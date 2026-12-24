"""Verifier：确定性的静态校验步骤（不走 LLM）。

生成产物是「Vite + React 18 多文件工程」（index.html / src/main.jsx / src/App.jsx / src/components/*.jsx /
src/styles.css / package.json）。这里负责生成后、修复后的静态检查：
工程结构完整、入口挂载正确、依赖只允许 react / react-dom、无外链资源、数据持久化约束；
编译正确性交给 builder.py 的真实 `vite build`，运行时正确性交给 runtime_check.py 的 headless Chromium。
"""
from __future__ import annotations

import json
import re

_REQUIRED = ("index.html", "src/main.jsx", "src/App.jsx")
_ALLOWED_PACKAGES = {"react", "react-dom", "react/jsx-runtime", "react/jsx-dev-runtime"}

# 生成页用 localStorage 持久化：预览注入的存储兼容层（api.py 的 _STORAGE_SHIM）会在页面脚本之前
# 接管 window.localStorage，写入经 postMessage 回写后端、按项目保存，刷新 / 重开工作台后恢复。
# 「有需要持久化的状态却没用 localStorage」判失败并进自动修复链路，避免生成出刷新即丢的应用；
# 纯展示页 / 只有标量 state（filter、tab）的页面豁免，不误触发修复。
# indexedDB / document.cookie 未被兼容层接管，仍不可用。
_LOCAL_STORAGE_RE = re.compile(r"localStorage\s*[.\[]")
_OTHER_STORAGE_RE = re.compile(r"indexedDB\s*[.\[]|document\.cookie")
# 集合型初始 state（待办 / 购物车 / 条目列表等用户产生的数据）+ 可输入控件 = 需要持久化的状态。
# 两者同时命中才判失败：落地页 / 作品集等纯展示页没有 input，不会误伤。
_STATE_COLLECTION_RE = re.compile(r"useState\s*\(\s*(?:\[|\{|\(\s*\)\s*=>)")
_USER_INPUT_RE = re.compile(r"<input\b|<textarea\b|<form\b|\bonSubmit\s*=", re.I)

# import ... from 'x' / export ... from 'x' / import('x') / require('x')
_IMPORT_RE = re.compile(
    r"""(?:\bfrom\s*|\bimport\s*\(\s*|\brequire\s*\(\s*)["']([^"']+)["']""",
)
_TEXT_EXT = (".html", ".htm", ".js", ".jsx", ".mjs", ".cjs")
# vite.config.* 是构建配置（合法导入 vite / @vitejs/plugin-react 等 devDependencies），不属于应用代码
_CONFIG_RE = re.compile(r"(^|/)vite\.config\.[cm]?[jt]s$")


def _imports(text: str) -> list[str]:
    return [m.group(1) for m in _IMPORT_RE.finditer(text or "")]


def _violations(files: dict[str, str]) -> list[tuple[str, str]]:
    """返回 [(文件名, 违规 import)]：裸包名不在 react / react-dom 白名单内的导入。"""
    out: list[tuple[str, str]] = []
    for name, content in files.items():
        if not name.lower().endswith((".js", ".jsx", ".mjs", ".cjs")) or _CONFIG_RE.search(name):
            continue
        for spec in _imports(content):
            if spec.startswith((".", "/", "http://", "https://")):
                continue
            if spec in _ALLOWED_PACKAGES or spec.startswith(("react/", "react-dom/")):
                continue
            out.append((name, spec))
    return out


def verify_files(files: dict[str, str]) -> dict:
    """返回 {passed, checks:[{name, ok, note}], errors:[str], bytes}。"""
    checks: list[dict] = []
    files = files or {}
    html = files.get("index.html") or ""
    low = html.lower()
    total = sum(len(v.encode("utf-8")) for k, v in files.items() if isinstance(v, str))
    kb = round(total / 1024, 1)
    src_files = sorted(k for k in files if k.startswith("src/") and k.endswith((".jsx", ".js", ".css")))
    comp_files = [k for k in src_files if k.startswith("src/components/")]

    # 1. 工程结构：必需文件 + package.json 声明 react / react-dom
    missing = [p for p in _REQUIRED if p not in files or len((files.get(p) or "").strip()) < 30]
    pkg_ok = True
    pkg_note = ""
    try:
        pkg = json.loads(files.get("package.json") or "{}")
        deps = {}
        if isinstance(pkg, dict):
            deps.update(pkg.get("dependencies") or {})
            deps.update(pkg.get("devDependencies") or {})
        if "react" not in deps or "react-dom" not in deps:
            pkg_ok = False
            pkg_note = "package.json 未声明 react / react-dom"
        else:
            if "vite" not in deps:
                pkg_note = "（未声明 vite）"
    except ValueError:
        pkg_ok = False
        pkg_note = "package.json 不是合法 JSON"
    struct_ok = not missing and pkg_ok
    if missing:
        struct_note = "缺少 " + "、".join(missing)
    elif not pkg_ok:
        struct_note = pkg_note
    else:
        struct_note = f"{len(src_files)} 个源文件（{len(comp_files)} 个组件）· {kb} KB{pkg_note}"
    checks.append({"name": "工程结构完整", "ok": struct_ok, "note": struct_note})

    # 2. 入口挂载：index.html 有 #root + module 入口指向 /src/main.jsx；main.jsx 用 createRoot 渲染 App
    root_el = bool(re.search(r"""id\s*=\s*["']root["']""", html))
    scripts = re.findall(r"<script\b[^>]*>", html, re.I)
    module_ok = any(re.search(r"""type\s*=\s*["']module["']""", t, re.I) and "/src/main.jsx" in t for t in scripts)
    main_src = files.get("src/main.jsx") or ""
    mount_ok = bool(re.search(r"createRoot\s*\(", main_src)) and bool(re.search(r"""from\s*["']\./App(\.jsx)?["']""", main_src)) and "App" in main_src
    entry_ok = root_el and module_ok and mount_ok
    parts = [
        "#root " + ("✓" if root_el else "✕"),
        "module 入口 " + ("✓" if module_ok else "✕"),
        "createRoot 挂载 " + ("✓" if mount_ok else "✕"),
    ]
    checks.append({"name": "入口挂载正确", "ok": entry_ok, "note": " · ".join(parts)})

    # 3. 依赖白名单：只允许 react / react-dom 与相对导入（生成工程在预装工具链上离线构建，无其他依赖可用）
    bad = _violations(files)
    if bad:
        uniq = sorted({f"{n} → {s}" for n, s in bad})
        dep_note = "不支持的依赖：" + "、".join(uniq[:3])
    else:
        dep_note = "仅 react / react-dom 与相对导入"
    checks.append({"name": "依赖白名单", "ok": not bad, "note": dep_note})

    # 4. 数据持久化：localStorage 由预览兼容层接管；有状态却不用 → 判失败进修复链路
    text_all = "\n".join(v for k, v in files.items() if isinstance(v, str) and k.lower().endswith(_TEXT_EXT))
    use_local = bool(_LOCAL_STORAGE_RE.search(text_all))
    other = sorted({m.group(0) for m in _OTHER_STORAGE_RE.finditer(text_all)})
    storage_ok = not other
    if use_local:
        storage_note = "数据自动存到服务器"
    elif _STATE_COLLECTION_RE.search(text_all) and _USER_INPUT_RE.search(text_all):
        storage_note = "有可持久化的状态却未使用 localStorage，刷新后会丢失；请用 getItem/setItem 保存并在初始化时读回"
        storage_ok = False
    else:
        storage_note = "未使用本地存储，页面无可持久化状态"
    if other:
        storage_note += "；另命中 " + "、".join(other[:2]) + "（不可用）"
    checks.append({"name": "数据持久化", "ok": storage_ok, "note": storage_note})

    # 5. 无外部资源依赖：不引用 CDN / 外链脚本样式图片字体
    ext: list[str] = []
    for name, content in files.items():
        if not isinstance(content, str):
            continue
        if name.lower().endswith((".html", ".htm", ".jsx", ".js")):
            ext += re.findall(
                r"<(?:script|link|img|iframe|source|video|audio)\b[^>]*\b(?:src|href)\s*=\s*[\"']\s*(?:https?:)?//",
                content,
                re.I,
            )
            ext += re.findall(r"""\bfrom\s*["']\s*(?:https?:)?//""", content, re.I)
            ext += re.findall(r"""\bimport\s*\(\s*["']\s*(?:https?:)?//""", content, re.I)
        if name.lower().endswith((".html", ".htm", ".css", ".jsx", ".js")):
            ext += re.findall(r"""@import\s+(?:url\()?\s*["']?\s*(?:https?:)?//""", content, re.I)
            ext += re.findall(r"""url\(\s*["']?\s*(?:https?:)?//""", content, re.I)
    checks.append(
        {
            "name": "无外部资源依赖",
            "ok": not ext,
            "note": f"发现 {len(ext)} 处外链" if ext else "全部本地打包，可离线运行",
        }
    )

    errors = [f"Verifier 静态检查未通过：{c['name']}（{c['note']}）" for c in checks if not c["ok"]]
    return {"passed": not errors, "checks": checks, "errors": errors, "bytes": total}


def check_lines(report: dict) -> list[str]:
    """把 checks 转成 Working Process 步骤里可展开的明细行。"""
    return [f"{'✓' if c['ok'] else '✕'} {c['name']}：{c['note']}" for c in report.get("checks", [])]
