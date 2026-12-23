"""对话型回复：chat（咨询直接回答）/ clarify（反问澄清）/ search（DeepSeek 联网搜索）。"""
from __future__ import annotations

import asyncio
import time
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlparse

import httpx
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langchain_deepseek import ChatDeepSeek

from ..config import get_settings
from ..schemas import ReplyResult, UsageMeta
from .prompts import CHAT_SYSTEM_PROMPT, CLARIFY_SYSTEM_PROMPT, SEARCH_SYSTEM_PROMPT


class ReplyError(RuntimeError):
    """回复生成失败（模型/搜索接口/超时）。"""


def _location_note(location: str | None, declined: bool = False) -> str:
    """把用户位置写进 system prompt；未知/已跳过时明确说明，避免模型拿历史对话里的城市当作用户所在地。"""
    if location:
        return (
            f"\n\n【用户当前位置】{location}（来自浏览器定位或 IP 估算）。"
            "当用户说「我这里 / 我这边 / 本地 / 附近」时指的就是这里；涉及本地天气、本地资讯等请直接使用该位置，不要再反问城市。"
        )
    if declined:
        return (
            "\n\n【用户当前位置】用户已明确选择不提供位置。"
            "即使历史对话或搜索结果里出现过某个城市，也不要把它当作用户所在地，不要替用户假定城市去回答本地天气、本地资讯等；"
            "遇到依赖位置的问题（如「我这里天气」），先简短说明不知道用户所在城市，请其告知城市名（或说明取决于所在城市），不要直接给出某个城市的具体信息。"
        )
    return (
        "\n\n【用户当前位置】未知（尚未确认）。"
        "如果用户说「我这里 / 本地 / 附近」但没说城市，先说明不知道其所在城市并请用户告知城市名；不要把历史对话里的城市当作用户所在地。"
    )


def _build_llm(temperature: float) -> ChatDeepSeek:
    s = get_settings()
    if not s.deepseek_api_key:
        raise ReplyError("DEEPSEEK_API_KEY 未配置（请复制 backend/.env.example 为 .env 并填入 Key）")
    return ChatDeepSeek(
        model=s.mike_model,
        api_key=s.deepseek_api_key,
        api_base=s.deepseek_base_url,
        temperature=temperature,
        reasoning_effort="low",
        max_retries=2,
        request_timeout=45,
    )


def _filter_history(history: list[str], location_declined: bool) -> list[str]:
    """用户明确跳过位置确认时，不把历史里的助手回答喂给模型，避免它沿用之前回答里出现过的城市。"""
    if not location_declined:
        return history
    return [item for item in history if item.startswith("user: ")]


def _history_messages(history: list[str], limit: int = 4) -> list:
    """把 'role: content' 形式的历史转成消息对象（截断过长内容，避免把代码整段塞回去）。"""
    out: list = []
    for item in history[-limit:]:
        role, sep, content = item.partition(": ")
        if not sep:
            continue
        content = content.strip()
        if len(content) > 500:
            content = content[:500] + "…"
        if role == "user":
            out.append(HumanMessage(content=content))
        elif role == "assistant":
            out.append(AIMessage(content=content))
    return out


def _text_of(content: Any) -> str:
    if isinstance(content, list):
        return "".join(x.get("text", "") if isinstance(x, dict) else str(x) for x in content)
    return str(content or "")


async def _generate(
    system_prompt: str,
    message: str,
    history: list[str],
    temperature: float = 0.4,
    location: str | None = None,
    location_declined: bool = False,
) -> ReplyResult:
    s = get_settings()
    llm = _build_llm(temperature)
    msgs = [
        SystemMessage(content=system_prompt + _location_note(location, location_declined)),
        *_history_messages(_filter_history(history, location_declined)),
        HumanMessage(content=message),
    ]
    t0 = time.perf_counter()
    last_error = ""
    for _ in range(2):
        try:
            resp = await asyncio.wait_for(llm.ainvoke(msgs), timeout=s.reply_timeout_s)
        except asyncio.TimeoutError:
            last_error = f"回复超时（>{s.reply_timeout_s:.0f}s）"
            continue
        except Exception as exc:  # noqa: BLE001
            last_error = f"{type(exc).__name__}: {exc}"
            continue
        text = _text_of(getattr(resp, "content", "")).strip()
        if text:
            usage = getattr(resp, "usage_metadata", None) or {}
            return ReplyResult(
                content=text,
                meta=UsageMeta(
                    model=s.mike_model,
                    elapsed_ms=int((time.perf_counter() - t0) * 1000),
                    input_tokens=int(usage.get("input_tokens") or 0),
                    output_tokens=int(usage.get("output_tokens") or 0),
                    tool_calls=[],
                ),
            )
        last_error = "模型返回空内容"
    raise ReplyError(f"回复生成失败（已重试）：{last_error}")


async def chat_reply(
    message: str, history: list[str] | None = None, location: str | None = None, location_declined: bool = False
) -> ReplyResult:
    """咨询/闲聊：基于模型已有知识如实回答。"""
    return await _generate(
        CHAT_SYSTEM_PROMPT, message, history or [], temperature=0.4, location=location, location_declined=location_declined
    )


async def clarify_reply(
    message: str, history: list[str] | None = None, location: str | None = None, location_declined: bool = False
) -> ReplyResult:
    """意图不明确：反问一句澄清。"""
    return await _generate(
        CLARIFY_SYSTEM_PROMPT, message, history or [], temperature=0.5, location=location, location_declined=location_declined
    )


# ---------------- DeepSeek 联网搜索（Chat Completions + deepseek_web_search 服务端工具） ----------------

def _clean_url(url: str) -> str:
    """只保留 http/https 链接（避免 javascript: 等协议被渲染成可点击来源）。"""
    url = (url or "").strip().split("#")[0]
    try:
        u = urlparse(url)
    except ValueError:
        return ""
    return url if u.scheme in ("http", "https") and u.netloc else ""


def _host_of(url: str) -> str:
    try:
        host = urlparse(url).hostname or ""
        return host[4:] if host.startswith("www.") else host
    except ValueError:
        return ""


def _collect_tools(message: dict[str, Any], max_sources: int) -> tuple[list[dict], list[str], list[str]]:
    """从 server_tool_calls / annotations 里提取来源、检索词与实际调用的工具。"""
    sources: list[dict] = []
    queries: list[str] = []
    tools: list[str] = []
    seen: set[str] = set()

    def add(title: str, url: str, site_name: str = "", snippet: str = "") -> None:
        url = _clean_url(url or "")
        if not url or url in seen:
            return
        seen.add(url)
        sources.append(
            {
                "title": (title or _host_of(url) or url)[:120],
                "url": url,
                "site_name": (site_name or _host_of(url))[:40],
                "snippet": (snippet or "").replace("\n", " ").strip()[:140],
            }
        )

    for step in message.get("server_tool_calls") or []:
        for call in step.get("calls") or []:
            if call.get("type") != "deepseek_web_search":
                continue
            if "deepseek_web_search" not in tools:
                tools.append("deepseek_web_search")
            action = call.get("action") or {}
            if action.get("type") == "search":
                for q in action.get("queries") or []:
                    q = str(q).strip()
                    if q and q not in queries:
                        queries.append(q)
            for src in call.get("sources") or []:
                if isinstance(src, dict) and src.get("url"):
                    add(str(src.get("title") or ""), str(src.get("url")), str(src.get("site_name") or ""), str(src.get("snippet") or ""))

    for ann in message.get("annotations") or []:
        if isinstance(ann, dict) and ann.get("type") == "url_citation":
            uc = ann.get("url_citation") or {}
            add(str(uc.get("title") or ""), str(uc.get("url") or ""))

    return sources[:max_sources], queries[:4], tools


async def web_search_reply(
    message: str, history: list[str] | None = None, location: str | None = None, location_declined: bool = False
) -> ReplyResult:
    """联网查询：调用 DeepSeek 服务端工具 deepseek_web_search（非思考模式），返回带来源的回答。"""
    s = get_settings()
    if not s.deepseek_api_key:
        raise ReplyError("DEEPSEEK_API_KEY 未配置（请复制 backend/.env.example 为 .env 并填入 Key）")

    today = datetime.now(timezone(timedelta(hours=8))).strftime("%Y-%m-%d")
    system = (
        f"{SEARCH_SYSTEM_PROMPT}\n\n今天日期：{today}（北京时间）。涉及「最近/本周/今天」等相对时间时以这个日期为准。"
        + _location_note(location, location_declined)
    )
    messages: list[dict[str, str]] = [{"role": "system", "content": system}]
    for item in _filter_history(list(history or []), location_declined)[-4:]:
        role, sep, content = item.partition(": ")
        if not sep:
            continue
        content = content.strip()
        if len(content) > 500:
            content = content[:500] + "…"
        if role in ("user", "assistant"):
            messages.append({"role": role, "content": content})
    messages.append({"role": "user", "content": message})

    payload = {
        "model": s.search_model,
        "messages": messages,
        "tools": [{"type": "deepseek_web_search"}],
        "thinking": {"type": "disabled"},
        "stream": False,
    }
    headers = {"Authorization": f"Bearer {s.deepseek_api_key}", "Content-Type": "application/json"}
    url = f"{s.deepseek_base_url.rstrip('/')}/chat/completions"

    t0 = time.perf_counter()
    last_error = ""
    data: dict[str, Any] | None = None
    async with httpx.AsyncClient(timeout=httpx.Timeout(s.search_timeout_s, connect=15.0)) as client:
        for _ in range(2):
            try:
                resp = await client.post(url, headers=headers, json=payload)
            except httpx.TimeoutException:
                last_error = f"联网搜索超时（>{s.search_timeout_s:.0f}s）"
                continue
            except httpx.HTTPError as exc:
                last_error = f"联网搜索网络错误：{type(exc).__name__}: {exc}"
                continue
            body: dict[str, Any]
            try:
                body = resp.json()
            except ValueError:
                last_error = f"联网搜索返回非 JSON（HTTP {resp.status_code}）"
                continue
            if resp.status_code != 200 or (isinstance(body.get("error"), dict) and not body.get("choices")):
                err = body.get("error") if isinstance(body.get("error"), dict) else {}
                last_error = f"联网搜索失败（HTTP {resp.status_code}）：{err.get('message') or str(body)[:160]}"
                if resp.status_code < 500 and resp.status_code != 429:
                    break  # 4xx 参数/权限类错误重试无意义
                continue
            data = body
            break

    if data is None:
        raise ReplyError(last_error or "联网搜索失败")

    choice = (data.get("choices") or [{}])[0]
    msg = choice.get("message") or {}
    finish = choice.get("finish_reason")
    content = _text_of(msg.get("content")).strip()
    sources, queries, tools = _collect_tools(msg, s.search_max_sources)
    if not content:
        if finish == "content_filter":
            content = "这个问题检索到的内容被安全策略拦截了，换个问法再试试？"
        else:
            content = "这次没搜到足够可靠的信息，可以换个更具体的问法，或补充时间、地域等条件再试。"
    usage = data.get("usage") or {}
    meta = UsageMeta(
        model=s.search_model,
        elapsed_ms=int((time.perf_counter() - t0) * 1000),
        input_tokens=int(usage.get("prompt_tokens") or 0),
        output_tokens=int(usage.get("completion_tokens") or 0),
        tool_calls=tools,
    )
    return ReplyResult(content=content, sources=sources, queries=queries, meta=meta)
