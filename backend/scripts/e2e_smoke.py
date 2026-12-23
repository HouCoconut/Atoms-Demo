"""端到端冒烟：项目 → 发消息 → SSE 事件流 → 审批/冲突/取消 → 事件回放。

用法（先启动后端 `python -m uvicorn app.main:app --port 8000`）：
    python scripts/e2e_smoke.py [base_url]
"""
from __future__ import annotations

import json
import sys
import threading
import time

import httpx

BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000").rstrip("/")
TERMINAL = {"waiting_approval", "failed", "cancelled", "succeeded"}


def read_sse(url: str, events: list[dict], stop: threading.Event) -> None:
    with httpx.Client(timeout=httpx.Timeout(90.0, read=90.0)) as c:
        with c.stream("GET", url) as r:
            etype = None
            for line in r.iter_lines():
                if stop.is_set():
                    break
                if line.startswith("data: "):
                    ev = json.loads(line[6:])
                    events.append(ev)
                elif line.startswith("event:"):
                    etype = line[6:].strip()
            _ = etype


def wait_status(run_id: str, want: set[str], timeout: float = 90.0) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        run = httpx.get(f"{BASE}/api/runs/{run_id}", timeout=10).json()
        if run.get("status") in want:
            return run
        time.sleep(0.4)
    raise TimeoutError(f"run {run_id} 未在 {timeout}s 内进入 {want}")


def main() -> None:
    h = httpx.get(f"{BASE}/health", timeout=10).json()
    assert h["status"] == "ok", h
    print("health ok:", h["db"], h["cache"])

    # 1) 建项目
    pid = httpx.post(f"{BASE}/api/projects", json={"name": "E2E 冒烟"}, timeout=10).json()["id"]
    print("project:", pid)

    # 2) 先开 SSE 再发消息
    events: list[dict] = []
    stop = threading.Event()
    t = threading.Thread(target=read_sse, args=(f"{BASE}/api/projects/{pid}/stream", events, stop), daemon=True)
    t.start()
    time.sleep(0.5)

    r = httpx.post(f"{BASE}/api/projects/{pid}/messages", json={"content": "做一个极简待办清单网页，可以添加和完成待办"}, timeout=15)
    assert r.status_code == 202, (r.status_code, r.text)
    run_id = r.json()["run_id"]
    print("run created:", run_id)

    # 3) 等 run 进入 waiting_approval
    run = wait_status(run_id, {"waiting_approval", "failed"})
    assert run["status"] == "waiting_approval", run
    print("run waiting_approval, plan:", run["plan"]["title"], "steps:", [s["title"] for s in run["steps"]])
    time.sleep(0.8)

    types = [e["type"] for e in events]
    print("SSE events:", types)
    for need in ("message.created", "run.created", "run.status", "step.started", "step.finished", "card.plan"):
        assert need in types, f"SSE 缺少 {need}: {types}"
    ids = [e["id"] for e in events]
    assert ids == sorted(ids) and len(ids) == len(set(ids)), ids

    # 4) 活跃 run 期间再发消息 → 409
    r2 = httpx.post(f"{BASE}/api/projects/{pid}/messages", json={"content": "再加个筛选"}, timeout=10)
    assert r2.status_code == 409, (r2.status_code, r2.text)
    print("conflict while waiting_approval -> 409 ok")

    # 5) 审批通过
    r3 = httpx.post(f"{BASE}/api/runs/{run_id}/approve", timeout=10)
    assert r3.status_code == 200 and r3.json()["status"] == "approved", r3.text
    time.sleep(0.6)
    assert any(e["type"] == "run.status" and e["payload"].get("status") == "approved" for e in events), types
    print("approve ok -> approved")

    # 6) 事件回放（after=0 与 Last-Event-ID 等价路径）
    replay = httpx.get(f"{BASE}/api/projects/{pid}/events", timeout=10).json()["items"]
    assert len(replay) >= len(events), (len(replay), len(events))
    last = replay[-2]["id"]
    tail = httpx.get(f"{BASE}/api/projects/{pid}/events", params={"after": last}, timeout=10).json()["items"]
    assert all(e["id"] > last for e in tail) and len(tail) == len(replay) - replay.index(replay[-2]) - 1
    print("events replay ok:", len(replay), "tail:", [e["type"] for e in tail])

    # 7) 项目详情
    detail = httpx.get(f"{BASE}/api/projects/{pid}", timeout=10).json()
    roles = [m["role"] for m in detail["messages"]]
    assert roles == ["user", "card"], roles
    assert detail["runs"][0]["status"] == "approved"
    print("project detail ok: messages", roles, "runs", len(detail["runs"]))

    # 8) 第二轮：发消息后立即取消
    r4 = httpx.post(f"{BASE}/api/projects/{pid}/messages", json={"content": "把主题色换成绿色"}, timeout=15)
    assert r4.status_code == 202, r4.text
    run2 = r4.json()["run_id"]
    r5 = httpx.post(f"{BASE}/api/runs/{run2}/cancel", timeout=10)
    assert r5.status_code == 200 and r5.json()["status"] == "cancelled", r5.text
    print("cancel ok -> cancelled")

    stop.set()
    t.join(timeout=3)
    print("\nALL PASSED")


if __name__ == "__main__":
    main()
