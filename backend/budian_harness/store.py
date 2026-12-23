from __future__ import annotations

import inspect
import json
import threading
import weakref
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

from .db import connect, init_db
from .ids import new_id


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


# A run may only leave 'running' once. After run.completed is emitted the runtime
# still flushes injections / drains the queue / continues goals; if one of those
# raised, the run boundary used to rewrite the finished run as failed (two
# terminal events for one run). finish_run now refuses to leave a terminal state.
TERMINAL_RUN_STATUSES = frozenset({"completed", "failed", "cancelled", "interrupted"})


def is_terminal_run_status(status: Any) -> bool:
    return isinstance(status, str) and status in TERMINAL_RUN_STATUSES


def _loads(value: str | bytes | None) -> dict[str, Any]:
    if not value:
        return {}
    try:
        parsed = json.loads(value)
    except json.JSONDecodeError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _local_date(value: Any, offset_minutes: int) -> str | None:
    """UTC event timestamp → local calendar date for the requested UTC offset."""
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return (parsed.astimezone(timezone.utc) + timedelta(minutes=offset_minutes)).date().isoformat()


def repair_tool_call_pairs(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """给每个 assistant.tool_calls 补齐配对的 tool 消息。

    OAI/DeepSeek 都要求 tool_calls 之后必须有对应 tool 结果，否则整条请求 400。
    取消（Stop / kill_agent / 进程被杀）可能发生在 assistant.message(tool_calls)
    落库之后、tool.result 落库之前，而事件日志是 append-only，这个缺口会永久留在
    历史里——之后每次发送都会 400，会话彻底不能用。所以必须在投影层修复。
    """
    # Walk only the (rare) assistant messages that actually carry tool calls.
    # Plain user/assistant runs are copied with C-level slice/extend; the
    # previous element-by-element Python append loop dominated long-history
    # rebuilds even when the conversation had no tool calls at all.
    n = len(messages)
    out: list[dict[str, Any]] | None = None
    copied_until = 0
    index = 0
    while index < n:
        message = messages[index]
        calls = message.get("tool_calls") if message.get("role") == "assistant" else None
        if not calls:
            index += 1
            continue
        if out is None:
            out = []
        if copied_until < index:
            out.extend(messages[copied_until:index])
        out.append(message)
        cursor = index + 1
        answered: set[str] = set()
        while cursor < n and messages[cursor].get("role") == "tool":
            tool_message = messages[cursor]
            out.append(tool_message)
            tool_call_id = tool_message.get("tool_call_id")
            if isinstance(tool_call_id, str):
                answered.add(tool_call_id)
            cursor += 1
        for call in calls:
            call_id = call.get("id") if isinstance(call, dict) else None
            if isinstance(call_id, str) and call_id and call_id not in answered:
                out.append({
                    "role": "tool",
                    "tool_call_id": call_id,
                    "content": "[interrupted: no tool result was recorded]",
                })
        copied_until = cursor
        index = cursor
    if out is None:
        return list(messages)
    if copied_until < n:
        out.extend(messages[copied_until:])
    return out



def _map_provider_event(
    event_type: str,
    data: dict[str, Any],
    *,
    include_tool_meta: bool = False,
) -> dict[str, Any] | None:
    """Map one persisted event to a provider-facing message (stateless)."""
    if event_type == "context.reminder":
        text = data.get("text")
        if not (isinstance(text, str) and text):
            return None
        return {"role": "user", "content": text}

    if event_type == "user.message":
        # Slash-command feedback is rendered as a system note by the UI but is
        # not a user turn: never send it back to the model.
        if data.get("command_result"):
            return None
        text = data.get("text")
        if not (isinstance(text, str) and text):
            return None
        mentions = data.get("mentions")
        if isinstance(mentions, list) and mentions:
            blocks = []
            for mention in mentions:
                if not isinstance(mention, dict):
                    continue
                if mention.get("kind", "file") == "file":
                    # 与附件一致：文件引用只带路径，不回灌旧内容。
                    blocks.append(
                        "[引用 file " + str(mention.get("name", "")) + "]\n"
                        "[File reference] " + json.dumps(
                            {"name": mention.get("name", ""), "path": mention.get("path", "")},
                            ensure_ascii=True,
                        )
                    )
                else:
                    blocks.append(
                        f"[引用 {mention.get('kind', 'file')} {mention.get('name', '')}]\n"
                        f"{mention.get('content', '')}"
                    )
            if blocks:
                text = text + "\n\n" + "\n\n".join(blocks)
        item: dict[str, Any] = {"role": "user", "content": text}
        images = data.get("images")
        if isinstance(images, list) and images:
            item["images"] = [str(path) for path in images]
        return item

    if event_type == "assistant.message":
        text = data.get("text") or ""
        tool_calls = data.get("tool_calls")
        provider_state = data.get("provider_state")
        if not text and not tool_calls and not provider_state:
            return None
        item = {"role": "assistant", "content": text}
        reasoning = data.get("reasoning")
        if isinstance(reasoning, str) and reasoning:
            item["reasoning_content"] = reasoning
        if tool_calls:
            item["tool_calls"] = tool_calls
        if isinstance(provider_state, (dict, list)) and provider_state:
            item["provider_state"] = provider_state
        return item

    if event_type == "tool.result":
        tool_call_id = data.get("tool_call_id")
        content = data.get("content")
        if not isinstance(tool_call_id, str) or not tool_call_id:
            return None
        images = data.get("images")
        if isinstance(images, list) and images:
            from .media import build_content

            try:
                content = build_content(
                    content if isinstance(content, str) else "",
                    [Path(str(path)) for path in images],
                )
            except Exception:
                pass
        item = {
            "role": "tool",
            "tool_call_id": tool_call_id,
            "content": content if isinstance(content, (str, list)) else "",
        }
        if include_tool_meta and isinstance(content, str):
            from .context import SHELL_MODEL_VIEW_CHARS

            if len(content) > SHELL_MODEL_VIEW_CHARS:
                trace_id = data.get("trace_id")
                if isinstance(trace_id, str) and trace_id:
                    item["_trace_id"] = trace_id
                if isinstance(data.get("shell_meta"), dict):
                    item["_shell_meta"] = data["shell_meta"]
                if data.get("storage_truncated"):
                    item["_storage_truncated"] = True
        return item
    return None


class EventStore:
    """Append-only session event log plus small projections.

    SQLite is the source of truth. Every user message, model message, run
    transition and (later) tool call keeps its original order and durable ID.
    """

    def __init__(self, db_path: Path):
        self.db_path = db_path
        init_db(db_path)
        self._write_lock = threading.Lock()
        # 追加事件时同步通知（Runtime 用它给 EventBus 更新持久化水位）。直接写
        # store 的路径（指令、定时触发、会话创建）不经过 bus.publish，若不在
        # 这里广播，transient 的 anchor_seq 会滞后，重连回放后误丢新事件。
        # 存弱引用：共享 store 的旧 Runtime 被丢弃后，其 EventBus 不应被 store 钉住。
        self._event_listeners: list[weakref.ReferenceType[Any]] = []

    def add_event_listener(self, listener: Callable[[str, int], None]) -> None:
        """注册落库监听。用弱引用保存，调用方必须持有 listener 的强引用。"""
        try:
            ref: weakref.ReferenceType[Any]
            ref = weakref.WeakMethod(listener) if inspect.ismethod(listener) else weakref.ref(listener)
        except TypeError:
            return
        self._event_listeners.append(ref)

    def _notify_event_listeners(self, session_id: str, seq: int) -> None:
        stale: list[weakref.ReferenceType[Any]] = []
        for ref in list(self._event_listeners):
            listener = ref()
            if listener is None:
                stale.append(ref)
                continue
            try:
                listener(session_id, seq)
            except Exception:  # noqa: BLE001 - 监听器失败不能影响事件落库
                pass
        for ref in stale:
            try:
                self._event_listeners.remove(ref)
            except ValueError:
                pass

    # -- sessions ---------------------------------------------------------
    def create_session(
        self,
        *,
        title: str = "",
        workspace: str | None = None,
        model: str | None = None,
        effort: str | None = None,
        mode: str = "approval",
        session_id: str | None = None,
        parent_session_id: str | None = None,
        agent_name: str | None = None,
        agent_permission: str | None = None,
        agent_status: str | None = None,
        project_id: str | None = None,
        project_workspace_id: str | None = None,
        run_location: str = "current",
    ) -> dict[str, Any]:
        session_id = session_id or new_id("ses")
        now = utc_now()
        conn = connect(self.db_path)
        try:
            with conn:
                conn.execute(
                    "INSERT INTO sessions(id, title, workspace, model, effort, mode, created_at, updated_at, "
                    "parent_session_id, agent_name, agent_permission, agent_status, "
                    "project_id, project_workspace_id, run_location) "
                    "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        session_id, title, workspace, model, effort, mode, now, now,
                        parent_session_id, agent_name, agent_permission, agent_status,
                        project_id, project_workspace_id, run_location,
                    ),
                )
        finally:
            conn.close()
        self.append_event(session_id, "session.created", {
            "title": title,
            "workspace": workspace,
            "model": model,
            "effort": effort,
            "mode": mode,
            "project_id": project_id,
            "project_workspace_id": project_workspace_id,
            "run_location": run_location,
        })
        return self.get_session(session_id)  # type: ignore[return-value]

    def events_of_type(self, session_id: str, event_type: str, limit: int = 200) -> list[dict[str, Any]]:
        """Newest-first events of one type (index-only, avoids loading the whole log).

        Ordering by ``rowid DESC`` instead of ``seq DESC`` lets SQLite walk the
        ``(session_id, type)`` index backwards and stop after ``LIMIT`` rows.
        Events are append-only and ``seq`` is assigned as ``MAX(seq)+1`` in the
        same insert transaction, so per-session rowid order always equals seq
        order.  Ordering by ``seq`` forced the planner onto
        ``idx_events_session_seq`` and scanned the entire session history
        backwards whenever the requested type was absent or rare (the common
        case for ``goal.updated`` / directive / experience lookups).
        """
        conn = connect(self.db_path)
        try:
            rows = conn.execute(
                "SELECT id, session_id, seq, type, data, created_at FROM events "
                "WHERE session_id = ? AND type = ? ORDER BY rowid DESC LIMIT ?",
                (session_id, event_type, int(limit)),
            ).fetchall()
        finally:
            conn.close()
        result = []
        for row in rows:
            item = dict(row)
            try:
                item["data"] = json.loads(item["data"])
            except (TypeError, ValueError):
                item["data"] = {}
            result.append(item)
        return result

    def event_data_since(self, session_id: str, after_seq: int) -> list[tuple[int, str]]:
        """(seq, data) for events newer than ``after_seq``, excluding compaction markers."""
        conn = connect(self.db_path)
        try:
            rows = conn.execute(
                "SELECT seq, data FROM events WHERE session_id = ? AND seq > ? "
                "AND type != 'context.compacted' ORDER BY seq ASC",
                (session_id, int(after_seq)),
            ).fetchall()
        finally:
            conn.close()
        return [(int(row["seq"]), row["data"]) for row in rows]

    def last_event_seq(self, session_id: str) -> int:
        """Newest event seq for a session (0 when empty). Cheap: index-only."""
        conn = connect(self.db_path)
        try:
            row = conn.execute(
                "SELECT MAX(seq) AS seq FROM events WHERE session_id = ?", (session_id,)
            ).fetchone()
            return int(row["seq"] or 0)
        finally:
            conn.close()

    def get_session(self, session_id: str) -> dict[str, Any] | None:
        conn = connect(self.db_path)
        try:
            row = conn.execute("SELECT * FROM sessions WHERE id=?", (session_id,)).fetchone()
        finally:
            conn.close()
        return dict(row) if row else None

    def list_sessions(self, *, include_archived: bool = False) -> list[dict[str, Any]]:
        conn = connect(self.db_path)
        try:
            where = "" if include_archived else "WHERE archived=0"
            rows = conn.execute(
                f"SELECT * FROM sessions {where} ORDER BY pinned DESC, updated_at DESC"
            ).fetchall()
        finally:
            conn.close()
        return [dict(row) for row in rows]

    def update_session(self, session_id: str, **fields: Any) -> dict[str, Any] | None:
        allowed = {
            "title", "workspace", "model", "effort", "mode", "archived", "pinned",
            "agent_status", "project_id", "project_workspace_id", "run_location",
        }
        updates = {key: value for key, value in fields.items() if key in allowed}
        if not updates:
            return self.get_session(session_id)
        updates["updated_at"] = utc_now()
        assignments = ", ".join(f"{key}=?" for key in updates)
        conn = connect(self.db_path)
        try:
            with conn:
                conn.execute(
                    f"UPDATE sessions SET {assignments} WHERE id=?",
                    (*updates.values(), session_id),
                )
        finally:
            conn.close()
        return self.get_session(session_id)

    # -- events -----------------------------------------------------------
    def insert_event(
        self,
        conn: Any,
        session_id: str,
        event_type: str,
        data: dict[str, Any],
    ) -> dict[str, Any]:
        """Insert one event on an already-open write transaction.

        The caller must hold :meth:`write_transaction`'s lock/transaction.
        Listeners are not notified here; call :meth:`notify_event` after the
        transaction commits.
        """
        event_id = new_id("evt")
        created_at = utc_now()
        row = conn.execute(
            "SELECT COALESCE(MAX(seq), 0) AS seq FROM events WHERE session_id=?",
            (session_id,),
        ).fetchone()
        seq = int(row["seq"]) + 1
        conn.execute(
            "INSERT INTO events(session_id, seq, id, type, data, created_at) VALUES(?,?,?,?,?,?)",
            (session_id, seq, event_id, event_type, json.dumps(data, ensure_ascii=False), created_at),
        )
        conn.execute("UPDATE sessions SET updated_at=? WHERE id=?", (created_at, session_id))
        return {
            "id": event_id,
            "session_id": session_id,
            "seq": seq,
            "type": event_type,
            "data": data,
            "created_at": created_at,
        }

    @contextmanager
    def write_transaction(self):
        """Serialize a write transaction with event appends and other writers.

        Yields a connection inside ``BEGIN IMMEDIATE`` while holding the
        store's write lock.  Use :meth:`insert_event` on the connection so a
        state change and its audit event commit (or roll back) atomically.
        """
        with self._write_lock:
            conn = connect(self.db_path)
            try:
                conn.execute("BEGIN IMMEDIATE")
                yield conn
                conn.execute("COMMIT")
            except BaseException:
                try:
                    conn.rollback()
                except Exception:
                    pass
                raise
            finally:
                conn.close()

    def notify_event(self, event: dict[str, Any]) -> None:
        """Notify listeners for a committed event returned by ``insert_event``."""
        session_id = event.get("session_id")
        seq = event.get("seq")
        if isinstance(session_id, str) and isinstance(seq, int):
            self._notify_event_listeners(session_id, seq)

    def append_event(self, session_id: str, event_type: str, data: dict[str, Any]) -> dict[str, Any]:
        with self.write_transaction() as conn:
            event = self.insert_event(conn, session_id, event_type, data)
        self.notify_event(event)
        return event

    def append_event_with_checkpoint(
        self,
        session_id: str,
        event_type: str,
        data: dict[str, Any],
        *,
        checkpoint: dict[str, Any],
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        """Append one event and upsert one checkpoint in the same transaction.

        Both writes commit or roll back together, avoiding a crash window
        between an adjacent event and its recovery checkpoint while keeping
        their resulting rows identical to sequential ``append_event`` +
        ``save_checkpoint`` calls.
        """

        events, saved_checkpoint = self.append_events_with_checkpoint(
            session_id, [(event_type, data)], checkpoint=checkpoint,
        )
        return events[0], saved_checkpoint

    def append_events_with_checkpoint(
        self,
        session_id: str,
        events: list[tuple[str, dict[str, Any]]],
        *,
        checkpoint: dict[str, Any],
    ) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        """Append ordered events and one checkpoint in a single transaction."""

        if not events:
            raise ValueError("events must not be empty")
        if checkpoint.get("session_id") != session_id:
            raise ValueError("checkpoint session_id must match event session_id")
        written: list[dict[str, Any]] = []
        with self._write_lock:
            conn = connect(self.db_path)
            try:
                conn.execute("BEGIN IMMEDIATE")
                row = conn.execute(
                    "SELECT COALESCE(MAX(seq), 0) AS seq FROM events WHERE session_id=?",
                    (session_id,),
                ).fetchone()
                seq = int(row["seq"])
                created_at = ""
                for event_type, data in events:
                    seq += 1
                    event_id = new_id("evt")
                    created_at = utc_now()
                    conn.execute(
                        "INSERT INTO events(session_id, seq, id, type, data, created_at) VALUES(?,?,?,?,?,?)",
                        (session_id, seq, event_id, event_type, json.dumps(data, ensure_ascii=False), created_at),
                    )
                    written.append({
                        "id": event_id,
                        "session_id": session_id,
                        "seq": seq,
                        "type": event_type,
                        "data": data,
                        "created_at": created_at,
                    })
                conn.execute("UPDATE sessions SET updated_at=? WHERE id=?", (created_at, session_id))
                from .checkpoints import _write_checkpoint

                saved_checkpoint = _write_checkpoint(conn, **checkpoint)
                conn.execute("COMMIT")
            except Exception:
                try:
                    conn.rollback()
                except Exception:
                    pass
                raise
            finally:
                conn.close()
        for event in written:
            self._notify_event_listeners(session_id, event["seq"])
        return written, saved_checkpoint

    def list_events(self, session_id: str, *, after_seq: int = 0, limit: int = 500) -> list[dict[str, Any]]:
        limit = max(1, min(limit, 2000))
        conn = connect(self.db_path)
        try:
            rows = conn.execute(
                "SELECT * FROM events WHERE session_id=? AND seq>? ORDER BY seq ASC LIMIT ?",
                (session_id, after_seq, limit),
            ).fetchall()
        finally:
            conn.close()
        return [
            {
                "id": row["id"],
                "session_id": row["session_id"],
                "seq": row["seq"],
                "type": row["type"],
                "data": _loads(row["data"]),
                "created_at": row["created_at"],
            }
            for row in rows
        ]

    def all_events(self, session_id: str) -> list[dict[str, Any]]:
        conn = connect(self.db_path)
        try:
            rows = conn.execute(
                "SELECT * FROM events WHERE session_id=? ORDER BY seq ASC",
                (session_id,),
            ).fetchall()
        finally:
            conn.close()
        return [
            {
                "id": row["id"],
                "session_id": row["session_id"],
                "seq": row["seq"],
                "type": row["type"],
                "data": _loads(row["data"]),
                "created_at": row["created_at"],
            }
            for row in rows
        ]

    def last_seq(self, session_id: str) -> int:
        conn = connect(self.db_path)
        try:
            row = conn.execute(
                "SELECT COALESCE(MAX(seq), 0) AS seq FROM events WHERE session_id=?",
                (session_id,),
            ).fetchone()
        finally:
            conn.close()
        return int(row["seq"])

    def terminal_run_event(self, session_id: str, run_id: str) -> dict[str, Any] | None:
        """Already-persisted terminal event for a run (crash reconciliation helper).

        Each terminal type is probed newest-first through the
        ``(session_id, type)`` index using ``rowid DESC`` (the same append-only
        invariant as :meth:`events_of_type`).  The first match of each type
        stops that probe, then the newest match across types wins.  The old
        ``ORDER BY seq DESC`` query walked ``idx_events_session_seq`` backwards
        over every event of the session and fetched all terminal rows before
        filtering ``run_id`` in Python.
        """
        best: dict[str, Any] | None = None
        conn = connect(self.db_path)
        try:
            for event_type in (
                "run.completed",
                "run.failed",
                "run.cancelled",
                "run.interrupted",
            ):
                rows = conn.execute(
                    "SELECT * FROM events WHERE session_id=? AND type=? "
                    "ORDER BY rowid DESC",
                    (session_id, event_type),
                )
                try:
                    for row in rows:
                        data = _loads(row["data"])
                        if data.get("run_id") != run_id:
                            continue
                        if best is None or int(row["seq"]) > int(best["seq"]):
                            best = {
                                "id": row["id"],
                                "session_id": row["session_id"],
                                "seq": row["seq"],
                                "type": row["type"],
                                "data": data,
                                "created_at": row["created_at"],
                            }
                        break
                finally:
                    rows.close()
        finally:
            conn.close()
        return best

    # -- schedules --------------------------------------------------------
    _SCHEDULE_FIELDS = {
        "title", "prompt", "kind", "interval_seconds", "interval_hours", "at_time",
        "at_minute", "days",
        "session_id", "workspace", "model", "effort", "enabled",
        "next_run_at", "last_run_at", "last_event_seq",
    }

    def create_schedule(
        self,
        *,
        title: str,
        prompt: str,
        kind: str,
        next_run_at: str,
        interval_seconds: int | None = None,
        interval_hours: int | None = None,
        at_time: str | None = None,
        at_minute: int | None = None,
        days: str = "",
        session_id: str | None = None,
        workspace: str | None = None,
        model: str | None = None,
        effort: str | None = None,
        schedule_id: str | None = None,
    ) -> dict[str, Any]:
        schedule_id = schedule_id or new_id("sch")
        now = utc_now()
        conn = connect(self.db_path)
        try:
            with conn:
                conn.execute(
                    "INSERT INTO schedules(id,title,prompt,kind,interval_seconds,interval_hours,"
                    "at_time,at_minute,days,"
                    "session_id,workspace,model,effort,enabled,created_at,updated_at,next_run_at,"
                    "last_run_at,last_event_seq) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        schedule_id, title, prompt, kind, interval_seconds, interval_hours,
                        at_time, at_minute, days,
                        session_id, workspace, model, effort, 1, now, now, next_run_at,
                        None, 0,
                    ),
                )
        finally:
            conn.close()
        return self.get_schedule(schedule_id) or {}

    def get_schedule(self, schedule_id: str) -> dict[str, Any] | None:
        conn = connect(self.db_path)
        try:
            row = conn.execute("SELECT * FROM schedules WHERE id=?", (schedule_id,)).fetchone()
        finally:
            conn.close()
        return dict(row) if row else None

    def list_schedules(self) -> list[dict[str, Any]]:
        conn = connect(self.db_path)
        try:
            rows = conn.execute(
                "SELECT * FROM schedules ORDER BY enabled DESC, next_run_at ASC"
            ).fetchall()
        finally:
            conn.close()
        return [dict(row) for row in rows]

    def update_schedule(self, schedule_id: str, **fields: Any) -> dict[str, Any] | None:
        updates = {key: value for key, value in fields.items() if key in self._SCHEDULE_FIELDS}
        if updates:
            updates["updated_at"] = utc_now()
            assignments = ", ".join(f"{key}=?" for key in updates)
            conn = connect(self.db_path)
            try:
                with conn:
                    conn.execute(
                        f"UPDATE schedules SET {assignments} WHERE id=?",
                        (*updates.values(), schedule_id),
                    )
            finally:
                conn.close()
        return self.get_schedule(schedule_id)

    def delete_schedule(self, schedule_id: str) -> bool:
        conn = connect(self.db_path)
        try:
            with conn:
                row = conn.execute("DELETE FROM schedules WHERE id=?", (schedule_id,))
                return row.rowcount > 0
        finally:
            conn.close()

    def due_schedules(self, now_iso: str, limit: int = 20) -> list[dict[str, Any]]:
        conn = connect(self.db_path)
        try:
            rows = conn.execute(
                "SELECT * FROM schedules WHERE enabled=1 AND next_run_at<=? "
                "ORDER BY next_run_at ASC LIMIT ?",
                (now_iso, max(1, int(limit))),
            ).fetchall()
        finally:
            conn.close()
        return [dict(row) for row in rows]

    # -- runs -------------------------------------------------------------
    def list_runs(self, status: str | None = None) -> list[dict[str, Any]]:
        """All runs, optionally filtered by status (used for startup reconciliation)."""
        conn = connect(self.db_path)
        try:
            if status is None:
                rows = conn.execute("SELECT id FROM runs ORDER BY created_at").fetchall()
            else:
                rows = conn.execute(
                    "SELECT id FROM runs WHERE status=? ORDER BY created_at", (status,)
                ).fetchall()
        finally:
            conn.close()
        return [run for row in rows if (run := self.get_run(row["id"])) is not None]

    def session_runs(self, session_id: str) -> list[dict[str, Any]]:
        """Runs belonging to one session, oldest first (agent usage accounting)."""
        conn = connect(self.db_path)
        try:
            rows = conn.execute(
                "SELECT id FROM runs WHERE session_id=? ORDER BY created_at",
                (session_id,),
            ).fetchall()
        finally:
            conn.close()
        return [run for row in rows if (run := self.get_run(row["id"])) is not None]

    def create_run(self, session_id: str, *, model: str | None, effort: str | None) -> dict[str, Any]:
        run_id = new_id("run")
        now = utc_now()
        conn = connect(self.db_path)
        try:
            with conn:
                conn.execute(
                    "INSERT INTO runs(id, session_id, status, model, effort, created_at, started_at) "
                    "VALUES(?,?,?,?,?,?,?)",
                    (run_id, session_id, "running", model, effort, now, now),
                )
        finally:
            conn.close()
        return self.get_run(run_id)  # type: ignore[return-value]

    def get_run(self, run_id: str) -> dict[str, Any] | None:
        conn = connect(self.db_path)
        try:
            row = conn.execute("SELECT * FROM runs WHERE id=?", (run_id,)).fetchone()
        finally:
            conn.close()
        if not row:
            return None
        run = dict(row)
        run["usage"] = _loads(run.get("usage"))
        return run

    def active_run(self, session_id: str) -> dict[str, Any] | None:
        conn = connect(self.db_path)
        try:
            row = conn.execute(
                "SELECT * FROM runs WHERE session_id=? AND status='running' ORDER BY created_at DESC LIMIT 1",
                (session_id,),
            ).fetchone()
        finally:
            conn.close()
        return self.get_run(row["id"]) if row else None

    def finish_run(
        self,
        run_id: str,
        *,
        status: str,
        usage: dict[str, Any] | None = None,
        error: str | None = None,
    ) -> dict[str, Any] | None:
        """Transition a run to a terminal status at most once.

        Terminal runs are immutable: a late failure handler (or startup
        reconciliation racing a just-finished run) gets the existing row back
        unchanged instead of overwriting the real outcome.
        """
        conn = connect(self.db_path)
        try:
            with conn:
                conn.execute(
                    "UPDATE runs SET status=?, usage=?, error=?, ended_at=? "
                    "WHERE id=? AND status NOT IN ('completed','failed','cancelled','interrupted')",
                    (status, json.dumps(usage or {}, ensure_ascii=False), error, utc_now(), run_id),
                )
        finally:
            conn.close()
        return self.get_run(run_id)

    # -- projections ------------------------------------------------------
    def _local_token_usage_records(self) -> list[dict[str, Any]]:
        """One record per model step, matching ``local_token_usage``'s counting rule."""
        records: dict[tuple[str, int], dict[str, Any]] = {}
        conn = connect(self.db_path)
        try:
            run_models = {
                row["id"]: row["model"]
                for row in conn.execute("SELECT id, model FROM runs")
            }
            rows = conn.execute(
                "SELECT CAST(data AS BLOB) AS data, created_at FROM events "
                "WHERE type='assistant.message' ORDER BY rowid"
            )
            for row in rows:
                try:
                    data = _loads(row["data"])
                except (ValueError, RecursionError):
                    # Skip payloads that cannot be decoded, not the whole history.
                    continue
                run_id, step = data.get("run_id"), data.get("step")
                if not isinstance(run_id, str) or not run_id.strip():
                    continue
                if type(step) is not int or step < 1:
                    continue
                usage = data.get("usage")
                if not isinstance(usage, dict) or usage.get("billing_source") == "mock":
                    continue
                tokens = usage.get("total_tokens")
                has_total = type(tokens) is int and tokens >= 0
                if not has_total:
                    prompt, completion = usage.get("prompt_tokens"), usage.get("completion_tokens")
                    if type(prompt) is not int or type(completion) is not int:
                        continue
                    if prompt < 0 or completion < 0:
                        continue
                    tokens = prompt + completion

                model = data.get("model")
                if not isinstance(model, str) or not model.strip():
                    model = run_models.get(run_id)
                key = (run_id, step)
                previous = records.get(key)
                # Prefer an explicit total even if a fallback was recorded earlier.
                if previous is None or (has_total and not previous["has_total"]):
                    records[key] = {
                        "run_id": run_id,
                        "step": step,
                        "usage": usage,
                        "total_tokens": tokens,
                        "has_total": has_total,
                        "model": model.strip() if isinstance(model, str) and model.strip() else None,
                        "created_at": row["created_at"],
                    }
        finally:
            conn.close()
        return list(records.values())

    def local_token_usage(self) -> dict[str, int]:
        """Count recorded provider usage once per model step across all sessions."""
        records = self._local_token_usage_records()
        return {
            "total_tokens": sum(record["total_tokens"] for record in records),
            "counted_steps": len(records),
        }

    def local_token_usage_details(self, tz_offset_minutes: int = 0) -> dict[str, Any]:
        """Global local usage summary plus local-day and per-model breakdowns."""
        from .session_stats import _usage_numbers

        offset = max(-840, min(840, int(tz_offset_minutes)))
        records = self._local_token_usage_records()
        summary: dict[str, Any] = {
            "total_tokens": 0,
            "input_tokens": 0,
            "output_tokens": 0,
            "cached_tokens": 0,
            "counted_steps": 0,
        }
        daily: dict[str, dict[str, Any]] = {}
        models: dict[str, dict[str, Any]] = {}

        for record in records:
            numbers = _usage_numbers(record["usage"])
            total_tokens = int(record["total_tokens"])
            input_tokens = max(0, int(numbers["input_tokens"]))
            output_tokens = max(0, int(numbers["output_tokens"]))
            cached_tokens = max(0, int(numbers["cached_tokens"]))
            model = record["model"] or ""
            day = _local_date(record["created_at"], offset)

            summary["total_tokens"] += total_tokens
            summary["input_tokens"] += input_tokens
            summary["output_tokens"] += output_tokens
            summary["cached_tokens"] += cached_tokens
            summary["counted_steps"] += 1

            if day is not None:
                bucket = daily.setdefault(day, {
                    "date": day,
                    "total_tokens": 0,
                    "input_tokens": 0,
                    "output_tokens": 0,
                    "cached_tokens": 0,
                    "counted_steps": 0,
                })
                bucket["total_tokens"] += total_tokens
                bucket["input_tokens"] += input_tokens
                bucket["output_tokens"] += output_tokens
                bucket["cached_tokens"] += cached_tokens
                bucket["counted_steps"] += 1

            bucket = models.setdefault(model, {
                "model": model,
                "total_tokens": 0,
                "input_tokens": 0,
                "output_tokens": 0,
                "cached_tokens": 0,
                "counted_steps": 0,
            })
            bucket["total_tokens"] += total_tokens
            bucket["input_tokens"] += input_tokens
            bucket["output_tokens"] += output_tokens
            bucket["cached_tokens"] += cached_tokens
            bucket["counted_steps"] += 1

        def finish(bucket: dict[str, Any]) -> dict[str, Any]:
            cached = bucket["cached_tokens"]
            entered = bucket["input_tokens"]
            bucket["cache_hit_rate"] = round(cached / entered, 4) if entered else 0.0
            return bucket

        finish(summary)
        for bucket in daily.values():
            finish(bucket)
        for bucket in models.values():
            finish(bucket)

        day_rows = [daily[day] for day in sorted(daily)]
        model_rows = sorted(
            models.values(),
            key=lambda item: (-item["total_tokens"], item["model"]),
        )
        return {
            **summary,
            "first_date": day_rows[0]["date"] if day_rows else None,
            "last_date": day_rows[-1]["date"] if day_rows else None,
            "daily": day_rows,
            "models": model_rows,
        }

    def list_children(self, parent_session_id: str) -> list[dict[str, Any]]:
        conn = connect(self.db_path)
        try:
            rows = conn.execute(
                "SELECT * FROM sessions WHERE parent_session_id=? ORDER BY created_at ASC",
                (parent_session_id,),
            ).fetchall()
        finally:
            conn.close()
        return [dict(row) for row in rows]

    def count_active_children(self, parent_session_id: str) -> int:
        conn = connect(self.db_path)
        try:
            row = conn.execute(
                "SELECT COUNT(DISTINCT sessions.id) AS count FROM sessions "
                "JOIN runs ON runs.session_id=sessions.id "
                "WHERE sessions.parent_session_id=? AND runs.status='running'",
                (parent_session_id,),
            ).fetchone()
        finally:
            conn.close()
        return int(row["count"] or 0)

    def count_active_descendants(self, root_session_id: str) -> int:
        """Count running subagents anywhere below ``root_session_id``.

        ``count_active_children`` only sees direct children; nested agents
        must share the same team concurrency budget as their root.
        """

        conn = connect(self.db_path)
        try:
            row = conn.execute(
                "WITH RECURSIVE descendants(id) AS ("
                "SELECT id FROM sessions WHERE parent_session_id=? "
                "UNION "
                "SELECT sessions.id FROM sessions "
                "JOIN descendants ON sessions.parent_session_id=descendants.id"
                ") "
                "SELECT COUNT(DISTINCT sessions.id) AS count FROM sessions "
                "JOIN descendants ON descendants.id=sessions.id "
                "LEFT JOIN runs ON runs.session_id=sessions.id "
                "AND runs.status='running' "
                "WHERE runs.id IS NOT NULL OR sessions.agent_status='running'",
                (root_session_id,),
            ).fetchone()
        finally:
            conn.close()
        return int(row["count"] or 0)

    def provider_messages(self, session_id: str) -> list[dict[str, Any]]:
        """Ordered model-visible turns, including tool calls and tool results.

        DeepSeek 官方要求：带 tools 的请求必须完整回传历史 assistant 的
        reasoning_content（含未发生工具调用的轮次），否则 API 返回 400。
        runtime 落库完整 reasoning，此处一并重建。
        """
        items, _ = self.provider_messages_since(session_id, 0)
        return repair_tool_call_pairs(items)

    def provider_messages_since(
        self,
        session_id: str,
        after_seq: int,
        *,
        include_reminders: bool = False,
        include_tool_meta: bool = False,
    ) -> tuple[list[dict[str, Any]], int]:
        """Model-visible turns with an event seq > ``after_seq`` (incremental).

        Synthetic ``context.reminder`` messages are only included when the
        runtime asks for the provider history (``include_reminders=True``);
        the public ``provider_messages`` view keeps excluding them.
        """
        event_types = ["user.message", "assistant.message", "tool.result"]
        if include_reminders:
            event_types.append("context.reminder")
        placeholders = ",".join("?" for _ in event_types)
        conn = connect(self.db_path)
        try:
            rows = conn.execute(
                "SELECT seq, type, data FROM events "
                "WHERE session_id=? AND seq > ? "
                f"AND type IN ({placeholders}) "
                "ORDER BY seq ASC",
                (session_id, int(after_seq), *event_types),
            ).fetchall()
        finally:
            conn.close()
        items: list[dict[str, Any]] = []
        last_seq = int(after_seq)
        for row in rows:
            last_seq = max(last_seq, int(row["seq"]))
            item = _map_provider_event(
                row["type"],
                _loads(row["data"]),
                include_tool_meta=include_tool_meta,
            )
            if item is not None:
                items.append(item)
        return items, last_seq

    def reconcile_sent_queue(self, *, grace_seconds: float = 120.0) -> list[dict[str, Any]]:
        """把"标记为 sent 但从未变成 user.message"的队列行收尾为 failed。

        队列的 pop→建 run 交接本来就不原子（queue.py 文档已写明）：进程在两步之间被杀，
        这一行会永远停在 sent，用户既看不到也没收到任何提示 —— 消息静默消失。

        判定"已投递"改为精确匹配，禁止再 LIKE 猜测（相似文本/通配符会掩盖真丢失）：
        1. 投递路径会在 user.message.data 写入 ``queue_id``，优先按 queue_id 精确匹配；
        2. 老数据没有 queue_id，退回 ``user.message.data.text`` 与队列文本**精确相等**。

        ``grace_seconds`` 为兼容保留参数（当前启动对账仍立即执行）。
        """
        conn = connect(self.db_path)
        try:
            rows = conn.execute(
                "SELECT id, session_id, text, created_at FROM queue_messages WHERE status='sent'"
            ).fetchall()
            payload_cache: dict[str, list[dict[str, Any]]] = {}
            claimed: dict[str, set[int]] = {}
            lost: list[dict[str, Any]] = []
            for row in rows:
                session_id = row["session_id"]
                text = row["text"]
                payloads = payload_cache.get(session_id)
                if payloads is None:
                    payloads = []
                    for event in conn.execute(
                        "SELECT data FROM events WHERE session_id=? AND type='user.message'",
                        (session_id,),
                    ).fetchall():
                        try:
                            payload = _loads(event["data"])
                        except (TypeError, ValueError):
                            continue
                        if isinstance(payload, dict):
                            payloads.append(payload)
                    payload_cache[session_id] = payloads
                delivered = any(
                    payload.get("queue_id") == row["id"] for payload in payloads
                )
                if not delivered and text:
                    # 老消息没有 queue_id 时才允许「文本精确相等」回退；按消息逐条
                    # 排除已有 queue_id 的新消息，而不是因为会话里出现过 queue_id
                    # 就全局关闭回退（否则更早的老 sent 行会被误判失败）。一条历史
                    # 消息最多认领一条队列行，避免重复文本把后面的行误判为已投递。
                    taken = claimed.setdefault(session_id, set())
                    for index, payload in enumerate(payloads):
                        if index in taken or payload.get("queue_id"):
                            continue
                        if payload.get("text") == text:
                            taken.add(index)
                            delivered = True
                            break
                if delivered:
                    continue
                with conn:
                    conn.execute(
                        "UPDATE queue_messages SET status='failed', error=? "
                        "WHERE id=? AND status='sent'",
                        ("delivery interrupted by restart", row["id"]),
                    )
                lost.append({
                    "id": row["id"],
                    "session_id": session_id,
                    "text": text[:200],
                    "error": "delivery interrupted by restart",
                })
            return lost
        finally:
            conn.close()

    def undelivered_injections(self) -> list[dict[str, Any]]:
        """崩溃恢复账本：已入队（injection.queued）但未投递（无 delivered 标记）的注入。"""
        conn = connect(self.db_path)
        try:
            queued = conn.execute(
                "SELECT session_id, data FROM events WHERE type='injection.queued' ORDER BY seq ASC"
            ).fetchall()
            delivered: set[str] = set()
            for row in conn.execute(
                "SELECT data FROM events WHERE type='injection.delivered'"
            ).fetchall():
                data = _loads(row["data"])
                if isinstance(data.get("injection_id"), str):
                    delivered.add(data["injection_id"])
            out: list[dict[str, Any]] = []
            for row in queued:
                data = _loads(row["data"])
                if not isinstance(data, dict):
                    continue
                injection_id = data.get("injection_id")
                if not isinstance(injection_id, str) or injection_id in delivered:
                    continue
                out.append({
                    "session_id": row["session_id"],
                    "injection_id": injection_id,
                    "source": data.get("source"),
                    "text": data.get("text"),
                })
            return out
        finally:
            conn.close()

    def remember_tool(self, session_id: str, tool: str) -> None:
        conn = connect(self.db_path)
        try:
            with conn:
                conn.execute(
                    "INSERT INTO auto_approvals(session_id, tool, created_at) VALUES(?,?,?) "
                    "ON CONFLICT(session_id, tool) DO NOTHING",
                    (session_id, tool, utc_now()),
                )
        finally:
            conn.close()

    def is_tool_remembered(self, session_id: str, tool: str) -> bool:
        conn = connect(self.db_path)
        try:
            row = conn.execute(
                "SELECT 1 FROM auto_approvals WHERE session_id=? AND tool=?",
                (session_id, tool),
            ).fetchone()
        finally:
            conn.close()
        return row is not None

    def event_by_id(self, event_id: str) -> dict[str, Any] | None:
        conn = connect(self.db_path)
        try:
            row = conn.execute("SELECT * FROM events WHERE id=?", (event_id,)).fetchone()
        finally:
            conn.close()
        if not row:
            return None
        return {
            "id": row["id"],
            "session_id": row["session_id"],
            "seq": row["seq"],
            "type": row["type"],
            "data": _loads(row["data"]),
            "created_at": row["created_at"],
        }

    def latest_event(self, session_id: str, event_type: str) -> dict[str, Any] | None:
        return self.latest_events(session_id, (event_type,))[event_type]

    def latest_events(
        self, session_id: str, event_types: tuple[str, ...] | list[str],
    ) -> dict[str, dict[str, Any] | None]:
        """Newest event per requested type, sharing one DB connection.

        Uses the same rowid ordering as :meth:`events_of_type`: a type that
        never appeared in a long session is resolved by one index probe
        instead of scanning every event of the session.
        """
        types = list(dict.fromkeys(event_types))
        result: dict[str, dict[str, Any] | None] = {}
        if not types:
            return result
        conn = connect(self.db_path)
        try:
            for event_type in types:
                row = conn.execute(
                    "SELECT * FROM events WHERE session_id=? AND type=? ORDER BY rowid DESC LIMIT 1",
                    (session_id, event_type),
                ).fetchone()
                result[event_type] = None if not row else {
                    "id": row["id"],
                    "session_id": row["session_id"],
                    "seq": row["seq"],
                    "type": row["type"],
                    "data": _loads(row["data"]),
                    "created_at": row["created_at"],
                }
        finally:
            conn.close()
        return result

    def latest_agent_event(
        self,
        session_id: str,
        agent_id: str,
        event_types: tuple[str, ...] | list[str] = (
            "agent.completed",
            "agent.failed",
            "agent.killed",
        ),
    ) -> dict[str, Any] | None:
        """Newest agent event of the requested types for one child session.

        ``json_valid`` guards corrupt legacy rows so one bad payload cannot
        abort roster or message-error lookups.
        """
        types = list(dict.fromkeys(event_types))
        if not types:
            return None
        conn = connect(self.db_path)
        try:
            for event_type in types:
                row = conn.execute(
                    "SELECT * FROM events WHERE session_id=? AND type=? "
                    "AND CASE WHEN json_valid(data) THEN json_extract(data, '$.agent_id') END = ? "
                    "ORDER BY rowid DESC LIMIT 1",
                    (session_id, event_type, agent_id),
                ).fetchone()
                if row is not None:
                    return {
                        "id": row["id"],
                        "session_id": row["session_id"],
                        "seq": row["seq"],
                        "type": row["type"],
                        "data": _loads(row["data"]),
                        "created_at": row["created_at"],
                    }
        finally:
            conn.close()
        return None

    def search_events(self, session_id: str, query: str, *, limit: int = 50) -> list[dict[str, Any]]:
        # The query is literal text, not a LIKE pattern: escape the escape
        # character itself plus the two wildcards so ``100%`` / ``a_b`` match
        # only literal occurrences.  SQLite LIKE stays case-insensitive for
        # ASCII letters as before.
        escaped = (
            query.replace("\\", "\\\\")
            .replace("%", "\\%")
            .replace("_", "\\_")
        )
        like = f"%{escaped}%"
        conn = connect(self.db_path)
        try:
            rows = conn.execute(
                "SELECT * FROM events WHERE session_id=? AND data LIKE ? ESCAPE '\\' "
                "ORDER BY seq ASC LIMIT ?",
                (session_id, like, max(1, min(limit, 200))),
            ).fetchall()
        finally:
            conn.close()
        return [
            {
                "id": row["id"],
                "session_id": row["session_id"],
                "seq": row["seq"],
                "type": row["type"],
                "data": _loads(row["data"]),
                "created_at": row["created_at"],
            }
            for row in rows
        ]
