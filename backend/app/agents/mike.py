"""主 Agent：Mike（Team Leader）——基于 deepagents + LangChain + DeepSeek。"""
from __future__ import annotations

import asyncio
import json
import re
import time
from functools import lru_cache
from typing import Any

from deepagents import create_deep_agent
from langchain.agents.structured_output import ToolStrategy
from langchain_deepseek import ChatDeepSeek

from ..config import get_settings
from ..schemas import MikePlan, MikePlanRequest, MikePlanResponse, UsageMeta
from .prompts import MIKE_SYSTEM_PROMPT


class MikeError(RuntimeError):
    """Mike 执行失败（模型/解析/超时）。"""


def _build_llm() -> ChatDeepSeek:
    s = get_settings()
    if not s.deepseek_api_key:
        raise MikeError("DEEPSEEK_API_KEY 未配置（请复制 backend/.env.example 为 .env 并填入 Key）")
    return ChatDeepSeek(
        model=s.mike_model,
        api_key=s.deepseek_api_key,
        api_base=s.deepseek_base_url,
        temperature=s.mike_temperature,
        reasoning_effort=s.mike_reasoning_effort,
        max_retries=2,
        request_timeout=60,
    )


@lru_cache(maxsize=1)
def get_mike_agent():
    """Mike 是 deep agent：自带 todo 规划中间件 + 文件工具，结构化输出走 ToolStrategy。"""
    return create_deep_agent(
        model=_build_llm(),
        system_prompt=MIKE_SYSTEM_PROMPT,
        response_format=ToolStrategy(MikePlan),
        name="mike",
    )


def _build_user_content(req: MikePlanRequest) -> str:
    parts = []
    if req.project_name:
        parts.append(f"项目名称：{req.project_name}")
    if req.current_files:
        parts.append("当前版本文件：" + "、".join(req.current_files))
    if req.current_spec:
        parts.append("上一版 Spec（JSON）：" + json.dumps(req.current_spec, ensure_ascii=False))
    if req.history:
        parts.append("最近对话：\n" + "\n".join(f"- {h}" for h in req.history[-3:]))
    parts.append("用户最新需求：\n" + req.message)
    return "\n\n".join(parts)


def _collect_usage(messages: list[Any]) -> tuple[int, int, list[str]]:
    tokens_in = tokens_out = 0
    tool_calls: list[str] = []
    for m in messages:
        usage = getattr(m, "usage_metadata", None) or {}
        tokens_in += int(usage.get("input_tokens") or 0)
        tokens_out += int(usage.get("output_tokens") or 0)
        for tc in getattr(m, "tool_calls", None) or []:
            name = tc.get("name") if isinstance(tc, dict) else getattr(tc, "name", None)
            if name:
                tool_calls.append(name)
    return tokens_in, tokens_out, tool_calls


_FENCE_RE = re.compile(r"```")
_BASE_SUFFIXES = ("", "}", "]", "}]", "}}", "]]", "}]}")


def _closing_suffix(text: str) -> str:
    """扫一遍括号栈，推导末尾需要补的闭合串（忽略字符串字面量内的括号）。"""
    stack: list[str] = []
    in_str = esc = False
    for ch in text:
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch in "{[":
            stack.append("}" if ch == "{" else "]")
        elif ch in "}]" and stack and stack[-1] == ch:
            stack.pop()
    return ('"' if in_str else "") + "".join(reversed(stack))


def _candidate_bodies(args: str) -> list[str]:
    """从畸形参数里裁出几个可能的 JSON 正文：原样 / 去代码围栏 / 截到最后一个结构字符。"""
    start = args.find("{")
    if start < 0:
        return []
    body = args[start:].strip()
    out = [body]
    cut = _FENCE_RE.split(body, maxsplit=1)[0].rstrip()
    if cut and cut not in out:
        out.append(cut)
    last = None
    for m in re.finditer(r'[}\]"]', cut):
        last = m
    if last:
        trimmed = cut[: last.end()]
        if trimmed and trimmed not in out:
            out.append(trimmed)
    return out


def _salvage_invalid_tool_call(state: dict[str, Any]) -> MikePlan | None:
    """DeepSeek 偶尔会把结构化工具参数写坏：末尾少括号、多吐字符或包一层代码围栏。

    这里做确定性的轻量修复（跳过围栏 / 定位首个 { / 按括号栈补闭合串），再用 raw_decode
    取出第一个完整 JSON 对象并按 MikePlan 校验，避免整次调用白跑。
    实测畸形形态：根对象缺最外层 }（最多见）、尾部多一个 }、acceptance 数组未闭合、围栏未闭合。
    """
    decoder = json.JSONDecoder()
    for m in reversed(state.get("messages", [])):
        for itc in getattr(m, "invalid_tool_calls", None) or []:
            if itc.get("name") != "MikePlan":
                continue
            args = (itc.get("args") or "").strip()
            for body in _candidate_bodies(args):
                auto = _closing_suffix(body)
                for suffix in dict.fromkeys(("", auto, *_BASE_SUFFIXES)):
                    try:
                        obj, _ = decoder.raw_decode(body + suffix)
                        return MikePlan.model_validate(obj)
                    except Exception:  # noqa: BLE001 —— 换下一个候选 / 下一条 invalid call
                        continue
    return None


def _extract_plan(state: dict[str, Any]) -> MikePlan | None:
    raw = state.get("structured_response")
    if raw is not None:
        return raw if isinstance(raw, MikePlan) else MikePlan.model_validate(raw)
    return _salvage_invalid_tool_call(state)


def _summarize_failure(state: dict[str, Any]) -> str:
    last = (state.get("messages") or [None])[-1]
    if last is None:
        return "无消息"
    kinds = f"finish={getattr(last, 'response_metadata', {}).get('finish_reason')}"
    invalid = getattr(last, "invalid_tool_calls", None) or []
    return f"{type(last).__name__} {kinds} invalid_tool_calls={len(invalid)}"


async def run_mike(req: MikePlanRequest) -> MikePlanResponse:
    """执行一次 Mike 规划，返回结构化 Plan+Spec 与用量信息。"""
    s = get_settings()
    agent = get_mike_agent()
    payload = {"messages": [{"role": "user", "content": _build_user_content(req)}]}

    t0 = time.perf_counter()
    state: dict[str, Any] | None = None
    plan: MikePlan | None = None
    last_error = ""
    tokens_in = tokens_out = 0  # 累计所有尝试（含失败/被重试的那次）的用量，避免少计
    tool_calls: list[str] = []
    for attempt in range(1, 3):  # 模型偶发空响应/坏 JSON 时重试一次
        try:
            state = await asyncio.wait_for(agent.ainvoke(payload), timeout=s.mike_timeout_s)
        except asyncio.TimeoutError as exc:
            raise MikeError(f"Mike 规划超时（>{s.mike_timeout_s:.0f}s）") from exc
        except Exception as exc:  # noqa: BLE001 —— 统一转成 MikeError 由 API 层映射
            last_error = f"{type(exc).__name__}: {exc}"
            continue
        msgs = state.get("messages", [])
        a, b, tc = _collect_usage(msgs)
        tokens_in += a
        tokens_out += b
        try:
            plan = _extract_plan(state)
        except Exception as exc:  # noqa: BLE001
            last_error = f"结构化结果校验失败：{exc}"
            plan = None
        if plan is not None:
            tool_calls = tc
            break
        last_error = f"模型未返回可用结构化结果（{_summarize_failure(state)}）"

    if plan is None or state is None:
        raise MikeError(f"Mike 规划失败（已重试）：{last_error}")

    elapsed_ms = int((time.perf_counter() - t0) * 1000)
    return MikePlanResponse(
        plan=plan,
        meta=UsageMeta(
            model=s.mike_model,
            elapsed_ms=elapsed_ms,
            input_tokens=tokens_in,
            output_tokens=tokens_out,
            tool_calls=tool_calls,
        ),
    )
