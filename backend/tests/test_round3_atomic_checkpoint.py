"""Atomic event + checkpoint transaction regressions (round 3)."""
from __future__ import annotations

from pathlib import Path

import pytest

from budian_harness.checkpoints import get_checkpoint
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
