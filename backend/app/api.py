"""HTTP API：项目 / 消息创建 run / SSE 事件流 / 审批 / 取消 / 运行时错误上报 / 版本与预览。"""
from __future__ import annotations

import hmac
import io
import json
import re
import time
import uuid
import zipfile

from fastapi import APIRouter, BackgroundTasks, Header, HTTPException, Query, Request
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel, Field

from . import cache
from .agents.mike import MikeError, run_mike
from .config import get_settings
from .db import pool
from .schemas import GeoPoint, LocationConfirm, MikePlanRequest, MikePlanResponse, RollbackRequest, RuntimeErrorReport, StackConfirm
from .services import geo as geo_svc
from .services import runs as svc
from .services import turns as turn_svc

router = APIRouter(prefix="/api")
preview_router = APIRouter()

_MEDIA_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml; charset=utf-8",
    ".txt": "text/plain; charset=utf-8",
    ".md": "text/markdown; charset=utf-8",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".ico": "image/x-icon",
}

# 预览时注入的运行时错误上报脚本：只注入到响应里，不改落库文件（导出/下载仍是干净源码）。
# 浏览器扩展（如 MetaMask）会往页面注入脚本，其报错 / 未处理 Promise 拒绝不属于页面自身缺陷，
# 这里直接忽略（filename 或 stack 指向 *-extension://），否则会误触发自动修复、白白多生成一个版本。
_PREVIEW_REPORTER = """<script>(function(){function send(m){try{parent.postMessage({source:'atoms-preview',type:'runtime-error',payload:m},'*')}catch(e){}}function ext(s){return /-extension:\\/\\/|Failed to connect to MetaMask/i.test(String(s||''))}window.addEventListener('error',function(e){var f=String((e&&e.filename)||''),st=String((e&&e.error&&e.error.stack)||'');if(ext(f)||ext(st))return;send({message:String((e&&e.message)||'Script error'),source:(f.split('/').pop()||'index.html'),lineno:Number((e&&e.lineno)||0),colno:Number((e&&e.colno)||0),stack:st.slice(0,1200)});},true);window.addEventListener('unhandledrejection',function(e){var r=e&&e.reason,st=String((r&&r.stack)||'');if(ext(st)||ext(String((r&&r.message)||'')))return;send({message:'Unhandled rejection: '+String((r&&r.message)||r),source:'index.html',lineno:0,colno:0,stack:st.slice(0,1200)});});})();</script>"""


# 预览时注入的本地存储兼容层：沙箱 iframe（opaque origin）里原生 localStorage 会抛 SecurityError，
# 这里在页面任何脚本之前把 window.localStorage / sessionStorage 接管成内存表：
#   - 初始值来自服务端按项目保存的快照（project_storage），刷新页面 / 重开工作台后数据仍在；
#   - localStorage 写入经 postMessage 发给主站，由主站回写 /api/projects/{id}/storage（防抖 600ms）；
#   - sessionStorage 只在本页有效，不持久化。
_STORAGE_SHIM = """<script>(function(){var initial=__SNAPSHOT__;var localMap={};try{var src=(initial&&initial.local)||{};for(var k in src){if(Object.prototype.hasOwnProperty.call(src,k))localMap[k]=String(src[k]);}}catch(e){}var sessionMap={};var timer=null;function push(){if(timer)return;timer=setTimeout(function(){timer=null;try{parent.postMessage({source:'atoms-preview',type:'storage-sync',payload:{local:localMap}},'*');}catch(e){}},80);}function make(map,persist){var api={getItem:function(k){k=String(k);return Object.prototype.hasOwnProperty.call(map,k)?map[k]:null;},setItem:function(k,v){map[String(k)]=String(v);if(persist)push();},removeItem:function(k){delete map[String(k)];if(persist)push();},clear:function(){for(var k in map){if(Object.prototype.hasOwnProperty.call(map,k))delete map[k];}if(persist)push();},key:function(i){var ks=Object.keys(map);return(i>=0&&i<ks.length)?ks[i]:null;}};try{Object.defineProperty(api,'length',{get:function(){return Object.keys(map).length;}});}catch(e){}return api;}var ls=make(localMap,true),ss=make(sessionMap,false);try{Object.defineProperty(window,'localStorage',{value:ls,configurable:true});}catch(e){}try{Object.defineProperty(window,'sessionStorage',{value:ss,configurable:true});}catch(e){}})();</script>"""

_MAX_STORAGE_KEYS = 100
_MAX_STORAGE_VALUE = 8192
_MAX_STORAGE_BYTES = 64 * 1024
_HEAD_OPEN_RE = re.compile(r"<head\b[^>]*>", re.I)

# 新版 React 工程版本构建失败（bundle 为空）时的占位预览页：明确告知原因，而不是 404 空白
_BUILD_FAILED_PAGE = (
    "<!DOCTYPE html><html lang=\"zh-CN\"><head><meta charset=\"UTF-8\" /><meta name=\"viewport\" "
    "content=\"width=device-width, initial-scale=1.0\" /><title>暂无预览</title><style>"
    "html,body{height:100%;margin:0}body{display:grid;place-items:center;background:#0f1117;color:#c9d1e2;"
    "font-family:-apple-system,'PingFang SC','Microsoft YaHei',sans-serif;text-align:center;padding:24px}"
    "b{display:block;font-size:15px;margin-bottom:8px;color:#e6ebf5}span{font-size:12.5px;color:#8791a6}</style>"
    "</head><body><div><b>该版本构建未通过，暂无预览</b><span>可在右侧代码面板查看源码，或继续发送消息让 Alex 修复</span></div></body></html>"
)


class ProjectCreate(BaseModel):
    name: str | None = Field(default=None, max_length=60)


class MessageCreate(BaseModel):
    content: str = Field(min_length=1, max_length=2000)
    location: GeoPoint | None = None


def _http(exc: Exception) -> HTTPException:
    if isinstance(exc, svc.NotFoundError):
        return HTTPException(status_code=404, detail=str(exc))
    if isinstance(exc, svc.ConflictError):
        return HTTPException(status_code=409, detail=str(exc))
    return HTTPException(status_code=500, detail=f"{type(exc).__name__}: {exc}")


def _clean_storage(raw: object) -> dict:
    """清洗生成应用回写的 localStorage 数据：只保留 {"local": {str: str}}，限制键数量与体积。"""
    local = raw.get("local") if isinstance(raw, dict) else None
    out: dict[str, str] = {}
    total = 0
    if isinstance(local, dict):
        for k, v in local.items():
            if len(out) >= _MAX_STORAGE_KEYS:
                break
            if not (isinstance(k, str) and isinstance(v, str)):
                continue
            k2, v2 = k[:120], v[:_MAX_STORAGE_VALUE]
            total += len(k2.encode("utf-8")) + len(v2.encode("utf-8")) + 4
            if total > _MAX_STORAGE_BYTES:
                break
            out[k2] = v2
    return {"local": out}


async def _load_storage(project_id: uuid.UUID) -> dict:
    try:
        async with pool().acquire() as conn:
            data = await conn.fetchval("SELECT data FROM project_storage WHERE project_id = $1", project_id)
        return data if isinstance(data, dict) else {}
    except Exception:  # noqa: BLE001 —— 读不到就当空快照，不影响预览
        return {}


def _inject_storage_shim(content: str, snapshot: dict) -> str:
    """把存储兼容层尽早注入（先于页面脚本执行），初始值来自服务端快照。

    优先插在 <meta charset> 之后：放在 <head> 最前面会把编码声明推到 1024 字节之外导致乱码。
    """
    payload = json.dumps(snapshot, ensure_ascii=False).replace("</", "<\\/")
    shim = _STORAGE_SHIM.replace("__SNAPSHOT__", payload)
    m = re.search(r"<meta\b[^>]*charset[^>]*>", content, re.I)
    if m:
        return content[: m.end()] + shim + content[m.end():]
    m = _HEAD_OPEN_RE.search(content)
    if m:
        return content[: m.end()] + shim + content[m.end():]
    m = re.search(r"<html\b[^>]*>", content, re.I)
    if m:
        return content[: m.end()] + shim + content[m.end():]
    return shim + content


class ProjectStorageUpdate(BaseModel):
    data: dict = Field(default_factory=dict)


# ---------------- 项目 ----------------

@router.post("/projects")
async def create_project(body: ProjectCreate) -> dict:
    return await svc.create_project(body.name or "未命名项目")


@router.get("/projects")
async def list_projects() -> dict:
    return {"items": await svc.list_projects()}


@router.get("/projects/{project_id}")
async def get_project(project_id: uuid.UUID) -> dict:
    try:
        return await svc.get_project(project_id)
    except Exception as exc:  # noqa: BLE001
        raise _http(exc) from exc


@router.delete("/projects/{project_id}")
async def delete_project(project_id: uuid.UUID) -> dict:
    """删除会话（级联删除消息 / run / 步骤 / 事件 / 版本）；生成中 409。"""
    try:
        await svc.delete_project(project_id)
    except Exception as exc:  # noqa: BLE001
        raise _http(exc) from exc
    return {"ok": True, "id": str(project_id)}


@router.post("/projects/{project_id}/rollback")
async def rollback(project_id: uuid.UUID, body: RollbackRequest) -> dict:
    try:
        return await svc.rollback_version(project_id, uuid.UUID(body.version_id))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="version_id 不是合法的 UUID") from exc
    except Exception as exc:  # noqa: BLE001
        raise _http(exc) from exc


# ---------------- 生成应用的数据持久化（预览 localStorage 兼容层回写） ----------------

@router.post("/projects/{project_id}/storage")
async def save_project_storage(project_id: uuid.UUID, body: ProjectStorageUpdate) -> dict:
    """预览页 localStorage 变更回写：按项目保存，下次打开预览注入快照恢复。"""
    cleaned = _clean_storage(body.data)
    try:
        async with pool().acquire() as conn:
            exists = await conn.fetchval("SELECT 1 FROM projects WHERE id = $1", project_id)
            if not exists:
                raise HTTPException(status_code=404, detail="项目不存在")
            await conn.execute(
                "INSERT INTO project_storage (project_id, data, updated_at) VALUES ($1, $2, now()) "
                "ON CONFLICT (project_id) DO UPDATE SET data = EXCLUDED.data, updated_at = now()",
                project_id, cleaned,
            )
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        raise _http(exc) from exc
    return {"ok": True, "keys": len(cleaned["local"])}


# ---------------- 消息 → 意图路由 → run / 回复 ----------------

@router.post("/projects/{project_id}/messages", status_code=202)
async def post_message(project_id: uuid.UUID, body: MessageCreate, background: BackgroundTasks) -> dict:
    """用户消息先落库并占轮次锁，后台做意图识别：build 走 Mike 规划+审批，chat/search/clarify 直接回复。"""
    try:
        res = await turn_svc.begin_turn(project_id, body.content)
    except Exception as exc:  # noqa: BLE001
        raise _http(exc) from exc
    background.add_task(
        turn_svc.execute_turn,
        uuid.UUID(res["turn_id"]), project_id, uuid.UUID(res["message_id"]), body.content.strip(), body.location,
    )
    return res


@router.get("/projects/{project_id}/events")
async def project_events(
    project_id: uuid.UUID,
    after: int = Query(0, ge=0),
    limit: int = Query(500, ge=1, le=1000),
) -> dict:
    return {"items": await svc.list_events(project_id, after=after, limit=limit)}


# ---------------- 位置确认卡片（对话流内确认位置） ----------------

@router.post("/projects/{project_id}/location/request")
async def location_request(project_id: uuid.UUID) -> dict:
    """在对话流中放置一张位置确认卡片（已有进行中的卡片则复用）。"""
    try:
        return await turn_svc.request_location_card(project_id)
    except Exception as exc:  # noqa: BLE001
        raise _http(exc) from exc


@router.post("/location-cards/{card_id}/confirm")
async def location_confirm(card_id: uuid.UUID, body: LocationConfirm, request: Request, background: BackgroundTasks) -> dict:
    """确认位置：ip=使用当前城市（IP 估算）/ gps=浏览器精确定位 / manual=手动输入 / skip=不用了。

    若卡片绑定了一条用户消息，确认后后台带着位置（或跳过标记）重新执行该消息的轮次。
    """
    try:
        res = await turn_svc.confirm_location(card_id, body, _client_ip(request))
    except Exception as exc:  # noqa: BLE001
        raise _http(exc) from exc
    replay = res.pop("replay", None)
    if replay:
        background.add_task(
            turn_svc.execute_turn,
            uuid.UUID(replay["turn_id"]),
            uuid.UUID(replay["project_id"]),
            uuid.UUID(replay["message_id"]),
            replay["content"],
            replay["location"],
            replay["skip_location"],
        )
    return {**res, "replaying": bool(replay)}


@router.post("/stack-cards/{card_id}/confirm")
async def stack_confirm(card_id: uuid.UUID, body: StackConfirm, background: BackgroundTasks) -> dict:
    """技术栈确认：confirm=同意改用 React + Vite 并重放原消息生成；cancel=放弃本次生成。"""
    try:
        res = await turn_svc.confirm_stack(card_id, body)
    except Exception as exc:  # noqa: BLE001
        raise _http(exc) from exc
    replay = res.pop("replay", None)
    if replay:
        background.add_task(
            turn_svc.execute_turn,
            uuid.UUID(replay["turn_id"]),
            uuid.UUID(replay["project_id"]),
            uuid.UUID(replay["message_id"]),
            replay["content"],
            replay["location"],
            replay["skip_location"],
            True,
        )
    return {**res, "replaying": bool(replay)}


def _sse(event: dict) -> str:
    return f"id: {event['id']}\ndata: {json.dumps(event, ensure_ascii=False)}\n\n"


@router.get("/projects/{project_id}/stream")
async def stream_project(project_id: uuid.UUID, request: Request, after: int = 0) -> StreamingResponse:
    """SSE：先订阅 Redis（避免漏事件）→ 回放 PG 历史 → 再消费实时事件，按 id 去重。"""
    last_id = after
    header_last = request.headers.get("last-event-id", "")
    if header_last.isdigit():
        last_id = max(last_id, int(header_last))

    async def gen():
        nonlocal last_id
        yield ": connected\n\n"
        pubsub = cache.client().pubsub(ignore_subscribe_messages=True)
        await pubsub.subscribe(cache.channel(str(project_id)))
        try:
            for ev in await svc.list_events(project_id, last_id, limit=1000):
                if int(ev["id"]) > last_id:
                    last_id = int(ev["id"])
                    yield _sse(ev)
            last_ping = time.monotonic()
            while True:
                if await request.is_disconnected():
                    break
                msg = await pubsub.get_message(ignore_subscribe_messages=True, timeout=1.0)
                if msg and msg.get("type") == "message":
                    try:
                        ev = json.loads(msg["data"])
                    except (TypeError, ValueError):
                        continue
                    if int(ev["id"]) > last_id:
                        last_id = int(ev["id"])
                        yield _sse(ev)
                        last_ping = time.monotonic()
                elif time.monotonic() - last_ping > 15:
                    last_ping = time.monotonic()
                    yield ": ping\n\n"
        finally:
            try:
                await pubsub.unsubscribe(cache.channel(str(project_id)))
                await pubsub.aclose()
            except Exception:  # noqa: BLE001
                pass

    return StreamingResponse(
        gen(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


# ---------------- runs ----------------

@router.get("/runs/{run_id}")
async def get_run(run_id: uuid.UUID) -> dict:
    try:
        return await svc.get_run(run_id)
    except Exception as exc:  # noqa: BLE001
        raise _http(exc) from exc


@router.post("/runs/{run_id}/approve")
async def approve(run_id: uuid.UUID, background: BackgroundTasks) -> dict:
    try:
        row = await svc.approve_run(run_id)
    except Exception as exc:  # noqa: BLE001
        raise _http(exc) from exc
    background.add_task(svc.execute_generation_run, run_id)
    return row


@router.post("/runs/{run_id}/decline")
async def decline(run_id: uuid.UUID) -> dict:
    try:
        return await svc.decline_run(run_id)
    except Exception as exc:  # noqa: BLE001
        raise _http(exc) from exc


@router.post("/runs/{run_id}/cancel")
async def cancel(run_id: uuid.UUID) -> dict:
    try:
        return await svc.cancel_run(run_id)
    except Exception as exc:  # noqa: BLE001
        raise _http(exc) from exc


@router.post("/runs/{run_id}/runtime-errors", status_code=202)
async def runtime_errors(run_id: uuid.UUID, body: RuntimeErrorReport, background: BackgroundTasks) -> dict:
    """预览页捕获到运行时错误（onerror / unhandledrejection）→ 触发 Alex 自动修复（≤1 轮）；扩展脚本报错直接忽略。"""
    try:
        res = await svc.submit_runtime_errors(run_id, body)
    except Exception as exc:  # noqa: BLE001
        raise _http(exc) from exc
    if not res.get("accepted"):
        return {"accepted": False, "ignored": res.get("ignored", "")}
    background.add_task(svc.execute_runtime_repair_run, run_id, res["errors"], res["repair_round"])
    return {"accepted": True, "run_id": res["run_id"], "repair_round": res["repair_round"]}


# ---------------- 版本 ----------------

@router.get("/versions/{version_id}")
async def get_version(version_id: uuid.UUID) -> dict:
    try:
        return await svc.get_version(version_id)
    except Exception as exc:  # noqa: BLE001
        raise _http(exc) from exc


@router.get("/versions/{version_id}/download")
async def download_version(version_id: uuid.UUID) -> Response:
    try:
        version = await svc.get_version(version_id)
        files = await svc.get_version_files(version_id)
    except Exception as exc:  # noqa: BLE001
        raise _http(exc) from exc
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, content in files.items():
            zf.writestr(name, content)
    filename = f"atoms-{version['label']}.zip"
    return Response(
        content=buf.getvalue(),
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{filename}"', "Cache-Control": "no-store"},
    )


# ---------------- 预览 ----------------

@preview_router.get("/preview/{project_id}/{version_id}/{path:path}")
async def preview_file(project_id: uuid.UUID, version_id: uuid.UUID, path: str = "") -> Response:
    """按版本提供产物文件。

    - 新版多文件 React 工程版本：服务的是 Vite 构建产物（versions.bundle：index.html + assets/*.js|css）；
    - 旧版单文件 HTML 版本（bundle 为空）：回退到 versions.files；
    - HTML 响应期注入 localStorage 兼容层与运行时错误上报脚本（不落库，下载/导出的源码保持干净）。
    """
    try:
        version = await svc.get_version(version_id)
        bundle = await svc.get_version_bundle(version_id)
        source_files = await svc.get_version_files(version_id)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=404, detail="版本不存在") from exc
    if version["project_id"] != str(project_id):
        raise HTTPException(status_code=404, detail="版本不属于该项目")
    name = (path or "index.html").lstrip("/")
    is_react_source = any(k in source_files for k in ("src/main.jsx", "src/App.jsx"))

    # CSP sandbox：即使在新窗口直接打开预览，页面也被放进独立的不透明源，不能带着应用同源身份调用 /api。
    # Access-Control-Allow-Origin: *：不透明源的 module script / crossorigin 样式请求会带 Origin: null，
    # 需要放开 CORS 才能加载 ./assets/*.js|css（产物本身是公开静态文件，且已被 sandbox 隔离）。
    headers = {
        "Cache-Control": "no-store",
        "X-Content-Type-Options": "nosniff",
        "Content-Security-Policy": "sandbox allow-scripts allow-forms allow-modals allow-popups",
        "Access-Control-Allow-Origin": "*",
    }

    if bundle:
        content = bundle.get(name)
        if content is None:
            raise HTTPException(status_code=404, detail=f"文件不存在：{name}")
    elif is_react_source:
        if name in ("index.html", "index.htm"):
            return Response(content=_BUILD_FAILED_PAGE, media_type="text/html; charset=utf-8", headers=headers)
        raise HTTPException(status_code=404, detail=f"文件不存在（构建产物不可用）：{name}")
    else:
        content = source_files.get(name)
        if content is None:
            raise HTTPException(status_code=404, detail=f"文件不存在：{name}")

    if name.lower().endswith((".html", ".htm")):
        # 先注入 localStorage 兼容层（含项目持久化快照），再在 </body> 前注入运行时错误上报脚本
        content = _inject_storage_shim(content, await _load_storage(project_id))
        low = content.lower()
        idx = low.rfind("</body>")
        content = (content[:idx] + _PREVIEW_REPORTER + content[idx:]) if idx != -1 else content + _PREVIEW_REPORTER
    ext = ("." + name.rsplit(".", 1)[-1].lower()) if "." in name else ""
    media = _MEDIA_TYPES.get(ext, "application/octet-stream")
    return Response(content=content, media_type=media, headers=headers)


# ---------------- 地理位置 ----------------

def _client_ip(request: Request) -> str | None:
    xff = request.headers.get("x-forwarded-for", "")
    if xff:
        first = xff.split(",")[0].strip()
        if first:
            return first
    real = request.headers.get("x-real-ip", "").strip()
    if real:
        return real
    return request.client.host if request.client else None


@router.get("/geo/reverse")
async def geo_reverse(lat: float, lon: float) -> dict:
    """经纬度 → 城市（BigDataCloud 反向地理编码，Redis 缓存 24h；服务不可用时 resolved=false 降级）。"""
    try:
        info = await geo_svc.reverse_geocode(lat, lon, source="gps")
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {**info.to_dict(), "resolved": bool(info.label)}


@router.get("/geo/ip")
async def geo_ip(request: Request) -> dict:
    """按客户端 IP 粗略估算城市（浏览器定位被拒绝/不可用时的兜底）。"""
    info = await geo_svc.locate_by_ip(_client_ip(request))
    if info is None or not info.label:
        raise HTTPException(status_code=503, detail="IP 定位暂不可用")
    return {**info.to_dict(), "resolved": True}


# ---------------- 直连 Agent（调试/冒烟，不落库） ----------------

@router.post("/agents/mike/plan", response_model=MikePlanResponse)
async def mike_plan_direct(
    req: MikePlanRequest,
    x_debug_token: str | None = Header(default=None, alias="X-Debug-Token"),
) -> MikePlanResponse:
    """调试接口：默认关闭，避免公网无凭证直连 Mike 消耗 DeepSeek 额度。

    需同时满足「配置了 ATOMS_DEBUG_API_TOKEN」且「请求头 X-Debug-Token 匹配」；
    不满足一律返回 404（不暴露接口存在）。公网入口另由 nginx 拒绝 /api/agents/。
    """
    expected = get_settings().debug_api_token
    if not expected or not x_debug_token or not hmac.compare_digest(x_debug_token, expected):
        raise HTTPException(status_code=404)
    try:
        return await run_mike(req)
    except MikeError as exc:
        raise HTTPException(status_code=504 if "超时" in str(exc) else 502, detail=str(exc)) from exc
