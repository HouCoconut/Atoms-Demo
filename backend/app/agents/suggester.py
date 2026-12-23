"""版本完成后的一句「下一步修改建议」（deepseek-flash，≤30 字）。

输入：项目名、本版 summary、当前版本 HTML 的精简摘要、最近对话；
输出：一句以动词开头、具体可执行的修改建议；失败/超时返回空串（不影响主流程）。
"""
from __future__ import annotations

import asyncio
import html as html_lib
import re

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_deepseek import ChatDeepSeek

from ..config import get_settings

SUGGEST_SYSTEM_PROMPT = """你是一位挑剔的产品设计与前端评审，在一版网页刚刚生成/修改完成后，给用户一句「下一步可以怎么改」的建议。

硬性要求：
1. 只输出这一句建议本身：不要编号、不要引号、不要解释、不要出现「建议」「可以试试」之类的引导语，末尾不加句号或感叹号。
2. 中文，不超过 30 个字，以动词开头（例如「加上」「改成」「补充」「把…」），具体、可执行，让用户点一下就能直接发出去开工。
3. 必须针对这一版页面的真实内容：优先提信息层级 / 交互反馈 / 移动端适配 / 视觉统一 / 贴合场景的小功能；不要建议页面里已经存在的东西（例如页面已是深色主题就别再建议改深色、已有固定底栏就别再建议固定底栏）。
4. 只提一个点，不要用「并」「和」把两件事串在一起。"""

_TAG_RE = re.compile(r"<[^>]+>")
_SCRIPT_RE = re.compile(r"<(script|style)[^>]*>.*?</\1>", re.S | re.I)


def _plain(text: str) -> str:
    """去标签 + 反转义 + 压缩空白。"""
    text = _TAG_RE.sub(" ", text or "")
    text = html_lib.unescape(text)
    return re.sub(r"\s+", " ", text).strip()


def _first(pattern: str, html: str) -> str:
    m = re.search(pattern, html, re.S | re.I)
    return _plain(m.group(1)) if m else ""


def _all(pattern: str, html: str, limit: int) -> list[str]:
    out = []
    for m in re.finditer(pattern, html, re.S | re.I):
        t = _plain(m.group(1))
        if t and t not in out:
            out.append(t)
        if len(out) >= limit:
            break
    return out


def page_digest(html: str, *, text_limit: int = 600) -> str:
    """把 HTML 压成给模型看的短摘要：标题 / 标题层级 / 按钮 / 输入提示 / CSS 变量 / 可见文字。"""
    html = html or ""
    parts: list[str] = []
    title = _first(r"<title[^>]*>(.*?)</title>", html)
    if title:
        parts.append("页面标题：" + title)
    heads = _all(r"<h[1-3][^>]*>(.*?)</h[1-3]>", html, 8)
    if heads:
        parts.append("标题层级：" + " / ".join(heads))
    buttons = _all(r"<button[^>]*>(.*?)</button>", html, 10)
    if buttons:
        parts.append("按钮：" + " / ".join(buttons))
    placeholders = []
    for m in re.finditer(r"""placeholder=["']([^"']+)["']""", html, re.I):
        t = _plain(m.group(1))
        if t and t not in placeholders:
            placeholders.append(t)
        if len(placeholders) >= 6:
            break
    if placeholders:
        parts.append("输入提示：" + " / ".join(placeholders))
    vars_ = []
    for m in re.finditer(r"(--[\w-]+)\s*:\s*([^;\n}]{1,40})", html):
        item = f"{m.group(1)}={m.group(2).strip()}"
        if item not in vars_:
            vars_.append(item)
        if len(vars_) >= 10:
            break
    if vars_:
        parts.append("CSS 变量：" + ", ".join(vars_))
    body = _SCRIPT_RE.sub(" ", html)
    text = _plain(body)
    if text:
        parts.append("可见文字：" + text[:text_limit] + ("…" if len(text) > text_limit else ""))
    return "\n".join(parts)


def clean_suggestion(raw: str, limit: int = 30) -> str:
    """清洗模型输出：取第一行、去掉编号/引号/前缀/句末标点，超过 limit 字截断。"""
    if not raw:
        return ""
    text = str(raw).strip()
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    if not lines:
        return ""
    s = lines[0]
    s = re.sub(r"^(?:[-*•·]\s*|\d+[.、)）]\s*)", "", s)
    s = re.sub(r"^(?:建议|下一步|修改建议)[:：]\s*", "", s)
    s = s.strip().strip("\"'“”‘’「」『』《》【】[]()（）`")
    s = s.rstrip("。．.！!～~；;，,")
    if len(s) > limit:
        s = s[:limit].rstrip("，,、；;：: ")
    return s.strip()


async def suggest_next_step(
    *,
    project_name: str | None,
    summary: str | None,
    html: str | None,
    history: list[str] | None = None,
    goal: str | None = None,
    timeout_s: float | None = None,
) -> str:
    """调 deepseek-flash 生成一句 ≤30 字的下一步修改建议；任何失败返回空串。"""
    s = get_settings()
    if not s.deepseek_api_key:
        return ""
    timeout = float(timeout_s or s.suggest_timeout_s)
    digest = page_digest(html or "")
    hist_lines = [h.strip() for h in (history or []) if h and h.strip()][-4:]
    user_msg = (
        f"项目名称：{project_name or '未命名项目'}\n"
        f"本版说明：{(summary or '').strip() or '（无）'}\n"
        f"核心需求：{(goal or '').strip()[:200] or '（未知）'}\n"
        f"最近对话：{'；'.join(h[:120] for h in hist_lines) or '（无）'}\n"
        "--- 当前页面摘要 ---\n"
        f"{digest}"
    )
    llm = ChatDeepSeek(
        model=s.mike_model,
        api_key=s.deepseek_api_key,
        api_base=s.deepseek_base_url,
        temperature=0.6,
        reasoning_effort="low",  # deepseek-flash 偶尔会先思考一段：给足 output 预算，避免思考吃满后没有正文
        max_tokens=800,
        max_retries=1,
        request_timeout=timeout,
    )
    try:
        resp = await asyncio.wait_for(
            llm.ainvoke([SystemMessage(content=SUGGEST_SYSTEM_PROMPT), HumanMessage(content=user_msg)]),
            timeout=timeout + 5,
        )
    except Exception:  # noqa: BLE001 —— 建议只是锦上添花，失败静默
        return ""
    content = resp.content if isinstance(resp.content, str) else str(resp.content or "")
    return clean_suggestion(content)
