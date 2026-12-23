"""Redis：事件总线（Pub/Sub）与项目级运行锁。"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import socket
import uuid
from typing import Any

from redis.asyncio import Redis

from .config import get_settings

log = logging.getLogger("atoms.cache")
_redis: Redis | None = None

# 进程实例标识：用于多实例 / 多 Worker 场景下区分「谁还活着」「锁是谁持有的」。
# 每次进程启动都会生成新的实例 id；心跳 key 有 TTL，进程挂掉后自动过期。
_INSTANCE_PREFIX = "inst_"
_instance_id = f"{_INSTANCE_PREFIX}{uuid.uuid4().hex[:12]}"
_HEARTBEAT_INTERVAL_S = 5.0
_HEARTBEAT_TTL_S = 20
_HOSTNAME = socket.gethostname()
_PID = os.getpid()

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


def instance_id() -> str:
    return _instance_id


def _instance_key(iid: str) -> str:
    return f"{get_settings().redis_prefix}instance:{iid}"


async def register_instance() -> None:
    """写入 / 刷新当前进程的心跳（TTL 20s，每 5s 刷新一次）。

    值里带上 host + pid：SIGTERM 超时被 SIGKILL 时 lifespan finally 不会执行，心跳 key 在 TTL 内残留，
    启动恢复会误判「归属实例仍存活」而跳过孤儿 run。本机实例可用 pid 校验出进程已死；
    跨机器实例无法校验 pid，仍退回信任 Redis 心跳，不破坏多实例语义。
    """
    await client().set(
        _instance_key(_instance_id),
        json.dumps({"host": _HOSTNAME, "pid": _PID}),
        ex=_HEARTBEAT_TTL_S,
    )


async def unregister_instance() -> None:
    try:
        await client().delete(_instance_key(_instance_id))
    except Exception:  # noqa: BLE001 —— 关闭阶段容忍 Redis 不可用
        pass


def _pid_alive(pid: int) -> bool:
    """本机 pid 是否仍是活着的 uvicorn 进程（避免 SIGKILL 后 TTL 内残留心跳 / pid 复用误判）。"""
    if pid == _PID:
        return True
    if os.name == "nt":  # Windows 无 /proc，保守信任心跳
        return True
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    try:
        with open(f"/proc/{pid}/cmdline", "rb") as f:
            cmd = f.read().replace(b"\x00", b" ").decode("utf-8", "replace")
        return "uvicorn" in cmd or "app.main:app" in cmd
    except OSError:
        return True  # 读不到就保守信任


async def instance_alive(iid: str) -> bool:
    raw = await client().get(_instance_key(iid))
    if raw is None:
        return False
    try:
        info = json.loads(raw)
    except (TypeError, ValueError):
        return True  # 兼容滚动升级期间旧值 "1"
    if not isinstance(info, dict):
        return True
    host, pid = info.get("host"), info.get("pid")
    if host != _HOSTNAME or not isinstance(pid, int):
        return True  # 非本机实例：无法用 pid 校验，保留多机多实例语义
    return _pid_alive(pid)


async def heartbeat_forever() -> None:
    """后台心跳任务：进程存活期间持续续期自己的实例 key。"""
    while True:
        try:
            await register_instance()
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            log.warning("instance heartbeat failed: %s", exc)
        await asyncio.sleep(_HEARTBEAT_INTERVAL_S)


def _run_owner_key(run_id: str) -> str:
    return f"{get_settings().redis_prefix}runowner:{run_id}"


async def set_run_owner(run_id: str) -> None:
    """记录该 run 由哪个进程实例负责执行（启动恢复只收尾「负责实例已不在」的 run）。"""
    await client().set(_run_owner_key(run_id), _instance_id, ex=24 * 3600)


async def get_run_owner(run_id: str) -> str | None:
    return await client().get(_run_owner_key(run_id))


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


async def acquire_run_lock(project_id: str, run_id: str, ttl_s: int = 1800) -> bool:
    return bool(await client().set(lock_key(project_id), run_id, nx=True, ex=ttl_s))


async def release_run_lock(project_id: str, run_id: str) -> None:
    await client().eval(_UNLOCK_LUA, 1, lock_key(project_id), run_id)


def _turn_value(holder: str) -> str:
    """轮次锁的值 = 「实例 id:持有者」，释放时校验整串，清理时按实例 id 判断是否还活着。"""
    return f"{_instance_id}:{holder}"


async def acquire_turn_lock(project_id: str, holder: str, ttl_s: int = 600) -> bool:
    return bool(await client().set(turn_key(project_id), _turn_value(holder), nx=True, ex=ttl_s))


async def release_turn_lock(project_id: str, holder: str) -> None:
    await client().eval(_UNLOCK_LUA, 1, turn_key(project_id), _turn_value(holder))


async def clear_turn_locks() -> int:
    """启动时清理「持有实例已不在」的轮次锁。

    带实例心跳以后，多实例 / 多 Worker 部署下不会误删其它存活实例正在持有的轮次锁；
    没有实例前缀的旧值视为遗留孤锁直接清理。不清理会让对应会话在 TTL 内一直 409「上一条消息还在处理中」。
    """
    pattern = f"{get_settings().redis_prefix}turn:project:*"
    removed = 0
    async for key in client().scan_iter(match=pattern, count=200):
        val = await client().get(key)
        owner = val.split(":", 1)[0] if isinstance(val, str) and val.startswith(_INSTANCE_PREFIX) else None
        if owner is not None and owner != _instance_id and await instance_alive(owner):
            continue  # 其它存活实例正在持有
        removed += int(await client().delete(key))
    return removed


async def sweep_run_locks(valid_holders: set[str]) -> int:
    """清理值不在 valid_holders 中的项目运行锁（启动恢复后调用：已中断 run 的孤锁会在 TTL 内挡住该项目）。

    valid_holders 是库里所有仍活跃的 run id（含其它实例拥有的），所以多实例下不会误删其它实例的运行锁。
    """
    pattern = f"{get_settings().redis_prefix}lock:project:*"
    removed = 0
    async for key in client().scan_iter(match=pattern, count=200):
        holder = await client().get(key)
        if holder is not None and holder not in valid_holders:
            removed += int(await client().delete(key))
    return removed
