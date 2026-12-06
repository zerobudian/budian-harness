"""启动恢复：进程被杀留下的 running run 不能把会话永久锁死。

用户环境会真实发生杀进程（引擎重启/设备重启），而 _start_run_locked 依据
active_run 拒绝新消息、停止按钮又没有 task 可取消——不回收就会永久锁死会话。
"""
from __future__ import annotations

import time

from fastapi.testclient import TestClient

from budian_harness.app import create_app
from budian_harness.config import Settings
from budian_harness.providers.base import Chunk
from budian_harness.store import EventStore


class OkProvider:
    name = "ok"

    async def stream(self, request):
        yield Chunk(type="text", text="ok")


def _settings(tmp_path):
    return Settings(data_dir=tmp_path / "data", provider="mock", serve_ui=False)


def test_orphan_running_run_is_reconciled_on_startup(tmp_path):
    settings = _settings(tmp_path)
    # 模拟“跑到一半进程被杀”：run 行停在 running，且没有任何 asyncio task。
    store = EventStore(settings.db_path)
    sid = store.create_session(title="crashed", workspace=str(tmp_path), mode="full")["id"]
    orphan = store.create_run(sid, model="m", effort="high")
    assert store.active_run(sid)["id"] == orphan["id"]

    with TestClient(create_app(settings, provider=OkProvider())) as client:
        run = client.app.state.store.get_run(orphan["id"])
        assert run["status"] == "interrupted", run
        events = client.get(f"/api/sessions/{sid}/events").json()["events"]
        interrupted = [e for e in events if e["type"] == "run.interrupted"]
        assert interrupted and interrupted[0]["data"]["run_id"] == orphan["id"]
        assert interrupted[0]["data"]["reason"] == "process_restart"
        # 关键：会话重新可用（不再被 ActiveRunError 永久拒绝）。
        response = client.post(f"/api/sessions/{sid}/messages", json={"text": "继续干活"})
        assert response.status_code == 200, response.text
        assert response.json()["run"]["id"] != orphan["id"]


def test_orphan_child_run_marks_agent_failed(tmp_path):
    settings = _settings(tmp_path)
    store = EventStore(settings.db_path)
    parent = store.create_session(title="parent", workspace=str(tmp_path), mode="full")["id"]
    child = store.create_session(
        title="worker", workspace=str(tmp_path), mode="full",
        parent_session_id=parent, agent_name="worker", agent_permission="full",
        agent_status="running",
    )["id"]
    store.create_run(child, model="m", effort="high")

    with TestClient(create_app(settings, provider=OkProvider())) as client:
        assert client.app.state.store.get_session(child)["agent_status"] == "failed"
        assert client.app.state.reconciled_runs == 1


def test_reconciliation_leaves_healthy_sessions_untouched(tmp_path):
    settings = _settings(tmp_path)
    with TestClient(create_app(settings, provider=OkProvider())) as client:
        sid = client.post("/api/sessions", json={"title": "healthy"}).json()["id"]
        assert client.post(f"/api/sessions/{sid}/messages", json={"text": "hi"}).status_code == 200
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            events = client.get(f"/api/sessions/{sid}/events").json()["events"]
            if any(e["type"] in {"run.completed", "run.failed"} for e in events):
                break
            time.sleep(0.02)
        assert not any(e["type"] == "run.interrupted" for e in events)
