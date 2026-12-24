"""技术栈护栏：确定性识别用户指定的、平台不支持的框架 / 组件库。

平台生成产物固定为 React 18 + Vite 5 多文件工程（服务端共享工具链只预装了这一套依赖，
构建不联网、不跑 npm install）。当 build 意图里出现其它技术栈时，不直接忽略用户要求去生成 React，
而是先给一张确认卡片如实告知不支持，由用户决定是否改用 React + Vite。

识别刻意用确定性正则而不是 LLM：与 Verifier 一样属于「确定性步骤而非 LLM」，可复现、不消耗额度。
"""
from __future__ import annotations

import re

SUPPORTED_STACK = "React + Vite"

# (正则, 展示名)：按顺序匹配，更具体的排前面；只列平台确实不支持的栈。
_STACK_RULES: list[tuple[str, str]] = [
    (r"react\s*native", "React Native"),
    (r"next\.?js", "Next.js"),
    (r"nuxt", "Nuxt"),
    (r"(?<![a-z])vue\s*2(?![a-z0-9])", "Vue 2"),
    (r"(?<![a-z])vue(?:\s*3|\.js|js)?(?![a-z])", "Vue 3"),
    (r"angular", "Angular"),
    (r"svelte", "Svelte"),
    (r"jquery", "jQuery"),
    (r"flutter", "Flutter"),
    (r"小程序", "小程序"),
    (r"原生\s*(?:html|js|javascript)|纯\s*(?:html|静态|js)|无框架|不使用框架|不用框架|零框架", "原生 HTML / 无框架"),
    (r"element\s*[- ]?plus|element\s*ui", "Element Plus 组件库"),
    (r"ant\s*design|antd", "Ant Design 组件库"),
    (r"(?<![a-z])vant(?![a-z])", "Vant 组件库"),
    (r"tailwind", "Tailwind CSS"),
    (r"bootstrap", "Bootstrap"),
]
_COMPILED = [(re.compile(p, re.I), label) for p, label in _STACK_RULES]

# 否定语境豁免：仍是确定性规则，不让 LLM 参与。
# 「不要用 vue3，用 react 做…」「不要 angular，帮我做个落地页」这类句子只是提到不支持的栈，
# 并不是在指定它；直接弹确认卡片会与用户原话相悖。
_NEG_BEFORE = re.compile(r"(?:不要|不用|别用|不使用|不采用|不写|无需|摒弃|去掉|排除|而非用|不是用)[^，。；,;]{0,4}$")
_TURN_TO_REACT = re.compile(r"用\s*react", re.I)


def _is_dismissed(text: str, m: re.Match) -> bool:
    """命中位置前后是否表明用户「否定了这个栈」或「转而要用 React」。

    只看命中点前后很短的窗口，不跨句；避免把「用 Vue3 而不是 React」误判成豁免
    （该句 Vue3 前无否定词、后窗口是「而不是 React」而非「用 React」）。
    """
    before = text[max(0, m.start() - 14):m.start()]
    after = text[m.end():m.end() + 32]
    return bool(_NEG_BEFORE.search(before) or _TURN_TO_REACT.search(after))


def detect_unsupported_stack(message: str) -> str | None:
    """返回用户指定的、平台不支持的技术栈展示名；被否定 / 转向 React 的提及不算指定。"""
    text = (message or "").strip()
    if not text:
        return None
    for pattern, label in _COMPILED:
        for m in pattern.finditer(text):
            if _is_dismissed(text, m):
                continue
            return label
    return None


def stack_notice(stack: str) -> str:
    """确认卡片上的如实告知文案。"""
    return f"当前不支持创建 {stack} 项目，但可以用 {SUPPORTED_STACK} 实现你要的页面。"
