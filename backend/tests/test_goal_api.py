from __future__ import annotations

import time

from fastapi.testclient import TestClient

from budian_harness.app import create_app
from budian_harness.config import Settings
from budian_harness.providers import MockProvider


def _session(client: TestClient) -> str:
    response = client.post("/api/sessions", json={"title": "goal api"})
    assert response.status_code == 200
    return response.json()["id"]


def _goal_events(client: TestClient, session_id: str) -> list[dict]:
    response = client.get(f"/api/sessions/{session_id}/events")
    assert response.status_code == 200
    return [event for event in response.json()["events"] if event["type"] == "goal.updated"]


def _inject_goal(client: TestClient, session_id: str, **goal) -> None:
    store = client.app.state.store
    payload = {
        "goal_id": "goal_injected",
        "text": "注入目标",
        "status": "draft",
        "created_at": "2026-01-01T00:00:00Z",
        "updated_at": "2026-01-01T00:00:00Z",
    }
    payload.update(goal)
    store.append_event(session_id, "goal.updated", payload)


def _wait_for_event(client: TestClient, session_id: str, event_type: str, timeout: float = 5.0) -> dict:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        response = client.get(f"/api/sessions/{session_id}/events")
        for event in response.json()["events"]:
            if event["type"] == event_type:
                return event
        time.sleep(0.02)
    raise AssertionError(f"timed out waiting for {event_type}")


def test_goal_start_creates_active_goal(client):
    session_id = _session(client)

    response = client.post(
        f"/api/sessions/{session_id}/goal",
        json={"action": "start", "text": "交付 REST 契约"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is True
    assert body["action"] == "start"
    assert body["active_run_id"] is None
    goal = body["goal"]
    assert goal["goal_id"].startswith("goal_")
    assert goal["text"] == "交付 REST 契约"
    assert goal["status"] == "active"
    assert goal["started_at"]
    assert goal["source"] == "user"

    events = _goal_events(client, session_id)
    assert len(events) == 1
    assert events[0]["seq"] == body["event_seq"]
    assert events[0]["data"]["status"] == "active"


def test_goal_start_and_edit_require_text(client):
    session_id = _session(client)

    missing = client.post(f"/api/sessions/{session_id}/goal", json={"action": "start"})
    assert missing.status_code == 400
    empty = client.post(
        f"/api/sessions/{session_id}/goal", json={"action": "start", "text": "   "}
    )
    assert empty.status_code == 400
    assert _goal_events(client, session_id) == []

    client.post(f"/api/sessions/{session_id}/goal", json={"action": "start", "text": "目标"})
    edit_missing = client.post(f"/api/sessions/{session_id}/goal", json={"action": "edit"})
    assert edit_missing.status_code == 400
    assert len(_goal_events(client, session_id)) == 1


def test_goal_edit_updates_text_and_keeps_identity(client):
    session_id = _session(client)
    started = client.post(
        f"/api/sessions/{session_id}/goal", json={"action": "start", "text": "旧目标"}
    ).json()
    goal_id = started["goal"]["goal_id"]

    response = client.post(
        f"/api/sessions/{session_id}/goal", json={"action": "edit", "text": "新目标"}
    )
    assert response.status_code == 200
    goal = response.json()["goal"]
    assert goal["goal_id"] == goal_id
    assert goal["text"] == "新目标"
    assert goal["status"] == "active"
    assert goal["started_at"] == started["goal"]["started_at"]


def test_goal_actions_without_goal_conflict_and_write_nothing(client):
    session_id = _session(client)

    for action in ("edit", "pause", "resume", "delete"):
        payload = {"action": action}
        if action == "edit":
            payload["text"] = "文本"
        response = client.post(f"/api/sessions/{session_id}/goal", json=payload)
        assert response.status_code == 409
    assert _goal_events(client, session_id) == []


def test_goal_start_conflicts_while_active(client):
    session_id = _session(client)
    client.post(f"/api/sessions/{session_id}/goal", json={"action": "start", "text": "进行中"})
    before = len(_goal_events(client, session_id))

    response = client.post(
        f"/api/sessions/{session_id}/goal", json={"action": "start", "text": "另一个"}
    )
    assert response.status_code == 409
    assert "已有进行中的目标" in response.json()["detail"]
    assert len(_goal_events(client, session_id)) == before


def test_goal_pause_resume_cycle(client):
    session_id = _session(client)
    _inject_goal(client, session_id, status="active", started_at="2026-01-01T00:00:00Z")

    pause_draft = client.post(f"/api/sessions/{session_id}/goal", json={"action": "pause"})
    assert pause_draft.status_code == 200
    assert pause_draft.json()["goal"]["status"] == "paused"

    pause_again = client.post(f"/api/sessions/{session_id}/goal", json={"action": "pause"})
    assert pause_again.status_code == 409
    assert "已经暂停" in pause_again.json()["detail"]

    resume = client.post(f"/api/sessions/{session_id}/goal", json={"action": "resume"})
    assert resume.status_code == 200
    assert resume.json()["goal"]["status"] == "active"

    resume_again = client.post(f"/api/sessions/{session_id}/goal", json={"action": "resume"})
    assert resume_again.status_code == 409
    assert "已经在进行中" in resume_again.json()["detail"]

    statuses = [event["data"]["status"] for event in _goal_events(client, session_id)]
    assert statuses == ["active", "paused", "active"]


def test_goal_pause_rejects_wrong_state_without_writing(client):
    session_id = _session(client)
    _inject_goal(client, session_id, status="draft")

    response = client.post(f"/api/sessions/{session_id}/goal", json={"action": "pause"})
    assert response.status_code == 409
    assert "只有进行中的目标可以暂停" in response.json()["detail"]
    assert len(_goal_events(client, session_id)) == 1  # only the injected event


def test_goal_delete_then_start_creates_new_goal(client):
    session_id = _session(client)
    first = client.post(
        f"/api/sessions/{session_id}/goal", json={"action": "start", "text": "第一个"}
    ).json()

    deleted = client.post(f"/api/sessions/{session_id}/goal", json={"action": "delete"})
    assert deleted.status_code == 200
    goal = deleted.json()["goal"]
    assert goal["status"] == "deleted"
    assert goal["ended_at"]
    assert goal["text"] == "第一个"

    delete_again = client.post(f"/api/sessions/{session_id}/goal", json={"action": "delete"})
    assert delete_again.status_code == 409
    assert "已经删除" in delete_again.json()["detail"]

    restarted = client.post(
        f"/api/sessions/{session_id}/goal", json={"action": "start", "text": "第二个"}
    )
    assert restarted.status_code == 200
    new_goal = restarted.json()["goal"]
    assert new_goal["status"] == "active"
    assert new_goal["goal_id"] != first["goal"]["goal_id"]
    assert new_goal["text"] == "第二个"


def test_goal_edit_rejects_ended_goal(client):
    session_id = _session(client)
    _inject_goal(client, session_id, status="completed", ended_at="2026-01-01T00:00:00Z")

    response = client.post(
        f"/api/sessions/{session_id}/goal", json={"action": "edit", "text": "改目标"}
    )
    assert response.status_code == 409
    assert "不能再修改" in response.json()["detail"]
    assert len(_goal_events(client, session_id)) == 1


def test_goal_action_on_unknown_session_returns_404(client):
    response = client.post("/api/sessions/ses_missing/goal", json={"action": "pause"})
    assert response.status_code == 404


def test_goal_action_rejects_unknown_action(client):
    session_id = _session(client)
    response = client.post(
        f"/api/sessions/{session_id}/goal", json={"action": "complete", "text": "x"}
    )
    assert response.status_code == 422


def test_goal_pause_keeps_inflight_run_and_stops_auto_continuation(tmp_path):
    settings = Settings(
        data_dir=tmp_path,
        provider="mock",
        serve_ui=False,
        retry_attempts=3,
        retry_delay=0,
    )
    app = create_app(settings, provider=MockProvider(delay=0.2))
    with TestClient(app) as client:
        session_id = _session(client)
        started = client.post(
            f"/api/sessions/{session_id}/goal", json={"action": "start", "text": "长目标"}
        )
        assert started.status_code == 200

        message = client.post(
            f"/api/sessions/{session_id}/messages", json={"text": "开始干活"}
        )
        assert message.status_code == 200
        run_id = message.json()["run"]["id"]

        paused = client.post(f"/api/sessions/{session_id}/goal", json={"action": "pause"})
        assert paused.status_code == 200
        # pause 不取消在途运行：run 仍标记为 active
        assert paused.json()["active_run_id"] == run_id

        completed = _wait_for_event(client, session_id, "run.completed")
        assert completed["data"]["run_id"] == run_id

        # pause 已停止自动续跑：等待足够时间后不应出现 goal.continued
        time.sleep(0.3)
        response = client.get(f"/api/sessions/{session_id}/events")
        types = [event["type"] for event in response.json()["events"]]
        assert "goal.continued" not in types

        latest = _goal_events(client, session_id)[-1]["data"]
        assert latest["status"] == "paused"
