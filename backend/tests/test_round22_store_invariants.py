"""Round 22: EventStore newest-first lookup invariants and query-plan guards.

The newest-first lookups order by ``rowid DESC`` so SQLite walks the
``(session_id, type)`` index backwards and stops at the limit.  That is only
correct because events are append-only and ``seq`` is assigned as
``MAX(seq) + 1`` inside the insert transaction, which makes per-session rowid
order identical to seq order.  These tests pin that invariant under sequential,
randomized-batch and concurrent writes, and keep both lookup paths off the
whole-session ``idx_events_session_seq`` scan.
"""
from __future__ import annotations

import json
import random
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import budian_harness.store as store_module
from budian_harness.store import EventStore


def _store(tmp_path: Path, name: str = "store.sqlite3") -> tuple[EventStore, str]:
    store = EventStore(tmp_path / name)
    session = store.create_session(title="round22")
    return store, session["id"]


def _rowid_seq_pairs(db_path: Path, session_id: str) -> list[tuple[int, int]]:
    with sqlite3.connect(db_path) as conn:
        return [
            (int(rowid), int(seq))
            for rowid, seq in conn.execute(
                "SELECT rowid, seq FROM events WHERE session_id=? ORDER BY rowid",
                (session_id,),
            )
        ]


def _assert_rowid_order_matches_seq(db_path: Path, session_id: str) -> list[dict[str, Any]]:
    pairs = _rowid_seq_pairs(db_path, session_id)
    seqs = [seq for _rowid, seq in pairs]
    assert seqs == sorted(seqs), "per-session rowid order must match seq order"
    assert seqs == list(range(1, len(seqs) + 1)), "seqs must be contiguous from 1"
    return pairs


def test_events_of_type_newest_first_limit_and_compaction_markers(tmp_path: Path) -> None:
    store, sid = _store(tmp_path)
    sequence = [
        ("user.message", {"text": "u0"}),
        ("context.compacted", {"summary": "s0", "manual": False}),
        ("assistant.message", {"text": "a0"}),
        ("user.message", {"text": "u1"}),
        ("goal.updated", {"text": "g0"}),
        # no_gain markers can carry an empty summary; they must still be visible
        # through events_of_type while staying out of event_data_since.
        ("context.compacted", {"summary": "", "manual": True}),
        ("user.message", {"text": "u2"}),
    ]
    for event_type, data in sequence:
        store.append_event(sid, event_type, data)
    _assert_rowid_order_matches_seq(store.db_path, sid)
    all_events = store.all_events(sid)

    for event_type in (
        "user.message",
        "context.compacted",
        "goal.updated",
        "session.created",
        "never.written",
    ):
        expected = [event for event in reversed(all_events) if event["type"] == event_type]
        for limit in (1, 2, 3, 200):
            got = store.events_of_type(sid, event_type, limit=limit)
            assert [event["id"] for event in got] == [event["id"] for event in expected[:limit]]
            assert [event["seq"] for event in got] == sorted(
                (event["seq"] for event in got), reverse=True
            )
        assert store.latest_event(sid, event_type) == (expected[0] if expected else None)

    latest = store.latest_events(
        sid, ("user.message", "goal.updated", "never.written", "user.message")
    )
    assert set(latest) == {"user.message", "goal.updated", "never.written"}
    assert latest["user.message"]["data"] == {"text": "u2"}
    assert latest["goal.updated"]["data"] == {"text": "g0"}
    assert latest["never.written"] is None

    markers = store.events_of_type(sid, "context.compacted")
    assert [marker["data"]["summary"] for marker in markers] == ["", "s0"]
    non_marker_seqs = [
        event["seq"] for event in all_events if event["type"] != "context.compacted"
    ]
    rows = store.event_data_since(sid, 0)
    assert [seq for seq, _data in rows] == non_marker_seqs
    assert [json.loads(data) for _seq, data in rows] == [
        event["data"] for event in all_events if event["type"] != "context.compacted"
    ]
    after = all_events[2]["seq"]
    assert [seq for seq, _data in store.event_data_since(sid, after)] == [
        seq for seq in non_marker_seqs if seq > after
    ]


class _RecordingConnection:
    def __init__(self, inner: Any, statements: list[tuple[str, tuple[Any, ...]]]) -> None:
        self._inner = inner
        self._statements = statements

    def execute(self, sql: str, *args: Any) -> Any:
        self._statements.append((sql, args))
        return self._inner.execute(sql, *args)

    def close(self) -> Any:
        return self._inner.close()


def test_newest_first_queries_use_type_index_without_session_scan(
    tmp_path: Path, monkeypatch: Any
) -> None:
    store, sid = _store(tmp_path)
    for index in range(120):
        event_type = "assistant.message" if index % 3 else "run.completed"
        store.append_event(sid, event_type, {"index": index, "type": event_type})
    reference = store.all_events(sid)

    statements: list[tuple[str, tuple[Any, ...]]] = []
    real_connect = store_module.connect

    def recording_connect(path: Path) -> _RecordingConnection:
        return _RecordingConnection(real_connect(path), statements)

    monkeypatch.setattr(store_module, "connect", recording_connect)
    try:
        assert store.events_of_type(sid, "goal.updated") == []
        assert [
            event["seq"]
            for event in store.events_of_type(sid, "run.completed", limit=2)
        ] == [event["seq"] for event in reversed(reference) if event["type"] == "run.completed"][:2]
        latest = store.latest_events(
            sid, ("goal.updated", "assistant.message", "session.directives")
        )
        assert latest["goal.updated"] is None
        assert latest["session.directives"] is None
        assert latest["assistant.message"]["seq"] == reference[-1]["seq"]
    finally:
        monkeypatch.setattr(store_module, "connect", real_connect)

    selects = [(sql, args) for sql, args in statements if "FROM events" in sql]
    assert len(selects) == 5, selects
    conn = sqlite3.connect(store.db_path)
    try:
        for sql, args in selects:
            assert "ORDER BY rowid DESC" in sql, sql
            plan = [
                str(row[3])
                for row in conn.execute("EXPLAIN QUERY PLAN " + sql, *args)
            ]
            assert any("idx_events_session_type" in step for step in plan), plan
            assert not any("idx_events_session_seq" in step for step in plan), plan
            assert not any("TEMP B-TREE" in step for step in plan), plan
    finally:
        conn.close()


def test_randomized_event_stream_matches_reference_and_preserves_rowid_order(
    tmp_path: Path,
) -> None:
    rng = random.Random(20261222)
    event_types = [
        "user.message",
        "assistant.message",
        "tool.result",
        "context.compacted",
        "goal.updated",
        "run.completed",
        "injection.queued",
        "session.directives",
    ]
    for case in range(5):
        store, sid = _store(tmp_path, f"random-{case}.sqlite3")
        run = store.create_run(sid, model="m", effort="high")
        checkpoint = {
            "run_id": run["id"],
            "session_id": sid,
            "phase": "tool",
            "open_call_ids": [],
        }
        for step in range(rng.randint(25, 45)):
            batch = [
                (
                    rng.choice(event_types),
                    {
                        "text": f"{case}-{step}-{offset}-{rng.randint(0, 99)}",
                        "step": step,
                        "offset": offset,
                    },
                )
                for offset in range(rng.randint(1, 3))
            ]
            if len(batch) == 1 and rng.random() < 0.5:
                written = [store.append_event(sid, *batch[0])]
            else:
                written, saved = store.append_events_with_checkpoint(
                    sid, batch, checkpoint=checkpoint
                )
                assert saved["session_id"] == sid
                assert saved["phase"] == "tool"
            assert [event["seq"] for event in written] == list(
                range(written[0]["seq"], written[0]["seq"] + len(written))
            )
            if step % 5 == 0:
                _assert_rowid_order_matches_seq(store.db_path, sid)

        _assert_rowid_order_matches_seq(store.db_path, sid)
        all_events = store.all_events(sid)
        for event_type in event_types + ["never.written"]:
            expected = [event for event in reversed(all_events) if event["type"] == event_type]
            limit = rng.choice([1, 2, 5, 50, 500])
            got = store.events_of_type(sid, event_type, limit=limit)
            assert [event["id"] for event in got] == [
                event["id"] for event in expected[:limit]
            ]
            assert store.latest_event(sid, event_type) == (
                expected[0] if expected else None
            )

        sampled_types = rng.sample(event_types, 3) + ["never.written"]
        latest = store.latest_events(sid, sampled_types)
        assert set(latest) == set(sampled_types)
        for event_type in sampled_types:
            expected = next(
                (
                    event
                    for event in reversed(all_events)
                    if event["type"] == event_type
                ),
                None,
            )
            assert latest[event_type] == expected

        after = rng.randint(0, len(all_events))
        expected_rows = [
            (event["seq"], event["data"])
            for event in all_events
            if event["seq"] > after and event["type"] != "context.compacted"
        ]
        rows = store.event_data_since(sid, after)
        assert [seq for seq, _data in rows] == [seq for seq, _data in expected_rows]
        assert [json.loads(data) for _seq, data in rows] == [
            data for _seq, data in expected_rows
        ]


def test_concurrent_appends_keep_seq_rowid_order_and_lookup_equivalence(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "concurrent.sqlite3"
    bootstrap = EventStore(db_path)
    sid = bootstrap.create_session(title="concurrent")["id"]
    run = bootstrap.create_run(sid, model="m", effort="high")
    stores = [EventStore(db_path) for _ in range(4)]

    def worker(store: EventStore, worker_id: int) -> list[int]:
        written_seqs: list[int] = []
        for step in range(12):
            if step % 3 == 0:
                written, _saved = store.append_events_with_checkpoint(
                    sid,
                    [
                        ("assistant.message", {"text": f"{worker_id}-{step}"}),
                        ("goal.updated", {"text": f"g-{worker_id}-{step}"}),
                    ],
                    checkpoint={
                        "run_id": run["id"],
                        "session_id": sid,
                        "phase": "tool",
                        "open_call_ids": [],
                    },
                )
            else:
                written = [
                    store.append_event(
                        sid,
                        "user.message" if step % 2 else "tool.result",
                        {
                            "text": f"{worker_id}-{step}",
                            "tool_call_id": f"c{worker_id}-{step}",
                        },
                    )
                ]
            written_seqs.extend(event["seq"] for event in written)
        return written_seqs

    with ThreadPoolExecutor(max_workers=len(stores)) as pool:
        futures = [
            pool.submit(worker, store, worker_id)
            for worker_id, store in enumerate(stores)
        ]
        results = [future.result() for future in futures]

    total = sum(len(chunk) for chunk in results)
    assert sorted(seq for chunk in results for seq in chunk) == list(
        range(2, total + 2)
    )
    _assert_rowid_order_matches_seq(db_path, sid)

    store = EventStore(db_path)
    all_events = store.all_events(sid)
    assert len(all_events) == total + 1
    for event_type in (
        "user.message",
        "assistant.message",
        "tool.result",
        "goal.updated",
        "context.compacted",
    ):
        expected = [event for event in reversed(all_events) if event["type"] == event_type]
        got = store.events_of_type(sid, event_type, limit=1000)
        assert [event["id"] for event in got] == [event["id"] for event in expected]
