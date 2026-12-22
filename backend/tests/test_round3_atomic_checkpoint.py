"""Atomic event + checkpoint transaction regressions (round 3)."""
from __future__ import annotations

from pathlib import Path

import pytest

from budian_harness.checkpoints import get_checkpoint
from budian_harness.config import Settings
from budian_harness.providers.base import Chunk
from budian_harness.runtime import Runtime
from budian_harness.store import EventStore


def _store(tmp_path: Path) -> tuple[EventStore, str]:
    store = EventStore(tmp_path / "atomic.sqlite")
    session = store.create_session(title="atomic", model="m", effort="high")
    return store, session["id"]


def test_event_and_checkpoint_commit_together(tmp_path: Path) -> None:
    store, session_id = _store(tmp_path)
    run = store.create_run(session_id, model="m", effort="high")
    run_id = run["id"]
    event, checkpoint = store.append_event_with_checkpoint(
        session_id,
        "run.started",
        {"run_id": run_id, "step": 0},
        checkpoint={
            "run_id": run_id,
            "session_id": session_id,
            "phase": "preparing",
            "resume_count": 2,
            "plan_mode": True,
            "mode": "full",
        },
    )
    events = store.list_events(session_id)
    assert events[-1]["id"] == event["id"]
    assert events[-1]["seq"] == event["seq"]
    stored = get_checkpoint(store, run_id)
    assert stored == checkpoint
    assert stored["last_event_seq"] == event["seq"]
    assert stored["phase"] == "preparing"
    assert stored["open_call_ids"] == []
    assert stored["resume_count"] == 2
    assert stored["plan_mode"] is True
    assert stored["mode"] == "full"


def test_checkpoint_failure_rolls_back_event_and_checkpoint(tmp_path: Path) -> None:
    store, session_id = _store(tmp_path)
    baseline = [item["id"] for item in store.list_events(session_id)]
    with pytest.raises(TypeError):
        # Missing run_id/phase makes checkpoint serialization fail after the
        # event insert; the single transaction must roll both writes back.
        store.append_event_with_checkpoint(
            session_id,
            "run.started",
            {"run_id": "run-2"},
            checkpoint={"session_id": session_id},
        )
    assert [item["id"] for item in store.list_events(session_id)] == baseline
    assert get_checkpoint(store, "run-2") is None


def test_checkpoint_session_mismatch_rejected(tmp_path: Path) -> None:
    store, session_id = _store(tmp_path)
    baseline = [item["id"] for item in store.list_events(session_id)]
    with pytest.raises(ValueError):
        store.append_event_with_checkpoint(
            session_id,
            "run.started",
            {"run_id": "run-3"},
            checkpoint={
                "run_id": "run-3",
                "session_id": "other-session",
                "phase": "preparing",
            },
        )
    assert [item["id"] for item in store.list_events(session_id)] == baseline
    assert get_checkpoint(store, "run-3") is None


def test_multiple_events_and_checkpoint_commit_together(tmp_path: Path) -> None:
    store, session_id = _store(tmp_path)
    run = store.create_run(session_id, model="m", effort="high")
    run_id = run["id"]
    events, checkpoint = store.append_events_with_checkpoint(
        session_id,
        [
            ("assistant.message", {"message_id": "a1"}),
            ("tool.call", {"tool_call_id": "c1", "name": "read_file"}),
        ],
        checkpoint={
            "run_id": run_id,
            "session_id": session_id,
            "phase": "tool",
            "open_call_ids": ["c1"],
        },
    )
    assert [event["type"] for event in events] == ["assistant.message", "tool.call"]
    assert events[1]["seq"] == events[0]["seq"] + 1
    persisted = store.list_events(session_id)
    assert [event["id"] for event in persisted[-2:]] == [event["id"] for event in events]
    stored = get_checkpoint(store, run_id)
    assert stored == checkpoint
    assert stored["last_event_seq"] == events[-1]["seq"]
    assert stored["phase"] == "tool"
    assert stored["open_call_ids"] == ["c1"]


def test_multiple_event_checkpoint_failure_rolls_back_all(tmp_path: Path) -> None:
    store, session_id = _store(tmp_path)
    baseline = [item["id"] for item in store.list_events(session_id)]
    with pytest.raises(TypeError):
        store.append_events_with_checkpoint(
            session_id,
            [
                ("assistant.message", {"message_id": "a1"}),
                ("tool.call", {"tool_call_id": "c1"}),
            ],
            checkpoint={"session_id": session_id},
        )
    assert [item["id"] for item in store.list_events(session_id)] == baseline


def test_empty_event_batch_rejected(tmp_path: Path) -> None:
    store, session_id = _store(tmp_path)
    with pytest.raises(ValueError):
        store.append_events_with_checkpoint(
            session_id,
            [],
            checkpoint={
                "run_id": "run-empty",
                "session_id": session_id,
                "phase": "tool",
            },
        )


class _OneReadProvider:
    name = "scripted"

    def __init__(self) -> None:
        self.calls = 0

    async def stream(self, request):
        self.calls += 1
        if self.calls == 1:
            yield Chunk(
                type="tool_call",
                tool_call={
                    "index": 0,
                    "id": "c1",
                    "type": "function",
                    "function": {
                        "name": "read_file",
                        "arguments": '{"path":"f.txt"}',
                    },
                },
            )
        else:
            yield Chunk(type="text", text="done")
        yield Chunk(type="done")


@pytest.mark.asyncio
async def test_runtime_uses_atomic_event_checkpoint_pairs(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    workspace = tmp_path / "ws"
    workspace.mkdir()
    (workspace / "f.txt").write_text("hello\n", encoding="utf-8")
    settings = Settings(data_dir=data_dir, provider="mock", serve_ui=False)
    store = EventStore(tmp_path / "runtime.sqlite3")
    pairs: list[tuple[str, str | None]] = []
    original_many = store.append_events_with_checkpoint

    def wrapped_many(session_id, events, *, checkpoint):
        for event_type, _data in events:
            pairs.append((event_type, checkpoint.get("phase")))
        return original_many(session_id, events, checkpoint=checkpoint)

    store.append_events_with_checkpoint = wrapped_many  # type: ignore[method-assign]
    runtime = Runtime(
        store, _OneReadProvider(), settings,
        default_model="m", model_contexts={"m": 100000},
    )
    session = store.create_session(
        title="atomic", workspace=str(workspace), mode="full",
    )
    try:
        started = await runtime.start_run(
            session["id"], text="go", model="m", effort="medium",
        )
        await runtime._tasks[started["run"]["id"]]
    finally:
        await runtime.shutdown()

    assert ("run.started", "preparing") in pairs
    assert ("assistant.message", "tool") in pairs
    assert ("tool.call", "tool") in pairs
    assert ("tool.result", "after_tool") in pairs
    assert ("run.completed", "completed") in pairs
    events = store.list_events(session["id"])
    assert [event["type"] for event in events].count("tool.call") == 1
    assert [event["type"] for event in events].count("tool.result") == 1
    types = [event["type"] for event in events]
    assert types.index("assistant.message") < types.index("tool.call") < types.index("tool.result")
