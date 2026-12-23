"""消息轮次编排：每条用户消息先落库 → Router 意图识别 → 按意图分流。

- build：创建 run，走现有 Mike 规划 → 等待批准 → Alex 生成 → Verifier 流程（复用 runs.py）
- chat：咨询建站/产品/技术等问题，模型基于已有知识如实回答
- search：实时/外部信息，调用 DeepSeek 服务端联网搜索（deepseek_web_search）
- clarify：意图不明确，反问一句让用户补充

chat / search / clarify 不创建 run、不占生成锁，回复直接写为 assistant 消息并通过 SSE 推送。
"""
from __future__ import annotations

import logging
import uuid
from typing import Any

from ..agents.responder import ReplyError, chat_reply, clarify_reply, web_search_reply
from ..agents.router import RouterError, route_intent
from ..cache import acquire_turn_lock, release_turn_lock
from ..db import pool
from ..schemas import GeoPoint, ReplyResult, RouteDecision, RouterRequest, UsageMeta
from .geo import GeoInfo, reverse_geocode
from .runs import ACTIVE_STATUSES, ConflictError, NotFoundError, emit_event, execute_mike_run, start_run

log = logging.getLogger("atoms.turns")


async def begin_turn(project_id: uuid.UUID, content: str) -> dict:
    """写入用户消息并占住轮次锁；后台由 execute_turn 做意图识别与分流。

    已有活动 run 或上一条消息仍在处理时返回 Conflict（409）。
    """
    content = content.strip()
    if not content:
        raise ConflictError("消息不能为空")
    turn_id, msg_id = uuid.uuid4(), uuid.uuid4()
    if not await acquire_turn_lock(str(project_id), str(turn_id)):
        raise ConflictError("上一条消息还在处理中，请稍候")
    try:
        async with pool().acquire() as conn:
            proj = await conn.fetchrow("SELECT id FROM projects WHERE id = $1", project_id)
            if proj is None:
                raise NotFoundError("项目不存在")
            active = await conn.fetchval(
                "SELECT id FROM runs WHERE project_id = $1 AND status = ANY($2::text[]) LIMIT 1",
                project_id, list(ACTIVE_STATUSES),
            )
            if active is not None:
                raise ConflictError("该项目已有正在进行的生成，请等待完成或先停止")
            await conn.execute(
                "INSERT INTO messages (id, project_id, role, content) VALUES ($1, $2, 'user', $3)",
                msg_id, project_id, content,
            )
    except Exception:
        await release_turn_lock(str(project_id), str(turn_id))
        raise

    await emit_event(project_id, None, "message.created", {"message": {"id": str(msg_id), "role": "user", "content": content}})
    await emit_event(project_id, None, "turn.started", {"message_id": str(msg_id), "turn_id": str(turn_id), "stage": "routing"})
    return {"turn_id": str(turn_id), "message_id": str(msg_id), "status": "routing"}


async def execute_turn(
    turn_id: uuid.UUID, project_id: uuid.UUID, message_id: uuid.UUID, content: str, location: GeoPoint | None = None
) -> None:
    """后台任务：位置解析 → 意图识别 → build 走 Mike/审批流；其余直接生成回复落库。失败不抛出，发 message.failed。"""
    intent = ""
    try:
        geo_label, _geo = await _resolve_location(message_id, location)
        async with pool().acquire() as conn:
            proj = await conn.fetchrow("SELECT name, active_version_id FROM projects WHERE id = $1", project_id)
            history_rows = await conn.fetch(
                "SELECT role, content FROM messages WHERE project_id = $1 AND role IN ('user', 'assistant') AND id <> $2 "
                "ORDER BY created_at DESC LIMIT 5",
                project_id, message_id,
            )
            has_version = proj is not None and proj["active_version_id"] is not None
            if not has_version:
                has_version = bool(await conn.fetchval("SELECT 1 FROM versions WHERE project_id = $1 LIMIT 1", project_id))
        history = [f"{r['role']}: {r['content']}" for r in reversed(history_rows)]

        decision, route_meta = await route_intent(
            RouterRequest(
                message=content,
                project_name=proj["name"] if proj else None,
                has_app=has_version,
                history=history,
                location=geo_label,
            )
        )
        intent = decision.intent
        await emit_event(
            project_id, None, "route.decided",
            {"message_id": str(message_id), "intent": intent, "reason": decision.reason, "queries": decision.queries},
        )

        if intent == "build":
            res = await start_run(project_id, content, message_id=message_id)
            await execute_mike_run(uuid.UUID(res["run_id"]), project_id, content)
            return

        if intent == "search":
            await emit_event(project_id, None, "turn.stage", {"message_id": str(message_id), "stage": "search"})
            reply = await web_search_reply(content, history, location=geo_label)
        elif intent == "clarify":
            await emit_event(project_id, None, "turn.stage", {"message_id": str(message_id), "stage": "clarify"})
            reply = await clarify_reply(content, history, location=geo_label)
        else:
            await emit_event(project_id, None, "turn.stage", {"message_id": str(message_id), "stage": "chat"})
            reply = await chat_reply(content, history, location=geo_label)

        msg = await _save_assistant(project_id, decision, reply, route_meta)
        await emit_event(project_id, None, "message.created", {"message": msg})

    except (RouterError, ReplyError, ConflictError, NotFoundError) as exc:
        await _fail_turn(project_id, message_id, intent, str(exc))
    except Exception as exc:  # noqa: BLE001
        log.exception("turn failed")
        await _fail_turn(project_id, message_id, intent, f"{type(exc).__name__}: {exc}")
    finally:
        try:
            await release_turn_lock(str(project_id), str(turn_id))
        except Exception:  # noqa: BLE001
            log.exception("failed to release turn lock")


async def _resolve_location(message_id: uuid.UUID, location: GeoPoint | None) -> tuple[str | None, GeoInfo | None]:
    """得到用户位置的中文城市标签，并把城市级结果写回 user 消息 meta（不落原始坐标）。

    - 有经纬度（gps）：反向地理编码成城市；编码服务不可用时退回前端给的 label
    - 只有城市标签（ip 估算）：直接使用（前端来自 /api/geo/ip，服务端已缓存）
    """
    if location is None:
        return None, None
    geo: GeoInfo | None = None
    if location.lat is not None and location.lon is not None:
        try:
            geo = await reverse_geocode(location.lat, location.lon, source=location.source)
        except ValueError:
            geo = None
        if geo is not None and not geo.label and location.label:
            geo = GeoInfo(lat=geo.lat, lon=geo.lon, city=(location.city or "").strip(), label=location.label.strip(), source=location.source)
    elif location.label or location.city:
        geo = GeoInfo(
            city=(location.city or "").strip(),
            label=(location.label or location.city or "").strip(),
            source="ip",
        )
    if geo is None or not geo.label:
        return None, geo
    try:
        async with pool().acquire() as conn:
            await conn.execute(
                "UPDATE messages SET meta = $2 WHERE id = $1",
                message_id,
                {"location": {"label": geo.label, "city": geo.city, "province": geo.province, "country": geo.country, "source": geo.source or location.source}},
            )
    except Exception:  # noqa: BLE001 —— 写回失败不影响本轮
        log.warning("save message location failed", exc_info=True)
    return geo.label, geo


async def _save_assistant(project_id: uuid.UUID, decision: RouteDecision, reply: ReplyResult, route_meta: UsageMeta) -> dict[str, Any]:
    """对话型回复写库（assistant 消息），返回给 SSE 的 payload。"""
    msg_id = uuid.uuid4()
    tokens = reply.meta.input_tokens + reply.meta.output_tokens + route_meta.input_tokens + route_meta.output_tokens
    meta: dict[str, Any] = {
        "type": "reply",
        "intent": decision.intent,
        "reason": decision.reason,
        "queries": reply.queries or decision.queries,
        "sources": reply.sources,
        "reply_meta": reply.meta.model_dump(),
        "route_meta": route_meta.model_dump(),
        "tokens": tokens,
    }
    async with pool().acquire() as conn:
        row = await conn.fetchrow(
            "INSERT INTO messages (id, project_id, role, content, meta) VALUES ($1, $2, 'assistant', $3, $4) RETURNING created_at",
            msg_id, project_id, reply.content, meta,
        )
    return {"id": str(msg_id), "role": "assistant", "content": reply.content, "meta": meta, "created_at": row["created_at"].isoformat()}


async def _fail_turn(project_id: uuid.UUID, message_id: uuid.UUID, intent: str, error: str) -> None:
    log.error("turn %s failed (intent=%s): %s", message_id, intent or "?", error)
    try:
        await emit_event(
            project_id, None, "message.failed",
            {"message_id": str(message_id), "intent": intent or None, "error": error[:500]},
        )
    except Exception:  # noqa: BLE001
        log.exception("failed to emit message.failed")
