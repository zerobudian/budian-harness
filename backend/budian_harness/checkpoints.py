"""Durable run checkpoints and small per-session recovery policies.

The checkpoint is intentionally narrow: the runtime writes it before every
model request and before a tool batch, so a process crash can decide whether
there was a safe place to continue or whether the user must look first.
"""

from __future__ import annotations

import json
from typing import Any

from .db import connect
from .store import EventStore, utc_now

SAFE_PHASES = frozenset({"preparing", "model_request", "after_tool"})
TERMINAL_PHASES = frozenset({"completed", "failed", "cancelled", "interrupted"})
RECOVERY_POLICIES = frozenset({"resume", "ask", "off"})


def _loads(value: Any, fallback: Any) -> Any:
    if not isinstance(value, str):
        return fallback
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return fallback


def _row(row: Any) -> dict[str, Any]:
    data = dict(row)
    data["open_call_ids"] = _loads(data.get("open_call_ids"), [])
    data["plan_mode"] = bool(data.get("plan_mode"))
    return data


def save_checkpoint(
    store: EventStore,
    *,
    run_id: str,
    session_id: str,
    phase: str,
    last_event_seq: int | None = None,
    open_call_ids: list[str] | None = None,
    resume_count: int | None = None,
    plan_mode: bool | None = None,
    mode: str | None = None,
) -> dict[str, Any]:
    """Persist one checkpoint with a single connection/transaction round trip.

    The previous implementation opened two extra connections (read existing,
    write, read back). Everything now happens on one connection and the
    returned dict is built from the exact values written.
    """

    conn = connect(store.db_path)
    try:
        with conn:
            return _write_checkpoint(
                conn,
                run_id=run_id,
                session_id=session_id,
                phase=phase,
                last_event_seq=last_event_seq,
                open_call_ids=open_call_ids,
                resume_count=resume_count,
                plan_mode=plan_mode,
                mode=mode,
            )
    finally:
        conn.close()


def _write_checkpoint(
    conn: Any,
    *,
    run_id: str,
    session_id: str,
    phase: str,
    last_event_seq: int | None = None,
    open_call_ids: list[str] | None = None,
    resume_count: int | None = None,
    plan_mode: bool | None = None,
    mode: str | None = None,
) -> dict[str, Any]:
    """Write one checkpoint on a caller-owned connection (no commit/close).

    Used both by ``save_checkpoint`` and by EventStore's atomic
    event+checkpoint transaction. Selection/write logic and return shape are
    identical to the sequential path so callers cannot observe a difference.
    """

    updated_at = utc_now()
    row = conn.execute(
        "SELECT * FROM turn_checkpoints WHERE run_id=?", (run_id,)
    ).fetchone()
    existing = _row(row) if row is not None else {}
    if last_event_seq is not None:
        seq = int(last_event_seq)
    elif existing and existing.get("last_event_seq"):
        seq = int(existing["last_event_seq"])
    else:
        seq_row = conn.execute(
            "SELECT MAX(seq) AS seq FROM events WHERE session_id = ?",
            (session_id,),
        ).fetchone()
        seq = int(seq_row[0] or 0)
    open_ids = (
        [str(item) for item in open_call_ids]
        if open_call_ids is not None
        else list(existing.get("open_call_ids") or [])
    )
    open_ids_json = json.dumps(open_ids, ensure_ascii=False)
    resume_value = (
        int(existing.get("resume_count") if resume_count is None else resume_count)
        if existing
        else int(resume_count or 0)
    )
    plan_value = bool(existing.get("plan_mode") if plan_mode is None else plan_mode)
    mode_value = str(mode or existing.get("mode") or "approval")
    conn.execute(
        "INSERT INTO turn_checkpoints(run_id, session_id, phase, last_event_seq, "
        "open_call_ids, resume_count, plan_mode, mode, updated_at) "
        "VALUES(?,?,?,?,?,?,?,?,?) "
        "ON CONFLICT(run_id) DO UPDATE SET phase=excluded.phase, "
        "last_event_seq=excluded.last_event_seq, open_call_ids=excluded.open_call_ids, "
        "resume_count=excluded.resume_count, plan_mode=excluded.plan_mode, "
        "mode=excluded.mode, updated_at=excluded.updated_at",
        (
            run_id,
            session_id,
            phase,
            seq,
            open_ids_json,
            resume_value,
            int(plan_value),
            mode_value,
            updated_at,
        ),
    )
    return {
        "run_id": run_id,
        "session_id": session_id,
        "phase": phase,
        "last_event_seq": seq,
        "open_call_ids": open_ids,
        "resume_count": resume_value,
        "plan_mode": plan_value,
        "mode": mode_value,
        "updated_at": updated_at,
    }


def get_checkpoint(store: EventStore, run_id: str) -> dict[str, Any] | None:
    conn = connect(store.db_path)
    try:
        row = conn.execute(
            "SELECT * FROM turn_checkpoints WHERE run_id=?", (run_id,)
        ).fetchone()
    finally:
        conn.close()
    return _row(row) if row is not None else None


def latest_checkpoint(store: EventStore, session_id: str) -> dict[str, Any] | None:
    conn = connect(store.db_path)
    try:
        row = conn.execute(
            "SELECT c.*, r.status AS run_status, r.created_at AS run_created_at, "
            "r.started_at AS run_started_at, r.ended_at AS run_ended_at, "
            "r.error AS run_error "
            "FROM turn_checkpoints c JOIN runs r ON r.id = c.run_id "
            "WHERE c.session_id=? ORDER BY c.updated_at DESC, r.created_at DESC LIMIT 1",
            (session_id,),
        ).fetchone()
    finally:
        conn.close()
    if row is None:
        return None
    data = _row(row)
    data["run_status"] = row["run_status"]
    return data


def list_recoverable_checkpoints(store: EventStore) -> list[dict[str, Any]]:
    """Interrupted runs whose checkpoint has not already been handled."""

    conn = connect(store.db_path)
    try:
        rows = conn.execute(
            "SELECT c.*, r.status AS run_status, r.created_at AS run_created_at, "
            "r.started_at AS run_started_at, r.ended_at AS run_ended_at "
            "FROM turn_checkpoints c JOIN runs r ON r.id = c.run_id "
            "WHERE r.status='interrupted' "
            "AND c.phase NOT IN ('recovery_required','recovery_skipped','resumed','resumed_manual') "
            "ORDER BY c.updated_at ASC, c.run_id ASC"
        ).fetchall()
    finally:
        conn.close()
    return [_row(row) for row in rows]


def latest_interrupted_checkpoint(
    store: EventStore, session_id: str
) -> dict[str, Any] | None:
    """Newest checkpoint whose run is still marked interrupted for a session."""

    conn = connect(store.db_path)
    try:
        row = conn.execute(
            "SELECT c.*, r.status AS run_status, r.created_at AS run_created_at, "
            "r.started_at AS run_started_at, r.ended_at AS run_ended_at "
            "FROM turn_checkpoints c JOIN runs r ON r.id = c.run_id "
            "WHERE c.session_id=? AND r.status='interrupted' "
            "ORDER BY c.updated_at DESC, r.created_at DESC LIMIT 1",
            (session_id,),
        ).fetchone()
    finally:
        conn.close()
    return _row(row) if row is not None else None


def get_resume_policy(store: EventStore, session_id: str, *, default: str = "resume") -> str:
    conn = connect(store.db_path)
    try:
        row = conn.execute(
            "SELECT policy FROM resume_policies WHERE session_id=?", (session_id,)
        ).fetchone()
    finally:
        conn.close()
    if row is not None and row["policy"] in RECOVERY_POLICIES:
        return str(row["policy"])
    return default if default in RECOVERY_POLICIES else "resume"


def set_resume_policy(store: EventStore, session_id: str, policy: str) -> str:
    if policy not in RECOVERY_POLICIES:
        raise ValueError(f"unknown resume policy: {policy}")
    conn = connect(store.db_path)
    try:
        with conn:
            conn.execute(
                "INSERT INTO resume_policies(session_id, policy, updated_at) VALUES(?,?,?) "
                "ON CONFLICT(session_id) DO UPDATE SET policy=excluded.policy, "
                "updated_at=excluded.updated_at",
                (session_id, policy, utc_now()),
            )
    finally:
        conn.close()
    return policy


def reset_goal_arming_on_restart(store: EventStore) -> int:
    """A restart disarms goal continuations until new evidence arrives."""

    conn = connect(store.db_path)
    try:
        with conn:
            cursor = conn.execute(
                "UPDATE goal_continuations SET armed=0, updated_at=? WHERE armed != 0",
                (utc_now(),),
            )
            return int(cursor.rowcount or 0)
    finally:
        conn.close()


def get_goal_continuation(store: EventStore, session_id: str) -> dict[str, Any] | None:
    conn = connect(store.db_path)
    try:
        row = conn.execute(
            "SELECT * FROM goal_continuations WHERE session_id=?", (session_id,)
        ).fetchone()
    finally:
        conn.close()
    if row is None:
        return None
    data = dict(row)
    data["armed"] = bool(data.get("armed"))
    return data


def set_goal_continuation(
    store: EventStore,
    session_id: str,
    *,
    goal_id: str,
    revision: int,
    armed: bool,
    rounds: int,
    budget: int,
) -> dict[str, Any]:
    conn = connect(store.db_path)
    try:
        with conn:
            conn.execute(
                "INSERT INTO goal_continuations(session_id, goal_id, revision, armed, "
                "rounds, budget, updated_at) VALUES(?,?,?,?,?,?,?) "
                "ON CONFLICT(session_id) DO UPDATE SET goal_id=excluded.goal_id, "
                "revision=excluded.revision, armed=excluded.armed, rounds=excluded.rounds, "
                "budget=excluded.budget, updated_at=excluded.updated_at",
                (
                    session_id,
                    goal_id,
                    int(revision),
                    int(bool(armed)),
                    int(rounds),
                    int(budget),
                    utc_now(),
                ),
            )
    finally:
        conn.close()
    return get_goal_continuation(store, session_id) or {}


def clear_goal_continuation(store: EventStore, session_id: str) -> None:
    conn = connect(store.db_path)
    try:
        with conn:
            conn.execute("DELETE FROM goal_continuations WHERE session_id=?", (session_id,))
    finally:
        conn.close()
