"""PostgreSQL 连接池与 schema 初始化。"""
from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

import asyncpg

from .config import get_settings

log = logging.getLogger("atoms.db")
_pool: asyncpg.Pool | None = None
SCHEMA_PATH = Path(__file__).resolve().parent / "sql" / "schema.sql"


async def _init_connection(conn: asyncpg.Connection) -> None:
    await conn.set_type_codec(
        "jsonb", encoder=lambda v: json.dumps(v, ensure_ascii=False), decoder=json.loads, schema="pg_catalog"
    )


async def init_db() -> None:
    global _pool
    if _pool is not None:
        return
    s = get_settings()
    _pool = await asyncpg.create_pool(
        host=s.pg_host,
        port=s.pg_port,
        user=s.pg_user,
        password=s.pg_password,
        database=s.pg_db,
        min_size=1,
        max_size=10,
        init=_init_connection,
        command_timeout=30,
    )
    async with _pool.acquire() as conn:
        await conn.execute(SCHEMA_PATH.read_text(encoding="utf-8"))
    log.info("postgres connected: %s:%s/%s", s.pg_host, s.pg_port, s.pg_db)


async def close_db() -> None:
    global _pool
    if _pool is not None:
        await _pool.close()
        _pool = None


def pool() -> asyncpg.Pool:
    if _pool is None:
        raise RuntimeError("数据库未初始化（init_db 尚未执行）")
    return _pool


async def ping() -> bool:
    async with pool().acquire() as conn:
        return (await conn.fetchval("SELECT 1")) == 1


def row_to_dict(row: asyncpg.Record | None) -> dict[str, Any] | None:
    if row is None:
        return None
    out: dict[str, Any] = {}
    for k, v in dict(row).items():
        if hasattr(v, "isoformat"):
            out[k] = v.isoformat()
        elif str(type(v)).endswith("UUID'>"):
            out[k] = str(v)
        else:
            out[k] = v
    return out
