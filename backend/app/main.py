"""Atoms-Demo FastAPI 入口：PostgreSQL 持久化 + Redis 事件总线 + 主 Agent Mike。"""
from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager, suppress

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from . import cache, db
from .api import preview_router, router
from .config import get_settings
from .services import runs as run_svc

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("atoms.api")
settings = get_settings()


@asynccontextmanager
async def lifespan(app: FastAPI):
    await db.init_db()
    await cache.init_redis()
    # 实例心跳：标记本进程存活（启动恢复 / 轮次锁清理据此判断哪些 run / 锁还归存活的实例负责）
    await cache.register_instance()
    heartbeat = asyncio.create_task(cache.heartbeat_forever())
    # 启动恢复：只收尾「负责实例已不在」的活跃 run 与孤锁，不会误伤同一部署里其它存活实例正在跑的任务
    recovered = await run_svc.recover_interrupted_runs()
    swept = await cache.sweep_run_locks(await run_svc.active_run_ids())
    turns = await cache.clear_turn_locks()
    if recovered or swept or turns:
        log.warning("startup recovery: %d interrupted run(s) -> failed, %d stale run lock(s), %d stale turn lock(s) removed", recovered, swept, turns)
    log.info(
        "atoms backend ready (instance=%s pg=%s:%s/%s redis=%s:%s)",
        cache.instance_id(), settings.pg_host, settings.pg_port, settings.pg_db, settings.redis_host, settings.redis_port,
    )
    try:
        yield
    finally:
        heartbeat.cancel()
        with suppress(asyncio.CancelledError):
            await heartbeat
        await cache.unregister_instance()
        await cache.close_redis()
        await db.close_db()


app = FastAPI(title="Atoms-Demo API", version="0.2.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=list(settings.allowed_origins),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(router)
app.include_router(preview_router)


@app.get("/health")
async def health() -> dict:
    pg_ok = redis_ok = False
    errs: list[str] = []
    try:
        pg_ok = await db.ping()
    except Exception as exc:  # noqa: BLE001
        errs.append(f"postgres: {type(exc).__name__}: {exc}")
    try:
        redis_ok = await cache.ping()
    except Exception as exc:  # noqa: BLE001
        errs.append(f"redis: {type(exc).__name__}: {exc}")
    return {
        "status": "ok" if pg_ok and redis_ok else "degraded",
        "db": {"postgres": pg_ok},
        "cache": {"redis": redis_ok},
        "agent": {"mike": {"model": settings.mike_model}, "alex": {"model": settings.alex_model}},
        "key_configured": bool(settings.deepseek_api_key),
        "errors": errs,
    }
