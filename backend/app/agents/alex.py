"""工程 Agent：Alex —— 基于 deepagents 文件工具（ls / read_file / write_file / edit_file）写多文件 React 工程。"""
from __future__ import annotations

import asyncio
import json
import time
from functools import lru_cache
from typing import Any

from deepagents import create_deep_agent
from langchain_deepseek import ChatDeepSeek

from ..config import get_settings
from ..schemas import AlexRequest, AlexResult, UsageMeta
from .prompts import ALEX_SYSTEM_PROMPT

TEXT_EXT = (".html", ".htm", ".css", ".js", ".jsx", ".mjs", ".json", ".svg", ".txt", ".md")


class AlexError(RuntimeError):
    """Alex 执行失败（模型/解析/超时/未产出完整 React 工程）。"""


# 阶梯重试的最后一级：预算拉满仍失败时，主动降低单次输出规模（区块数、卡片数、分块写入）
_COMPACT_ADDENDUM = """

## 降级策略（本次生成已连续重试，务必优先保证交付一个能构建通过的完整工程）
- 页面最多 4 个区块，每区块最多 3 张卡片；组件最多拆 1 个（/src/components/ 下 1 个文件即可），砍掉非必要的装饰、重复样式与冗余文案。
- 禁止在回复里复述 JSX、代码或思考过程；写完文件后只输出一行版本说明。
- create 时允许分文件、分块写入：先 write_file 依次写入 /package.json、/index.html、/src/main.jsx、/src/styles.css，
  再写 /src/App.jsx 的骨架，用 edit_file 逐段补齐区块；单次工具参数不要过长。
- 目标是先交付一个能通过 vite build 的最小完整工程，而不是一次写完所有细节。
"""


def _build_llm(max_tokens: int) -> ChatDeepSeek:
    s = get_settings()
    if not s.deepseek_api_key:
        raise AlexError("DEEPSEEK_API_KEY 未配置（请复制 backend/.env.example 为 .env 并填入 Key）")
    return ChatDeepSeek(
        model=s.alex_model,
        api_key=s.deepseek_api_key,
        api_base=s.deepseek_base_url,
        temperature=s.alex_temperature,
        reasoning_effort="low",
        max_tokens=max_tokens,
        max_retries=2,
        request_timeout=120,
    )


@lru_cache(maxsize=4)
def get_alex_agent(max_tokens: int, compact: bool = False):
    """Alex 是 deep agent：文件工具直接操作 state['files'] 这个虚拟工作区，无需真实沙箱。

    按 (预算, 是否降规模) 缓存，最多 3 个实例，供阶梯重试切换配置。
    """
    prompt = ALEX_SYSTEM_PROMPT + (_COMPACT_ADDENDUM if compact else "")
    return create_deep_agent(
        model=_build_llm(max_tokens),
        system_prompt=prompt,
        name="alex",
    )


def _spec_text(req: AlexRequest) -> str:
    spec = req.spec
    if spec is None and isinstance(req.plan, dict):
        spec = req.plan.get("spec")
    if not spec:
        return ""
    return json.dumps(spec, ensure_ascii=False, separators=(",", ":"))


def _plan_text(req: AlexRequest) -> str:
    if not isinstance(req.plan, dict):
        return ""
    steps = req.plan.get("plan") or []
    lines = []
    for i, st in enumerate(steps, 1):
        if isinstance(st, dict):
            lines.append(f"{i}. {st.get('title', '')}：{st.get('detail', '')}")
    return "\n".join(lines)


def _project_missing(files: dict[str, str]) -> list[str]:
    """检查是否构成了一个完整的 React 工程；返回缺失项（空列表 = 完整）。"""
    missing: list[str] = []
    html = files.get("index.html") or ""
    low = html.lower()
    if len(html) < 80 or "id=\"root\"" not in html and "id='root'" not in html:
        missing.append("index.html（缺少 #root 挂载点）")
    elif "/src/main.jsx" not in html and "./src/main.jsx" not in html:
        missing.append("index.html（缺少指向 /src/main.jsx 的 module 脚本）")
    main = files.get("src/main.jsx") or ""
    if len(main) < 30 or "createRoot" not in main:
        missing.append("src/main.jsx（createRoot 入口）")
    app = files.get("src/App.jsx") or ""
    if len(app) < 40:
        missing.append("src/App.jsx（主组件）")
    return missing


def _files_brief(files: dict[str, str]) -> str:
    names = sorted(files.keys())[:12]
    return f"{len(files)} 个文件：{', '.join(names)}" if names else "无文件"


def _build_user_content(req: AlexRequest) -> str:
    parts: list[str] = []
    cur = req.current_files or {}
    html = cur.get("index.html", "")
    if req.kind == "create":
        parts.append("任务：从零实现新应用（create）")
        if req.project_name:
            parts.append(f"项目名称：{req.project_name}")
        parts.append("用户需求：\n" + req.instruction)
        if plan := _plan_text(req):
            parts.append("执行计划：\n" + plan)
        if spec := _spec_text(req):
            parts.append("Spec（JSON）：" + spec)
        parts.append(
            "请在虚拟工作区写入完整的 Vite + React 工程：/package.json、/index.html、/src/main.jsx、/src/styles.css、"
            "/src/App.jsx（以及需要的 /src/components/*.jsx），写完后输出一行版本说明。"
        )
    elif req.kind == "modify":
        parts.append("任务：按指令修改现有应用（modify）")
        if req.project_name:
            parts.append(f"项目名称：{req.project_name}")
        if req.prev_summary:
            parts.append(f"当前版本说明：{req.prev_summary}")
        parts.append(f"当前 React 工程已载入工作区（{_files_brief(cur)}）。")
        parts.append("用户修改指令：\n" + req.instruction)
        if spec := _spec_text(req):
            parts.append("最新 Spec（JSON）：" + spec)
        parts.append(
            "要求：先用 ls / read_file 读取相关文件（如 /src/App.jsx、/src/components/*.jsx、/src/styles.css），"
            "只修改指令涉及的部分，其余区块、样式、功能与文案原样保留；改动完成后写回对应文件，最后输出一行版本说明。"
        )
    else:  # repair
        parts.append("任务：修复错误（repair）：当前版本构建、校验或运行时未通过")
        if req.project_name:
            parts.append(f"项目名称：{req.project_name}")
        parts.append(f"当前 React 工程已载入工作区（{_files_brief(cur)}）。")
        if req.error_log:
            parts.append("错误信息：\n" + "\n".join(f"- {e}" for e in req.error_log[:12]))
        parts.append("用户反馈：\n" + req.instruction)
        parts.append(
            "要求：先 read_file 读取错误提到的文件，结合错误信息定位根因（JSX 语法、导入路径写错、缺文件/缺导出、"
            "导入未安装的包、空引用、hooks 时机等），做最小必要修复并写回对应文件；不得删除原有功能，最后输出一行版本说明。"
        )
    return "\n\n".join(parts)


def _collect_usage(messages: list[Any]) -> tuple[int, int, list[str]]:
    """累计 token 用量，并把工具调用整理成 `write_file("src/App.jsx")` 这类明细行。"""
    tokens_in = tokens_out = 0
    tool_calls: list[str] = []
    for m in messages:
        usage = getattr(m, "usage_metadata", None) or {}
        tokens_in += int(usage.get("input_tokens") or 0)
        tokens_out += int(usage.get("output_tokens") or 0)
        for tc in getattr(m, "tool_calls", None) or []:
            name = tc.get("name") if isinstance(tc, dict) else getattr(tc, "name", None)
            if not name:
                continue
            args = tc.get("args") if isinstance(tc, dict) else getattr(tc, "args", None)
            if isinstance(args, str):
                try:
                    args = json.loads(args)
                except ValueError:
                    args = {}
            path = ""
            if isinstance(args, dict):
                path = str(args.get("file_path") or args.get("path") or "").lstrip("/")
            tool_calls.append(f'{name}("/{path}")' if path else f"{name}()")
    return tokens_in, tokens_out, tool_calls


def _normalize_files(raw: dict[str, Any] | None) -> dict[str, str]:
    out: dict[str, str] = {}
    for path, data in (raw or {}).items():
        name = str(path).lstrip("/")
        if not name or ".." in name.split("/"):
            continue
        if name.split("/")[0] in ("node_modules", "dist", ".vite", ".git"):
            continue
        if not name.lower().endswith(TEXT_EXT):
            continue
        content: Any = data.get("content") if isinstance(data, dict) else data
        if isinstance(content, bytes):
            try:
                content = content.decode("utf-8")
            except UnicodeDecodeError:
                continue
        if isinstance(content, list):  # 兼容按行存储的实现
            content = "\n".join(str(x) for x in content)
        if isinstance(content, str):
            out[name] = content
    return out


def _salvage_from_tool_calls(messages: list[Any]) -> dict[str, str]:
    """state['files'] 里没有产出时，退而从 write_file / edit_file 的工具调用参数里抢救。"""
    out: dict[str, str] = {}
    for m in messages:
        for tc in getattr(m, "tool_calls", None) or []:
            name = tc.get("name") if isinstance(tc, dict) else getattr(tc, "name", None)
            args = tc.get("args") if isinstance(tc, dict) else getattr(tc, "args", None)
            if isinstance(args, str):
                try:
                    args = json.loads(args)
                except ValueError:
                    continue
            if not isinstance(args, dict):
                continue
            path = str(args.get("file_path") or args.get("path") or "").lstrip("/")
            if name == "write_file" and path and isinstance(args.get("content"), str):
                out[path] = args["content"]
            elif name == "edit_file" and path in out and isinstance(args.get("old_string"), str):
                out[path] = out[path].replace(args["old_string"], str(args.get("new_string") or ""), 1)
    return out


def _extract_summary(messages: list[Any], req: AlexRequest) -> str:
    text = ""
    for m in reversed(messages):
        if type(m).__name__ != "AIMessage":
            continue
        c = getattr(m, "content", "")
        if isinstance(c, list):
            c = "".join(x.get("text", "") if isinstance(x, dict) else str(x) for x in c)
        c = str(c or "").strip()
        if c:
            text = c
            break
    line = ""
    for raw in text.splitlines():
        s = raw.strip().strip("#>*-` ").strip()
        if s:
            line = s
            break
    if not line:
        line = {"create": "生成首版应用", "modify": "按指令修改应用", "repair": "自动修复错误"}[req.kind]
    line = line.replace("**", "").replace("`", "").rstrip("，,。.;；:：、 ")
    return line[:40].rstrip("，,。.;；:：、 ")


def _summarize_failure(state: dict[str, Any] | None) -> str:
    msgs = (state or {}).get("messages") or []
    if not msgs:
        return "无消息"
    last = msgs[-1]
    invalid = getattr(last, "invalid_tool_calls", None) or []
    finish = getattr(last, "response_metadata", {}).get("finish_reason")
    return f"{type(last).__name__} finish={finish} invalid_tool_calls={len(invalid)}"


async def run_alex(req: AlexRequest) -> AlexResult:
    """执行一次 Alex 编码：返回工作区最终文件、版本说明与用量。"""
    s = get_settings()
    # 阶梯式自动重试：首次 64K → 第二次 128K → 第三次 128K + 降规模策略
    steps = [
        (s.alex_max_tokens, False),
        (s.alex_retry_max_tokens, False),
        (s.alex_retry_max_tokens, True),
    ]
    user_content = _build_user_content(req)
    seeded = {"/" + k.lstrip("/"): {"content": v, "encoding": "utf-8"} for k, v in req.current_files.items() if isinstance(v, str)}

    t0 = time.perf_counter()
    state: dict[str, Any] | None = None
    files: dict[str, str] = {}
    last_error = ""
    tokens_in = tokens_out = 0  # 累计所有尝试（含失败/被重试的那次）的用量，避免少计
    tool_calls: list[str] = []
    for attempt, (max_tokens, compact) in enumerate(steps, 1):
        tag = f"第 {attempt} 次（预算 {max_tokens}{' + 降规模' if compact else ''}）"
        agent = get_alex_agent(max_tokens, compact)
        payload: dict[str, Any] = {"messages": [{"role": "user", "content": user_content}]}
        if seeded:
            payload["files"] = seeded
        try:
            state = await asyncio.wait_for(agent.ainvoke(payload, config={"recursion_limit": 40}), timeout=s.alex_timeout_s)
        except asyncio.TimeoutError as exc:
            raise AlexError(f"Alex 编码超时（>{s.alex_timeout_s:.0f}s，{tag}）") from exc
        except Exception as exc:  # noqa: BLE001
            last_error = f"{tag}：{type(exc).__name__}: {exc}"
            continue
        messages = state.get("messages", [])
        a, b, tc = _collect_usage(messages)
        tokens_in += a
        tokens_out += b
        files = _normalize_files(state.get("files"))
        missing = _project_missing(files)
        if missing:
            files = {**files, **_salvage_from_tool_calls(messages)}
            missing = _project_missing(files)
        if not missing:
            tool_calls = tc
            break
        last_error = (
            f"{tag}：未产出完整 React 工程（{_summarize_failure(state)}；"
            f"缺少 {'、'.join(missing)}；当前 {_files_brief(files)}）"
        )
        files = {}

    if not files or _project_missing(files):
        raise AlexError(f"Alex 编码失败（已自动重试 {len(steps)} 次）：{last_error}")

    elapsed_ms = int((time.perf_counter() - t0) * 1000)
    return AlexResult(
        files=files,
        summary=_extract_summary(messages, req),
        message=_extract_summary(messages, req),
        meta=UsageMeta(
            model=s.alex_model,
            elapsed_ms=elapsed_ms,
            input_tokens=tokens_in,
            output_tokens=tokens_out,
            tool_calls=tool_calls,
        ),
    )
