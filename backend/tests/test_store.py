from __future__ import annotations

from budian_harness.store import EventStore


def test_events_are_ordered_and_replayable(tmp_path):
    store = EventStore(tmp_path / "harness.sqlite3")
    session = store.create_session(title="demo", workspace=str(tmp_path))

    first = store.append_event(session["id"], "user.message", {"text": "你好"})
    second = store.append_event(session["id"], "assistant.message", {"text": "收到"})

    assert first["seq"] == 2  # session.created is seq 1
    assert second["seq"] == 3
    assert [event["seq"] for event in store.list_events(session["id"])] == [1, 2, 3]
    assert [event["seq"] for event in store.list_events(session["id"], after_seq=2)] == [3]
    assert store.last_seq(session["id"]) == 3


def test_provider_messages_keep_original_order(tmp_path):
    store = EventStore(tmp_path / "harness.sqlite3")
    session = store.create_session(title="demo")
    store.append_event(session["id"], "user.message", {"text": "第一问"})
    store.append_event(session["id"], "assistant.message", {"text": "第一答"})
    store.append_event(session["id"], "run.completed", {"run_id": "run_1"})
    store.append_event(session["id"], "user.message", {"text": "第二问"})

    assert store.provider_messages(session["id"]) == [
        {"role": "user", "content": "第一问"},
        {"role": "assistant", "content": "第一答"},
        {"role": "user", "content": "第二问"},
    ]


def test_runs_have_durable_status_and_usage(tmp_path):
    store = EventStore(tmp_path / "harness.sqlite3")
    session = store.create_session(title="demo")
    run = store.create_run(session["id"], model="kimi-k3.1-pro", effort="high")

    assert store.active_run(session["id"])["id"] == run["id"]
    finished = store.finish_run(run["id"], status="completed", usage={"prompt_tokens": 10})
    assert finished["status"] == "completed"
    assert finished["usage"]["prompt_tokens"] == 10
    assert store.active_run(session["id"]) is None


def test_finish_run_cannot_overwrite_a_terminal_status(tmp_path):
    store = EventStore(tmp_path / "harness.sqlite3")
    session = store.create_session(title="demo")
    run = store.create_run(session["id"], model="kimi-k3.1-pro", effort="high")

    completed = store.finish_run(run["id"], status="completed", usage={"prompt_tokens": 10})
    late = store.finish_run(run["id"], status="failed", error="late failure")

    assert late == completed
    assert late["status"] == "completed"
    assert late["error"] is None
    assert late["usage"]["prompt_tokens"] == 10
    assert late["ended_at"] == completed["ended_at"]
    # Every terminal status is sticky, not just completed.
    for terminal in ("failed", "cancelled", "interrupted"):
        other = store.create_run(session["id"], model="m", effort=None)
        store.finish_run(other["id"], status=terminal)
        assert store.finish_run(other["id"], status="completed")["status"] == terminal
