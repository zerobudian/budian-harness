"""Focused regressions for runtime audit fixes (H7/H8/M13/M14/M15/L1-L4)."""
from __future__ import annotations

import asyncio
import sqlite3
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest

from budian_harness.config import Settings
from budian_harness.context import compact_events
from budian_harness.media import MediaError
from budian_harness.prewarm import CachePrewarmer
from budian_harness.providers.base import ChatRequest, Chunk
from budian_harness.providers.mock import MockProvider
from budian_harness.queue import QueueRegistry, SessionQueue
from budian_harness.runtime import Runtime
from budian_harness.session_stats import collect_session_stats
from budian_harness.store import EventStore, is_terminal_run_status
from budian_harness.turn_projection import TurnProjection
from budian_harness.tools.base import UNTRUSTED_PREFIX


def _settings(tmp: Path, **overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "data_dir": tmp / "data",
        "provider": "mock",
        "serve_ui": False,
        "goal_auto_continue": False,
    }
    values.update(overrides)
    settings = Settings(**values)
    settings.ensure_dirs()
    return settings


def _runtime(
    tmp: Path,
    *,
    provider: Any | None = None,
    model_contexts: dict[str, int] | None = None,
    **settings_overrides: Any,
) -> Runtime:
    return Runtime(
        EventStore(tmp / "h.sqlite3"),
        provider if provider is not None else MockProvider(),
        _settings(tmp, **settings_overrides),
        default_model="m",
        model_contexts=model_contexts or {"m": 100_000, "m2": 100_000},
    )


def _session(
    runtime: Runtime,
    tmp: Path,
    *,
    session_id: str | None = None,
    parent_session_id: str | None = None,
) -> dict[str, Any]:
    return runtime.store.create_session(
        title="test",
        workspace=str(tmp),
        model="m",
        mode="full",
        session_id=session_id,
        parent_session_id=parent_session_id,
    )


async def _wait_terminal(runtime: Runtime, run_id: str, timeout: float = 8.0) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        run = runtime.store.get_run(run_id)
        if run is not None and is_terminal_run_status(run["status"]):
            return run
        await asyncio.sleep(0.01)
    raise AssertionError(f"run did not finish: {runtime.store.get_run(run_id)}")


def _group(i: int) -> list[tuple[str, dict[str, Any]]]:
    call_id = f"call_{i}"
    return [
        ("assistant.message", {
            "text": f"step {i}: " + "a" * 200,
            "tool_calls": [{
                "id": call_id,
                "type": "function",
                "function": {"name": "read_file", "arguments": "{}"},
            }],
        }),
        ("tool.call", {"tool_call_id": call_id, "name": "read_file", "arguments": "{}"}),
        ("tool.result", {
            "tool_call_id": call_id,
            "name": "read_file",
            "content": "SECRET_RESULT-" + ("R" * 4000),
            "is_error": False,
        }),
    ]


# -- H7: single long user turn must compact while preserving active user ----
def test_h7_single_user_turn_boundary_keeps_user_and_recent_groups():
    events: list[dict[str, Any]] = []
    seq = 0

    def add(event_type: str, data: dict[str, Any]) -> None:
        nonlocal seq
        seq += 1
        events.append({
            "id": f"evt_{seq}", "session_id": "s", "seq": seq,
            "type": event_type, "data": data,
            "created_at": "2026-01-01T00:00:00.000Z",
        })

    add("user.message", {"message_id": "msg_u", "text": "Fix the whole repo."})
    for i in range(10):
        for event_type, data in _group(i):
            add(event_type, data)
    result = compact_events(
        events, context_limit=20_000, threshold=0.0, keep_recent_turns=4,
        measure_after=False,
    )
    assert result.triggered
    assert result.messages[0]["role"] == "user"
    assert result.messages[0]["content"] == "Fix the whole repo."
    assert result.active_user_event_id == "evt_1"
    assert "evt_1" in result.kept_event_ids
    assert "SECRET_RESULT" not in result.summary
    # Only the last 4 groups and the active user message are kept.
    assert len(result.kept_event_ids) == 1 + 4 * 3
    assert result.compacted_event_ids and "evt_1" not in result.compacted_event_ids


@pytest.mark.asyncio
async def test_h7_runtime_auto_compaction_preserves_active_user_on_replay(tmp_path):
    runtime = _runtime(tmp_path, model_contexts={"m": 20_000}, compact_threshold=0.01)
    try:
        sid = _session(runtime, tmp_path)["id"]
        user = runtime.store.append_event(sid, "user.message", {
            "message_id": "msg_u", "text": "Fix the whole repo.",
        })
        for i in range(12):
            for event_type, data in _group(i):
                runtime.store.append_event(sid, event_type, data)
        first = runtime._history_messages(sid, "m")
        markers = runtime.store.events_of_type(sid, "context.compacted")
        assert markers, "expected auto compaction marker for single long user turn"
        marker = markers[0]["data"]
        assert marker["active_user_event_id"] == user["id"]
        assert "SECRET_RESULT" not in marker["summary"]
        assert len(marker["summary"]) <= 6000
        user_messages = [m.content for m in first if m.role == "user"]
        assert user_messages == ["Fix the whole repo."]
        second = runtime._history_messages(sid, "m")
        assert [m.content for m in second if m.role == "user"] == ["Fix the whole repo."]
    finally:
        await runtime.shutdown()


# -- H8: streaming projection must stay linear ------------------------------
def test_h8_projection_coalesces_assistant_stream_snapshots():
    projection = TurnProjection("s", "t")
    emitted: list[dict[str, Any]] = []
    emitted += projection.start(prompt="hi")
    emitted += projection.consume({
        "type": "assistant.delta", "seq": 1,
        "data": {"message_id": "m", "run_id": "r", "text": "x" * 5},
    })
    for _ in range(2000):
        out = projection.consume({
            "type": "assistant.delta", "seq": 1,
            "data": {"message_id": "m", "run_id": "r", "text": "x" * 5},
        })
        assert len(out) == 1
        emitted += out
    emitted += projection.consume({
        "type": "assistant.message", "seq": 1,
        "data": {"message_id": "m", "run_id": "r", "text": "done"},
    })
    emitted += projection.finish("completed")
    assert [e["sequence"] for e in emitted] == list(range(1, len(emitted) + 1))
    # start + created + one live update + completed + turn.completed
    assert len(projection.events) == 5
    assert len(emitted) == 2000 + 5


# -- M13: synthetic/injected messages never execute slash commands ----------
@pytest.mark.asyncio
async def test_m13_synthetic_and_injected_messages_do_not_run_commands(tmp_path):
    runtime = _runtime(tmp_path)
    try:
        sid = _session(runtime, tmp_path)["id"]
        result = await runtime.start_run(
            sid, text="/model m2", model="m", synthetic=True,
        )
        await _wait_terminal(runtime, result["run"]["id"])
        assert runtime.store.get_session(sid)["model"] == "m"
        events = runtime.store.all_events(sid)
        assert not any(
            e["type"] == "user.message"
            and (e["data"] or {}).get("command_result") == "model"
            for e in events
        )
        user_event = next(e for e in events if e["type"] == "user.message")
        assert user_event["data"]["text"] == "/model m2"
        assert user_event["data"]["synthetic"] is True

        sid2 = _session(runtime, tmp_path)["id"]
        result2 = await runtime.start_run(
            sid2, text="/goal injected", model="m", injection=True,
        )
        await _wait_terminal(runtime, result2["run"]["id"])
        events2 = runtime.store.all_events(sid2)
        assert not any(e["type"] == "goal.updated" for e in events2)
        user2 = next(e for e in events2 if e["type"] == "user.message")
        assert user2["data"]["text"] == "/goal injected"
        assert user2["data"]["injection"] is True
    finally:
        await runtime.shutdown()


# -- M14: forgetting a session clears all in-process state ------------------
@pytest.mark.asyncio
async def test_m14_forget_session_clears_caches_and_purges_queue(tmp_path):
    runtime = _runtime(tmp_path)
    try:
        sid = _session(runtime, tmp_path)["id"]
        runtime._session_languages[sid] = "en"
        runtime._session_models[sid] = "m2"
        runtime._goal_continuations[sid] = 2
        runtime._pending_midrun_compactions.add(sid)
        runtime._pending_injections[sid] = ["x"]
        runtime._last_compaction_summaries[sid] = "sum"
        runtime._history_cache[sid] = {"seq": 1}
        runtime._token_stats[sid] = (1, 2, 3)
        runtime._provider_cache[sid] = {"seq": 1}
        runtime._compacted_provider_cache[sid] = {"seq": 1}
        runtime._prompt_freeze[sid] = {}
        runtime._system_prompt_cache[sid] = ((), "", "")
        runtime._agent_root_ids[sid] = sid
        runtime._untrusted_output_sessions.add(sid)
        runtime._rebuild_pending.add(sid)
        runtime._stats_accumulators[sid] = object()  # type: ignore[assignment]
        runtime.queues.get(sid).enqueue("keep me")
        shadow = asyncio.create_task(asyncio.Event().wait())
        runtime._register_shadow_stream(sid, shadow)

        assert runtime.forget_session(sid) is True
        assert sid not in runtime.queues._queues
        assert list(runtime.queues.get(sid).list()) == []
        assert sid not in runtime._session_languages
        assert sid not in runtime._session_models
        assert sid not in runtime._goal_continuations
        assert sid not in runtime._pending_midrun_compactions
        assert sid not in runtime._pending_injections
        assert sid not in runtime._last_compaction_summaries
        assert sid not in runtime._history_cache
        assert sid not in runtime._token_stats
        assert sid not in runtime._provider_cache
        assert sid not in runtime._compacted_provider_cache
        assert sid not in runtime._prompt_freeze
        assert sid not in runtime._system_prompt_cache
        assert sid not in runtime._agent_root_ids
        assert sid not in runtime._untrusted_output_sessions
        assert sid not in runtime._rebuild_pending
        assert sid not in runtime._stats_accumulators
        with pytest.raises(asyncio.CancelledError):
            await shadow
    finally:
        await runtime.shutdown()


# -- M15: upload path validation before taint or writes ----------------------
@pytest.mark.asyncio
async def test_m15_images_must_stay_inside_uploads_before_any_write(tmp_path):
    runtime = _runtime(tmp_path)
    try:
        parent = _session(runtime, tmp_path)["id"]
        sid = _session(runtime, tmp_path, parent_session_id=parent)["id"]
        outside = tmp_path / "outside.png"
        outside.write_bytes(b"\x89PNG\r\n\x1a\n" + b"x" * 32)
        with pytest.raises(MediaError):
            await runtime.start_run(
                sid, text=f"{UNTRUSTED_PREFIX}hi", images=[str(outside)],
            )
        assert [
            e for e in runtime.store.all_events(sid)
            if e["type"] != "session.created"
        ] == []
        assert runtime.store.active_run(sid) is None
        assert sid not in runtime._untrusted_output_sessions
        with pytest.raises(MediaError):
            runtime.enqueue_message(sid, text="hi", images=[str(outside)])
        assert runtime.queue_snapshot(sid) == []

        upload_dir = Path(runtime.settings.data_dir) / "uploads"
        upload_dir.mkdir(parents=True, exist_ok=True)
        good = upload_dir / "good.png"
        good.write_bytes(b"\x89PNG\r\n\x1a\n" + b"y" * 32)
        result = await runtime.start_run(sid, text="ok", images=[str(good)])
        finished = await _wait_terminal(runtime, result["run"]["id"])
        assert finished["status"] == "completed"
    finally:
        await runtime.shutdown()


# -- L1: queue history retention + pagination -------------------------------
def test_l1_queue_prunes_terminal_history_and_paginates(tmp_path):
    queue = SessionQueue(max_size=2, history_limit=2, history_retention_seconds=None)
    for i in range(4):
        message = queue.enqueue(str(i))
        assert queue.cancel(message.id) is True
    live = queue.enqueue("live")
    statuses = [m.status for m in queue.list()]
    assert statuses.count("queued") == 1
    assert statuses.count("cancelled") == 2
    assert live.id in [m.id for m in queue.list("queued")]
    all_messages = queue.list()
    assert queue.list(limit=1, offset=1) == all_messages[1:2]
    assert queue.list("cancelled", limit=1) == queue.list("cancelled")[:1]
    with pytest.raises(Exception):
        queue.list(limit=0)
    # Retention removes old terminal rows but never queued rows.
    aged = SessionQueue(max_size=2, history_limit=None, history_retention_seconds=10)
    m = aged.enqueue("old")
    aged.cancel(m.id)
    aged.enqueue("still queued")
    future = datetime.now(timezone.utc) + timedelta(seconds=60)
    assert aged.prune(future) == 1
    assert [x.text for x in aged.list()] == ["still queued"]

    store = EventStore(tmp_path / "q.sqlite3")
    durable_session = store.create_session(title="q", workspace=str(tmp_path))
    registry = QueueRegistry(
        max_size=2, db_path=store.db_path,
        history_limit=2, history_retention_seconds=None,
    )
    durable = registry.get(durable_session["id"])
    for i in range(4):
        item = durable.enqueue(str(i))
        assert durable.cancel(item.id) is True
    durable_live = durable.enqueue("live")
    durable_statuses = [m.status for m in durable.list()]
    assert durable_statuses.count("queued") == 1
    assert durable_statuses.count("cancelled") == 2
    assert durable_live.id in [m.id for m in durable.list("queued")]
    assert durable.list(limit=1, offset=1) == durable.list()[1:2]


# -- L2: run/goal/user writes are one transaction and taint waits for success
@pytest.mark.asyncio
async def test_l2_run_start_rolls_back_goal_and_user_on_run_insert_failure(tmp_path):
    runtime = _runtime(tmp_path)
    try:
        sid = _session(runtime, tmp_path)["id"]
        conn = sqlite3.connect(runtime.store.db_path)
        try:
            conn.execute(
                "CREATE TRIGGER fail_runs BEFORE INSERT ON runs "
                "WHEN NEW.model='failmodel' BEGIN SELECT RAISE(ABORT, 'boom'); END"
            )
            conn.commit()
        finally:
            conn.close()
        with pytest.raises(sqlite3.DatabaseError):
            await runtime.start_run(sid, text="/goal blocked", model="failmodel")
        assert runtime.store.events_of_type(sid, "goal.updated") == []
        assert runtime.store.events_of_type(sid, "user.message") == []
        assert runtime.store.active_run(sid) is None
    finally:
        await runtime.shutdown()


# -- L3: real run cancels an in-flight prewarm shadow stream -----------------
@pytest.mark.asyncio
async def test_l3_start_run_cancels_prewarm_shadow_stream(tmp_path):
    runtime = _runtime(tmp_path)
    try:
        sid = _session(runtime, tmp_path)["id"]

        class BlockingProvider:
            name = "blocking"

            def __init__(self) -> None:
                self.started = asyncio.Event()
                self.cancelled = asyncio.Event()

            async def stream(self, request: ChatRequest):
                self.started.set()
                try:
                    await asyncio.Event().wait()
                except asyncio.CancelledError:
                    self.cancelled.set()
                    raise
                yield Chunk(type="done", finish_reason="stop")

        class GoodProvider:
            name = "good"

            async def stream(self, request: ChatRequest):
                yield Chunk(type="text", text="real")
                yield Chunk(type="done", finish_reason="stop")

        blocking = BlockingProvider()
        runtime.provider = blocking
        prewarmer = CachePrewarmer(runtime, timeout=30)
        runtime.prewarmer = prewarmer
        prewarmer.record(
            session_id=sid, model="m", effort=None,
            messages=[{"role": "user", "content": "warm"}],
        )
        prewarm_task = asyncio.create_task(prewarmer.run_once())
        await asyncio.wait_for(blocking.started.wait(), timeout=2)
        runtime.provider = GoodProvider()
        result = await runtime.start_run(sid, text="real", model="m")
        await _wait_terminal(runtime, result["run"]["id"])
        assert await asyncio.wait_for(blocking.cancelled.wait(), timeout=2)
        summary = await asyncio.wait_for(prewarm_task, timeout=2)
        assert summary["skipped"] == 1
        assert summary["failed"] == 0
        assert summary["attempts"] == 1
    finally:
        await runtime.shutdown()


# -- L4: context.updated stats only fold newly appended events ---------------
@pytest.mark.asyncio
async def test_l4_session_stats_updates_incrementally_without_full_scan(tmp_path):
    runtime = _runtime(tmp_path)
    try:
        sid = _session(runtime, tmp_path)["id"]
        runtime.store.append_event(sid, "run.started", {"run_id": "r1", "model": "m"})
        runtime.store.append_event(sid, "assistant.message", {
            "run_id": "r1", "step": 1, "text": "hi",
            "usage": {"prompt_tokens": 10, "completion_tokens": 5},
            "generation_ms": 100,
        })
        first = runtime._collect_session_stats(sid, "m")
        calls: list[int] = []
        original_list_events = runtime.store.list_events
        original_all_events = runtime.store.all_events

        def recording_list_events(session_id: str, *, after_seq: int = 0, limit: int = 500):
            calls.append(after_seq)
            return original_list_events(session_id, after_seq=after_seq, limit=limit)

        runtime.store.list_events = recording_list_events  # type: ignore[method-assign]
        runtime.store.all_events = lambda *_: (_ for _ in ()).throw(AssertionError("full scan"))  # type: ignore[method-assign]
        runtime.store.append_event(sid, "assistant.message", {
            "run_id": "r1", "step": 2, "text": "again",
            "usage": {"prompt_tokens": 4, "completion_tokens": 2},
            "generation_ms": 50,
        })
        second = runtime._collect_session_stats(sid, "m")
        assert calls and calls[0] > 0
        expected = collect_session_stats(
            original_all_events(sid),
            model_contexts=runtime.model_contexts,
            compact_threshold=runtime.settings.compact_threshold,
            session_model="m",
        )
        assert first["input_tokens"] == 10
        assert second["input_tokens"] == 14
        assert second == expected
    finally:
        await runtime.shutdown()
