"""Verifier：确定性的静态校验步骤（不走 LLM）。

运行时错误由预览页的 onerror / unhandledrejection 实时上报（见 api.py 的 /runtime-errors）；
后端 headless Chromium 运行验证见 runtime_check.py。这里负责生成后、修复后的静态检查：
结构完整、标签配对、存储/外链等资源约束。
"""
from __future__ import annotations

import re

_SIZE_MIN = 200

# 生成页可以用 localStorage 持久化：预览注入的存储兼容层（api.py 的 _STORAGE_SHIM）会在页面脚本之前
# 接管 window.localStorage，写入经 postMessage 回写后端、按项目保存，刷新 / 重开工作台后恢复。
# 所以 localStorage 只做提示不再判失败；indexedDB / document.cookie 未被兼容层接管，仍不可用。
_LOCAL_STORAGE_RE = re.compile(r"localStorage\s*[.\[]")
_OTHER_STORAGE_RE = re.compile(r"indexedDB\s*[.\[]|document\.cookie")


def verify_files(files: dict[str, str]) -> dict:
    """返回 {passed, checks:[{name, ok, note}], errors:[str], bytes}。"""
    checks: list[dict] = []
    html = files.get("index.html") or ""
    low = html.lower()
    size = len(html.encode("utf-8"))
    kb = round(size / 1024, 1)

    ok = size >= _SIZE_MIN and "<html" in low and "</html>" in low
    checks.append({"name": "HTML 结构完整", "ok": ok, "note": f"index.html · {kb} KB"})

    opens = len(re.findall(r"<script\b", html, re.I))
    closes = len(re.findall(r"</script\s*>", html, re.I))
    ok = opens == closes and opens >= 1
    note = f"<script> × {opens}" if opens == closes else f"开 {opens} / 闭 {closes}"
    if opens == 0:
        note = "未包含内联脚本"
    checks.append({"name": "内联脚本配对", "ok": ok, "note": note})

    so = len(re.findall(r"<style\b", html, re.I))
    sc = len(re.findall(r"</style\s*>", html, re.I))
    checks.append({"name": "内联样式配对", "ok": so == sc, "note": f"<style> × {so}"})

    use_local = bool(_LOCAL_STORAGE_RE.search(html))
    other = sorted({m.group(0) for m in _OTHER_STORAGE_RE.finditer(html)})
    if use_local:
        storage_note = "使用 localStorage（预览兼容层已接管，按项目保存，刷新保留）"
    else:
        storage_note = "未使用本地存储，刷新后状态重置"
    if other:
        storage_note += "；另命中 " + "、".join(other[:2]) + "（不可用）"
    checks.append(
        {
            "name": "数据持久化",
            "ok": not other,
            "note": storage_note,
        }
    )

    ext = re.findall(
        r"<(?:script|link|img|iframe|source|video|audio)\b[^>]*\b(?:src|href)\s*=\s*[\"']\s*(?:https?:)?//",
        html,
        re.I,
    )
    if re.search(r"@import\s+(?:url\()?\s*[\"']?\s*(?:https?:)?//", html, re.I):
        ext.append("@import")
    checks.append(
        {
            "name": "无外部资源依赖",
            "ok": not ext,
            "note": f"发现 {len(ext)} 处外链" if ext else "全部内联，可离线运行",
        }
    )

    errors = [f"Verifier 静态检查未通过：{c['name']}（{c['note']}）" for c in checks if not c["ok"]]
    return {"passed": not errors, "checks": checks, "errors": errors, "bytes": size}


def check_lines(report: dict) -> list[str]:
    """把 checks 转成 Working Process 步骤里可展开的明细行。"""
    return [f"{'✓' if c['ok'] else '✕'} {c['name']}：{c['note']}" for c in report.get("checks", [])]
