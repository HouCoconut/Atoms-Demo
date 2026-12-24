"""后端运行时验证：用 headless Chromium 真正打开生成页面并观察它。

静态校验只能看 HTML 文本；这一步把预览 URL 交给真实浏览器加载（与应用内 iframe 相同的
CSP sandbox），等 JS 渲染完成后检查：是否加载成功、是否渲染出内容、有没有未捕获异常 /
console.error、点击一个主要按钮是否出错。失败项会作为错误日志交给 Alex 自动修复。

Playwright / 浏览器属于可选基础设施：本地未安装时本步骤降级为「跳过」，不让 run 失败。
"""
from __future__ import annotations

import asyncio
import logging
import os
import re
import shutil
import tempfile
import time
from typing import Any, Callable

log = logging.getLogger("atoms.runtime")

# 未显式配置时回落到部署约定目录（systemd 里也配了同一路径，双保险）
if not os.environ.get("PLAYWRIGHT_BROWSERS_PATH") and os.name != "nt" and os.path.isdir("/opt/ms-playwright"):
    os.environ["PLAYWRIGHT_BROWSERS_PATH"] = "/opt/ms-playwright"

# 1.8G 小内存机器：同一时间只允许一个 Chromium 实例
_SEM = asyncio.Semaphore(1)

# 服务以非 root 用户（systemd User=atoms）运行，Chromium 原生沙箱可用。
# 注意 Playwright 的 chromium_sandbox 默认 False，会自行注入 --no-sandbox；必须显式置 True，
# 让每个任务的独立进程 + 独立 profile 目录里的渲染进程真正受 Chromium 进程级沙箱约束。
# 再加 V8 堆上限，避免单个生成页把内存吃满；与 45s 总超时、并发 1、用完即删一起构成资源与隔离约束。
_LAUNCH_ARGS = [
    "--disable-dev-shm-usage",
    "--disable-gpu",
    "--disable-extensions",
    "--disable-background-networking",
    "--js-flags=--max-old-space-size=256",
]
_NAV_TIMEOUT_MS = 15000
_SETTLE_MS = 700
_PROBE_WAIT_MS = 400
_OVERALL_TIMEOUT_S = 45.0

_NOISE_RE = re.compile(r"favicon\.ico", re.I)

_METRICS_JS = """() => {
  const body = document.body;
  const text = ((body && body.innerText) || '').replace(/\\s+/g, ' ').trim();
  const interactive = document.querySelectorAll('button, a[href], input, select, textarea, [role="button"], [onclick]').length;
  const media = document.querySelectorAll('canvas, svg, img, video').length;
  return { textLen: text.length, interactive, media };
}"""

# 选一个安全的主交互按钮做点击探测：跳过明显有破坏性/会跳走的文案
_PROBE_JS = """() => {
  const bad = /删除|清空|重置|退出|关闭|取消|结算|支付|提交|登录|返回|注销|logout|delete|clear|reset|close|cancel|sign ?out/i;
  const els = Array.from(document.querySelectorAll('button, [role="button"], a[href], input[type="button"], input[type="submit"]'));
  for (const el of els) {
    if (el.disabled) continue;
    if (el.offsetParent === null) continue;
    const label = ((el.innerText || el.value || el.getAttribute('aria-label')) || '').trim();
    if (!label) continue;
    if (bad.test(label)) continue;
    el.setAttribute('data-atoms-probe', '1');
    return label.slice(0, 24);
  }
  return null;
}"""


def _check(name: str, ok: bool, note: str) -> dict:
    return {"name": name, "ok": ok, "note": note}


def _truncate(s: Any, n: int = 160) -> str:
    s = " ".join(str(s).split())
    return s if len(s) <= n else s[: n - 1] + "…"


def _build_report(checks: list[dict], stats: dict) -> dict:
    errors = [f"运行时验证未通过：{c['name']}（{c['note']}）" for c in checks if not c["ok"]]
    detail = [f"{'✓' if c['ok'] else '✕'} {c['name']}：{c['note']}" for c in checks]
    return {
        "available": True,
        "passed": not errors,
        "checks": checks,
        "errors": errors,
        "detail": detail,
        "stats": stats,
    }


def _skipped(reason: str) -> dict:
    note = f"已跳过（{reason}）"
    return {
        "available": False,
        "passed": True,
        "checks": [_check("运行时验证", True, note)],
        "errors": [],
        "detail": [f"✓ 运行时验证（headless Chromium）：{note}"],
        "stats": {},
    }


async def _dismiss(dialog: Any) -> None:
    try:
        await dialog.dismiss()
    except Exception:  # noqa: BLE001
        pass


async def runtime_check(url: str) -> dict:
    """在 headless Chromium 中打开 url 并做运行时校验。返回 report 结构。"""
    try:
        from playwright.async_api import async_playwright  # 延迟导入：未安装时不影响静态校验
    except Exception as exc:  # noqa: BLE001
        return _skipped(f"Playwright 不可用：{type(exc).__name__}")

    async with _SEM:
        try:
            return await asyncio.wait_for(_probe(async_playwright, url), timeout=_OVERALL_TIMEOUT_S)
        except asyncio.TimeoutError:
            return _build_report(
                [_check("页面可加载", False, f"超时（>{int(_OVERALL_TIMEOUT_S)}s 未完成加载与检测）")],
                {},
            )
        except Exception as exc:  # noqa: BLE001 —— 浏览器起不来等基础设施问题：跳过而非误杀
            log.warning("runtime check skipped: %s: %s", type(exc).__name__, exc)
            return _skipped(f"浏览器不可用：{type(exc).__name__}: {_truncate(str(exc), 80)}")


async def _probe(async_playwright: Callable, url: str) -> dict:
    t0 = time.monotonic()
    page_errors: list[str] = []
    console_errors: list[str] = []

    async with async_playwright() as p:
        # 每个任务独立 profile 目录，用完即删，不复用上次任务的浏览器状态
        user_data_dir = tempfile.mkdtemp(prefix="atoms-chromium-")
        ctx = await p.chromium.launch_persistent_context(
            user_data_dir=user_data_dir,
            headless=True,
            chromium_sandbox=True,
            args=_LAUNCH_ARGS,
            viewport={"width": 1280, "height": 800},
        )
        try:
            page = ctx.pages[0] if ctx.pages else await ctx.new_page()
            page.on("pageerror", lambda e: page_errors.append(str(e)))

            def _on_console(msg: Any) -> None:
                if msg.type != "error":
                    return
                text = msg.text or ""
                loc = ""
                try:
                    loc = (msg.location or {}).get("url", "")
                except Exception:  # noqa: BLE001
                    pass
                # 浏览器自动请求 /favicon.ico 的 404 属于噪音，不算页面缺陷
                if _NOISE_RE.search(text) or "favicon" in loc.lower():
                    return
                console_errors.append(text)

            page.on("console", _on_console)
            page.on("dialog", lambda d: asyncio.ensure_future(_dismiss(d)))

            load_ok = False
            status = 0
            load_note = ""
            try:
                resp = await page.goto(url, wait_until="load", timeout=_NAV_TIMEOUT_MS)
                status = resp.status if resp is not None else 0
                load_ok = status == 200
                if not load_ok:
                    load_note = f"HTTP {status}"
            except Exception as exc:  # noqa: BLE001
                load_note = _truncate(f"{type(exc).__name__}: {exc}", 100)

            await page.wait_for_timeout(_SETTLE_MS)
            load_ms = int((time.monotonic() - t0) * 1000)

            metrics = {"textLen": 0, "interactive": 0, "media": 0}
            if load_ok:
                try:
                    metrics = await page.evaluate(_METRICS_JS)
                except Exception:  # noqa: BLE001
                    pass

            checks: list[dict] = [
                _check("页面可加载", load_ok, f"HTTP {status} · {load_ms}ms" if load_ok else f"加载失败：{load_note}"),
            ]

            rendered = bool(metrics.get("textLen") or metrics.get("interactive") or metrics.get("media"))
            if rendered:
                render_note = (
                    f"可见文本 {metrics.get('textLen', 0)} 字 · 可交互元素 {metrics.get('interactive', 0)} 个"
                    f" · 图形/画布 {metrics.get('media', 0)} 个"
                )
            else:
                render_note = "页面空白，没有任何可见内容" if load_ok else "页面未加载，无法渲染"
            checks.append(_check("页面已渲染内容", load_ok and rendered, render_note))

            pe = [e for e in page_errors if not _NOISE_RE.search(e)]
            checks.append(
                _check("无未捕获异常", not pe, "0 个" if not pe else f"{len(pe)} 个：{_truncate(pe[0], 120)}")
            )

            ce = [e for e in console_errors if not _NOISE_RE.search(e)]
            checks.append(
                _check("无控制台错误", not ce, "0 条 console.error" if not ce else f"{len(ce)} 条：{_truncate(ce[0], 120)}")
            )

            # 交互探测：点击一个安全的主按钮，捕捉交互期抛出的异常
            if load_ok and rendered:
                probe_label = None
                try:
                    probe_label = await page.evaluate(_PROBE_JS)
                except Exception:  # noqa: BLE001
                    probe_label = None
                if probe_label:
                    before_pe, before_ce = len(page_errors), len(console_errors)
                    clicked = True
                    try:
                        await page.locator('[data-atoms-probe="1"]').first.click(timeout=2500)
                        await page.wait_for_timeout(_PROBE_WAIT_MS)
                    except Exception:  # noqa: BLE001 —— 元素不可点击（被遮挡/已消失）：不当作缺陷
                        clicked = False
                    if clicked:
                        new_pe = [e for e in page_errors[before_pe:] if not _NOISE_RE.search(e)]
                        new_ce = [e for e in console_errors[before_ce:] if not _NOISE_RE.search(e)]
                        probe_ok = not (new_pe or new_ce)
                        if probe_ok:
                            probe_note = f"点击「{probe_label}」后无异常"
                        else:
                            probe_note = f"点击「{probe_label}」后出现异常：{_truncate((new_pe or new_ce)[0], 120)}"
                        checks.append(_check("基础交互无异常", probe_ok, probe_note))

            stats = {"load_ms": load_ms, "status": status, **metrics}
            return _build_report(checks, stats)
        finally:
            await ctx.close()
            shutil.rmtree(user_data_dir, ignore_errors=True)
