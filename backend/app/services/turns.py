"""消息轮次编排：每条用户消息先落库 → Router 意图识别 → 按意图分流。

- build：创建 run，走现有 Mike 规划 → 等待批准 → Alex 生成 → Verifier 流程（复用 runs.py）
- chat：咨询建站/产品/技术等问题，模型基于已有知识如实回答
- search：实时/外部信息，调用 DeepSeek 服务端联网搜索（deepseek_web_search）
- clarify：意图不明确，反问一句让用户补充

位置确认：当问题依赖用户所在位置且尚无位置时，不直接弹浏览器授权，而是在对话流中写一张位置确认卡片
（messages.role='card', meta.type='location'）；用户确认/跳过后再回到原消息继续路由。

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
from ..schemas import GeoPoint, LocationConfirm, ReplyResult, RouteDecision, RouterRequest, StackConfirm, UsageMeta
from .geo import GeoInfo, locate_by_ip, reverse_geocode
from .runs import ACTIVE_STATUSES, ConflictError, NotFoundError, emit_event, execute_mike_run, start_run
from .stack_guard import detect_unsupported_stack, stack_notice

log = logging.getLogger("atoms.turns")


async def begin_turn(project_id: uuid.UUID, content: str) -> dict:
    """写入用户消息并占住轮次锁；后台由 execute_turn 做意图识别与分流。

    已有活动 run 或上一条消息仍在处理时返回 Conflict（409）；新消息会让该项目里尚未处理的位置确认卡片失效。
    """
    content = content.strip()
    if not content:
        raise ConflictError("消息不能为空")
    turn_id, msg_id = uuid.uuid4(), uuid.uuid4()
    if not await acquire_turn_lock(str(project_id), str(turn_id)):
        raise ConflictError("上一条消息还在处理中，请稍候")
    expired: list[tuple[str, str]] = []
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
            pending = await conn.fetch(
                "SELECT id, meta FROM messages WHERE project_id = $1 AND role = 'card' "
                "AND meta->>'type' IN ('location', 'stack') AND meta->>'status' = 'pending'",
                project_id,
            )
            for row in pending:
                ctype = (row["meta"] or {}).get("type") or "location"
                new_meta = {**(row["meta"] or {}), "status": "expired"}
                await conn.execute("UPDATE messages SET meta = $2 WHERE id = $1", row["id"], new_meta)
                expired.append((str(row["id"]), ctype))
    except Exception:
        await release_turn_lock(str(project_id), str(turn_id))
        raise

    await emit_event(project_id, None, "message.created", {"message": {"id": str(msg_id), "role": "user", "content": content}})
    await emit_event(project_id, None, "turn.started", {"message_id": str(msg_id), "turn_id": str(turn_id), "stage": "routing"})
    for cid, ctype in expired:
        if ctype == "stack":
            await emit_event(project_id, None, "card.stack", {"card_id": cid, "status": "expired"})
        else:
            await emit_event(project_id, None, "card.location", {"card_id": cid, "status": "expired", "location": None})
    return {"turn_id": str(turn_id), "message_id": str(msg_id), "status": "routing"}


async def execute_turn(
    turn_id: uuid.UUID,
    project_id: uuid.UUID,
    message_id: uuid.UUID,
    content: str,
    location: GeoPoint | None = None,
    skip_location: bool = False,
    stack_confirmed: bool = False,
) -> None:
    """后台任务：位置解析 → 意图识别 → build 走 Mike/审批流；其余直接生成回复落库。

    stack_confirmed：用户已在技术栈确认卡片里同意改用 React + Vite，本轮不再重复拦截。
    """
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
                location_declined=skip_location and not geo_label,
            )
        )
        intent = decision.intent
        need_location = bool(decision.needs_location) and intent != "build" and not geo_label and not skip_location
        await emit_event(
            project_id, None, "route.decided",
            {
                "message_id": str(message_id), "intent": intent, "reason": decision.reason,
                "queries": decision.queries, "needs_location": need_location,
            },
        )
        if need_location:
            # 在对话流中请用户确认位置（不直接弹浏览器授权）；确认/跳过后再回到本消息重新路由
            await _create_location_card(project_id, message_id, content)
            return

        if intent == "build":
            # 用户指定了平台不支持的技术栈时，先如实告知并请其确认降级，不静默生成 React 工程
            stack = None if stack_confirmed else detect_unsupported_stack(content)
            if stack:
                await _create_stack_card(project_id, message_id, content, stack)
                return
            res = await start_run(project_id, content, message_id=message_id)
            await execute_mike_run(uuid.UUID(res["run_id"]), project_id, content)
            return

        declined = skip_location and not geo_label
        if intent == "search":
            await emit_event(project_id, None, "turn.stage", {"message_id": str(message_id), "stage": "search"})
            reply = await web_search_reply(content, history, location=geo_label, location_declined=declined)
        elif intent == "clarify":
            await emit_event(project_id, None, "turn.stage", {"message_id": str(message_id), "stage": "clarify"})
            reply = await clarify_reply(content, history, location=geo_label, location_declined=declined)
        else:
            await emit_event(project_id, None, "turn.stage", {"message_id": str(message_id), "stage": "chat"})
            reply = await chat_reply(content, history, location=geo_label, location_declined=declined)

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


# ---------------- 技术栈确认卡片（用户指定不支持的框架时，如实告知并请其确认降级） ----------------

async def _create_stack_card(project_id: uuid.UUID, message_id: uuid.UUID, text: str, stack: str) -> dict:
    card_id = uuid.uuid4()
    meta: dict[str, Any] = {
        "type": "stack",
        "status": "pending",
        "message_id": str(message_id),
        "text": (text or "").strip()[:80],
        "stack": stack,
        "notice": stack_notice(stack),
    }
    async with pool().acquire() as conn:
        row = await conn.fetchrow(
            "INSERT INTO messages (id, project_id, role, content, meta) VALUES ($1, $2, 'card', '', $3) RETURNING created_at",
            card_id, project_id, meta,
        )
    msg = {"id": str(card_id), "role": "card", "content": "", "meta": meta, "created_at": row["created_at"].isoformat()}
    await emit_event(project_id, None, "message.created", {"message": msg})
    return msg


async def confirm_stack(card_id: uuid.UUID, body: StackConfirm) -> dict:
    """处理技术栈确认卡片：confirm=同意用 React + Vite 并重放原消息；cancel=放弃本次生成。"""
    async with pool().acquire() as conn:
        card = await conn.fetchrow("SELECT id, project_id, meta FROM messages WHERE id = $1 AND role = 'card'", card_id)
    if card is None or (card["meta"] or {}).get("type") != "stack":
        raise NotFoundError("技术栈确认卡片不存在")
    meta: dict[str, Any] = dict(card["meta"] or {})
    if meta.get("status") != "pending":
        raise ConflictError("该确认已处理或已失效，请重新发送消息")
    project_id: uuid.UUID = card["project_id"]
    accepted = body.action == "confirm"
    status = "accepted" if accepted else "declined"
    new_meta = {**meta, "status": status}

    turn_id = uuid.uuid4()
    if not await acquire_turn_lock(str(project_id), str(turn_id)):
        raise ConflictError("有消息正在处理中，请稍候再试")
    replay: dict[str, Any] | None = None
    try:
        async with pool().acquire() as conn:
            async with conn.transaction():
                updated = await conn.fetchrow(
                    "UPDATE messages SET meta = $2 WHERE id = $1 AND role = 'card' AND meta->>'status' = 'pending' RETURNING id",
                    card_id, new_meta,
                )
                if updated is None:
                    raise ConflictError("该确认已处理或已失效，请重新发送消息")
                msg_id_str = meta.get("message_id")
                if accepted and msg_id_str:
                    um = await conn.fetchrow(
                        "SELECT id, content, meta FROM messages WHERE id = $1 AND project_id = $2 AND role = 'user'",
                        uuid.UUID(str(msg_id_str)), project_id,
                    )
                    if um is not None:
                        umeta = {**(um["meta"] or {}), "stack_confirmed": True}
                        await conn.execute("UPDATE messages SET meta = $2 WHERE id = $1", um["id"], umeta)
                        replay = {
                            "turn_id": str(turn_id),
                            "project_id": str(project_id),
                            "message_id": str(um["id"]),
                            "content": um["content"],
                            "location": None,
                            "skip_location": False,
                            "stack_confirmed": True,
                        }
    except Exception:
        await release_turn_lock(str(project_id), str(turn_id))
        raise

    await emit_event(project_id, None, "card.stack", {"card_id": str(card_id), "status": status})
    if replay is not None:
        await emit_event(project_id, None, "turn.started", {"message_id": replay["message_id"], "turn_id": str(turn_id), "stage": "routing"})
    else:
        await release_turn_lock(str(project_id), str(turn_id))
    return {"card_id": str(card_id), "status": status, "replay": replay}


# ---------------- 位置确认卡片（对话流内确认，而非浏览器授权弹框） ----------------

async def _create_location_card(project_id: uuid.UUID, message_id: uuid.UUID | None, text: str = "") -> dict:
    card_id = uuid.uuid4()
    meta: dict[str, Any] = {
        "type": "location",
        "status": "pending",
        "message_id": str(message_id) if message_id else None,
        "text": (text or "").strip()[:60],
        "location": None,
    }
    async with pool().acquire() as conn:
        row = await conn.fetchrow(
            "INSERT INTO messages (id, project_id, role, content, meta) VALUES ($1, $2, 'card', '', $3) RETURNING created_at",
            card_id, project_id, meta,
        )
    msg = {"id": str(card_id), "role": "card", "content": "", "meta": meta, "created_at": row["created_at"].isoformat()}
    await emit_event(project_id, None, "message.created", {"message": msg})
    return msg


async def request_location_card(project_id: uuid.UUID) -> dict:
    """用户从定位胶囊发起：有进行中的确认卡片就复用，否则新建一张（不绑定具体消息，仅用于设置默认位置）。"""
    async with pool().acquire() as conn:
        proj = await conn.fetchrow("SELECT id FROM projects WHERE id = $1", project_id)
        if proj is None:
            raise NotFoundError("项目不存在")
        row = await conn.fetchrow(
            "SELECT id, meta FROM messages WHERE project_id = $1 AND role = 'card' AND meta->>'type' = 'location' "
            "AND meta->>'status' = 'pending' ORDER BY created_at DESC LIMIT 1",
            project_id,
        )
    if row is not None:
        return {"id": str(row["id"]), "role": "card", "content": "", "meta": row["meta"] or {}}
    return await _create_location_card(project_id, None, "")


async def _location_from_action(body: LocationConfirm, client_ip: str | None) -> dict[str, str] | None:
    """按用户选择的动作得到城市级位置（不保存原始经纬度）。"""
    if body.action == "skip":
        return None
    if body.action == "ip":
        info = await locate_by_ip(client_ip)
        if info is None or not info.label:
            raise ConflictError("IP 定位暂不可用，请手动输入城市或使用「浏览器精确定位」")
        return {"label": info.label, "city": info.city, "province": info.province, "source": "ip"}
    if body.action == "manual":
        label = (body.label or "").strip()[:30]
        if not label:
            raise ConflictError("请输入城市名")
        return {"label": label, "city": label, "province": "", "source": "manual"}
    # gps：经纬度 → 中文城市
    if body.lat is None or body.lon is None:
        raise ConflictError("缺少经纬度")
    geo = await reverse_geocode(body.lat, body.lon, source="gps")
    if not geo.label:
        raise ConflictError("无法解析该位置，请手动输入城市")
    return {"label": geo.label, "city": geo.city, "province": geo.province, "source": "gps"}


async def confirm_location(card_id: uuid.UUID, body: LocationConfirm, client_ip: str | None = None) -> dict:
    """处理位置确认卡片：写入卡片结果 → 若有绑定的用户消息，后台带着位置（或跳过标记）重新执行该消息的轮次。"""
    async with pool().acquire() as conn:
        card = await conn.fetchrow("SELECT id, project_id, meta FROM messages WHERE id = $1 AND role = 'card'", card_id)
    if card is None or (card["meta"] or {}).get("type") != "location":
        raise NotFoundError("位置确认卡片不存在")
    meta: dict[str, Any] = dict(card["meta"] or {})
    if meta.get("status") != "pending":
        raise ConflictError("该位置确认已处理或已失效，请重新发送消息")
    project_id: uuid.UUID = card["project_id"]

    location = await _location_from_action(body, client_ip)
    status = "skipped" if body.action == "skip" else "resolved"
    new_meta = {**meta, "status": status, "location": location}

    turn_id = uuid.uuid4()
    if not await acquire_turn_lock(str(project_id), str(turn_id)):
        raise ConflictError("有消息正在处理中，请稍候再试")
    replay: dict[str, Any] | None = None
    try:
        async with pool().acquire() as conn:
            async with conn.transaction():
                updated = await conn.fetchrow(
                    "UPDATE messages SET meta = $2 WHERE id = $1 AND role = 'card' AND meta->>'status' = 'pending' RETURNING id",
                    card_id, new_meta,
                )
                if updated is None:
                    raise ConflictError("该位置确认已处理或已失效，请重新发送消息")
                msg_id_str = meta.get("message_id")
                if msg_id_str:
                    um = await conn.fetchrow(
                        "SELECT id, content, meta FROM messages WHERE id = $1 AND project_id = $2 AND role = 'user'",
                        uuid.UUID(str(msg_id_str)), project_id,
                    )
                    if um is not None:
                        if location:
                            umeta = dict(um["meta"] or {})
                            umeta["location"] = location
                            await conn.execute("UPDATE messages SET meta = $2 WHERE id = $1", um["id"], umeta)
                        point = None
                        if location:
                            point = GeoPoint(
                                lat=body.lat if body.action == "gps" else None,
                                lon=body.lon if body.action == "gps" else None,
                                source=location["source"],
                                label=location["label"],
                                city=location.get("city") or None,
                            )
                        replay = {
                            "turn_id": str(turn_id),
                            "project_id": str(project_id),
                            "message_id": str(um["id"]),
                            "content": um["content"],
                            "location": point,
                            "skip_location": body.action == "skip",
                        }
    except Exception:
        await release_turn_lock(str(project_id), str(turn_id))
        raise

    await emit_event(project_id, None, "card.location", {"card_id": str(card_id), "status": status, "location": location})
    if replay is not None:
        await emit_event(project_id, None, "turn.started", {"message_id": replay["message_id"], "turn_id": str(turn_id), "stage": "routing"})
    else:
        await release_turn_lock(str(project_id), str(turn_id))
    return {"card_id": str(card_id), "status": status, "location": location, "replay": replay}


async def _resolve_location(message_id: uuid.UUID, location: GeoPoint | None) -> tuple[str | None, GeoInfo | None]:
    """得到用户位置的中文城市标签，并把城市级结果写回 user 消息 meta（不落原始坐标）。

    - 有经纬度（gps）：反向地理编码成城市；编码服务不可用时退回前端给的 label
    - 只有城市标签（ip 估算 / 手动输入）：直接使用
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
            source=location.source,
        )
    if geo is None or not geo.label:
        return None, geo
    try:
        async with pool().acquire() as conn:
            await conn.execute(
                "UPDATE messages SET meta = COALESCE(meta, '{}'::jsonb) || $2::jsonb WHERE id = $1",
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
