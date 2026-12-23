"""端到端冒烟：意图路由（chat / search / clarify / build）→ 审批 → Alex 生成 → Verifier → 预览/下载 → 运行时错误自修复 → 多轮修改 → 取消。

用法（先启动后端 `python -m uvicorn app.main:app --port 8000`）：
    python scripts/e2e_smoke.py [base_url]
"""
from __future__ import annotations

import io
import json
import sys
import threading
import time
import zipfile

import httpx

BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000").rstrip("/")
ACTIVE = {"queued", "planning", "waiting_approval", "approved", "running", "verifying", "fixing"}


def read_sse(url: str, events: list[dict], stop: threading.Event) -> None:
    with httpx.Client(timeout=httpx.Timeout(120.0, read=120.0)) as c:
        with c.stream("GET", url) as r:
            for line in r.iter_lines():
                if stop.is_set():
                    break
                if line.startswith("data: "):
                    events.append(json.loads(line[6:]))


def wait_status(run_id: str, want: set[str], timeout: float = 150.0) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        run = httpx.get(f"{BASE}/api/runs/{run_id}", timeout=10).json()
        if run.get("status") in want:
            return run
        time.sleep(0.5)
    raise TimeoutError(f"run {run_id} 未在 {timeout}s 内进入 {want}")


def wait_version(project_id: str, count: int, timeout: float = 150.0) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        vs = httpx.get(f"{BASE}/api/projects/{project_id}", timeout=10).json()["versions"]
        if len(vs) >= count:
            return
        time.sleep(0.5)
    raise TimeoutError(f"项目 {project_id} 未在 {timeout}s 内产出第 {count} 个版本")


def wait_run_for_message(project_id: str, message_id: str, timeout: float = 90.0) -> str:
    """消息先经 Router 识别意图；build 意图才会创建 run（trigger_message_id = 该消息）。"""
    deadline = time.time() + timeout
    while time.time() < deadline:
        detail = httpx.get(f"{BASE}/api/projects/{project_id}", timeout=10).json()
        for r in detail["runs"]:
            if r.get("trigger_message_id") == message_id:
                return r["id"]
        time.sleep(0.3)
    raise TimeoutError(f"消息 {message_id} 未在 {timeout}s 内路由到 build run")


def post_message(project_id: str, content: str, timeout: float = 10.0) -> dict:
    """发消息；上一条轮次的锁刚释放时可能 409，短暂重试。"""
    deadline = time.time() + timeout
    while True:
        r = httpx.post(f"{BASE}/api/projects/{project_id}/messages", json={"content": content}, timeout=15)
        if r.status_code == 202:
            return r.json()
        if r.status_code == 409 and time.time() < deadline:
            time.sleep(0.3)
            continue
        raise AssertionError((r.status_code, r.text))


def wait_location_card(
    project_id: str, message_id: str | None = None, status: str = "pending", timeout: float = 45.0
) -> dict:
    """等待对话流中的位置确认卡片（role='card' & meta.type=='location'）进入指定状态。"""
    deadline = time.time() + timeout
    while time.time() < deadline:
        detail = httpx.get(f"{BASE}/api/projects/{project_id}", timeout=10).json()
        for m in detail["messages"]:
            meta = m.get("meta") or {}
            if m["role"] != "card" or meta.get("type") != "location":
                continue
            if meta.get("status") != status:
                continue
            if message_id and meta.get("message_id") != message_id:
                continue
            return {"message": m, "detail": detail}
        time.sleep(0.4)
    raise TimeoutError(f"项目 {project_id} 未在 {timeout}s 内出现 {status} 的位置确认卡片")


def wait_assistant(project_id: str, after_count: int, timeout: float = 70.0) -> tuple[dict, dict]:
    """等待 assistant 消息数量超过 after_count，返回 (该条 assistant 消息, 项目详情)。"""
    deadline = time.time() + timeout
    while time.time() < deadline:
        detail = httpx.get(f"{BASE}/api/projects/{project_id}", timeout=10).json()
        outs = [m for m in detail["messages"] if m["role"] == "assistant"]
        if len(outs) > after_count:
            return outs[after_count], detail
        time.sleep(0.4)
    raise TimeoutError(f"项目 {project_id} 未在 {timeout}s 内收到第 {after_count + 1} 条 assistant 回复")


def main() -> None:
    h = httpx.get(f"{BASE}/health", timeout=10).json()
    assert h["status"] == "ok", h
    print("health ok:", h["db"], h["cache"])

    # 1) 建项目 + 开 SSE
    pid = httpx.post(f"{BASE}/api/projects", json={"name": "E2E 冒烟"}, timeout=10).json()["id"]
    events: list[dict] = []
    stop = threading.Event()
    threading.Thread(target=read_sse, args=(f"{BASE}/api/projects/{pid}/stream", events, stop), daemon=True).start()
    time.sleep(0.5)

    # 2) 发消息 → Router 识别 build → Mike 规划 → waiting_approval
    r = httpx.post(f"{BASE}/api/projects/{pid}/messages", json={"content": "做一个极简待办清单网页，可以添加和完成待办"}, timeout=15)
    assert r.status_code == 202 and r.json()["status"] == "routing", (r.status_code, r.text)
    run_id = wait_run_for_message(pid, r.json()["message_id"])
    run = wait_status(run_id, {"waiting_approval", "failed"})
    assert run["status"] == "waiting_approval", run
    print("[1] route=build → mike ok:", run["plan"]["title"], "| tokens:", run["tokens_in"] + run["tokens_out"])
    assert httpx.post(f"{BASE}/api/projects/{pid}/messages", json={"content": "再来"}, timeout=10).status_code == 409

    # 3) 批准 → Alex 生成 → Verifier → succeeded
    r = httpx.post(f"{BASE}/api/runs/{run_id}/approve", timeout=10)
    assert r.status_code == 200 and r.json()["status"] == "approved", r.text
    run = wait_status(run_id, {"succeeded", "failed"})
    assert run["status"] == "succeeded", (run["status"], run.get("error"))
    detail = httpx.get(f"{BASE}/api/projects/{pid}", timeout=10).json()
    assert len(detail["versions"]) == 1, detail["versions"]
    v1 = detail["versions"][0]
    assert v1["label"] == "v1" and len(v1["html"]) > 500 and detail["active_version_id"] == v1["id"]
    print("[2] generate ok:", v1["label"], v1["summary"], "|", v1["size"], "bytes | steps:", [s["title"] for s in run["steps"]])

    time.sleep(0.6)
    types = [e["type"] for e in events]
    for need in ("message.created", "run.status", "step.started", "step.finished", "card.plan", "card.version", "verify.result"):
        assert need in types, f"SSE 缺少 {need}: {types}"
    statuses = [e["payload"].get("status") for e in events if e["type"] == "run.status"]
    print("[3] SSE statuses:", statuses)
    assert statuses[:5] == ["planning", "waiting_approval", "approved", "running", "verifying"], statuses
    assert "succeeded" in statuses
    ids = [e["id"] for e in events]
    assert ids == sorted(ids), "SSE 事件乱序"

    # 4) 预览（注入错误上报脚本）& 下载（干净源码）
    prev = httpx.get(f"{BASE}/preview/{pid}/{v1['id']}/index.html", timeout=10)
    assert prev.status_code == 200 and "atoms-preview" in prev.text and "text/html" in prev.headers["content-type"]
    assert prev.text.count("atoms-preview") == 1
    dl = httpx.get(f"{BASE}/api/versions/{v1['id']}/download", timeout=15)
    assert dl.status_code == 200 and dl.headers["content-type"].startswith("application/zip"), dl.headers
    with zipfile.ZipFile(io.BytesIO(dl.content)) as zf:
        names = zf.namelist()
        assert "index.html" in names and "atoms-preview" not in zf.read("index.html").decode("utf-8")
    print("[4] preview + download ok:", names, "| zip bytes:", len(dl.content))

    # 5) 运行时错误上报 → Verifier 失败 → Alex 修复 → 二次校验 → v2
    bad = {"message": "TypeError: Cannot read properties of null (reading 'addEventListener')", "source": "index.html", "lineno": 214, "colno": 18}
    r = httpx.post(f"{BASE}/api/runs/{run_id}/runtime-errors", json=bad, timeout=10)
    assert r.status_code == 202 and r.json()["repair_round"] == 1, (r.status_code, r.text)
    deadline = time.time() + 150
    while time.time() < deadline:
        run = httpx.get(f"{BASE}/api/runs/{run_id}", timeout=10).json()
        vs = httpx.get(f"{BASE}/api/projects/{pid}", timeout=10).json()["versions"]
        if run["status"] in ("succeeded", "failed") and len(vs) >= 2:
            break
        time.sleep(0.5)
    assert run["status"] == "succeeded", (run["status"], run.get("error"))
    assert len(vs) == 2 and vs[0]["label"] == "v2" and vs[0]["parent_version_id"] == v1["id"], [v["label"] for v in vs]
    print("[5] runtime repair ok:", vs[0]["label"], vs[0]["summary"], "| steps:", [f"{s['agent']}:{s['title']}:{s['status']}" for s in run["steps"]])

    # 6) 第二次运行时错误 → 409（已达修复上限）
    r = httpx.post(f"{BASE}/api/runs/{run_id}/runtime-errors", json=bad, timeout=10)
    assert r.status_code == 409, (r.status_code, r.text)
    print("[6] repair cap ok -> 409:", r.json()["detail"])

    # 7) 多轮修改（modify）：发新消息 → 审批 → v3
    r = httpx.post(f"{BASE}/api/projects/{pid}/messages", json={"content": "把主题改成深色，并把输入框固定在底部"}, timeout=15)
    assert r.status_code == 202, r.text
    run2 = wait_run_for_message(pid, r.json()["message_id"])
    run = wait_status(run2, {"waiting_approval", "failed"})
    assert run["status"] == "waiting_approval" and run["intent"] == "modify", run
    assert httpx.post(f"{BASE}/api/runs/{run2}/approve", timeout=10).status_code == 200
    run = wait_status(run2, {"succeeded", "failed"})
    assert run["status"] == "succeeded", (run["status"], run.get("error"))
    detail = httpx.get(f"{BASE}/api/projects/{pid}", timeout=10).json()
    assert len(detail["versions"]) == 3 and detail["versions"][0]["label"] == "v3"
    print("[7] modify ok:", detail["versions"][0]["label"], detail["versions"][0]["summary"], "|", detail["versions"][0]["size"], "bytes")

    # 8) 回滚到 v1
    r = httpx.post(f"{BASE}/api/projects/{pid}/rollback", json={"version_id": v1["id"]}, timeout=10)
    assert r.status_code == 200 and r.json()["active_version_id"] == v1["id"], r.text
    assert httpx.get(f"{BASE}/api/projects/{pid}", timeout=10).json()["active_version_id"] == v1["id"]
    print("[8] rollback ok ->", r.json()["version"]["label"])

    # 9) decline 与 cancel 旁路
    pid2 = httpx.post(f"{BASE}/api/projects", json={"name": "E2E 旁路"}, timeout=10).json()["id"]
    r = httpx.post(f"{BASE}/api/projects/{pid2}/messages", json={"content": "做一个个人作品集页面"}, timeout=15)
    run3 = wait_run_for_message(pid2, r.json()["message_id"])
    wait_status(run3, {"waiting_approval", "failed"})
    assert httpx.post(f"{BASE}/api/runs/{run3}/decline", timeout=10).json()["status"] == "declined"
    r = httpx.post(f"{BASE}/api/projects/{pid2}/messages", json={"content": "做一个产品落地页"}, timeout=15)
    assert r.status_code == 202, r.text
    run4 = wait_run_for_message(pid2, r.json()["message_id"])
    wait_status(run4, {"waiting_approval", "failed"})
    assert httpx.post(f"{BASE}/api/runs/{run4}/cancel", timeout=10).json()["status"] == "cancelled"
    print("[9] decline & cancel ok")

    # 10) 意图路由：chat / search / clarify 直接回复（不产生 run），build 仍走规划与审批
    pid3 = httpx.post(f"{BASE}/api/projects", json={"name": "E2E 意图路由"}, timeout=10).json()["id"]

    turn = post_message(pid3, "做一个响应式布局要注意哪些问题？")
    msg, detail = wait_assistant(pid3, 0)
    meta = msg["meta"] or {}
    assert meta.get("intent") == "chat", meta
    assert len(msg["content"]) >= 20 and not detail["runs"], (msg["content"], [r["status"] for r in detail["runs"]])
    print("[10a] route=chat ok:", msg["content"][:46].replace("\n", " "), "…")

    turn = post_message(pid3, "最近一周 AI 领域有什么重要新闻？")
    msg, detail = wait_assistant(pid3, 1)
    meta = msg["meta"] or {}
    assert meta.get("intent") == "search", meta
    assert len(msg["content"]) >= 20 and meta.get("queries"), meta
    srcs = meta.get("sources") or []
    print("[10b] route=search ok:", f"queries={meta['queries']}", f"| sources={len(srcs)}", "|", msg["content"][:40].replace("\n", " "), "…")

    turn = post_message(pid3, "帮我弄一下")
    msg, detail = wait_assistant(pid3, 2)
    meta = msg["meta"] or {}
    assert meta.get("intent") == "clarify", meta
    assert ("？" in msg["content"] or "?" in msg["content"]) and not detail["runs"], msg["content"]
    print("[10c] route=clarify ok:", msg["content"])

    ev_types = [e["type"] for e in httpx.get(f"{BASE}/api/projects/{pid3}/events", timeout=10).json()["items"]]
    for need in ("message.created", "turn.started", "route.decided", "turn.stage"):
        assert need in ev_types, f"意图路由事件缺少 {need}: {ev_types}"
    assert not detail["runs"], "chat/search/clarify 不应创建 run"

    turn = post_message(pid3, "做一个极简待办应用")
    run5 = wait_run_for_message(pid3, turn["message_id"])
    run = wait_status(run5, {"waiting_approval", "failed"})
    assert run["status"] == "waiting_approval" and run["intent"] == "create", (run["status"], run.get("error"))
    assert httpx.post(f"{BASE}/api/runs/{run5}/cancel", timeout=10).json()["status"] == "cancelled"
    print("[10d] route=build ok: 同一会话先聊天后建站，仍正常进入规划与审批")

    # 11) 地理位置：经纬度 → 城市；带位置的消息让「我这里」类查询直接落到城市；消息 meta 只存城市级信息
    g = httpx.get(f"{BASE}/api/geo/reverse", params={"lat": 30.2741, "lon": 120.1551}, timeout=20).json()
    assert "杭州" in g.get("label", "") and "杭州" in g.get("city", ""), g
    ipg = httpx.get(f"{BASE}/api/geo/ip", timeout=20)
    assert ipg.status_code in (200, 503), ipg.text
    pid4 = httpx.post(f"{BASE}/api/projects", json={"name": "E2E 定位"}, timeout=10).json()["id"]
    r = httpx.post(
        f"{BASE}/api/projects/{pid4}/messages",
        json={"content": "今天我这里天气怎么样？", "location": {"lat": 30.2741, "lon": 120.1551, "source": "gps"}},
        timeout=15,
    )
    assert r.status_code == 202, r.text
    msg, detail = wait_assistant(pid4, 0)
    assert (msg["meta"] or {}).get("intent") == "search", msg["meta"]
    assert "杭州" in msg["content"], msg["content"]
    user_msg = [m for m in detail["messages"] if m["role"] == "user"][0]
    assert (user_msg["meta"] or {}).get("location", {}).get("label") == "浙江省杭州市", user_msg["meta"]
    assert '"lat"' not in json.dumps(user_msg["meta"], ensure_ascii=False), "消息 meta 不应保存原始坐标"
    print("[11] geolocation ok:", g["label"], "| ip:", ipg.status_code, "| 回复:", msg["content"][:36].replace("\n", " "), "…")

    # 12) 位置确认卡片：位置类提问先出卡片 → 确认/跳过后重放原消息；新消息使旧卡片过期；面板主动设置位置
    pid5 = httpx.post(f"{BASE}/api/projects", json={"name": "E2E 位置确认卡片"}, timeout=10).json()["id"]
    turn = post_message(pid5, "今天我这里天气怎么样？")
    card = wait_location_card(pid5, turn["message_id"], "pending")
    card_id = card["message"]["id"]
    meta = card["message"]["meta"]
    assert meta.get("text") == "今天我这里天气怎么样？" and meta.get("status") == "pending", meta
    assert not [m for m in card["detail"]["messages"] if m["role"] == "assistant"], "出卡片时不应已有助手回复"
    assert not card["detail"]["runs"], "位置确认卡片不应创建 run"
    r = httpx.post(f"{BASE}/api/location-cards/{card_id}/confirm", json={"action": "manual", "label": "北京"}, timeout=15)
    assert r.status_code == 200, r.text
    res = r.json()
    assert res["status"] == "resolved" and (res["location"] or {}).get("label") == "北京", res
    assert res["replaying"] is True, res
    msg, detail = wait_assistant(pid5, 0)
    assert (msg["meta"] or {}).get("intent") == "search" and "北京" in msg["content"], msg
    u = [m for m in detail["messages"] if m["role"] == "user" and m["id"] == turn["message_id"]][0]
    assert (u["meta"] or {}).get("location", {}).get("label") == "北京", u["meta"]
    print("[12a] location card → manual ok:", msg["content"][:36].replace("\n", " "), "…")

    turn = post_message(pid5, "后天我这里会降温吗？")
    card = wait_location_card(pid5, turn["message_id"], "pending")
    r = httpx.post(f"{BASE}/api/location-cards/{card['message']['id']}/confirm", json={"action": "skip"}, timeout=15)
    assert r.status_code == 200 and r.json()["status"] == "skipped" and r.json()["replaying"], r.text
    msg, detail = wait_assistant(pid5, 1)
    assert (msg["meta"] or {}).get("intent") in ("search", "chat", "clarify"), msg["meta"]
    assert any(k in msg["content"] for k in ("城市", "？", "?")), msg["content"]
    u = [m for m in detail["messages"] if m["role"] == "user" and m["id"] == turn["message_id"]][0]
    assert not (u["meta"] or {}).get("location"), "跳过时不应写入位置"
    assert httpx.post(f"{BASE}/api/location-cards/{card['message']['id']}/confirm", json={"action": "skip"}, timeout=10).status_code == 409
    print("[12b] location card → skip ok:", msg["content"][:36].replace("\n", " "), "…")

    # 面板「设置位置」：无绑定消息的卡片，确认后只更新位置，不重放任何消息
    r = httpx.post(f"{BASE}/api/projects/{pid5}/location/request", timeout=10)
    assert r.status_code == 200, r.text
    free_card = r.json()
    assert not (free_card.get("meta") or {}).get("message_id"), free_card
    r = httpx.post(
        f"{BASE}/api/location-cards/{free_card['id']}/confirm", json={"action": "manual", "label": "上海市"}, timeout=15
    )
    assert r.status_code == 200 and r.json()["status"] == "resolved" and not r.json()["replaying"], r.text
    assert r.json()["location"]["label"] == "上海市", r.json()
    assert len([m for m in httpx.get(f"{BASE}/api/projects/{pid5}", timeout=10).json()["messages"] if m["role"] == "assistant"]) == 2
    print("[12c] location panel ok →", r.json()["location"]["label"])

    # 待确认卡片遇到新消息 → 过期，不能再确认
    turn = post_message(pid5, "我这里明天下不下雨？")
    old = wait_location_card(pid5, turn["message_id"], "pending")
    post_message(pid5, "推荐一部好看的科幻电影")
    wait_assistant(pid5, 2)
    wait_location_card(pid5, turn["message_id"], "expired")
    r = httpx.post(f"{BASE}/api/location-cards/{old['message']['id']}/confirm", json={"action": "ip"}, timeout=10)
    assert r.status_code == 409, (r.status_code, r.text)
    ev_types = [e["type"] for e in httpx.get(f"{BASE}/api/projects/{pid5}/events", timeout=10).json()["items"]]
    assert "card.location" in ev_types, f"缺少 card.location 事件: {ev_types}"
    print("[12d] location card expire ok")

    # 13) 历史会话：列表（按最近活跃排序 + 版本数/首条消息）→ 删除级联
    lst = httpx.get(f"{BASE}/api/projects", timeout=10).json()["items"]
    mine = [p for p in lst if p["id"] == pid3]
    assert mine and mine[0]["version_count"] >= 0 and mine[0].get("first_message"), mine
    assert "updated_at" in mine[0] and "message_count" in mine[0], mine[0]
    tmp = httpx.post(f"{BASE}/api/projects", json={"name": "E2E 待删除会话"}, timeout=10).json()["id"]
    post_message(tmp, "做一个极简待办应用")
    assert any(p["id"] == tmp for p in httpx.get(f"{BASE}/api/projects", timeout=10).json()["items"])
    # 规划进行中（活跃 run / 轮次锁）删除应被拒绝
    r = httpx.delete(f"{BASE}/api/projects/{tmp}", timeout=10)
    if r.status_code == 200:
        raise AssertionError("进行中的会话不应允许删除")
    assert r.status_code == 409, (r.status_code, r.text)
    # 规划完成后（waiting_approval）可删除，且级联（GET 404）
    deadline = time.time() + 60
    while time.time() < deadline:
        det = httpx.get(f"{BASE}/api/projects/{tmp}", timeout=10).json()
        if any(x["status"] == "waiting_approval" for x in det["runs"]):
            break
        time.sleep(0.5)
    r = httpx.delete(f"{BASE}/api/projects/{tmp}", timeout=10)
    assert r.status_code == 200 and r.json()["ok"], r.text
    assert httpx.get(f"{BASE}/api/projects/{tmp}", timeout=10).status_code == 404
    assert not any(p["id"] == tmp for p in httpx.get(f"{BASE}/api/projects", timeout=10).json()["items"])
    print("[13] history list & delete ok:", "projects =", len(lst))

    stop.set()
    print("\nALL PASSED")


if __name__ == "__main__":
    main()
