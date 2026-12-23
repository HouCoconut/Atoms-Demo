"""Run 编排（PostgreSQL 持久化 + Redis 事件总线）：当前只接主 Agent Mike。"""
from __future__ import annotations

import logging
import uuid
from typing import Any

import asyncpg

from ..agents.mike import MikeError, run_mike
from ..cache import acquire_run_lock, publish_event, release_run_lock
from ..db import pool, row_to_dict
from ..schemas import MikePlanRequest

log = logging.getLogger("atoms.runs")

ACTIVE_STATUSES = ("queued", "planning", "waiting_approval", "running", "verifying", "fixing")


class NotFoundError(Exception):
    pass


class ConflictError(Exception):
    pass


def _iso(v: Any) -> Any:
    if hasattr(v, "isoformat"):
        return v.isoformat()
    return v


async def emit_event(project_id: uuid.UUID, run_id: uuid.UUID | None, type_: str, payload: dict | None = None) -> dict:
    """事件写 PG（可重放）+ 推 Redis（实时 SSE）。"""
    payload = payload or {}
    async with pool().acquire() as conn:
        row = await conn.fetchrow(
            "INSERT INTO events (project_id, run_id, type, payload) VALUES ($1, $2, $3, $4) RETURNING id, created_at",
            project_id, run_id, type_, payload,
        )
    event = {
        "id": row["id"],
        "project_id": str(project_id),
        "run_id": str(run_id) if run_id else None,
        "type": type_,
        "payload": payload,
        "created_at": row["created_at"].isoformat(),
    }
    try:
        await publish_event(str(project_id), event)
    except Exception as exc:  # noqa: BLE001 —— 事件已落库，推送失败不影响主流程
        log.warning("publish event failed: %s", exc)
    return event


# ---------------- projects ----------------

async def create_project(name: str) -> dict:
    pid = uuid.uuid4()
    async with pool().acquire() as conn:
        row = await conn.fetchrow("INSERT INTO projects (id, name) VALUES ($1, $2) RETURNING *", pid, name.strip() or "未命名项目")
    return row_to_dict(row)


async def list_projects() -> list[dict]:
    async with pool().acquire() as conn:
        rows = await conn.fetch("SELECT * FROM projects ORDER BY created_at DESC LIMIT 50")
    return [row_to_dict(r) for r in rows]


async def get_project(project_id: uuid.UUID) -> dict:
    async with pool().acquire() as conn:
        proj = await conn.fetchrow("SELECT * FROM projects WHERE id = $1", project_id)
        if proj is None:
            raise NotFoundError("项目不存在")
        messages = await conn.fetch("SELECT * FROM messages WHERE project_id = $1 ORDER BY created_at ASC", project_id)
        runs = await conn.fetch("SELECT * FROM runs WHERE project_id = $1 ORDER BY created_at DESC LIMIT 20", project_id)
        versions = await conn.fetch("SELECT * FROM versions WHERE project_id = $1 ORDER BY number DESC", project_id)
    out = row_to_dict(proj)
    out["messages"] = [row_to_dict(m) for m in messages]
    out["runs"] = [row_to_dict(r) for r in runs]
    out["versions"] = [row_to_dict(v) for v in versions]
    return out


# ---------------- runs ----------------

async def start_run(project_id: uuid.UUID, content: str) -> dict:
    """创建 user message + run(queued)，拿不到项目锁或撞唯一索引都返回 Conflict。"""
    content = content.strip()
    if not content:
        raise ConflictError("消息不能为空")
    async with pool().acquire() as conn:
        proj = await conn.fetchrow("SELECT id, name FROM projects WHERE id = $1", project_id)
    if proj is None:
        raise NotFoundError("项目不存在")

    run_id, msg_id = uuid.uuid4(), uuid.uuid4()
    if not await acquire_run_lock(str(project_id), str(run_id)):
        raise ConflictError("该项目已有正在进行的生成，请等待完成或先停止")

    try:
        async with pool().acquire() as conn:
            async with conn.transaction():
                await conn.execute(
                    "INSERT INTO messages (id, project_id, role, content) VALUES ($1, $2, 'user', $3)",
                    msg_id, project_id, content,
                )
                await conn.execute(
                    "INSERT INTO runs (id, project_id, status, trigger_message_id, model) VALUES ($1, $2, 'queued', $3, $4)",
                    run_id, project_id, msg_id, None,
                )
    except asyncpg.UniqueViolationError as exc:
        await release_run_lock(str(project_id), str(run_id))
        raise ConflictError("该项目已有正在进行的生成，请等待完成或先停止") from exc
    except Exception:
        await release_run_lock(str(project_id), str(run_id))
        raise

    await emit_event(project_id, run_id, "message.created", {"message": {"id": str(msg_id), "role": "user", "content": content}})
    await emit_event(project_id, run_id, "run.created", {"status": "queued"})
    return {"run_id": str(run_id), "message_id": str(msg_id), "status": "queued"}


async def _add_step(run_id: uuid.UUID, agent: str, title: str) -> dict:
    step_id = uuid.uuid4()
    async with pool().acquire() as conn:
        row = await conn.fetchrow(
            """
            INSERT INTO steps (id, run_id, seq, agent, title, status)
            SELECT $1, $2, COALESCE(MAX(seq), 0) + 1, $3, $4, 'running' FROM steps WHERE run_id = $2
            RETURNING *
            """,
            step_id, run_id, agent, title,
        )
    return row_to_dict(row)


async def execute_mike_run(run_id: uuid.UUID, project_id: uuid.UUID, user_text: str) -> None:
    """后台任务：Mike 规划 → 写回 run / step / 卡片消息 / 事件。

    失败不抛出（后台任务抛错只会打日志），状态与错误都落到库里。
    """
    step_id: uuid.UUID | None = None
    try:
        async with pool().acquire() as conn:
            updated = await conn.fetchrow(
                "UPDATE runs SET status = 'planning' WHERE id = $1 AND status = 'queued' RETURNING id", run_id
            )
            if updated is None:
                return  # 入队前已被取消
            proj = await conn.fetchrow("SELECT name FROM projects WHERE id = $1", project_id)
            prev_plan = await conn.fetchval(
                "SELECT plan FROM runs WHERE project_id = $1 AND id <> $2 AND plan IS NOT NULL ORDER BY created_at DESC LIMIT 1",
                project_id, run_id,
            )
            history_rows = await conn.fetch(
                "SELECT role, content FROM messages WHERE project_id = $1 AND role IN ('user', 'assistant') AND id <> "
                "(SELECT trigger_message_id FROM runs WHERE id = $2) ORDER BY created_at DESC LIMIT 5",
                project_id, run_id,
            )

        await emit_event(project_id, run_id, "run.status", {"status": "planning"})
        step = await _add_step(run_id, "mike", "理解需求，产出计划与 Spec")
        step_id = uuid.UUID(step["id"])
        await emit_event(project_id, run_id, "step.started", {"step": step})

        req = MikePlanRequest(
            message=user_text,
            project_name=proj["name"] if proj else None,
            current_spec=(prev_plan or {}).get("spec") if isinstance(prev_plan, dict) else None,
            history=[f"{r['role']}: {r['content']}" for r in reversed(history_rows)],
        )
        resp = await run_mike(req)
        plan_dict = resp.plan.model_dump()
        meta_dict = resp.meta.model_dump()

        async with pool().acquire() as conn:
            cur_status = await conn.fetchval("SELECT status FROM runs WHERE id = $1", run_id)
            if cur_status == "cancelled":
                await conn.execute("UPDATE steps SET status = 'failed', ended_at = now() WHERE id = $1", step_id)
                return
            seq = await conn.fetchval("SELECT seq FROM steps WHERE id = $1", step_id)
            seq = seq or 1
            detail = [
                f"意图识别：{'新建应用' if resp.plan.intent == 'create' else '增量修改'}",
                "Spec：" + " / ".join(s.name for s in resp.plan.spec.sections),
                f"模型 {resp.meta.model} · {resp.meta.elapsed_ms}ms · in {resp.meta.input_tokens} / out {resp.meta.output_tokens} tokens",
            ]
            await conn.execute(
                "UPDATE steps SET status = 'done', detail = $2, ended_at = now() WHERE id = $1", step_id, detail
            )
            await conn.execute(
                """
                UPDATE runs SET status = 'waiting_approval', intent = $2, model = $3, tokens_in = $4,
                       tokens_out = $5, duration_ms = $6, plan = $7, error = NULL
                 WHERE id = $1
                """,
                run_id, resp.plan.intent, resp.meta.model, resp.meta.input_tokens, resp.meta.output_tokens,
                resp.meta.elapsed_ms, plan_dict,
            )
            card_id = uuid.uuid4()
            await conn.execute(
                "INSERT INTO messages (id, project_id, role, content, meta) VALUES ($1, $2, 'card', '', $3)",
                card_id, project_id, {"type": "plan", "run_id": str(run_id), "plan": plan_dict, "meta": meta_dict},
            )

        await emit_event(project_id, run_id, "step.finished", {"step_id": str(step_id), "seq": seq, "status": "done", "detail": detail})
        await emit_event(project_id, run_id, "card.plan", {
            "message_id": str(card_id), "plan": plan_dict, "meta": meta_dict,
        })
        await emit_event(project_id, run_id, "run.status", {"status": "waiting_approval", "intent": resp.plan.intent})

    except Exception as exc:  # noqa: BLE001
        err = str(exc) if isinstance(exc, MikeError) else f"{type(exc).__name__}: {exc}"
        log.exception("mike run %s failed: %s", run_id, err)
        try:
            async with pool().acquire() as conn:
                if step_id is not None:
                    await conn.execute(
                        "UPDATE steps SET status = 'failed', detail = $2, ended_at = now() WHERE id = $1",
                        step_id, [err[:300]],
                    )
                await conn.execute(
                    "UPDATE runs SET status = 'failed', error = $2, ended_at = now() WHERE id = $1 AND status <> 'cancelled'",
                    run_id, err[:1000],
                )
            await emit_event(project_id, run_id, "step.finished", {"step_id": str(step_id) if step_id else None, "status": "failed", "detail": [err[:300]]})
            await emit_event(project_id, run_id, "run.status", {"status": "failed", "error": err[:500]})
        except Exception:  # noqa: BLE001
            log.exception("failed to persist run failure")


async def _finish_run(run_id: uuid.UUID, approve: bool) -> dict:
    async with pool().acquire() as conn:
        run = await conn.fetchrow("SELECT * FROM runs WHERE id = $1", run_id)
        if run is None:
            raise NotFoundError("run 不存在")
        if run["status"] != "waiting_approval":
            raise ConflictError(f"当前状态为 {run['status']}，不可审批")
        new_status = "approved" if approve else "declined"
        row = await conn.fetchrow(
            "UPDATE runs SET status = $2, ended_at = now() WHERE id = $1 AND status = 'waiting_approval' RETURNING *",
            run_id, new_status,
        )
    await emit_event(run["project_id"], run_id, "run.status", {"status": new_status})
    await release_run_lock(str(run["project_id"]), str(run_id))
    return row_to_dict(row)


async def approve_run(run_id: uuid.UUID) -> dict:
    return await _finish_run(run_id, True)


async def decline_run(run_id: uuid.UUID) -> dict:
    return await _finish_run(run_id, False)


async def cancel_run(run_id: uuid.UUID) -> dict:
    async with pool().acquire() as conn:
        run = await conn.fetchrow("SELECT * FROM runs WHERE id = $1", run_id)
        if run is None:
            raise NotFoundError("run 不存在")
        if run["status"] not in ("queued", "planning", "waiting_approval"):
            raise ConflictError(f"当前状态为 {run['status']}，不可取消")
        row = await conn.fetchrow(
            "UPDATE runs SET status = 'cancelled', ended_at = now(), error = '用户已停止' "
            "WHERE id = $1 AND status IN ('queued', 'planning', 'waiting_approval') RETURNING *",
            run_id,
        )
    await emit_event(run["project_id"], run_id, "run.status", {"status": "cancelled"})
    await release_run_lock(str(run["project_id"]), str(run_id))
    return row_to_dict(row)


async def get_run(run_id: uuid.UUID) -> dict:
    async with pool().acquire() as conn:
        run = await conn.fetchrow("SELECT * FROM runs WHERE id = $1", run_id)
        if run is None:
            raise NotFoundError("run 不存在")
        steps = await conn.fetch("SELECT * FROM steps WHERE run_id = $1 ORDER BY seq ASC", run_id)
    out = row_to_dict(run)
    out["steps"] = [row_to_dict(s) for s in steps]
    return out


async def list_events(project_id: uuid.UUID, after: int = 0, limit: int = 500) -> list[dict]:
    async with pool().acquire() as conn:
        rows = await conn.fetch(
            "SELECT * FROM events WHERE project_id = $1 AND id > $2 ORDER BY id ASC LIMIT $3",
            project_id, after, limit,
        )
    return [row_to_dict(r) for r in rows]
