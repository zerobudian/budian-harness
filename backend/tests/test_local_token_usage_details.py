from __future__ import annotations

from contextlib import closing

from fastapi.testclient import TestClient

from budian_harness.app import create_app
from budian_harness.db import connect
from budian_harness.providers import MockProvider

URL = "/api/settings/token-usage-details"


def _append(store, session_id, run_id, step, usage, *, model, when):
    event = store.append_event(session_id, "assistant.message", {
        "run_id": run_id,
        "step": step,
        "usage": usage,
        **({"model": model} if model is not None else {}),
    })
    with closing(connect(store.db_path)) as conn:
        with conn:
            conn.execute("UPDATE events SET created_at=? WHERE id=?", (when, event["id"]))
    return event


def test_local_token_usage_details_groups_days_models_and_cache(client):
    store = client.app.state.store
    session = store.create_session()["id"]
    run_a = store.create_run(session, model="model-a", effort=None)["id"]
    run_b = store.create_run(session, model="model-b", effort=None)["id"]

    # Later explicit total must replace the fallback total for the same step.
    _append(store, session, run_a, 1, {
        "prompt_tokens": 80,
        "completion_tokens": 20,
        "prompt_cache_hit_tokens": 60,
    }, model="model-a", when="2026-12-15T16:30:00+00:00")
    _append(store, session, run_a, 1, {
        "total_tokens": 300,
        "prompt_tokens": 200,
        "completion_tokens": 100,
        "prompt_tokens_details": {"cached_tokens": 120},
    }, model="model-a", when="2026-12-15T16:30:00+00:00")
    # Missing data.model falls back to the run's model.
    _append(store, session, run_a, 2, {
        "prompt_tokens": 50,
        "completion_tokens": 10,
        "prompt_cache_hit_tokens": 5,
    }, model=None, when="2026-12-15T15:30:00+00:00")
    _append(store, session, run_b, 1, {
        "total_tokens": 40,
        "prompt_tokens": 30,
        "completion_tokens": 10,
        "opencode": {"tokens": {"cache_read": 10}},
    }, model="model-b", when="2026-12-14T12:00:00+00:00")
    # Mock usage must not enter either the card total or the new breakdown.
    _append(store, session, run_b, 2, {
        "total_tokens": 999,
        "billing_source": "mock",
    }, model="model-mock", when="2026-12-15T12:00:00+00:00")

    response = client.get(URL, params={"tz_offset": 480})
    assert response.status_code == 200
    body = response.json()
    assert body["total_tokens"] == 400
    assert body["input_tokens"] == 280
    assert body["output_tokens"] == 120
    assert body["cached_tokens"] == 135
    assert body["counted_steps"] == 3
    assert body["cache_hit_rate"] == 0.4821
    assert body["first_date"] == "2026-12-14"
    assert body["last_date"] == "2026-12-16"

    assert [(item["date"], item["total_tokens"]) for item in body["daily"]] == [
        ("2026-12-14", 40),
        ("2026-12-15", 60),
        ("2026-12-16", 300),
    ]
    assert body["models"] == [
        {
            "model": "model-a",
            "total_tokens": 360,
            "input_tokens": 250,
            "output_tokens": 110,
            "cached_tokens": 125,
            "counted_steps": 2,
            "cache_hit_rate": 0.5,
        },
        {
            "model": "model-b",
            "total_tokens": 40,
            "input_tokens": 30,
            "output_tokens": 10,
            "cached_tokens": 10,
            "counted_steps": 1,
            "cache_hit_rate": 0.3333,
        },
    ]
    # The existing settings card must stay on exactly the same total/count.
    assert client.get("/api/settings/token-usage").json() == {
        "total_tokens": 400,
        "counted_steps": 3,
    }

    utc = client.get(URL, params={"tz_offset": 0}).json()
    assert [(item["date"], item["total_tokens"]) for item in utc["daily"]] == [
        ("2026-12-14", 40),
        ("2026-12-15", 360),
    ]


def test_local_token_usage_details_empty_auth_and_offset_validation(client, settings):
    empty = client.get(URL).json()
    assert empty["total_tokens"] == 0
    assert empty["input_tokens"] == 0
    assert empty["output_tokens"] == 0
    assert empty["cached_tokens"] == 0
    assert empty["counted_steps"] == 0
    assert empty["first_date"] is None
    assert empty["last_date"] is None
    assert empty["daily"] == []
    assert empty["models"] == []
    assert client.get(URL, params={"tz_offset": 841}).status_code == 422

    settings.api_token = "local-test-token"
    app = create_app(settings, provider=MockProvider())
    with TestClient(app) as secure_client:
        assert secure_client.get(URL).status_code == 401
        assert secure_client.get(
            URL, headers={"Authorization": "Bearer local-test-token"}
        ).status_code == 200
