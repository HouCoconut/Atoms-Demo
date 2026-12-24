"""Run 编排（PostgreSQL 持久化 + Redis 事件总线）。

流程：queued → planning（Mike）→ waiting_approval → approved → running（Alex）→ verifying（Verifier）
      → succeeded | failed；校验/运行出错时 fixing（Alex 自动修复，≤ REPAIR_MAX_ROUNDS 轮）→ verifying。
旁路终态：declined / cancelled。事件先写 events 表再推 Redis，SSE 据此重放。
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import uuid
from typing import Any

import asyncpg

from ..agents.alex import run_alex
from ..agents.mike import MikeError, run_mike
from ..agents.suggester import suggest_next_step
from ..cache import (
    acquire_run_lock,
    acquire_turn_lock,
    get_run_owner,
    instance_alive,
    instance_id,
    publish_event,
    release_run_lock,
    release_turn_lock,
    set_run_owner,
)
from ..config import get_settings
from ..db import pool, row_to_dict
from ..schemas import AlexRequest, MikePlanRequest, RuntimeErrorReport
from .builder import build_project
from .runtime_check import runtime_check
from .verifier import check_lines, verify_files

log = logging.getLogger("atoms.runs")

ACTIVE_STATUSES = ("queued", "planning", "waiting_approval", "approved", "running", "verifying", "fixing")
TERMINAL_STATUSES = ("succeeded", "failed", "cancelled", "declined")


class NotFoundError(Exception):
    pass


class ConflictError(Exception):
    pass


# ---------------- 事件 ----------------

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


# ---------------- 启动恢复：上次进程遗留的活跃 run ---------------- #

# 会被中断的「进行中」状态：启动瞬间还停在这些状态，说明产出它们的进程已不在（后台任务随进程消失）。
# waiting_approval 不在其中：计划 / Spec 已落库，仍可正常 Approve 或 Decline。
_INTERRUPTED_STATUSES = ("queued", "planning", "approved", "running", "verifying", "fixing")
_INTERRUPTED_ERROR = "服务已重启，本次生成被中断，请重新发送消息"


async def recover_interrupted_runs() -> int:
    """启动时收尾孤儿 run：置 failed、把仍在 running 的步骤置 failed、写事件（SSE 重放可见），避免项目被永久锁死。

    runs 表有部分唯一索引：同一项目只允许一个活跃 run。若上次进程在生成中途退出而 run 仍停在活跃状态，
    该项目之后每次发消息都会被 409「已有正在进行的生成」挡住且前端看不出原因；这里统一标记为失败并释放锁。
    多实例 / 多 Worker 部署下只收尾「负责它的实例已经不在（心跳 key 过期）」的 run，不会误杀其它存活实例的任务。
    返回被恢复的 run 数。
    """
    async with pool().acquire() as conn:
        candidates = await conn.fetch(
            "SELECT id, project_id FROM runs WHERE status = ANY($1::text[]) ORDER BY created_at",
            list(_INTERRUPTED_STATUSES),
        )
    orphan_ids: set[uuid.UUID] = set()
    for run in candidates:
        owner = await get_run_owner(str(run["id"]))
        if owner and owner != instance_id() and await instance_alive(owner):
            continue  # 归属的实例仍存活（正在执行），不归本次启动恢复处理
        orphan_ids.add(run["id"])
    if not orphan_ids:
        return 0

    results: list[dict[str, Any]] = []
    async with pool().acquire() as conn:
        async with conn.transaction():
            for run in candidates:
                if run["id"] not in orphan_ids:
                    continue
                # 先抢状态（条件更新），抢到才收尾步骤，避免并发启动的实例重复写 step.finished
                updated = await conn.fetchrow(
                    "UPDATE runs SET status = 'failed', error = $2, ended_at = now() "
                    "WHERE id = $1 AND status = ANY($3::text[]) RETURNING tokens_in, tokens_out",
                    run["id"], _INTERRUPTED_ERROR, list(_INTERRUPTED_STATUSES),
                )
                if updated is None:
                    continue
                failed_steps = await conn.fetch(
                    "UPDATE steps SET status = 'failed', detail = $2, ended_at = now() "
                    "WHERE run_id = $1 AND status = 'running' RETURNING id, seq",
                    run["id"], [_INTERRUPTED_ERROR],
                )
                results.append({
                    "id": run["id"], "project_id": run["project_id"],
                    "tokens": updated["tokens_in"] + updated["tokens_out"],
                    "steps": [(s["id"], s["seq"]) for s in failed_steps],
                })
    for item in results:
        for step_id, seq in item["steps"]:
            await emit_event(
                item["project_id"], item["id"], "step.finished",
                {"step_id": str(step_id), "seq": seq, "status": "failed", "detail": [_INTERRUPTED_ERROR]},
            )
        await emit_event(
            item["project_id"], item["id"], "run.status",
            {"status": "failed", "error": _INTERRUPTED_ERROR, "tokens": item["tokens"]},
        )
        log.warning("recovered interrupted run %s (project %s) -> failed", item["id"], item["project_id"])
    return len(results)


async def active_run_ids() -> set[str]:
    """当前仍处于活跃状态的 run id 集合（启动时用来判断哪些项目锁是合法持有的）。"""
    async with pool().acquire() as conn:
        rows = await conn.fetch("SELECT id FROM runs WHERE status = ANY($1::text[])", list(ACTIVE_STATUSES))
    return {str(r["id"]) for r in rows}


# ---------------- 版本 ----------------

def version_payload(row: dict[str, Any]) -> dict:
    """把 versions 行整理成 API / SSE 统一的版本结构。

    files 是 React 工程源码（index.html / src/**.jsx / src/styles.css / package.json …）；
    bundle 是 Vite 构建产物（dist：index.html + assets/*.js|css），预览服务的是它。
    旧版单文件 HTML 版本的 bundle 为空，预览回退到 files。
    """
    files = row.get("files") or {}
    if isinstance(files, str):
        try:
            files = json.loads(files)
        except ValueError:
            files = {}
    if not isinstance(files, dict):
        files = {}
    bundle = row.get("bundle") or {}
    if isinstance(bundle, str):
        try:
            bundle = json.loads(bundle)
        except ValueError:
            bundle = {}
    if not isinstance(bundle, dict):
        bundle = {}
    html = files.get("index.html", "")
    src_size = len(html.encode("utf-8"))
    bundle_size = sum(len(v.encode("utf-8")) for v in bundle.values() if isinstance(v, str))
    return {
        "id": str(row["id"]),
        "project_id": str(row["project_id"]),
        "number": row["number"],
        "label": row.get("label") or f"v{row['number']}",
        "summary": row.get("summary") or "",
        "suggestion": row.get("suggestion") or "",
        "html": html,
        "files": files,
        "built": bool(bundle),
        "bundle_files": sorted(bundle.keys()),
        "size": bundle_size or src_size,
        "source_size": src_size,
        "file_names": sorted(files.keys()),
        "parent_version_id": str(row["parent_version_id"]) if row.get("parent_version_id") else None,
        "run_id": str(row["run_id"]) if row.get("run_id") else None,
        "created_at": row["created_at"],
    }


# ---------------- projects ----------------

async def create_project(name: str) -> dict:
    pid = uuid.uuid4()
    async with pool().acquire() as conn:
        row = await conn.fetchrow("INSERT INTO projects (id, name) VALUES ($1, $2) RETURNING *", pid, name.strip() or "未命名项目")
    return row_to_dict(row)


async def list_projects() -> list[dict]:
    """历史会话列表：按最近活跃时间倒序，附带版本数、消息数与首条用户消息（预览）。"""
    async with pool().acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT p.id, p.name, p.created_at, p.active_version_id,
                   (SELECT count(*) FROM versions v WHERE v.project_id = p.id)::int AS version_count,
                   (SELECT count(*) FROM messages m WHERE m.project_id = p.id)::int AS message_count,
                   (SELECT m.content FROM messages m
                     WHERE m.project_id = p.id AND m.role = 'user'
                     ORDER BY m.created_at ASC LIMIT 1) AS first_message,
                   GREATEST(
                     p.created_at,
                     COALESCE((SELECT max(m.created_at) FROM messages m WHERE m.project_id = p.id), p.created_at),
                     COALESCE((SELECT max(r.created_at) FROM runs r WHERE r.project_id = p.id), p.created_at),
                     COALESCE((SELECT max(v.created_at) FROM versions v WHERE v.project_id = p.id), p.created_at)
                   ) AS updated_at
            FROM projects p
            ORDER BY updated_at DESC
            LIMIT 50
            """
        )
    return [row_to_dict(r) for r in rows]


async def delete_project(project_id: uuid.UUID) -> None:
    """删除会话（级联删除消息 / run / 步骤 / 事件 / 版本）。

    有消息正在处理、或生成正在执行（规划 / 生成 / 校验 / 修复）时返回 409；
    仅停在「等待批准」的 run 尚未有后台任务，随项目一起删除。
    """
    holder = str(uuid.uuid4())
    if not await acquire_turn_lock(str(project_id), holder):
        raise ConflictError("该项目有消息正在处理中，请稍候再删除")
    waiting: list[str] = []
    try:
        async with pool().acquire() as conn:
            proj = await conn.fetchrow("SELECT id FROM projects WHERE id = $1", project_id)
            if proj is None:
                raise NotFoundError("项目不存在")
            active = await conn.fetch(
                "SELECT id, status FROM runs WHERE project_id = $1 AND status = ANY($2::text[])",
                project_id, list(ACTIVE_STATUSES),
            )
            if any(r["status"] != "waiting_approval" for r in active):
                raise ConflictError("该项目正在生成中，请先停止后再删除")
            waiting = [str(r["id"]) for r in active]
            await conn.execute("DELETE FROM projects WHERE id = $1", project_id)
    finally:
        await release_turn_lock(str(project_id), holder)
    for rid in waiting:
        try:
            await release_run_lock(str(project_id), rid)  # 停在「等待批准」的 run 也持有项目锁，删除时一并释放
        except Exception:  # noqa: BLE001
            log.warning("release run lock after delete failed: %s", rid)


async def get_project(project_id: uuid.UUID) -> dict:
    async with pool().acquire() as conn:
        proj = await conn.fetchrow("SELECT * FROM projects WHERE id = $1", project_id)
        if proj is None:
            raise NotFoundError("项目不存在")
        messages = await conn.fetch("SELECT * FROM messages WHERE project_id = $1 ORDER BY created_at ASC", project_id)
        runs = await conn.fetch("SELECT * FROM runs WHERE project_id = $1 ORDER BY created_at DESC LIMIT 20", project_id)
        versions = await conn.fetch("SELECT * FROM versions WHERE project_id = $1 ORDER BY number DESC", project_id)
        steps = []
        if runs:
            steps = await conn.fetch(
                "SELECT * FROM steps WHERE run_id = ANY($1::uuid[]) ORDER BY seq ASC", [r["id"] for r in runs]
            )
    steps_by_run: dict[str, list[dict]] = {}
    for s in steps:
        d = row_to_dict(s)
        steps_by_run.setdefault(d["run_id"], []).append(d)
    out = row_to_dict(proj)
    out["messages"] = [row_to_dict(m) for m in messages]
    run_list = []
    for r in runs:
        d = row_to_dict(r)
        d["steps"] = steps_by_run.get(d["id"], [])
        run_list.append(d)
    out["runs"] = run_list
    out["versions"] = [version_payload(row_to_dict(v)) for v in versions]
    return out


# ---------------- runs：创建与规划 ----------------

async def start_run(project_id: uuid.UUID, content: str, *, message_id: uuid.UUID | None = None) -> dict:
    """创建 run(queued) 并拿项目锁；撞锁或撞唯一索引都返回 Conflict。

    message_id 由调用方给出时（意图路由已把用户消息落库），不再重复插入 user message。
    """
    content = content.strip()
    if not content:
        raise ConflictError("消息不能为空")
    async with pool().acquire() as conn:
        proj = await conn.fetchrow("SELECT id, name FROM projects WHERE id = $1", project_id)
    if proj is None:
        raise NotFoundError("项目不存在")

    run_id, msg_id = uuid.uuid4(), message_id or uuid.uuid4()
    if not await acquire_run_lock(str(project_id), str(run_id)):
        raise ConflictError("该项目已有正在进行的生成，请等待完成或先停止")

    try:
        async with pool().acquire() as conn:
            async with conn.transaction():
                if message_id is None:
                    await conn.execute(
                        "INSERT INTO messages (id, project_id, role, content) VALUES ($1, $2, 'user', $3)",
                        msg_id, project_id, content,
                    )
                await conn.execute(
                    "INSERT INTO runs (id, project_id, status, trigger_message_id) VALUES ($1, $2, 'queued', $3)",
                    run_id, project_id, msg_id,
                )
    except asyncpg.UniqueViolationError as exc:
        await release_run_lock(str(project_id), str(run_id))
        raise ConflictError("该项目已有正在进行的生成，请等待完成或先停止") from exc
    except Exception:
        await release_run_lock(str(project_id), str(run_id))
        raise

    try:
        await set_run_owner(str(run_id))
    except Exception as exc:  # noqa: BLE001 —— 归属标记失败不影响 run 本身（仅启动恢复时按「无主」处理）
        log.warning("set run owner failed: %s", exc)
    if message_id is None:
        await emit_event(project_id, run_id, "message.created", {"message": {"id": str(msg_id), "role": "user", "content": content}})
    await emit_event(project_id, run_id, "run.created", {"status": "queued", "message_id": str(msg_id)})
    return {"run_id": str(run_id), "message_id": str(msg_id), "status": "queued"}


async def _start_step(run_id: uuid.UUID, project_id: uuid.UUID, agent: str, title: str) -> dict:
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
    step = row_to_dict(row)
    await emit_event(project_id, run_id, "step.started", {"step": step})
    return step


async def _finish_step(step_id: uuid.UUID, run_id: uuid.UUID, project_id: uuid.UUID, status: str, detail: list[str]) -> None:
    async with pool().acquire() as conn:
        row = await conn.fetchrow(
            "UPDATE steps SET status = $2, detail = $3, ended_at = now() WHERE id = $1 RETURNING seq",
            step_id, status, detail,
        )
    if row is not None:
        await emit_event(project_id, run_id, "step.finished", {"step_id": str(step_id), "seq": row["seq"], "status": status, "detail": detail})


async def execute_mike_run(run_id: uuid.UUID, project_id: uuid.UUID, user_text: str) -> None:
    """后台任务：Mike 规划 → 写回 run / step / 卡片消息 / 事件。失败不抛出，状态与错误落库并释放锁。"""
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
        step = await _start_step(run_id, project_id, "mike", "理解需求，产出计划与 Spec")
        step_id = uuid.UUID(step["id"])

        req = MikePlanRequest(
            message=user_text,
            project_name=proj["name"] if proj else None,
            current_spec=(prev_plan or {}).get("spec") if isinstance(prev_plan, dict) else None,
            history=[f"{r['role']}: {r['content']}" for r in reversed(history_rows)],
        )
        resp = await run_mike(req)
        plan_dict = resp.plan.model_dump()
        meta_dict = resp.meta.model_dump()
        tokens = resp.meta.input_tokens + resp.meta.output_tokens

        async with pool().acquire() as conn:
            cur_status = await conn.fetchval("SELECT status FROM runs WHERE id = $1", run_id)
            if cur_status == "cancelled":
                # 已停止也照记这次 Mike 消耗的 tokens，并把步骤收尾（发 step.finished，避免前端一直转圈）
                await _add_usage(run_id, resp.meta.input_tokens, resp.meta.output_tokens, resp.meta.elapsed_ms)
                await _finish_step(step_id, run_id, project_id, "failed", ["用户已停止"])
                return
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

        await emit_event(project_id, run_id, "step.finished", {"step_id": str(step_id), "seq": step["seq"], "status": "done", "detail": detail})
        await emit_event(project_id, run_id, "card.plan", {"message_id": str(card_id), "plan": plan_dict, "meta": meta_dict})
        await emit_event(
            project_id, run_id, "run.status",
            {"status": "waiting_approval", "intent": resp.plan.intent, "tokens": tokens, "elapsed_ms": resp.meta.elapsed_ms},
        )

    except Exception as exc:  # noqa: BLE001
        err = str(exc) if isinstance(exc, MikeError) else f"{type(exc).__name__}: {exc}"
        await _abort_with_error(run_id, project_id, step_id, err)


async def _abort_with_error(run_id: uuid.UUID, project_id: uuid.UUID | None, step_id: uuid.UUID | None, err: str) -> None:
    """后台任务兜底：把失败写进 step / run 并发事件，最后释放项目锁。"""
    log.error("run %s failed: %s", run_id, err)
    try:
        if project_id is None:
            async with pool().acquire() as conn:
                project_id = await conn.fetchval("SELECT project_id FROM runs WHERE id = $1", run_id)
        if project_id is None:
            return
        if step_id is not None:
            async with pool().acquire() as conn:
                row = await conn.fetchrow(
                    "UPDATE steps SET status = 'failed', detail = $2, ended_at = now() WHERE id = $1 RETURNING seq, status",
                    step_id, [err[:300]],
                )
            if row is not None:
                await emit_event(project_id, run_id, "step.finished", {"step_id": str(step_id), "seq": row["seq"], "status": "failed", "detail": [err[:300]]})
        async with pool().acquire() as conn:
            row = await conn.fetchrow(
                "UPDATE runs SET status = 'failed', error = $2, ended_at = now() "
                "WHERE id = $1 AND status NOT IN ('cancelled', 'succeeded', 'declined') RETURNING tokens_in, tokens_out",
                run_id, err[:1000],
            )
        if row is not None:
            await emit_event(project_id, run_id, "run.status", {"status": "failed", "error": err[:500], "tokens": row["tokens_in"] + row["tokens_out"]})
    except Exception:  # noqa: BLE001
        log.exception("failed to persist run failure")
    finally:
        try:
            await release_run_lock(str(project_id), str(run_id))
        except Exception:  # noqa: BLE001
            log.exception("failed to release run lock")


# ---------------- 审批 / 取消 ----------------

async def _finish_run(run_id: uuid.UUID, approve: bool) -> dict:
    async with pool().acquire() as conn:
        run = await conn.fetchrow("SELECT * FROM runs WHERE id = $1", run_id)
        if run is None:
            raise NotFoundError("run 不存在")
        if run["status"] != "waiting_approval":
            raise ConflictError(f"当前状态为 {run['status']}，不可审批")
        new_status = "approved" if approve else "declined"
        row = await conn.fetchrow(
            "UPDATE runs SET status = $2, ended_at = CASE WHEN $2 = 'declined' THEN now() ELSE ended_at END "
            "WHERE id = $1 AND status = 'waiting_approval' RETURNING *",
            run_id, new_status,
        )
    if row is None:
        raise ConflictError("状态已变化，请重试")
    if approve:
        try:
            await set_run_owner(str(run_id))  # 审批实例接着执行生成任务
        except Exception as exc:  # noqa: BLE001
            log.warning("set run owner failed: %s", exc)
    await emit_event(run["project_id"], run_id, "run.status", {"status": new_status})
    if not approve:
        await release_run_lock(str(run["project_id"]), str(run_id))
    return row_to_dict(row)


async def approve_run(run_id: uuid.UUID) -> dict:
    """批准计划：状态转 approved，项目锁保持到生成结束。"""
    return await _finish_run(run_id, True)


async def decline_run(run_id: uuid.UUID) -> dict:
    return await _finish_run(run_id, False)


async def cancel_run(run_id: uuid.UUID) -> dict:
    async with pool().acquire() as conn:
        run = await conn.fetchrow("SELECT * FROM runs WHERE id = $1", run_id)
        if run is None:
            raise NotFoundError("run 不存在")
        if run["status"] not in ACTIVE_STATUSES:
            raise ConflictError(f"当前状态为 {run['status']}，不可取消")
        row = await conn.fetchrow(
            "UPDATE runs SET status = 'cancelled', ended_at = now(), error = '用户已停止' "
            "WHERE id = $1 AND status = ANY($2::text[]) RETURNING *",
            run_id, list(ACTIVE_STATUSES),
        )
    if row is None:
        raise ConflictError("状态已变化，请重试")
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


# ---------------- 生成 / 校验 / 修复 ----------------

async def _create_version(
    project_id: uuid.UUID,
    run_id: uuid.UUID,
    files: dict[str, str],
    summary: str,
    parent_id: uuid.UUID | str | None,
    bundle: dict[str, str] | None = None,
) -> dict | None:
    """写入不可变版本；若该 run 在落库瞬间已被取消则返回 None（不产生版本、不改 active_version）。"""
    vid = uuid.uuid4()
    parent_uuid = uuid.UUID(str(parent_id)) if parent_id else None
    async with pool().acquire() as conn:
        async with conn.transaction():
            run_status = await conn.fetchval("SELECT status FROM runs WHERE id = $1 FOR UPDATE", run_id)
            if run_status is None or run_status == "cancelled":
                return None  # 已取消：即使 Alex 刚好跑完也不再写版本，避免取消后仍冒出「新版本」
            await conn.execute("SELECT id FROM projects WHERE id = $1 FOR UPDATE", project_id)  # 同项目版本号串行
            number = await conn.fetchval("SELECT COALESCE(MAX(number), 0) + 1 FROM versions WHERE project_id = $1", project_id)
            row = await conn.fetchrow(
                "INSERT INTO versions (id, project_id, number, label, summary, files, bundle, parent_version_id, run_id) "
                "VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9) RETURNING *",
                vid, project_id, number, f"v{number}", summary.strip()[:80] or f"v{number}", files, bundle or {}, parent_uuid, run_id,
            )
            await conn.execute("UPDATE projects SET active_version_id = $2 WHERE id = $1", project_id, vid)
    return row_to_dict(row)


async def _add_usage(run_id: uuid.UUID, tokens_in: int, tokens_out: int, elapsed_ms: int) -> None:
    async with pool().acquire() as conn:
        await conn.execute(
            "UPDATE runs SET tokens_in = tokens_in + $2, tokens_out = tokens_out + $3, duration_ms = COALESCE(duration_ms, 0) + $4 WHERE id = $1",
            run_id, tokens_in, tokens_out, elapsed_ms,
        )


async def _run_status_payload(run_id: uuid.UUID, status: str, **extra: Any) -> dict:
    async with pool().acquire() as conn:
        row = await conn.fetchrow("SELECT tokens_in, tokens_out, duration_ms FROM runs WHERE id = $1", run_id)
    payload: dict[str, Any] = {"status": status, **extra}
    if row is not None:
        payload["tokens"] = row["tokens_in"] + row["tokens_out"]
        payload["elapsed_ms"] = row["duration_ms"]
    return payload


async def _transition_to_verifying(run_id: uuid.UUID, project_id: uuid.UUID, **extra: Any) -> bool:
    """把 DB 状态与事件流一起切到 verifying。

    历史上这里只发 run.status 事件、不落库，DB 仍停在 running/fixing；而进入自动修复用的是
    `WHERE status='verifying'` 条件更新，条件落空后直接 return，run 会永远卡在「校验中」。
    状态写入与事件必须同步，取消时条件更新失败返回 False，调用方就地退出。
    """
    async with pool().acquire() as conn:
        row = await conn.fetchrow(
            "UPDATE runs SET status = 'verifying' WHERE id = $1 AND status IN ('running', 'fixing') RETURNING id",
            run_id,
        )
    if row is None:
        return False
    await emit_event(project_id, run_id, "run.status", await _run_status_payload(run_id, "verifying", **extra))
    return True


async def _mark_succeeded(run_id: uuid.UUID, project_id: uuid.UUID, version_id: uuid.UUID | None = None) -> bool:
    async with pool().acquire() as conn:
        row = await conn.fetchrow(
            "UPDATE runs SET status = 'succeeded', ended_at = now(), error = NULL "
            "WHERE id = $1 AND status IN ('running', 'verifying', 'fixing') RETURNING tokens_in, tokens_out, duration_ms",
            run_id,
        )
    if row is None:
        return False
    await emit_event(
        project_id, run_id, "run.status",
        {"status": "succeeded", "tokens": row["tokens_in"] + row["tokens_out"], "elapsed_ms": row["duration_ms"]},
    )
    await release_run_lock(str(project_id), str(run_id))
    _schedule_suggestion(project_id, version_id)
    return True


# ---------------- 下一步修改建议（版本完成后由 deepseek-flash 异步生成一句 ≤30 字） ----------------

_suggest_tasks: set[asyncio.Task] = set()


def _schedule_suggestion(project_id: uuid.UUID, version_id: uuid.UUID | None = None) -> None:
    """不阻塞主流程：后台生成建议，失败静默（建议只是锦上添花）。version_id 固定为本次产出的版本。"""
    try:
        task = asyncio.create_task(_generate_suggestion(project_id, version_id))
    except RuntimeError:  # 没有运行中的事件循环
        return
    _suggest_tasks.add(task)
    task.add_done_callback(_suggest_tasks.discard)


async def _generate_suggestion(project_id: uuid.UUID, version_id: uuid.UUID | None = None) -> None:
    """取本次产出的版本 → 调模型出一句建议 → 写回 versions.suggestion → 推 card.suggestion 事件。"""
    try:
        async with pool().acquire() as conn:
            proj = await conn.fetchrow("SELECT name, active_version_id FROM projects WHERE id = $1", project_id)
            if proj is None:
                return
            target_vid = version_id or proj["active_version_id"]
            if not target_vid:
                return
            ver = await conn.fetchrow("SELECT * FROM versions WHERE id = $1 AND project_id = $2", target_vid, project_id)
            if ver is None or (ver["suggestion"] or "").strip():
                return  # 已生成过就不再重复调模型
            rows = await conn.fetch(
                "SELECT role, content FROM messages WHERE project_id = $1 AND role IN ('user', 'assistant') "
                "ORDER BY created_at DESC LIMIT 6",
                project_id,
            )
        files = ver["files"]
        if isinstance(files, str):
            try:
                files = json.loads(files)
            except ValueError:
                files = {}
        html = files.get("index.html", "") if isinstance(files, dict) else ""
        app_src = ""
        if isinstance(files, dict):
            app_src = "\n\n".join(
                f"// {name}\n{content}"
                for name, content in sorted(files.items())
                if isinstance(content, str) and name.endswith((".jsx", ".html", ".css"))
            )
        history = [f"{r['role']}: {r['content']}" for r in reversed(rows)]
        goal = next((r["content"] for r in rows if r["role"] == "user"), "")
        text = await suggest_next_step(
            project_name=proj["name"],
            summary=ver["summary"],
            html=app_src or html,
            history=history,
            goal=goal,
        )
        if not text:
            return
        async with pool().acquire() as conn:
            updated = await conn.fetchrow(
                "UPDATE versions SET suggestion = $2 WHERE id = $1 AND COALESCE(suggestion, '') = '' RETURNING id",
                ver["id"], text,
            )
        if updated is None:
            return
        await emit_event(project_id, ver["run_id"], "card.suggestion", {"version_id": str(ver["id"]), "suggestion": text})
    except Exception as exc:  # noqa: BLE001 —— 建议生成失败不影响任何主流程
        log.warning("generate suggestion failed: %s", exc)


async def _mark_failed(run_id: uuid.UUID, project_id: uuid.UUID, error: str) -> bool:
    async with pool().acquire() as conn:
        row = await conn.fetchrow(
            "UPDATE runs SET status = 'failed', error = $2, ended_at = now() "
            "WHERE id = $1 AND status NOT IN ('cancelled', 'declined', 'succeeded') RETURNING tokens_in, tokens_out, duration_ms",
            run_id, error[:1000],
        )
    if row is None:
        return False
    await emit_event(
        project_id, run_id, "run.status",
        {"status": "failed", "error": error[:500], "tokens": row["tokens_in"] + row["tokens_out"], "elapsed_ms": row["duration_ms"]},
    )
    await release_run_lock(str(project_id), str(run_id))
    return True


async def _is_cancelled(run_id: uuid.UUID) -> bool:
    async with pool().acquire() as conn:
        return (await conn.fetchval("SELECT status FROM runs WHERE id = $1", run_id)) == "cancelled"


def _tool_lines(tool_calls: list[str]) -> list[str]:
    """Alex 的工具调用明细（alex.py 里已整理成 write_file("src/App.jsx") 这类形式），去重并限制条数。"""
    seen: list[str] = []
    for tc in tool_calls:
        line = tc if "(" in tc else f"{tc}()"
        if line not in seen:
            seen.append(line)
    return seen[:6]


async def _run_build(run_id: uuid.UUID, project_id: uuid.UUID, files: dict[str, str]) -> dict:
    """构建步骤：把多文件 React 工程用 Vite 编译成 dist 产物（独立步骤卡片，失败可定位到具体文件/行）。"""
    step = await _start_step(run_id, project_id, "verifier", "构建 React 工程（Vite 打包）")
    report = await build_project(files)
    await _finish_step(
        uuid.UUID(step["id"]), run_id, project_id, "done" if report["passed"] else "failed", report["detail"]
    )
    await emit_event(
        project_id, run_id, "build.result",
        {"passed": report["passed"], "checks": report["checks"], "errors": report["errors"], "stats": report.get("stats", {})},
    )
    return report


def _files_kb(files: dict[str, str]) -> float:
    return round(sum(len(v.encode("utf-8")) for v in files.values() if isinstance(v, str)) / 1024, 1)


async def _run_verifier(
    run_id: uuid.UUID,
    project_id: uuid.UUID,
    files: dict[str, str],
    title: str,
    round_no: int,
    version_id: uuid.UUID | None = None,
    build: dict | None = None,
) -> dict:
    """Verifier 校验步骤：静态校验 + 构建通过后用 headless Chromium 做后端运行时验证。

    build 为该版本的构建报告（builder.build_project 的返回值）：构建失败时不执行运行时验证，
    构建错误与静态错误合并后交给 Alex 自动修复。返回合并后的 report（checks / errors / passed）。
    """
    step = await _start_step(run_id, project_id, "verifier", title)
    report = verify_files(files)
    detail = check_lines(report)
    build_passed = build is None or bool(build.get("passed"))
    if not report["passed"]:
        detail.append("运行时验证：静态检查未通过，未执行")
    elif not build_passed:
        detail.append("运行时验证：构建未通过，未执行")
    await _finish_step(uuid.UUID(step["id"]), run_id, project_id, "done" if report["passed"] else "failed", detail)

    checks = list(report["checks"])
    errors = list(report["errors"])
    if build is not None:
        checks = list(build.get("checks", [])) + checks
        errors = list(build.get("errors", [])) + errors
    passed = not errors

    if passed and version_id is not None:
        runtime_step = await _start_step(run_id, project_id, "verifier", "后端运行验证（headless Chromium）")
        base = get_settings().self_base_url.rstrip("/")
        url = f"{base}/preview/{project_id}/{version_id}/index.html"
        rt = await runtime_check(url)
        await _finish_step(
            uuid.UUID(runtime_step["id"]), run_id, project_id, "done" if rt["passed"] else "failed", rt["detail"]
        )
        checks.extend(rt["checks"])
        errors.extend(rt["errors"])
        passed = passed and rt["passed"]
    await emit_event(
        project_id, run_id, "verify.result",
        {"round": round_no, "passed": passed, "checks": checks, "errors": errors},
    )
    return {"passed": passed, "checks": checks, "errors": errors}


async def execute_generation_run(run_id: uuid.UUID) -> None:
    """后台任务：批准后 Alex 生成/修改 → 写入新版本 → Verifier → 成功；静态检查不过则自动修复 1 轮。"""
    project_id: uuid.UUID | None = None
    step_id: uuid.UUID | None = None
    try:
        async with pool().acquire() as conn:
            run = await conn.fetchrow("SELECT * FROM runs WHERE id = $1", run_id)
            if run is None:
                return
            project_id = run["project_id"]
            moved = await conn.fetchrow("UPDATE runs SET status = 'running' WHERE id = $1 AND status = 'approved' RETURNING id", run_id)
            if moved is None:
                return  # 已被取消
            proj = await conn.fetchrow("SELECT id, name, active_version_id FROM projects WHERE id = $1", project_id)
            cur_ver = None
            if proj["active_version_id"]:
                cur_ver = await conn.fetchrow("SELECT * FROM versions WHERE id = $1", proj["active_version_id"])
            trigger = ""
            if run["trigger_message_id"]:
                trigger = await conn.fetchval("SELECT content FROM messages WHERE id = $1", run["trigger_message_id"]) or ""
            plan = run["plan"] if isinstance(run["plan"], dict) else {}
            intent = run["intent"] or ("modify" if cur_ver else "create")
            proj_name = proj["name"]
            cur_files = (cur_ver["files"] if cur_ver else {}) or {}
            cur_summary = cur_ver["summary"] if cur_ver else None
            cur_id = cur_ver["id"] if cur_ver else None

        kind = "create" if intent == "create" else "modify"
        await emit_event(project_id, run_id, "run.status", {"status": "running", "intent": intent})
        step = await _start_step(run_id, project_id, "alex", "编写 React 工程（多文件组件）" if kind == "create" else "读取当前工程并应用修改")
        step_id = uuid.UUID(step["id"])

        result = await run_alex(
            AlexRequest(
                kind=kind, instruction=trigger, project_name=proj_name, spec=plan.get("spec"), plan=plan,
                current_files=cur_files if kind == "modify" else {}, prev_summary=cur_summary,
            )
        )
        await _add_usage(run_id, result.meta.input_tokens, result.meta.output_tokens, result.meta.elapsed_ms)
        if await _is_cancelled(run_id):
            await _finish_step(step_id, run_id, project_id, "failed", ["用户已停止"])
            return
        await _finish_step(
            step_id, run_id, project_id, "done",
            _tool_lines(result.meta.tool_calls) + [
                f"已写入 {len(result.files)} 个源文件 · {_files_kb(result.files)} KB，开始构建",
                f"模型 {result.meta.model} · {result.meta.elapsed_ms}ms · in {result.meta.input_tokens} / out {result.meta.output_tokens} tokens",
            ],
        )
        step_id = None

        # 构建：把多文件 React 工程用 Vite 编译成 dist 产物（失败会带着编译错误进修复链路）
        build = await _run_build(run_id, project_id, result.files)
        files = build.get("files") or result.files
        artifacts = build.get("artifacts") or {}
        if await _is_cancelled(run_id):
            return

        version = await _create_version(project_id, run_id, files, result.summary, cur_id, bundle=artifacts)
        if version is None:  # 写库瞬间已被取消：不产出版本
            return
        await emit_event(project_id, run_id, "card.version", {"version": version_payload(version)})

        if not await _transition_to_verifying(run_id, project_id):
            return  # 已被取消
        report = await _run_verifier(
            run_id, project_id, files, "静态校验（工程结构 / 入口 / 依赖 / 持久化）", round_no=1,
            version_id=version["id"], build=build,
        )
        if report["passed"]:
            await _mark_succeeded(run_id, project_id, version["id"])
            return

        # 静态检查未通过：自动进入修复（≤ repair_max_rounds 轮）
        max_rounds = get_settings().repair_max_rounds
        if max_rounds <= 0:
            await _mark_failed(run_id, project_id, "；".join(report["errors"]) or "Verifier 校验未通过")
            return
        async with pool().acquire() as conn:
            moved = await conn.fetchrow(
                "UPDATE runs SET status = 'fixing', repair_rounds = repair_rounds + 1 "
                "WHERE id = $1 AND status IN ('running', 'verifying') RETURNING repair_rounds",
                run_id,
            )
        if moved is None:
            return
        await emit_event(project_id, run_id, "run.status", {"status": "fixing", "round": moved["repair_rounds"]})
        await _repair_loop(run_id, project_id, row_to_dict(version), report["errors"], moved["repair_rounds"], proj_name, plan)

    except Exception as exc:  # noqa: BLE001
        await _abort_with_error(run_id, project_id, step_id, f"{type(exc).__name__}: {exc}")


async def execute_runtime_repair_run(run_id: uuid.UUID, errors: list[str], round_no: int) -> None:
    """后台任务：预览页上报运行时错误后，记录 Verifier 失败步骤 → Alex 修复 → 二次校验。"""
    project_id: uuid.UUID | None = None
    step_id: uuid.UUID | None = None
    try:
        async with pool().acquire() as conn:
            run = await conn.fetchrow("SELECT * FROM runs WHERE id = $1", run_id)
            if run is None:
                return
            project_id = run["project_id"]
            if run["status"] != "fixing":
                return  # 已被取消
            proj = await conn.fetchrow("SELECT name, active_version_id FROM projects WHERE id = $1", project_id)
            # 基于「当前预览（active）版本」修复，而不是最新版本：用户回滚到 v1 后预览报错，不应去改 vN
            prev = None
            if proj is not None and proj["active_version_id"]:
                prev = await conn.fetchrow("SELECT * FROM versions WHERE id = $1", proj["active_version_id"])
            plan = run["plan"] if isinstance(run["plan"], dict) else {}
            proj_name = proj["name"] if proj else None

        vstep = await _start_step(run_id, project_id, "verifier", "检测到运行时异常")
        await _finish_step(uuid.UUID(vstep["id"]), run_id, project_id, "failed", errors)
        await emit_event(project_id, run_id, "verify.result", {"round": round_no, "passed": False, "checks": [], "errors": errors})
        if await _is_cancelled(run_id):
            return
        await _repair_loop(run_id, project_id, row_to_dict(prev) if prev else None, errors, round_no, proj_name, plan)
    except Exception as exc:  # noqa: BLE001
        await _abort_with_error(run_id, project_id, step_id, f"{type(exc).__name__}: {exc}")


async def _repair_loop(
    run_id: uuid.UUID,
    project_id: uuid.UUID,
    prev_version: dict | None,
    errors: list[str],
    round_no: int,
    project_name: str | None,
    plan: dict,
) -> None:
    """Alex 根据错误日志修复 → 新版本 → 二次校验 → 成功或失败（不再递归）。"""
    step_id: uuid.UUID | None = None
    try:
        step = await _start_step(run_id, project_id, "alex", "根据错误日志自动修复")
        step_id = uuid.UUID(step["id"])
        prev_files = (prev_version or {}).get("files") or {}
        result = await run_alex(
            AlexRequest(
                kind="repair",
                instruction="页面校验或运行时出错，请根据错误信息定位根因并修复，保持原有功能不变",
                project_name=project_name,
                spec=plan.get("spec") if isinstance(plan, dict) else None,
                plan=plan,
                current_files=prev_files,
                error_log=errors,
                prev_summary=(prev_version or {}).get("summary"),
            )
        )
        await _add_usage(run_id, result.meta.input_tokens, result.meta.output_tokens, result.meta.elapsed_ms)
        if await _is_cancelled(run_id):
            await _finish_step(step_id, run_id, project_id, "failed", ["用户已停止"])
            return
        await _finish_step(
            step_id, run_id, project_id, "done",
            [e[:120] for e in errors[:3]] + _tool_lines(result.meta.tool_calls) + [
                f"已写入 {len(result.files)} 个源文件 · {_files_kb(result.files)} KB，开始重新构建",
                f"模型 {result.meta.model} · {result.meta.elapsed_ms}ms · in {result.meta.input_tokens} / out {result.meta.output_tokens} tokens",
            ],
        )
        step_id = None

        build = await _run_build(run_id, project_id, result.files)
        files = build.get("files") or result.files
        artifacts = build.get("artifacts") or {}
        if await _is_cancelled(run_id):
            return

        version = await _create_version(
            project_id, run_id, files, result.summary, (prev_version or {}).get("id"), bundle=artifacts
        )
        if version is None:  # 写库瞬间已被取消：不产出版本
            return
        await emit_event(project_id, run_id, "card.version", {"version": version_payload(version)})

        if not await _transition_to_verifying(run_id, project_id, round=round_no + 1):
            return  # 已被取消
        report = await _run_verifier(
            run_id, project_id, files, "二次校验", round_no=round_no + 1, version_id=version["id"], build=build
        )
        if report["passed"]:
            await _mark_succeeded(run_id, project_id, version["id"])
        else:
            await _mark_failed(run_id, project_id, "自动修复后仍未通过校验：" + ("；".join(report["errors"]) or "Verifier 校验未通过"))
    except Exception as exc:  # noqa: BLE001
        await _abort_with_error(run_id, project_id, step_id, f"{type(exc).__name__}: {exc}")


# ---------------- 运行时错误上报 ----------------

# 浏览器扩展（MetaMask 等）注入脚本抛出的报错：来源 / 调用栈 / 消息指向 *-extension://，不属于页面自身缺陷
_EXT_ORIGIN_RE = re.compile(r"[a-z0-9-]+-extension://|Failed to connect to MetaMask", re.I)


async def submit_runtime_errors(run_id: uuid.UUID, report: RuntimeErrorReport) -> dict:
    """预览页捕获到运行时错误：仅对 succeeded 且未超修复上限的 run 受理，转 fixing 并返回待执行任务信息。"""
    max_rounds = get_settings().repair_max_rounds
    msg = report.message.strip()
    if _EXT_ORIGIN_RE.search("\n".join([msg, report.source or "", report.stack or ""])):
        # 扩展注入脚本的噪音：不占用修复轮次、不生成新版本，直接忽略
        return {"accepted": False, "ignored": "browser-extension"}
    lines = [msg if msg.lower().startswith(("uncaught", "error", "typeerror", "referenceerror", "syntaxerror")) else f"Uncaught {msg}"]
    lines.append(f"    at {report.source or 'index.html'}:{report.lineno or 0}:{report.colno or 0}")
    if report.stack:
        extra = [ln.strip() for ln in report.stack.splitlines()[:4] if ln.strip() and ln.strip() != msg]
        lines.extend("    " + ln for ln in extra)

    async with pool().acquire() as conn:
        run = await conn.fetchrow("SELECT * FROM runs WHERE id = $1", run_id)
        if run is None:
            raise NotFoundError("run 不存在")
        if run["status"] != "succeeded":
            raise ConflictError(f"当前状态为 {run['status']}，仅已完成的 run 接受运行时错误上报")
        if run["repair_rounds"] >= max_rounds:
            raise ConflictError(f"已达自动修复上限（{max_rounds} 轮），可继续发送消息让 Alex 修改")
        project_id = run["project_id"]
        # 只有「当前预览版本正是该 run 产出」时才受理：回滚到旧版本后旧预览页的报错不应触发对最新版本的修复
        active_vid = await conn.fetchval("SELECT active_version_id FROM projects WHERE id = $1", project_id)
        active_run = (
            await conn.fetchval("SELECT run_id FROM versions WHERE id = $1", active_vid) if active_vid else None
        )
        if str(active_run or "") != str(run_id):
            return {"accepted": False, "ignored": "stale-version"}

    if not await acquire_run_lock(str(project_id), str(run_id)):
        raise ConflictError("该项目已有正在进行的生成，请稍候")
    try:
        async with pool().acquire() as conn:
            row = await conn.fetchrow(
                "UPDATE runs SET status = 'fixing', repair_rounds = repair_rounds + 1, error = NULL "
                "WHERE id = $1 AND status = 'succeeded' AND repair_rounds < $2 RETURNING repair_rounds",
                run_id, max_rounds,
            )
    except Exception:
        await release_run_lock(str(project_id), str(run_id))
        raise
    if row is None:
        await release_run_lock(str(project_id), str(run_id))
        raise ConflictError("状态已变化，请稍后重试")

    round_no = row["repair_rounds"]
    try:
        await set_run_owner(str(run_id))  # 修复任务由当前实例执行
    except Exception as exc:  # noqa: BLE001
        log.warning("set run owner failed: %s", exc)
    await emit_event(project_id, run_id, "run.status", {"status": "fixing", "round": round_no})
    return {"accepted": True, "run_id": str(run_id), "repair_round": round_no, "errors": lines}


# ---------------- 版本：查询 / 回滚 ----------------

async def list_versions(project_id: uuid.UUID) -> list[dict]:
    async with pool().acquire() as conn:
        rows = await conn.fetch("SELECT * FROM versions WHERE project_id = $1 ORDER BY number DESC", project_id)
    return [version_payload(row_to_dict(r)) for r in rows]


async def get_version(version_id: uuid.UUID) -> dict:
    async with pool().acquire() as conn:
        row = await conn.fetchrow("SELECT * FROM versions WHERE id = $1", version_id)
    if row is None:
        raise NotFoundError("版本不存在")
    return version_payload(row_to_dict(row))


async def get_version_files(version_id: uuid.UUID) -> dict[str, str]:
    async with pool().acquire() as conn:
        row = await conn.fetchrow("SELECT files FROM versions WHERE id = $1", version_id)
    if row is None:
        raise NotFoundError("版本不存在")
    return row["files"] or {}


async def get_version_bundle(version_id: uuid.UUID) -> dict[str, str]:
    """版本的构建产物（Vite dist：index.html + assets/*.js|css）；旧版单文件版本为空 dict。"""
    async with pool().acquire() as conn:
        row = await conn.fetchrow("SELECT bundle FROM versions WHERE id = $1", version_id)
    if row is None:
        raise NotFoundError("版本不存在")
    bundle = row["bundle"] or {}
    if isinstance(bundle, str):
        try:
            bundle = json.loads(bundle)
        except ValueError:
            bundle = {}
    return bundle if isinstance(bundle, dict) else {}


async def rollback_version(project_id: uuid.UUID, version_id: uuid.UUID) -> dict:
    """回滚 = 把项目的 active_version_id 指回历史版本（版本本身不可变）。"""
    async with pool().acquire() as conn:
        proj = await conn.fetchrow("SELECT id FROM projects WHERE id = $1", project_id)
        if proj is None:
            raise NotFoundError("项目不存在")
        ver = await conn.fetchrow("SELECT id FROM versions WHERE id = $1 AND project_id = $2", version_id, project_id)
        if ver is None:
            raise NotFoundError("版本不存在或不属于该项目")
        await conn.execute("UPDATE projects SET active_version_id = $2 WHERE id = $1", project_id, version_id)
        row = await conn.fetchrow("SELECT * FROM versions WHERE id = $1", version_id)
    return {"project_id": str(project_id), "active_version_id": str(version_id), "version": version_payload(row_to_dict(row))}


async def list_events(project_id: uuid.UUID, after: int = 0, limit: int = 500) -> list[dict]:
    async with pool().acquire() as conn:
        rows = await conn.fetch(
            "SELECT * FROM events WHERE project_id = $1 AND id > $2 ORDER BY id ASC LIMIT $3",
            project_id, after, limit,
        )
    return [row_to_dict(r) for r in rows]
