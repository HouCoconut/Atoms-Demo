"""构建步骤：把多文件 React 工程（Vite + React 18）编译成可预览的静态产物。

生成产物不再是单文件 HTML，而是一个真正的 Vite + React 工程：
    /index.html            入口（<div id="root"></div> + <script type="module" src="/src/main.jsx">）
    /src/main.jsx          createRoot 挂载 + 引入全局样式
    /src/App.jsx           主组件（可再拆 /src/components/*.jsx）
    /src/styles.css        全局样式
    /package.json          react / react-dom / vite / @vitejs/plugin-react

构建在服务器共享工具链（默认 /opt/atoms/react-toolchain，预装上述依赖）上执行真实 `vite build`：
  - 源文件写入临时目录，node_modules 软链到共享工具链，不联网、不跑 npm install；
  - 服务端统一写构建配置（base: './'，保证在 /preview/{project}/{version}/ 子路径下资源可加载）；
  - 1.8G 小内存机器：同时只跑一个构建（信号量），NODE_OPTIONS=--max-old-space-size=384，超时保护；
  - 构建失败（JSX 语法错误、导入不存在、缺入口文件等）把 vite / esbuild 的错误信息交给 Alex 自动修复。

Playwright 一样，Node / 工具链属于可选基础设施：未安装时本步骤降级为「跳过」，不让 run 失败。
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import shutil
import tempfile
import time
from typing import Any

from ..config import get_settings

log = logging.getLogger("atoms.builder")

# 同时只跑一个 vite build（1.8G 内存）
_SEM = asyncio.Semaphore(1)

TEXT_EXT = (".html", ".htm", ".js", ".jsx", ".mjs", ".cjs", ".css", ".json", ".svg", ".txt", ".md")
# 允许写入虚拟工作区的文件扩展名（与 alex.py 的 TEXT_EXT 保持一致）
SKILL_EXT = TEXT_EXT

_REQUIRED = ("index.html", "src/main.jsx", "src/App.jsx")
_MAX_SOURCE_FILES = 40
_MAX_SOURCE_FILE_BYTES = 200 * 1024
_MAX_SOURCE_TOTAL_BYTES = 600 * 1024
_MAX_ARTIFACTS = 30
_MAX_ARTIFACT_BYTES = 4 * 1024 * 1024
_MAX_ARTIFACT_TOTAL_BYTES = 6 * 1024 * 1024
_ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")

DEFAULT_PACKAGE_JSON = """{
  "name": "atoms-app",
  "private": true,
  "version": "1.0.0",
  "type": "module",
  "scripts": {
    "dev": "vite",
    "build": "vite build",
    "preview": "vite preview"
  },
  "dependencies": {
    "react": "^18.3.1",
    "react-dom": "^18.3.1"
  },
  "devDependencies": {
    "@vitejs/plugin-react": "^4.3.4",
    "vite": "^5.4.11"
  }
}
"""

DEFAULT_VITE_CONFIG = """import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

export default defineConfig({
  base: './',
  plugins: [react()],
  build: { outDir: 'dist', emptyOutDir: true },
});
"""

# 服务端构建用配置：固定 base './'（预览挂在 /preview/{project}/{version}/ 子路径，绝对路径会 404）。
# 生成工程自带的 vite.config.js 下载后可直接 npm run build；这里的配置只用于服务端构建，优先级更高。
_BUILD_CONFIG = """import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

export default defineConfig({
  base: './',
  plugins: [react()],
  logLevel: 'warn',
  build: {
    outDir: 'dist',
    emptyOutDir: true,
    assetsInlineLimit: 0,
    cssCodeSplit: false,
    sourcemap: false,
    minify: 'esbuild',
    chunkSizeWarningLimit: 2000,
  },
});
"""


def _check(name: str, ok: bool, note: str) -> dict:
    return {"name": name, "ok": ok, "note": note}


def _truncate(s: Any, n: int = 1500) -> str:
    s = str(s or "")
    return s if len(s) <= n else s[: n - 1] + "…"


def normalize_source(files: dict[str, str] | None) -> dict[str, str]:
    """清洗 Alex 工作区：只保留工程源码，剔除构建产物/依赖目录，补齐默认 package.json 与 vite.config.js。"""
    out: dict[str, str] = {}
    for path, content in (files or {}).items():
        if not isinstance(content, str):
            continue
        name = str(path).replace("\\", "/").lstrip("/")
        if not name or ".." in name.split("/"):
            continue
        parts = name.split("/")
        if parts[0] in ("node_modules", "dist", ".vite", ".git") or name in ("package-lock.json", "pnpm-lock.yaml", "yarn.lock"):
            continue
        if not name.lower().endswith(TEXT_EXT):
            continue
        out[name] = content
    # 容错：Alex 漏写工程脚手架文件时补齐默认版本，避免纯粹因为样板文件失败
    out.setdefault("package.json", DEFAULT_PACKAGE_JSON)
    out.setdefault("vite.config.js", DEFAULT_VITE_CONFIG)
    return out


def _resolve_toolchain() -> tuple[str | None, str | None, str]:
    """返回 (node 可执行文件, vite 入口, 问题说明)。"""
    s = get_settings()
    node = s.node_bin if os.path.sep in s.node_bin or s.node_bin.endswith(".exe") else (shutil.which(s.node_bin) or "")
    if not node:
        for cand in ("/opt/node/bin/node", "/usr/local/bin/node", "/usr/bin/node"):
            if os.path.isfile(cand):
                node = cand
                break
    if not node or not os.path.isfile(node):
        return None, None, "未找到 Node.js"
    tc = s.react_toolchain_dir
    vite = os.path.join(tc, "node_modules", "vite", "bin", "vite.js")
    if not os.path.isfile(vite):
        return None, None, f"构建工具链不存在：{tc}"
    if not os.path.isdir(os.path.join(tc, "node_modules", "react")):
        return None, None, f"工具链缺少 react：{tc}"
    return node, vite, ""


def _skipped(reason: str, source: dict[str, str] | None = None) -> dict:
    note = f"已跳过（{reason}）"
    return {
        "available": False,
        "passed": True,
        "checks": [_check("工程构建", True, note)],
        "errors": [],
        "detail": [f"✓ 构建（Vite + React）：{note}"],
        "artifacts": {},
        "files": source if source is not None else {},
        "stats": {},
    }


def _fail(checks: list[dict], errors: list[str], source: dict[str, str], ms: int = 0) -> dict:
    detail = [f"{'✓' if c['ok'] else '✕'} {c['name']}：{c['note']}" for c in checks] + errors[:6]
    return {
        "available": True,
        "passed": False,
        "checks": checks,
        "errors": errors,
        "detail": detail,
        "artifacts": {},
        "files": source,
        "stats": {"ms": ms, "source_files": len(source)},
    }


def _clean_error(stderr: str, stdout: str, workdir: str = "") -> list[str]:
    """从 vite / esbuild 输出里提取可读的错误行（把临时目录换成工程内相对路径、去 ANSI / 栈噪音、截断）。"""
    raw = _ANSI_RE.sub("", "\n".join([stderr or "", stdout or ""]))
    if workdir:
        for prefix in (workdir.replace("\\", "/") + "/", workdir + "/", workdir + "\\", workdir):
            raw = raw.replace(prefix, "")
    lines: list[str] = []
    for ln in raw.splitlines():
        t = ln.rstrip()
        s = t.strip()
        if not s:
            continue
        if s.startswith(("npm notice", "npm warn", "> ", "vite v", "transforming", "rendering chunks", "computing gzip")):
            continue
        if s.startswith("at ") or "node_modules" in s or "failureErrorWithLog" in s:
            continue  # 构建工具内部栈帧，对修复没有帮助
        if len(lines) < 14:
            lines.append(t[:240])
    if not lines:
        return ["vite build 失败（无错误输出）"]
    text = "\n".join(lines)
    return ["构建失败：\n" + _truncate(text, 1500)]


def _short_error(errs: list[str]) -> str:
    """取一行最像根因的错误做步骤标题。"""
    text = errs[0] if errs else ""
    for ln in text.splitlines():
        s = ln.strip()
        if not s or s.startswith("构建失败") or s == "error during build:":
            continue
        if any(k in s for k in ("ERROR", "Could not resolve", "Failed to resolve", "Missing", "缺少", "Expected")):
            return _truncate(s, 110)
    for ln in text.splitlines():
        s = ln.strip()
        if s and not s.startswith("构建失败"):
            return _truncate(s, 110)
    return "vite build 失败"


def _precheck(source: dict[str, str]) -> list[str]:
    errs: list[str] = []
    missing = [p for p in _REQUIRED if p not in source or len(source.get(p) or "") < 30]
    if missing:
        errs.append("缺少工程必需文件：" + "、".join(missing))
    try:
        pkg = json.loads(source.get("package.json") or "{}")
    except ValueError as exc:
        errs.append(f"package.json 不是合法 JSON：{exc}")
        pkg = {}
    deps = {}
    if isinstance(pkg, dict):
        deps.update(pkg.get("dependencies") or {})
    if "react" not in deps or "react-dom" not in deps:
        errs.append("package.json 未声明 react / react-dom 依赖")
    total = sum(len(v.encode("utf-8")) for v in source.values())
    if len(source) > _MAX_SOURCE_FILES:
        errs.append(f"源文件过多（{len(source)} 个，上限 {_MAX_SOURCE_FILES}）")
    if total > _MAX_SOURCE_TOTAL_BYTES:
        errs.append(f"源码总体积过大（{round(total / 1024)} KB，上限 {_MAX_SOURCE_TOTAL_BYTES // 1024} KB）")
    for name, content in source.items():
        if len(content.encode("utf-8")) > _MAX_SOURCE_FILE_BYTES:
            errs.append(f"单个文件过大：{name}（上限 {_MAX_SOURCE_FILE_BYTES // 1024} KB）")
            break
    return errs


def _collect_artifacts(dist_dir: str) -> tuple[dict[str, str], str]:
    """收集 dist 下的文本产物（index.html + assets/*），返回 (artifacts, 错误说明)。"""
    artifacts: dict[str, str] = {}
    total = 0
    for root, _dirs, files in os.walk(dist_dir):
        for fn in sorted(files):
            full = os.path.join(root, fn)
            rel = os.path.relpath(full, dist_dir).replace("\\", "/")
            if rel.endswith(".map"):
                continue
            ext = os.path.splitext(fn)[1].lower()
            if ext not in (".html", ".htm", ".js", ".mjs", ".css", ".svg", ".json", ".txt", ".ico"):
                return {}, f"构建产物包含不支持的二进制资源：{rel}"
            size = os.path.getsize(full)
            if size > _MAX_ARTIFACT_BYTES:
                return {}, f"构建产物过大：{rel}（{round(size / 1024)} KB，上限 {_MAX_ARTIFACT_BYTES // 1024} KB）"
            if len(artifacts) >= _MAX_ARTIFACTS:
                return {}, f"构建产物文件过多（上限 {_MAX_ARTIFACTS} 个）"
            if total + size > _MAX_ARTIFACT_TOTAL_BYTES:
                return {}, f"构建产物总体积过大（上限 {_MAX_ARTIFACT_TOTAL_BYTES // 1024} KB）"
            try:
                with open(full, "r", encoding="utf-8") as f:
                    artifacts[rel] = f.read()
            except UnicodeDecodeError:
                return {}, f"构建产物不是 UTF-8 文本：{rel}"
            total += size
    if "index.html" not in artifacts:
        return {}, "构建产物缺少 index.html"
    if not any(k.startswith("assets/") and k.endswith(".js") for k in artifacts):
        return {}, "构建产物缺少 JS bundle（assets/*.js）"
    return artifacts, ""


async def build_project(files: dict[str, str] | None) -> dict:
    """构建多文件 React 工程；返回 {available, passed, checks, errors, detail, artifacts, files, stats}。"""
    source = normalize_source(files)
    node, vite, problem = _resolve_toolchain()
    if node is None or vite is None:
        log.warning("build skipped: %s", problem)
        return _skipped(problem or "未知原因", source)

    pre_errors = _precheck(source)
    if pre_errors:
        checks = [_check("工程文件齐全", False, "；".join(pre_errors)[:160])]
        return _fail(checks, pre_errors, source)

    s = get_settings()
    toolchain = s.react_toolchain_dir
    base_tmp = s.build_tmp_dir
    workdir = ""
    async with _SEM:
        t0 = time.monotonic()
        try:
            os.makedirs(base_tmp, exist_ok=True)
            workdir = tempfile.mkdtemp(prefix="v-", dir=base_tmp)
            src_root = os.path.join(workdir, "src")
            os.makedirs(src_root, exist_ok=True)
            for name, content in source.items():
                full = os.path.join(workdir, name)
                parent = os.path.dirname(full)
                if parent and not os.path.isdir(parent):
                    os.makedirs(parent, exist_ok=True)
                with open(full, "w", encoding="utf-8", newline="\n") as f:
                    f.write(content)
            with open(os.path.join(workdir, "atoms.build.config.mjs"), "w", encoding="utf-8", newline="\n") as f:
                f.write(_BUILD_CONFIG)
            # 如果 Alex 写了自己的 vite.config.js，必须让位给服务端配置（传给 --config）。
            link = os.path.join(workdir, "node_modules")
            target_nm = os.path.join(toolchain, "node_modules")
            try:
                os.symlink(target_nm, link, target_is_directory=True)
            except OSError:
                if os.name == "nt":
                    # Windows 本地开发没有符号链接权限：退回复制 node_modules（仅本地开发场景）
                    await asyncio.to_thread(shutil.copytree, target_nm, link)
                else:
                    raise

            env = dict(os.environ)
            env["NODE_ENV"] = "production"
            env["NODE_OPTIONS"] = "--max-old-space-size=384"
            env["CI"] = "1"
            if os.name != "nt":
                env["HOME"] = workdir
            cmd = [
                node, vite, "build",
                "--config", os.path.join(workdir, "atoms.build.config.mjs"),
                "--logLevel", "warn",
            ]
            proc = await asyncio.create_subprocess_exec(
                *cmd, cwd=workdir, env=env,
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
            )
            timed_out = False
            try:
                out_b, err_b = await asyncio.wait_for(proc.communicate(), timeout=s.build_timeout_s)
            except asyncio.TimeoutError:
                timed_out = True
                try:
                    proc.kill()
                except ProcessLookupError:
                    pass
                try:
                    out_b, err_b = await asyncio.wait_for(proc.communicate(), timeout=5)
                except Exception:  # noqa: BLE001
                    out_b, err_b = b"", b""
            ms = int((time.monotonic() - t0) * 1000)
            stdout = (out_b or b"").decode("utf-8", "replace")
            stderr = (err_b or b"").decode("utf-8", "replace")

            if timed_out:
                checks = [_check("工程可构建", False, f"超时（>{int(s.build_timeout_s)}s）")]
                return _fail(checks, [f"Vite 构建超时（>{int(s.build_timeout_s)}s）"], source, ms)
            if proc.returncode != 0:
                errs = _clean_error(stderr, stdout, workdir)
                checks = [_check("工程可构建", False, _short_error(errs))]
                return _fail(checks, errs, source, ms)

            artifacts, collect_err = _collect_artifacts(os.path.join(workdir, "dist"))
            if collect_err:
                checks = [_check("构建产物完整", False, collect_err)]
                return _fail(checks, [f"构建产物异常：{collect_err}"], source, ms)

            total_kb = round(sum(len(v.encode("utf-8")) for v in artifacts.values()) / 1024, 1)
            js = [k for k in artifacts if k.startswith("assets/") and k.endswith(".js")]
            css = [k for k in artifacts if k.startswith("assets/") and k.endswith(".css")]
            note = f"{len(artifacts)} 个文件 · {total_kb} KB · {ms}ms（{len(js)} JS / {len(css)} CSS）"
            checks = [
                _check("工程可构建", True, f"vite build 成功 · {ms}ms"),
                _check("构建产物完整", True, note),
            ]
            detail = [f"✓ {c['name']}：{c['note']}" for c in checks] + [
                "产物：" + " / ".join(sorted(artifacts.keys())[:6])
            ]
            log.info("build ok: %d source files -> %d artifacts, %s KB, %sms", len(source), len(artifacts), total_kb, ms)
            return {
                "available": True,
                "passed": True,
                "checks": checks,
                "errors": [],
                "detail": detail,
                "artifacts": artifacts,
                "files": source,
                "stats": {"ms": ms, "source_files": len(source), "artifacts": len(artifacts), "bytes": int(total_kb * 1024)},
            }
        except Exception as exc:  # noqa: BLE001 —— 基础设施异常：不误杀主流程
            log.exception("build crashed")
            return _skipped(f"构建器异常：{type(exc).__name__}: {_truncate(str(exc), 80)}", source)
        finally:
            if workdir:
                shutil.rmtree(workdir, ignore_errors=True)
