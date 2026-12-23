"""HTTP API：项目 / 消息创建 run / SSE 事件流 / 审批 / 取消。"""
from __future__ import annotations

import asyncio
import json
import time
import uuid

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from . import cache
from .agents.mike import MikeError, run_mike
from .schemas import MikePlanRequest, MikePlanResponse
from .services import runs as svc

router = APIRouter(prefix="/api")


class ProjectCreate(BaseModel):
    name: str | None = Field(default=None, max_length=60)


class MessageCreate(BaseModel):
    content: str = Field(min_length=1, max_length=2000)


def _http(exc: Exception) -> HTTPException:
    if isinstance(exc, svc.NotFoundError):
        return HTTPException(status_code=404, detail=str(exc))
    if isinstance(exc, svc.ConflictError):
        return HTTPException(status_code=409, detail=str(exc))
    return HTTPException(status_code=500, detail=f"{type(exc).__name__}: {exc}")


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


# ---------------- 消息 → run ----------------

@router.post("/projects/{project_id}/messages", status_code=202)
async def post_message(project_id: uuid.UUID, body: MessageCreate, background: BackgroundTasks) -> dict:
    try:
        res = await svc.start_run(project_id, body.content)
    except Exception as exc:  # noqa: BLE001
        raise _http(exc) from exc
    background.add_task(svc.execute_mike_run, uuid.UUID(res["run_id"]), project_id, body.content.strip())
    return res


@router.get("/projects/{project_id}/events")
async def project_events(project_id: uuid.UUID, after: int = 0, limit: int = 500) -> dict:
    return {"items": await svc.list_events(project_id, after=after, limit=limit)}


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
async def approve(run_id: uuid.UUID) -> dict:
    try:
        return await svc.approve_run(run_id)
    except Exception as exc:  # noqa: BLE001
        raise _http(exc) from exc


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


# ---------------- 直连 Agent（调试/冒烟，不落库） ----------------

@router.post("/agents/mike/plan", response_model=MikePlanResponse)
async def mike_plan_direct(req: MikePlanRequest) -> MikePlanResponse:
    try:
        return await run_mike(req)
    except MikeError as exc:
        raise HTTPException(status_code=504 if "超时" in str(exc) else 502, detail=str(exc)) from exc
