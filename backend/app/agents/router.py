"""意图路由：判断用户消息属于 build（生成/修改页面）/ chat（咨询直接回答）/ search（联网查询）/ clarify（反问澄清）。"""
from __future__ import annotations

import asyncio
import json
import time
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from typing import Any

from deepagents import create_deep_agent
from langchain.agents.structured_output import ToolStrategy
from langchain_deepseek import ChatDeepSeek

from ..config import get_settings
from ..schemas import RouteDecision, RouterRequest, UsageMeta
from .prompts import ROUTER_SYSTEM_PROMPT


class RouterError(RuntimeError):
    """意图识别失败（模型/解析/超时）。"""


def _build_llm() -> ChatDeepSeek:
    s = get_settings()
    if not s.deepseek_api_key:
        raise RouterError("DEEPSEEK_API_KEY 未配置（请复制 backend/.env.example 为 .env 并填入 Key）")
    return ChatDeepSeek(
        model=s.mike_model,
        api_key=s.deepseek_api_key,
        api_base=s.deepseek_base_url,
        temperature=0.0,
        reasoning_effort="low",
        max_retries=2,
        request_timeout=40,
    )


@lru_cache(maxsize=1)
def get_router_agent():
    return create_deep_agent(
        model=_build_llm(),
        system_prompt=ROUTER_SYSTEM_PROMPT,
        response_format=ToolStrategy(RouteDecision),
        name="router",
    )


def _today_str() -> str:
    """北京时间今天（给模型注入当前日期，避免把「最近一周」算成过时的日期范围）。"""
    return datetime.now(timezone(timedelta(hours=8))).strftime("%Y-%m-%d")


def _build_user_content(req: RouterRequest) -> str:
    parts: list[str] = [f"今天日期：{_today_str()}（北京时间）"]
    if req.location:
        parts.append(f"用户当前位置：{req.location}（用户说「我这里 / 本地 / 附近 / 这边」时指的就是这里）")
    elif req.location_declined:
        parts.append("用户当前位置：未知（用户已选择不提供位置；本次不要再请求位置确认，needs_location 必须为 false）")
    else:
        parts.append("用户当前位置：未知（尚未确认；问题若依赖用户所在位置，needs_location 填 true）")
    if req.project_name:
        parts.append(f"当前项目：{req.project_name}（{'已有生成版本' if req.has_app else '尚未生成过页面'}）")
    if req.history:
        parts.append("最近对话：\n" + "\n".join(f"- {h}" for h in req.history[-4:]))
    parts.append("用户最新消息：\n" + req.message)
    return "\n\n".join(parts)


def _salvage_invalid_tool_call(state: dict[str, Any]) -> RouteDecision | None:
    """DeepSeek 偶发函数参数 JSON 尾部多字符，从 invalid_tool_calls 里 raw_decode 抢救。"""
    decoder = json.JSONDecoder()
    for m in reversed(state.get("messages", [])):
        for itc in getattr(m, "invalid_tool_calls", None) or []:
            if itc.get("name") != "RouteDecision":
                continue
            args = (itc.get("args") or "").lstrip()
            try:
                obj, _ = decoder.raw_decode(args)
                return RouteDecision.model_validate(obj)
            except Exception:  # noqa: BLE001
                continue
    return None


def _extract(state: dict[str, Any]) -> RouteDecision | None:
    raw = state.get("structured_response")
    if raw is not None:
        return raw if isinstance(raw, RouteDecision) else RouteDecision.model_validate(raw)
    return _salvage_invalid_tool_call(state)


def _collect_usage(messages: list[Any]) -> tuple[int, int, list[str]]:
    tokens_in = tokens_out = 0
    tools: list[str] = []
    for m in messages:
        usage = getattr(m, "usage_metadata", None) or {}
        tokens_in += int(usage.get("input_tokens") or 0)
        tokens_out += int(usage.get("output_tokens") or 0)
        for tc in getattr(m, "tool_calls", None) or []:
            name = tc.get("name") if isinstance(tc, dict) else getattr(tc, "name", None)
            if name:
                tools.append(name)
    return tokens_in, tokens_out, tools


def _normalize(d: RouteDecision, message: str) -> RouteDecision:
    queries = [q.strip() for q in (d.queries or []) if q and q.strip()][:3]
    if d.intent == "search":
        if not queries:
            queries = [message.strip()[:40]]
    else:
        queries = []
    reason = (d.reason or "").strip()[:40]
    needs_location = bool(d.needs_location) and d.intent != "build"
    return RouteDecision(intent=d.intent, reason=reason, queries=queries, needs_location=needs_location)


async def route_intent(req: RouterRequest) -> tuple[RouteDecision, UsageMeta]:
    """识别用户意图，返回 RouteDecision 与用量。"""
    s = get_settings()
    agent = get_router_agent()
    payload = {"messages": [{"role": "user", "content": _build_user_content(req)}]}
    t0 = time.perf_counter()
    state: dict[str, Any] | None = None
    decision: RouteDecision | None = None
    last_error = ""
    for _ in range(2):  # 偶发空响应/坏 JSON 重试一次
        try:
            state = await asyncio.wait_for(agent.ainvoke(payload), timeout=s.router_timeout_s)
        except asyncio.TimeoutError as exc:
            raise RouterError(f"意图识别超时（>{s.router_timeout_s:.0f}s）") from exc
        except Exception as exc:  # noqa: BLE001
            last_error = f"{type(exc).__name__}: {exc}"
            continue
        try:
            decision = _extract(state)
        except Exception as exc:  # noqa: BLE001
            last_error = f"结构化结果校验失败：{exc}"
            decision = None
        if decision is not None:
            break
        last = (state.get("messages") or [None])[-1]
        last_error = f"模型未返回可用结构化结果（{type(last).__name__ if last else '无消息'}）"

    if decision is None or state is None:
        raise RouterError(f"意图识别失败（已重试）：{last_error}")

    decision = _normalize(decision, req.message)
    tokens_in, tokens_out, tools = _collect_usage(state.get("messages", []))
    meta = UsageMeta(
        model=s.mike_model,
        elapsed_ms=int((time.perf_counter() - t0) * 1000),
        input_tokens=tokens_in,
        output_tokens=tokens_out,
        tool_calls=tools,
    )
    return decision, meta
