"""Redis：事件总线（Pub/Sub）与项目级运行锁。"""
from __future__ import annotations

import json
import logging
from typing import Any

from redis.asyncio import Redis

from .config import get_settings

log = logging.getLogger("atoms.cache")
_redis: Redis | None = None

# 只有持有者才能释放自己的锁
_UNLOCK_LUA = """
if redis.call('get', KEYS[1]) == ARGV[1] then
  return redis.call('del', KEYS[1])
else
  return 0
end
"""


async def init_redis() -> None:
    global _redis
    if _redis is not None:
        return
    s = get_settings()
    _redis = Redis(host=s.redis_host, port=s.redis_port, db=s.redis_db, decode_responses=True)
    await _redis.ping()
    log.info("redis connected: %s:%s db=%s", s.redis_host, s.redis_port, s.redis_db)


async def close_redis() -> None:
    global _redis
    if _redis is not None:
        await _redis.aclose()
        _redis = None


def client() -> Redis:
    if _redis is None:
        raise RuntimeError("Redis 未初始化（init_redis 尚未执行）")
    return _redis


def channel(project_id: str) -> str:
    return f"{get_settings().redis_prefix}events:{project_id}"


def lock_key(project_id: str) -> str:
    return f"{get_settings().redis_prefix}lock:project:{project_id}"


async def ping() -> bool:
    return bool(await client().ping())


async def publish_event(project_id: str, event: dict[str, Any]) -> None:
    await client().publish(channel(project_id), json.dumps(event, ensure_ascii=False))


def turn_key(project_id: str) -> str:
    """消息轮次锁（意图识别 + 对话回复阶段）：与生成 run 锁分开，避免聊天占用生成锁。"""
    return f"{get_settings().redis_prefix}turn:project:{project_id}"


async def acquire_run_lock(project_id: str, run_id: str, ttl_s: int = 600) -> bool:
    return bool(await client().set(lock_key(project_id), run_id, nx=True, ex=ttl_s))


async def release_run_lock(project_id: str, run_id: str) -> None:
    await client().eval(_UNLOCK_LUA, 1, lock_key(project_id), run_id)


async def acquire_turn_lock(project_id: str, holder: str, ttl_s: int = 180) -> bool:
    return bool(await client().set(turn_key(project_id), holder, nx=True, ex=ttl_s))


async def release_turn_lock(project_id: str, holder: str) -> None:
    await client().eval(_UNLOCK_LUA, 1, turn_key(project_id), holder)
