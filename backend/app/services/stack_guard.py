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


def detect_unsupported_stack(message: str) -> str | None:
    """返回用户指定的、平台不支持的技术栈展示名；没有则返回 None。"""
    text = (message or "").strip()
    if not text:
        return None
    for pattern, label in _COMPILED:
        if pattern.search(text):
            return label
    return None


def stack_notice(stack: str) -> str:
    """确认卡片上的如实告知文案。"""
    return f"当前不支持创建 {stack} 项目，但可以用 {SUPPORTED_STACK} 实现你要的页面。"
