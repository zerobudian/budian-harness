from __future__ import annotations

from fastapi.testclient import TestClient


def test_stats_endpoint_404_for_missing_session(client: TestClient):
    response = client.get("/api/sessions/ses_missing/stats")
    assert response.status_code == 404
    assert response.json()["detail"] == "session not found"


def test_stats_endpoint_empty_session_contract(client: TestClient):
    session = client.post("/api/sessions", json={"title": "empty"}).json()
    body = client.get(f"/api/sessions/{session['id']}/stats").json()
    assert body["session_id"] == session["id"]
    assert body["input_tokens"] == 0
    assert body["output_tokens"] == 0
    assert body["total_tokens"] == 0
    assert body["cached_tokens"] == 0
    assert body["cache_hit_rate"] == 0.0
    assert body["duration_ms"] == 0
    assert body["steps"] == 0
    assert body["files_changed"] == 0
    assert body["tokens_per_second"] == 0.0
    assert body["context"] == {"used_tokens": 0, "limit": 0, "percent": 0.0}


def test_stats_endpoint_aggregates_events(client: TestClient):
    session = client.post("/api/sessions", json={"title": "usage"}).json()
    sid = session["id"]
    store = client.app.state.store
    store.append_event(sid, "run.started", {"run_id": "r1", "model": "deepseek-v4.1-flash"})
    store.append_event(sid, "tool.call", {"run_id": "r1", "tool_call_id": "c1"})
    store.append_event(sid, "tool.call", {"run_id": "r1", "tool_call_id": "c2"})
    for path in ("a.py", "b.py", "a.py"):
        store.append_event(sid, "file.changed", {"run_id": "r1", "path": path})
    store.append_event(sid, "run.completed", {
        "run_id": "r1", "duration_ms": 10_000,
        "usage": {
            "prompt_tokens": 1_500, "completion_tokens": 300,
            "prompt_tokens_details": {"cached_tokens": 1_200},
        },
    })
    store.append_event(sid, "context.updated", {
        "used_tokens": 372_000, "context_limit": 1_000_000, "percent": 0.372,
    })

    body = client.get(f"/api/sessions/{sid}/stats").json()
    assert body["input_tokens"] == 1_500
    assert body["output_tokens"] == 300
    assert body["cached_tokens"] == 1_200
    assert body["cache_hit_rate"] == 0.8
    assert body["duration_ms"] == 10_000
    assert body["steps"] == 2
    assert body["files_changed"] == 2
    assert body["tokens_per_second"] == 30.0
    assert body["context"] == {"used_tokens": 372_000, "limit": 1_000_000, "percent": 0.372}
