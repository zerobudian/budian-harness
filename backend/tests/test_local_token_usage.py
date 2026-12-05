from __future__ import annotations

import time
from contextlib import closing

import pytest
from fastapi.testclient import TestClient

from budian_harness.app import create_app
from budian_harness.db import connect
from budian_harness.providers import MockProvider


URL = "/api/settings/token-usage"


def test_local_token_usage_requires_configured_bearer_and_is_separate_from_quota(settings):
    settings.api_token = "local-test-token"
    app = create_app(settings, provider=MockProvider())
    with TestClient(app) as client:
        assert client.get(URL).status_code == 401
        assert client.get(URL, headers={"Authorization": "Bearer incorrect"}).status_code == 401
        headers = {"Authorization": f"Bearer {settings.api_token}"}
        response = client.get(URL, headers=headers)
        assert response.status_code == 200
        assert response.json() == {"total_tokens": 0, "counted_steps": 0}
        assert client.get("/api/usage", headers=headers).status_code == 409


def test_local_token_usage_counts_retained_steps_across_archived_sessions(client):
    store = client.app.state.store
    parent = store.create_session()["id"]
    child = store.create_session(parent_session_id=parent)["id"]
    store.update_session(parent, archived=True)
    store.update_session(child, archived=True)
    parent_run = store.create_run(parent, model=None, effort=None)["id"]
    child_run = store.create_run(child, model=None, effort=None)["id"]

    def append(session_id, run_id, step, usage, **fields):
        return store.append_event(session_id, "assistant.message", {
            "run_id": run_id,
            "step": step,
            "usage": usage,
            **fields,
        })

    append(parent, parent_run, 1, {
        "total_tokens": 11,
        "prompt_tokens": 90,
        "completion_tokens": 88,
        "prompt_cache_hit_tokens": 50,
        "prompt_tokens_details": {"cached_tokens": 48},
        "completion_tokens_details": {"reasoning_tokens": 47},
    }, text="", tool_calls=[{"id": "tool_call_1"}])
    append(parent, parent_run, 1, {"total_tokens": 600})
    append(child, parent_run, 1, {"total_tokens": 800})
    append(parent, parent_run, 2, {"prompt_tokens": 0, "completion_tokens": 3}, text="answer")
    append(parent, parent_run, 3, {"prompt_tokens": 7, "completion_tokens": 5})
    append(parent, parent_run, 3, {"total_tokens": 0, "prompt_tokens": 7, "completion_tokens": 5})
    append(parent, parent_run, 4, {"total_tokens": 801, "billing_source": "mock"})
    append(child, child_run, 1, {})
    append(child, child_run, 1, {"total_tokens": 802, "billing_source": "mock"})
    append(child, child_run, 1, {
        "total_tokens": -1,
        "prompt_tokens": 4,
        "completion_tokens": 5,
        "prompt_tokens_details": {"cached_tokens": 2},
        "completion_tokens_details": {"reasoning_tokens": 3},
    })
    append(child, child_run, 2, {"prompt_tokens": 0, "completion_tokens": 0})
    store.append_event(child, "assistant.message", {"run_id": child_run, "step": 3, "interrupted": True})

    summary = {"total_tokens": 10000, "prompt_tokens": 5000, "completion_tokens": 5000}
    store.finish_run(parent_run, status="completed", usage=summary)
    store.finish_run(child_run, status="cancelled", usage=summary)
    store.append_event(parent, "run.completed", {"run_id": parent_run, "step": 5, "usage": summary})
    store.append_event(parent, "agent.completed", {"run_id": child_run, "step": 5, "usage": summary})
    response = client.get(URL)
    assert response.status_code == 200
    assert response.json() == {"total_tokens": 23, "counted_steps": 5}


@pytest.mark.parametrize("data", [
    {"run_id": "run_example", "step": 1, "usage": None},
    {"run_id": "run_example", "step": 1, "usage": [5, 6]},
    {"run_id": "run_example", "step": 1, "usage": {"total_tokens": True}},
    {"run_id": "run_example", "step": 1, "usage": {"total_tokens": 4.0}},
    {"run_id": "run_example", "step": 1, "usage": {"total_tokens": "4"}},
    {"run_id": "run_example", "step": 1, "usage": {"prompt_tokens": 10}},
    {"run_id": "run_example", "step": 1, "usage": {"completion_tokens": 10}},
    {"run_id": "run_example", "step": 1, "usage": {"prompt_tokens": 10, "completion_tokens": -1}},
    {"run_id": "run_example", "step": 1, "usage": {"prompt_tokens": True, "completion_tokens": 5}},
    {"run_id": "run_example", "step": 1, "usage": {"input_tokens": 3, "output_tokens": 5}},
    {"step": 1, "usage": {"total_tokens": 10}},
    {"run_id": "", "step": 1, "usage": {"total_tokens": 10}},
    {"run_id": "run_example", "usage": {"total_tokens": 10}},
    {"run_id": "run_example", "step": "1", "usage": {"total_tokens": 10}},
    {"run_id": "run_example", "step": True, "usage": {"total_tokens": 10}},
    {"run_id": "run_example", "step": 0, "usage": {"total_tokens": 10}},
])
def test_local_token_usage_ignores_invalid_usage_or_step_identity(client, data):
    store = client.app.state.store
    store.append_event(store.create_session()["id"], "assistant.message", data)
    response = client.get(URL)
    assert response.status_code == 200
    assert response.json() == {"total_tokens": 0, "counted_steps": 0}


def test_local_token_usage_skips_corrupt_payloads_without_losing_valid_usage(client):
    store = client.app.state.store
    session = store.create_session()["id"]
    with closing(connect(store.db_path)) as conn:
        for corrupt in ("{", "[]", b"\xff", "[" * 2000):
            event_id = store.append_event(session, "assistant.message", {})["id"]
            with conn:
                conn.execute("UPDATE events SET data=CAST(? AS TEXT) WHERE id=?", (corrupt, event_id))
    store.append_event(session, "assistant.message", {
        "run_id": "run_example", "step": 1, "usage": {"total_tokens": 5},
    })
    response = client.get(URL)
    assert response.status_code == 200
    assert response.json() == {"total_tokens": 5, "counted_steps": 1}


def test_local_token_usage_excludes_usage_written_by_mock_provider(client):
    session = client.post("/api/sessions", json={}).json()["id"]
    assert client.post(f"/api/sessions/{session}/messages", json={"text": "mock"}).status_code == 200
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline:
        assistant = client.app.state.store.latest_event(session, "assistant.message")
        if assistant:
            break
        time.sleep(0.02)
    else:
        pytest.fail("mock provider did not persist an assistant message")
    assert assistant["data"]["usage"]["billing_source"] == "mock"
    assert assistant["data"]["usage"]["prompt_tokens"] > 0
    response = client.get(URL)
    assert response.status_code == 200
    assert response.json() == {"total_tokens": 0, "counted_steps": 0}
