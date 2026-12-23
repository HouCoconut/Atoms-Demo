"""Verifier：确定性的静态校验步骤（不走 LLM）。

运行时错误由预览页的 onerror / unhandledrejection 实时上报（见 api.py 的 /runtime-errors），
这里负责生成后、修复后的静态检查：结构完整、标签配对、无受限 API、无外链。
"""
from __future__ import annotations

import re

_SIZE_MIN = 200

# 受限 iframe（sandbox 无 allow-same-origin）里访问这些 API 会抛 SecurityError。
# 但生成页面普遍把存储访问包在 try/catch 里并做内存态降级（刷新即重置），属于安全写法，
# 不应被静态检查拦下进入无意义的自动修复；真正的运行时错误由预览页 onerror 上报链路兜底。
_STORAGE_API_RE = re.compile(r"(?:localStorage|sessionStorage)\s*[.\[]|indexedDB\s*[.\[]|document\.cookie")
_TRY_OPEN_RE = re.compile(r"\btry\s*\{", re.I)
_CATCH_CLOSE_RE = re.compile(r"\}\s*catch\b", re.I)
_GUARD_BEFORE = 600
_GUARD_AFTER = 200


def _storage_guarded(html: str, positions: list[int]) -> bool:
    """每个受限存储访问点是否真的被 try{...}catch 紧邻包裹。

    只检查「命中点前有 try{、后有 }catch」，避免页面别处存在无关的 try/catch 就把裸调用误放行。
    """
    for pos in positions:
        before = html[max(0, pos - _GUARD_BEFORE): pos]
        after = html[pos: min(len(html), pos + _GUARD_AFTER)]
        if not _TRY_OPEN_RE.search(before) or not _CATCH_CLOSE_RE.search(after):
            return False
    return True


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

    hits = list(_STORAGE_API_RE.finditer(html))
    used = sorted({m.group(0) for m in hits})
    guarded = _storage_guarded(html, [m.start() for m in hits])
    if not used:
        storage_note = "未使用 localStorage 等"
    elif guarded:
        storage_note = "命中 " + "、".join(used[:3]) + "（已 try/catch 降级）"
    else:
        storage_note = "命中 " + "、".join(used[:3]) + "（裸调用，受限 iframe 内会抛异常）"
    checks.append(
        {
            "name": "无受限存储访问",
            "ok": not used or guarded,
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
