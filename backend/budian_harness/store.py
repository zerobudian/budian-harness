from __future__ import annotations

import json
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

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


def repair_tool_call_pairs(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """给每个 assistant.tool_calls 补齐配对的 tool 消息。

    OAI/DeepSeek 都要求 tool_calls 之后必须有对应 tool 结果，否则整条请求 400。
    取消（Stop / kill_agent / 进程被杀）可能发生在 assistant.message(tool_calls)
    落库之后、tool.result 落库之前，而事件日志是 append-only，这个缺口会永久留在
    历史里——之后每次发送都会 400，会话彻底不能用。所以必须在投影层修复。
    """
    out: list[dict[str, Any]] = []
    index = 0
    while index < len(messages):
        message = messages[index]
        calls = message.get("tool_calls") if message.get("role") == "assistant" else None
        if not calls:
            out.append(message)
            index += 1
            continue
        out.append(message)
        cursor = index + 1
        answered: set[str] = set()
        while cursor < len(messages) and messages[cursor].get("role") == "tool":
            out.append(messages[cursor])
            tool_call_id = messages[cursor].get("tool_call_id")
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
        index = cursor
    return out



def _map_provider_event(event_type: str, data: dict[str, Any]) -> dict[str, Any] | None:
    """Map one persisted event to a provider-facing message (stateless)."""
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
        if not text and not tool_calls:
            return None
        item = {"role": "assistant", "content": text}
        reasoning = data.get("reasoning")
        if isinstance(reasoning, str) and reasoning:
            item["reasoning_content"] = reasoning
        if tool_calls:
            item["tool_calls"] = tool_calls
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
        return {
            "role": "tool",
            "tool_call_id": tool_call_id,
            "content": content if isinstance(content, (str, list)) else "",
        }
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
    ) -> dict[str, Any]:
        session_id = session_id or new_id("ses")
        now = utc_now()
        conn = connect(self.db_path)
        try:
            with conn:
                conn.execute(
                    "INSERT INTO sessions(id, title, workspace, model, effort, mode, created_at, updated_at, "
                    "parent_session_id, agent_name, agent_permission, agent_status) "
                    "VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        session_id, title, workspace, model, effort, mode, now, now,
                        parent_session_id, agent_name, agent_permission, agent_status,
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
        })
        return self.get_session(session_id)  # type: ignore[return-value]

    def events_of_type(self, session_id: str, event_type: str, limit: int = 200) -> list[dict[str, Any]]:
        """Newest-first events of one type (index-only, avoids loading the whole log)."""
        conn = connect(self.db_path)
        try:
            rows = conn.execute(
                "SELECT id, session_id, seq, type, data, created_at FROM events "
                "WHERE session_id = ? AND type = ? ORDER BY seq DESC LIMIT ?",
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
            "agent_status",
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
    def append_event(self, session_id: str, event_type: str, data: dict[str, Any]) -> dict[str, Any]:
        event_id = new_id("evt")
        created_at = utc_now()
        with self._write_lock:
            conn = connect(self.db_path)
            try:
                conn.execute("BEGIN IMMEDIATE")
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
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise
            finally:
                conn.close()
        return {
            "id": event_id,
            "session_id": session_id,
            "seq": seq,
            "type": event_type,
            "data": data,
            "created_at": created_at,
        }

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
    def local_token_usage(self) -> dict[str, int]:
        """Count recorded provider usage once per model step across all sessions."""
        counts: dict[tuple[str, int], tuple[int, bool]] = {}
        conn = connect(self.db_path)
        try:
            rows = conn.execute(
                "SELECT CAST(data AS BLOB) AS data FROM events "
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

                key = (run_id, step)
                previous = counts.get(key)
                # Prefer an explicit total even if a fallback was recorded earlier.
                if previous is None or (has_total and not previous[1]):
                    counts[key] = (tokens, has_total)
        finally:
            conn.close()
        return {"total_tokens": sum(tokens for tokens, _ in counts.values()), "counted_steps": len(counts)}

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

    def provider_messages(self, session_id: str) -> list[dict[str, Any]]:
        """Ordered model-visible turns, including tool calls and tool results.

        DeepSeek 官方要求：带 tools 的请求必须完整回传历史 assistant 的
        reasoning_content（含未发生工具调用的轮次），否则 API 返回 400。
        runtime 落库完整 reasoning，此处一并重建。
        """
        items, _ = self.provider_messages_since(session_id, 0)
        return repair_tool_call_pairs(items)

    def provider_messages_since(
        self, session_id: str, after_seq: int
    ) -> tuple[list[dict[str, Any]], int]:
        """Model-visible turns with an event seq > ``after_seq`` (incremental)."""
        conn = connect(self.db_path)
        try:
            rows = conn.execute(
                "SELECT seq, type, data FROM events "
                "WHERE session_id=? AND seq > ? "
                "AND type IN ('user.message', 'assistant.message', 'tool.result') "
                "ORDER BY seq ASC",
                (session_id, int(after_seq)),
            ).fetchall()
        finally:
            conn.close()
        items: list[dict[str, Any]] = []
        last_seq = int(after_seq)
        for row in rows:
            last_seq = max(last_seq, int(row["seq"]))
            item = _map_provider_event(row["type"], _loads(row["data"]))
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
                    # 老数据没有 queue_id 时才允许「文本精确相等」回退；并且一条历史
                    # 消息最多认领一条队列行。否则用户先后两次发送相同文本时，第一条
                    # 会让第二条被误判为已投递，那一行永远停在 sent（静默丢失）。
                    has_queue_ids = any(payload.get("queue_id") for payload in payloads)
                    if not has_queue_ids:
                        taken = claimed.setdefault(session_id, set())
                        for index, payload in enumerate(payloads):
                            if index in taken:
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
        conn = connect(self.db_path)
        try:
            row = conn.execute(
                "SELECT * FROM events WHERE session_id=? AND type=? ORDER BY seq DESC LIMIT 1",
                (session_id, event_type),
            ).fetchone()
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

    def search_events(self, session_id: str, query: str, *, limit: int = 50) -> list[dict[str, Any]]:
        like = f"%{query}%"
        conn = connect(self.db_path)
        try:
            rows = conn.execute(
                "SELECT * FROM events WHERE session_id=? AND data LIKE ? ORDER BY seq ASC LIMIT ?",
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
