from __future__ import annotations

import asyncio
import threading
import time

import pytest
from fastapi.testclient import TestClient

from budian_harness.app import create_app
from budian_harness.config import Settings
from budian_harness.providers.base import Chunk
from budian_harness.settings_store import MemorySecretStore


class ScriptedProvider:
    """Hold the first model call so tests can inspect an in-flight run."""

    name = "scripted"

    def __init__(self):
        self.requests = []
        self.release = threading.Event()

    async def stream(self, request):
        self.requests.append(request)
        if len(self.requests) == 1:
            if not await asyncio.to_thread(self.release.wait, 5):
                raise RuntimeError("test did not release scripted provider")
        yield Chunk(type="text", text="Work performed.")
        yield Chunk(type="done")


def _events(client, session_id):
    response = client.get(f"/api/sessions/{session_id}/events")
    assert response.status_code == 200
    return response.json()["events"]


def _wait(client, session_id, predicate, timeout=2):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        events = _events(client, session_id)
        if predicate(events):
            return events
        time.sleep(0.01)
    raise AssertionError(f"timed out; events: {[e['type'] for e in _events(client, session_id)]}")


def _session(client, tmp_path):
    response = client.post("/api/sessions", json={
        "title": "idle goal wakeup", "workspace": str(tmp_path), "mode": "full",
    })
    assert response.status_code == 200
    return response.json()["id"]


def _prepare_paused_goal(client, session_id):
    # Seed a paused goal without issuing a start action that itself should wake work.
    client.app.state.store.append_event(session_id, "goal.updated", {
        "goal_id": "goal_paused", "text": "Deliver the goal", "status": "paused",
        "created_at": "2026-01-01T00:00:00Z", "updated_at": "2026-01-01T00:00:00Z",
        "started_at": "2026-01-01T00:00:00Z", "source": "user",
    })


def _action(client, session_id, action):
    body = {"action": action}
    if action == "start":
        body["text"] = "Deliver the goal"
    response = client.post(f"/api/sessions/{session_id}/goal", json=body)
    assert response.status_code == 200, response.text
    assert response.json()["goal"]["status"] == "active"
    return response.json()


@pytest.fixture
def scripted_client(tmp_path):
    provider = ScriptedProvider()
    settings = Settings(data_dir=tmp_path / "data", provider="mock", serve_ui=False,
                        goal_auto_continue=True, max_goal_continuations=1)
    app = create_app(settings, provider=provider, secrets=MemorySecretStore())
    with TestClient(app) as client:
        try:
            yield client, provider
        finally:
            provider.release.set()


@pytest.mark.parametrize("action", ["start", "resume"])
def test_idle_goal_action_starts_model_work(scripted_client, tmp_path, action):
    client, provider = scripted_client
    session_id = _session(client, tmp_path)
    if action == "resume":
        _prepare_paused_goal(client, session_id)

    result = _action(client, session_id, action)
    events = _wait(client, session_id, lambda es: bool(provider.requests) and any(
        e["type"] == "run.started" for e in es
    ))
    goal_event = next(e for e in events if e["seq"] == result["event_seq"])
    runs = [e for e in events if e["type"] == "run.started"]
    messages = [e for e in events if e["type"] == "user.message"]
    assert len(runs) == 1
    assert goal_event["seq"] < runs[0]["seq"]
    assert len(messages) == 1 and messages[0]["data"]["synthetic"] is True
    assert len(provider.requests) == 1


@pytest.mark.parametrize("action", ["start", "resume"])
def test_goal_action_during_run_does_not_start_a_parallel_run(scripted_client, tmp_path, action):
    client, provider = scripted_client
    session_id = _session(client, tmp_path)
    if action == "resume":
        _prepare_paused_goal(client, session_id)

    response = client.post(f"/api/sessions/{session_id}/messages", json={"text": "Existing work"})
    assert response.status_code == 200
    run_id = response.json()["run"]["id"]
    _wait(client, session_id, lambda es: bool(provider.requests))

    result = _action(client, session_id, action)
    assert result["active_run_id"] == run_id
    events = _events(client, session_id)
    assert [e["data"]["run_id"] for e in events if e["type"] == "run.started"] == [run_id]
    assert len(provider.requests) == 1

    provider.release.set()
    events = _wait(client, session_id, lambda es: any(
        e["type"] == "goal.continuation.stopped" for e in es
    ))
    runs = [e for e in events if e["type"] == "run.started"]
    assert len(runs) == 2
    completed = next(e for e in events if e["type"] == "run.completed" and e["data"]["run_id"] == run_id)
    assert completed["seq"] < runs[1]["seq"]
    assert len(provider.requests) == 2


@pytest.mark.parametrize("action", ["pause", "delete"])
def test_idle_wakeup_obeys_goal_stop_during_run(scripted_client, tmp_path, action):
    client, provider = scripted_client
    session_id = _session(client, tmp_path)
    _action(client, session_id, "start")
    _wait(client, session_id, lambda es: bool(provider.requests))
    response = client.post(f"/api/sessions/{session_id}/goal", json={"action": action})
    assert response.status_code == 200
    provider.release.set()
    events = _wait(client, session_id, lambda es: any(e["type"] == "run.completed" for e in es))
    assert len([e for e in events if e["type"] == "run.started"]) == 1
    assert len(provider.requests) == 1


def test_resume_resets_cap_after_prior_goal_stopped(scripted_client, tmp_path):
    client, provider = scripted_client
    session_id = _session(client, tmp_path)
    _action(client, session_id, "start")
    provider.release.set()
    events = _wait(client, session_id, lambda es: len([e for e in es if e["type"] == "goal.continuation.stopped"]) == 1)
    # 2026-12-05：达到续跑上限后目标自动转 paused（不能停在 active 假装还活着），
    # 所以这里不需要（也不允许）再手动 pause，直接检查状态并 resume。
    goal = [e for e in events if e["type"] == "goal.updated"][-1]["data"]
    assert goal["status"] == "paused"
    assert goal.get("reason") == "max_continuations"
    assert client.post(f"/api/sessions/{session_id}/goal", json={"action": "pause"}).status_code == 409
    _action(client, session_id, "resume")
    events = _wait(client, session_id, lambda es: len([e for e in es if e["type"] == "goal.continuation.stopped"]) == 2)
    assert len([e for e in events if e["type"] == "run.started"]) == 4
    assert len(provider.requests) == 4


def test_waiting_continuation_rechecks_goal_state_under_lock(scripted_client, tmp_path):
    client, provider = scripted_client
    session_id = _session(client, tmp_path)
    _prepare_paused_goal(client, session_id)
    runtime = client.app.state.runtime

    async def race():
        lock = runtime._lock_for(session_id)
        async with lock:
            task = asyncio.create_task(runtime._maybe_continue_goal(
                session_id=session_id, model="mock", effort=None, mode="full",
            ))
            await asyncio.sleep(0)  # Let continuation wait on the held session lock.
            assert not task.done()
        await task

    client.portal.call(race)
    events = _events(client, session_id)
    assert not any(e["type"] in {"run.started", "goal.continued"} for e in events)
    assert not provider.requests
