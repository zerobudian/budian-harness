from __future__ import annotations

import json
import threading
from pathlib import Path
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta, timezone
from typing import Literal

from .db import connect
from .ids import new_id


QueueStatus = Literal["queued", "sent", "cancelled", "failed"]
QUEUE_STATUSES: tuple[QueueStatus, ...] = ("queued", "sent", "cancelled", "failed")
# Terminal rows are history for the UI; queued rows are never pruned.
QUEUE_HISTORY_LIMIT = 200
QUEUE_HISTORY_RETENTION_SECONDS = 7 * 24 * 3600


def _validate_history_options(
    history_limit: int | None,
    history_retention_seconds: float | None,
) -> None:
    if history_limit is not None and (
        isinstance(history_limit, bool)
        or not isinstance(history_limit, int)
        or history_limit < 0
    ):
        raise QueueError("history_limit must be a non-negative integer or None")
    if history_retention_seconds is not None and (
        isinstance(history_retention_seconds, bool)
        or not isinstance(history_retention_seconds, (int, float))
        or history_retention_seconds < 0
    ):
        raise QueueError("history_retention_seconds must be a non-negative number or None")


def _validate_page(limit: int | None, offset: int) -> None:
    if offset is None:
        offset = 0
    if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
        raise QueueError("offset must be a non-negative integer")
    if limit is not None and (
        isinstance(limit, bool) or not isinstance(limit, int) or limit < 1
    ):
        raise QueueError("limit must be a positive integer or None")


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


class QueueError(Exception):
    """Raised when a message cannot be added to or used by a session queue."""


@dataclass
class QueuedMessage:
    id: str
    text: str
    model: str | None = None
    effort: str | None = None
    mode: str | None = None
    images: list[str] = field(default_factory=list)
    language: str | None = None
    status: QueueStatus = "queued"
    created_at: str = field(default_factory=utc_now)
    error: str | None = None


class SessionQueue:
    """FIFO queue for messages submitted while a run is still active.

    All messages are kept in submission order so the UI can show queued,
    sent, cancelled and failed entries. Only ``queued`` messages count toward
    ``max_size`` and take part in ``peek`` / ``pop_next``. Public methods
    return snapshots; state changes go through the queue methods.
    """

    def __init__(
        self,
        max_size: int = 20,
        *,
        history_limit: int | None = QUEUE_HISTORY_LIMIT,
        history_retention_seconds: float | None = QUEUE_HISTORY_RETENTION_SECONDS,
    ):
        if isinstance(max_size, bool) or not isinstance(max_size, int) or max_size < 1:
            raise QueueError("max_size must be a positive integer")
        _validate_history_options(history_limit, history_retention_seconds)
        self.max_size = max_size
        self.history_limit = history_limit
        self.history_retention_seconds = history_retention_seconds
        self._messages: list[QueuedMessage] = []
        self._lock = threading.Lock()

    def _prune_locked(
        self,
        now: datetime | None = None,
        *,
        protect_id: str | None = None,
    ) -> int:
        """Drop old/excess terminal snapshots; queued rows always survive."""

        current = now or datetime.now(timezone.utc)
        protected_index = next(
            (
                index for index, message in enumerate(self._messages)
                if protect_id is not None and message.id == protect_id
            ),
            None,
        )
        terminal = [
            index for index, message in enumerate(self._messages)
            if message.status != "queued"
        ]
        drop: set[int] = set()
        if self.history_retention_seconds is not None:
            cutoff = current - timedelta(seconds=self.history_retention_seconds)
            for index in terminal:
                if index == protected_index:
                    continue
                try:
                    created = datetime.fromisoformat(self._messages[index].created_at)
                except (TypeError, ValueError):
                    continue
                if created.tzinfo is None:
                    created = created.replace(tzinfo=timezone.utc)
                if created < cutoff:
                    drop.add(index)
        if self.history_limit is not None:
            kept = 0
            for index in reversed(terminal):
                if index in drop:
                    continue
                if index == protected_index:
                    kept += 1
                    continue
                kept += 1
                if kept > self.history_limit:
                    drop.add(index)
        if not drop:
            return 0
        self._messages = [
            message for index, message in enumerate(self._messages)
            if index not in drop
        ]
        return len(drop)

    def prune(self, now: datetime | None = None) -> int:
        """Prune terminal history; never removes a queued message."""

        with self._lock:
            return self._prune_locked(now)

    def _queued_count(self) -> int:
        return sum(1 for message in self._messages if message.status == "queued")

    def _find(self, message_id: str) -> QueuedMessage | None:
        for message in self._messages:
            if message.id == message_id:
                return message
        return None

    @staticmethod
    def _snapshot(message: QueuedMessage) -> QueuedMessage:
        # images 是可变 list；快照必须与内部状态、其他快照互不共享。
        return replace(message, images=list(message.images))

    def enqueue(
        self,
        text: str,
        model: str | None = None,
        effort: str | None = None,
        mode: str | None = None,
        images: list[str] | None = None,
        language: str | None = None,
    ) -> QueuedMessage:
        """Append a message. Empty text and a full queue raise ``QueueError``."""
        if not isinstance(text, str):
            raise QueueError("message text must be a string")
        if not text.strip():
            raise QueueError("message text must not be empty")
        if images is not None and not isinstance(images, list):
            raise QueueError("images must be a list of paths")
        with self._lock:
            if self._queued_count() >= self.max_size:
                raise QueueError(f"message queue is full (max_size={self.max_size})")
            message = QueuedMessage(
                id=new_id("msg"),
                text=text,
                model=model,
                effort=effort,
                mode=mode,
                images=list(images or []),
                language=language,
            )
            self._messages.append(message)
            self._prune_locked()
            return self._snapshot(message)

    def cancel(self, message_id: str) -> bool:
        """Cancel a queued message. Only messages in ``queued`` can be cancelled."""
        with self._lock:
            message = self._find(message_id)
            if message is None or message.status != "queued":
                return False
            message.status = "cancelled"
            self._prune_locked()
            return True

    def peek(self) -> QueuedMessage | None:
        """Return the next message that would be sent, without changing it."""
        with self._lock:
            for message in self._messages:
                if message.status == "queued":
                    return self._snapshot(message)
            return None

    def pop_next(self) -> QueuedMessage | None:
        """Take the oldest queued message, mark it sent, and return it."""
        with self._lock:
            for message in self._messages:
                if message.status == "queued":
                    message.status = "sent"
                    self._prune_locked(protect_id=message.id)
                    return self._snapshot(message)
            return None

    def mark_failed(self, message_id: str, error: str) -> bool:
        """Mark a queued or sent message as failed and record the error."""
        with self._lock:
            message = self._find(message_id)
            if message is None or message.status not in {"queued", "sent"}:
                return False
            message.status = "failed"
            message.error = error
            self._prune_locked()
            return True

    def requeue(self, message_id: str) -> bool:
        """Put a popped-but-not-delivered (``sent``) message back in the queue.

        Used when starting a run after ``pop_next`` is cancelled/fails: the
        delivery never happened, so the message must not stay stuck in
        ``sent``.  Order is preserved because the entry stays in ``_messages``.
        """
        with self._lock:
            message = self._find(message_id)
            if message is None or message.status != "sent":
                return False
            message.status = "queued"
            message.error = None
            return True

    def list(
        self,
        status: QueueStatus | None = None,
        *,
        limit: int | None = None,
        offset: int = 0,
    ) -> list[QueuedMessage]:
        """Return snapshots in submission order, optionally filtered by status."""
        if status is not None and status not in QUEUE_STATUSES:
            raise QueueError(f"unknown message status: {status}")
        _validate_page(limit, offset)
        with self._lock:
            matched = [
                self._snapshot(message)
                for message in self._messages
                if status is None or message.status == status
            ]
            end = None if limit is None else offset + limit
            return matched[offset:end]

    def clear(self) -> int:
        """Cancel every queued message and return how many were cleared.

        Sent, cancelled and failed entries are kept so callers can still show
        what happened to them.
        """
        with self._lock:
            cleared = 0
            for message in self._messages:
                if message.status == "queued":
                    message.status = "cancelled"
                    cleared += 1
            self._prune_locked()
            return cleared


class SQLiteSessionQueue:
    """Durable queue. Pop and creation of a run are deliberately not atomic.

    A popped item is never replayed automatically after a crash: it may have
    caused side effects already. Conversely, a crash in the handoff can lose a
    delivery. Startup does not drain queued items.
    """

    def __init__(
        self,
        db_path: Path,
        session_id: str,
        max_size: int,
        *,
        history_limit: int | None = QUEUE_HISTORY_LIMIT,
        history_retention_seconds: float | None = QUEUE_HISTORY_RETENTION_SECONDS,
    ):
        _validate_history_options(history_limit, history_retention_seconds)
        self.db_path, self.session_id, self.max_size = db_path, session_id, max_size
        self.history_limit = history_limit
        self.history_retention_seconds = history_retention_seconds

    def _prune_conn(
        self,
        conn,
        now: datetime | None = None,
        *,
        protect_id: str | None = None,
    ) -> int:
        """Delete terminal rows only; queued rows are never pruned."""

        removed = 0
        if self.history_retention_seconds is not None:
            cutoff = (
                (now or datetime.now(timezone.utc))
                - timedelta(seconds=self.history_retention_seconds)
            ).isoformat(timespec="milliseconds")
            if protect_id is None:
                removed += conn.execute(
                    "DELETE FROM queue_messages WHERE session_id=? AND status!='queued' "
                    "AND created_at < ?",
                    (self.session_id, cutoff),
                ).rowcount
            else:
                removed += conn.execute(
                    "DELETE FROM queue_messages WHERE session_id=? AND status!='queued' "
                    "AND created_at < ? AND id != ?",
                    (self.session_id, cutoff, protect_id),
                ).rowcount
        if self.history_limit is not None:
            if protect_id is None:
                removed += conn.execute(
                    "DELETE FROM queue_messages WHERE session_id=? AND status!='queued' "
                    "AND id NOT IN (SELECT id FROM queue_messages WHERE session_id=? "
                    "AND status!='queued' ORDER BY ordinal DESC LIMIT ?)",
                    (self.session_id, self.session_id, self.history_limit),
                ).rowcount
            else:
                removed += conn.execute(
                    "DELETE FROM queue_messages WHERE session_id=? AND status!='queued' "
                    "AND id != ? AND id NOT IN (SELECT id FROM queue_messages WHERE "
                    "session_id=? AND status!='queued' ORDER BY ordinal DESC LIMIT ?)",
                    (self.session_id, protect_id, self.session_id, self.history_limit),
                ).rowcount
        return removed

    def prune(
        self, now: datetime | None = None, *, protect_id: str | None = None,
    ) -> int:
        conn = connect(self.db_path)
        try:
            conn.execute("BEGIN IMMEDIATE")
            removed = self._prune_conn(conn, now, protect_id=protect_id)
            conn.commit()
            return removed
        except Exception:
            try:
                conn.rollback()
            except Exception:
                pass
            raise
        finally:
            conn.close()

    def purge(self) -> int:
        """Remove every queue row for this session (session deletion)."""

        conn = connect(self.db_path)
        try:
            with conn:
                return conn.execute(
                    "DELETE FROM queue_messages WHERE session_id=?",
                    (self.session_id,),
                ).rowcount
        finally:
            conn.close()

    @staticmethod
    def _message(row) -> QueuedMessage:
        return QueuedMessage(id=row['id'], text=row['text'], model=row['model'],
                             effort=row['effort'], mode=row['mode'],
                             images=json.loads(row['images']), language=row['language'],
                             status=row['status'], created_at=row['created_at'], error=row['error'])

    def enqueue(self, text: str, model: str | None = None, effort: str | None = None,
                mode: str | None = None, images: list[str] | None = None,
                language: str | None = None, *, dedup_key: str | None = None) -> QueuedMessage:
        if not isinstance(text, str):
            raise QueueError('message text must be a string')
        if not text.strip():
            raise QueueError('message text must not be empty')
        if images is not None and not isinstance(images, list):
            raise QueueError('images must be a list of paths')
        if dedup_key is not None and (not isinstance(dedup_key, str) or not dedup_key):
            raise QueueError('dedup_key must be a non-empty string')
        conn = connect(self.db_path)
        try:
            conn.execute('BEGIN IMMEDIATE')
            if dedup_key is not None:
                row = conn.execute('SELECT * FROM queue_messages WHERE session_id=? AND dedup_key=?',
                                   (self.session_id, dedup_key)).fetchone()
                if row is not None:
                    conn.commit()
                    return self._message(row)
            count = conn.execute("SELECT count(*) FROM queue_messages WHERE session_id=? AND status='queued'",
                                 (self.session_id,)).fetchone()[0]
            if count >= self.max_size:
                raise QueueError(f'message queue is full (max_size={self.max_size})')
            message = QueuedMessage(id=new_id('msg'), text=text, model=model, effort=effort,
                                    mode=mode, images=list(images or []), language=language)
            conn.execute('INSERT INTO queue_messages (id, session_id, text, model, effort, mode, images, '
                         'language, status, created_at, error, dedup_key) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)',
                         (message.id, self.session_id, message.text, message.model, message.effort,
                          message.mode, json.dumps(message.images, ensure_ascii=False), message.language,
                          message.status, message.created_at, message.error, dedup_key))
            self._prune_conn(conn)
            conn.commit()
            return message
        finally:
            conn.close()

    def claim_for_promotion(self, message_id: str) -> QueuedMessage | None:
        """CAS 把 queued 行抢占为 sent，用于「立即发送」。

        抢占成功才返回行；并发点击/已被别处取走时返回 None，调用方据 404/409 如实回应。
        抢占后若建 run 失败，调用方必须 revert_promotion 把行放回队列 —— 绝不丢消息。
        """
        conn = connect(self.db_path)
        try:
            conn.execute('BEGIN IMMEDIATE')
            row = conn.execute(
                "SELECT * FROM queue_messages WHERE session_id=? AND id=? AND status='queued'",
                (self.session_id, message_id),
            ).fetchone()
            if row is None:
                conn.commit()
                return None
            conn.execute("UPDATE queue_messages SET status='sent' WHERE id=? AND status='queued'", (message_id,))
            conn.commit()
            message = self._message(row)
            message.status = 'sent'
            return message
        finally:
            conn.close()

    def revert_promotion(self, message_id: str) -> bool:
        """把抢占失败的行放回 queued（只允许 sent→queued）。"""
        return self.requeue(message_id)

    def requeue(self, message_id: str) -> bool:
        """把已 pop 但尚未真正起跑的 sent 行放回 queued（只允许 sent→queued）。"""
        return bool(self._update(
            "UPDATE queue_messages SET status='queued', error=NULL WHERE session_id=? AND id=? AND status='sent'",
            (self.session_id, message_id),
        ))

    def cancel(self, message_id: str) -> bool:
        changed = bool(self._update(
            "UPDATE queue_messages SET status='cancelled' WHERE session_id=? AND id=? AND status='queued'",
            (self.session_id, message_id),
        ))
        if changed:
            self.prune()
        return changed

    def peek(self) -> QueuedMessage | None:
        conn = connect(self.db_path)
        try:
            row = conn.execute("SELECT * FROM queue_messages WHERE session_id=? AND status='queued' ORDER BY ordinal LIMIT 1", (self.session_id,)).fetchone()
            return self._message(row) if row else None
        finally:
            conn.close()

    def pop_next(self) -> QueuedMessage | None:
        conn = connect(self.db_path)
        try:
            # Common case: no queued message. Probe read-only first so idle
            # runtime steps do not take a SQLite write lock and commit.
            row = conn.execute(
                "SELECT * FROM queue_messages WHERE session_id=? AND status='queued' "
                "ORDER BY ordinal LIMIT 1",
                (self.session_id,),
            ).fetchone()
            if row is None:
                return None
            conn.execute('BEGIN IMMEDIATE')
            # Recheck under the write lock: another consumer may have claimed it
            # between the probe and BEGIN IMMEDIATE.
            row = conn.execute(
                "SELECT * FROM queue_messages WHERE session_id=? AND status='queued' "
                "ORDER BY ordinal LIMIT 1",
                (self.session_id,),
            ).fetchone()
            if row is None:
                conn.rollback()
                return None
            conn.execute(
                "UPDATE queue_messages SET status='sent' WHERE id=? AND status='queued'",
                (row['id'],),
            )
            self._prune_conn(conn, protect_id=row['id'])
            conn.commit()
            message = self._message(row)
            message.status = 'sent'
            return message
        except Exception:
            try:
                conn.rollback()
            except Exception:
                pass
            raise
        finally:
            conn.close()

    def _update(self, sql: str, params: tuple) -> int:
        conn = connect(self.db_path)
        try:
            with conn:
                return conn.execute(sql, params).rowcount
        finally:
            conn.close()

    def mark_failed(self, message_id: str, error: str) -> bool:
        changed = bool(self._update(
            "UPDATE queue_messages SET status='failed', error=? WHERE session_id=? AND id=? AND status IN ('queued','sent')",
            (error, self.session_id, message_id),
        ))
        if changed:
            self.prune()
        return changed

    def list(
        self,
        status: QueueStatus | None = None,
        *,
        limit: int | None = None,
        offset: int = 0,
    ) -> list[QueuedMessage]:
        if status is not None and status not in QUEUE_STATUSES:
            raise QueueError(f'unknown message status: {status}')
        _validate_page(limit, offset)
        conn = connect(self.db_path)
        try:
            sql = 'SELECT * FROM queue_messages WHERE session_id=?'
            params = (self.session_id,)
            if status is not None:
                sql += ' AND status=?'
                params += (status,)
            sql += ' ORDER BY ordinal'
            if limit is not None or offset:
                sql += ' LIMIT ? OFFSET ?'
                params += (-1 if limit is None else limit, offset)
            return [self._message(row) for row in conn.execute(sql, params)]
        finally:
            conn.close()

    def clear(self) -> int:
        cleared = self._update(
            "UPDATE queue_messages SET status='cancelled' WHERE session_id=? AND status='queued'",
            (self.session_id,),
        )
        if cleared:
            self.prune()
        return cleared


class QueueRegistry:
    """Per-session ``SessionQueue`` instances created on first use."""

    def __init__(
        self,
        max_size: int = 20,
        *,
        db_path: Path | None = None,
        history_limit: int | None = QUEUE_HISTORY_LIMIT,
        history_retention_seconds: float | None = QUEUE_HISTORY_RETENTION_SECONDS,
    ):
        if isinstance(max_size, bool) or not isinstance(max_size, int) or max_size < 1:
            raise QueueError("max_size must be a positive integer")
        _validate_history_options(history_limit, history_retention_seconds)
        self.max_size = max_size
        self.db_path = db_path
        self.history_limit = history_limit
        self.history_retention_seconds = history_retention_seconds
        self._queues: dict[str, SessionQueue | SQLiteSessionQueue] = {}
        self._lock = threading.Lock()

    def get(self, session_id: str) -> SessionQueue | SQLiteSessionQueue:
        if not isinstance(session_id, str) or not session_id:
            raise QueueError("session_id must be a non-empty string")
        with self._lock:
            queue = self._queues.get(session_id)
            if queue is None:
                queue = (SQLiteSessionQueue(
                    self.db_path, session_id, self.max_size,
                    history_limit=self.history_limit,
                    history_retention_seconds=self.history_retention_seconds,
                )
                         if self.db_path is not None else SessionQueue(self.max_size))
                self._queues[session_id] = queue
            return queue

    def drop(self, session_id: str) -> bool:
        """Forget a session queue. Returns whether one existed."""
        with self._lock:
            return self._queues.pop(session_id, None) is not None

    def forget(self, session_id: str, *, purge: bool = False) -> bool:
        """Forget a session queue and optionally delete its durable history."""

        existed = self.drop(session_id)
        if purge and self.db_path is not None:
            queue = SQLiteSessionQueue(
                self.db_path, session_id, self.max_size,
                history_limit=self.history_limit,
                history_retention_seconds=self.history_retention_seconds,
            )
            queue.purge()
            existed = True
        return existed
