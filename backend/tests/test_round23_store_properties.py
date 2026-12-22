"""Round 23: EventStore search escaping and terminal-run lookup invariants.

Two residuals from Round 22 are pinned here:

* ``search_events`` used the caller's text directly inside ``LIKE '%...%'``,
  so ``%`` and ``_`` acted as wildcards instead of literal characters.
* ``terminal_run_event`` ordered by ``seq`` and filtered ``run_id`` in Python,
  walking the whole-session seq index and materialising every terminal row.
  It now probes each terminal type newest-first through the
  ``(session_id, type)`` index and stops at the first match per type.

Both fixes are checked deterministically, against randomized reference
implementations, and with query-plan guards.
"""
from __future__ import annotations

import random
import re
import sqlite3
from pathlib import Path
from typing import Any

import budian_harness.store as store_module
from budian_harness.store import EventStore

TERMINAL_TYPES = (
    "run.completed",
    "run.failed",
    "run.cancelled",
    "run.interrupted",
)


def _store(tmp_path: Path, name: str = "store.sqlite3") -> tuple[EventStore, str]:
    store = EventStore(tmp_path / name)
    session = store.create_session(title="round23")
    return store, session["id"]


def _raw_search_rows(db_path: Path, session_id: str) -> list[tuple[str, str]]:
    conn = sqlite3.connect(db_path)
    try:
        return [
            (event_id, data)
            for event_id, data in conn.execute(
                "SELECT id, data FROM events WHERE session_id=? ORDER BY seq ASC",
                (session_id,),
            ).fetchall()
        ]
    finally:
        conn.close()


def _expected_search_ids(
    rows: list[tuple[str, str]], query: str, limit: int
) -> list[str]:
    """Literal substring search over raw event JSON, ASCII-case-insensitive.

    This mirrors SQLite LIKE semantics for a fully escaped pattern (ASCII
    letters ignore case; every other character is literal).
    """
    capped = max(1, min(int(limit), 200))
    pattern = re.compile(re.escape(query), re.IGNORECASE | re.ASCII)
    return [event_id for event_id, data in rows if pattern.search(data)][:capped]


def _expected_terminal(
    events: list[dict[str, Any]], run_id: str
) -> dict[str, Any] | None:
    for event in reversed(events):
        if event["type"] not in TERMINAL_TYPES:
            continue
        data = event["data"]
        if isinstance(data, dict) and data.get("run_id") == run_id:
            return event
    return None


def test_search_events_matches_wildcards_and_backslash_literally(tmp_path: Path) -> None:
    store, sid = _store(tmp_path)
    store.append_event(sid, "user.message", {"text": "100 percent done"})
    literal_percent = store.append_event(sid, "user.message", {"text": "100% done"})
    literal_underscore = store.append_event(sid, "user.message", {"text": "a_b"})
    store.append_event(sid, "user.message", {"text": "axb"})
    upper_underscore = store.append_event(sid, "user.message", {"text": "A_B"})
    slash_text = store.append_event(sid, "user.message", {"text": "C:\\temp\\100%_x"})
    other = store.create_session(title="other")["id"]
    store.append_event(other, "user.message", {"text": "100% done"})

    assert [e["id"] for e in store.search_events(sid, "100%")] == [
        literal_percent["id"],
        slash_text["id"],
    ]
    assert {e["id"] for e in store.search_events(sid, "a_b")} == {
        literal_underscore["id"],
        upper_underscore["id"],
    }
    assert [e["id"] for e in store.search_events(sid, "a_b", limit=1)] == [
        literal_underscore["id"]
    ]
    # search_events matches the raw event JSON, so a backslash in the payload
    # appears doubled there.  It must not be swallowed as an escape prefix,
    # and the query must still find both the `%` and `_` literals.
    assert [
        e["id"] for e in store.search_events(sid, "\\\\temp\\\\100%_x")
    ] == [slash_text["id"]]
    # Empty query keeps matching every event of the session in seq order.
    assert [e["id"] for e in store.search_events(sid, "", limit=3)] == [
        e["id"] for e in store.all_events(sid)
    ][:3]


def test_search_events_randomized_matches_literal_substring_reference(tmp_path: Path) -> None:
    rng = random.Random(20261223)
    alphabet = "abAB01%_\\中文 你好.-/xX"
    store, sid = _store(tmp_path)
    texts: list[str] = []
    for index in range(120):
        text = "".join(rng.choice(alphabet) for _ in range(rng.randint(1, 10)))
        texts.append(text)
        event_type = rng.choice(
            ["user.message", "assistant.message", "tool.result", "goal.updated"]
        )
        store.append_event(sid, event_type, {"text": text, "index": index})

    queries: list[str] = [
        "100%", "a_b", "\\", "\\\\", "%_", "_%", "A_B", "a\\b", "%%",
    ]
    for text in rng.sample(texts, 12):
        queries.append(text)
        if len(text) >= 2:
            start = rng.randrange(len(text))
            queries.append(text[start:start + rng.randint(1, min(4, len(text) - start))])
        queries.append(text.upper())
        queries.append(text.lower())
    for _ in range(80):
        queries.append(
            "".join(rng.choice(alphabet) for _ in range(rng.randint(0, 6)))
        )

    rows = _raw_search_rows(store.db_path, sid)
    for query in queries:
        for limit in (1, 2, 5, 50, 500):
            got = [event["id"] for event in store.search_events(sid, query, limit=limit)]
            assert got == _expected_search_ids(rows, query, limit), (
                query,
                limit,
            )


def test_terminal_run_event_picks_newest_terminal_across_types(tmp_path: Path) -> None:
    store, sid = _store(tmp_path)
    other = store.create_session(title="other")["id"]
    store.append_event(sid, "user.message", {"run_id": "r1", "text": "not terminal"})
    store.append_event(sid, "run.completed", {"run_id": "r0", "usage": {"total_tokens": 1}})
    store.append_event(sid, "run.completed", {"run_id": "r1", "usage": {"total_tokens": 2}})
    store.append_event(sid, "run.failed", {"run_id": "r1"})
    newest = store.append_event(sid, "run.interrupted", {"run_id": "r1", "reason": "x"})
    store.append_event(sid, "run.cancelled", {"run_id": "r2"})
    store.append_event(sid, "run.completed", {"nested": {"run_id": "r1"}})
    store.append_event(other, "run.completed", {"run_id": "r1"})

    # Duplicate terminal types for one run: the newest row of that type wins.
    older = store.append_event(sid, "run.failed", {"run_id": "dup", "attempt": 1})
    newer = store.append_event(sid, "run.failed", {"run_id": "dup", "attempt": 2})
    assert older["seq"] < newer["seq"]

    # Malformed and non-object payloads are skipped rather than crashing.
    conn = sqlite3.connect(store.db_path)
    try:
        with conn:
            seq = conn.execute(
                "SELECT COALESCE(MAX(seq), 0) + 1 FROM events WHERE session_id=?",
                (sid,),
            ).fetchone()[0]
            conn.execute(
                "INSERT INTO events(session_id, seq, id, type, data, created_at) "
                "VALUES(?,?,?,?,?,?)",
                (sid, seq, "evt_bad_json", "run.completed", "{not-json", "2026-12-23"),
            )
            conn.execute(
                "INSERT INTO events(session_id, seq, id, type, data, created_at) "
                "VALUES(?,?,?,?,?,?)",
                (sid, seq + 1, "evt_array", "run.completed", '["r1"]', "2026-12-23"),
            )
    finally:
        conn.close()

    events = store.all_events(sid)
    for run_id in ("r0", "r1", "r2", "dup", "missing"):
        expected = _expected_terminal(events, run_id)
        assert store.terminal_run_event(sid, run_id) == expected, run_id
    assert store.terminal_run_event(sid, "r1")["id"] == newest["id"]
    assert store.terminal_run_event(sid, "dup")["id"] == newer["id"]


def test_terminal_run_event_randomized_matches_reference(tmp_path: Path) -> None:
    rng = random.Random(20261223)
    terminal_choices = list(TERMINAL_TYPES)
    other_choices = [
        "user.message", "assistant.message", "tool.result",
        "goal.updated", "context.reminder",
    ]
    for case in range(6):
        store, sid = _store(tmp_path, f"terminal-{case}.sqlite3")
        for index in range(rng.randint(60, 120)):
            event_type = rng.choice(terminal_choices + other_choices)
            run_id = rng.choice(["r0", "r1", "r2", "r3", "R1", None])
            shape = rng.randrange(5)
            if shape == 0:
                payload: Any = {"run_id": run_id, "usage": {"total_tokens": index}}
            elif shape == 1:
                payload = {"run_id": run_id, "marker": index}
            elif shape == 2:
                payload = {"nested": {"run_id": run_id}, "index": index}
            elif shape == 3:
                payload = {"other": run_id, "text": f"r0-{index}"}
            else:
                payload = {"run_id": run_id, "text": "%_\\" * rng.randint(0, 3)}
            store.append_event(sid, event_type, payload)

        events = store.all_events(sid)
        for run_id in ("r0", "r1", "r2", "r3", "R1", "absent"):
            expected = _expected_terminal(events, run_id)
            assert store.terminal_run_event(sid, run_id) == expected, (case, run_id)


class _RecordingConnection:
    def __init__(self, inner: Any, statements: list[tuple[str, tuple[Any, ...]]]) -> None:
        self._inner = inner
        self._statements = statements

    def execute(self, sql: str, *args: Any) -> Any:
        self._statements.append((sql, args))
        return self._inner.execute(sql, *args)

    def close(self) -> Any:
        return self._inner.close()


def test_store_lookups_use_indexed_queries_without_session_scan(
    tmp_path: Path, monkeypatch: Any
) -> None:
    store, sid = _store(tmp_path)
    target = None
    for index in range(300):
        if index % 5 == 0:
            event_type = "run.completed"
            payload = {"run_id": f"r{index % 17}", "index": index}
        elif index % 5 == 1:
            event_type = "run.failed"
            payload = {"run_id": f"r{index % 17}", "index": index}
        elif index % 5 == 2:
            event_type = "assistant.message"
            payload = {"text": f"msg-{index}", "index": index}
        elif index % 5 == 3:
            event_type = "user.message"
            payload = {"text": f"needle 100%_{index}", "index": index}
        else:
            event_type = "tool.result"
            payload = {"content": f"out-{index}", "index": index}
        event = store.append_event(sid, event_type, payload)
        if index == 298:
            target = store.append_event(
                sid, "run.interrupted", {"run_id": "r_target", "index": index}
            )

    statements: list[tuple[str, tuple[Any, ...]]] = []
    real_connect = store_module.connect

    def recording_connect(path: Path) -> _RecordingConnection:
        return _RecordingConnection(real_connect(path), statements)

    monkeypatch.setattr(store_module, "connect", recording_connect)
    try:
        found = store.terminal_run_event(sid, "r_target")
        missing = store.terminal_run_event(sid, "r_never")
        searched = store.search_events(sid, "100%_", limit=3)
    finally:
        monkeypatch.setattr(store_module, "connect", real_connect)

    assert found == target
    assert missing is None
    assert [event["data"]["index"] for event in searched] == [3, 8, 13]

    event_selects = [(sql, args) for sql, args in statements if "FROM events" in sql]
    terminal_selects = [(sql, args) for sql, args in event_selects if "type=?" in sql]
    search_selects = [(sql, args) for sql, args in event_selects if "LIKE" in sql]
    assert len(terminal_selects) == 8, terminal_selects
    assert len(search_selects) == 1, search_selects
    assert "ESCAPE '\\'" in search_selects[0][0]
    assert "ORDER BY seq ASC" in search_selects[0][0]

    conn = sqlite3.connect(store.db_path)
    try:
        for sql, args in terminal_selects:
            assert "ORDER BY rowid DESC" in sql, sql
            plan = [
                str(row[3]) for row in conn.execute("EXPLAIN QUERY PLAN " + sql, *args)
            ]
            assert any("idx_events_session_type" in step for step in plan), (sql, plan)
            assert not any("idx_events_session_seq" in step for step in plan), (sql, plan)
            assert not any("TEMP B-TREE" in step for step in plan), (sql, plan)

        sql, args = search_selects[0]
        plan = [
            str(row[3]) for row in conn.execute("EXPLAIN QUERY PLAN " + sql, *args)
        ]
        assert any("idx_events_session_seq" in step for step in plan), plan
        assert not any("TEMP B-TREE" in step for step in plan), plan
    finally:
        conn.close()
