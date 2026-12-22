from __future__ import annotations

import json
import threading
from pathlib import Path
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from typing import Literal

from .db import connect
from .ids import new_id


QueueStatus = Literal["queued", "sent", "cancelled", "failed"]
QUEUE_STATUSES: tuple[QueueStatus, ...] = ("queued", "sent", "cancelled", "failed")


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

    def __init__(self, max_size: int = 20):
        if isinstance(max_size, bool) or not isinstance(max_size, int) or max_size < 1:
            raise QueueError("max_size must be a positive integer")
        self.max_size = max_size
        self._messages: list[QueuedMessage] = []
        self._lock = threading.Lock()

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
            return self._snapshot(message)

    def cancel(self, message_id: str) -> bool:
        """Cancel a queued message. Only messages in ``queued`` can be cancelled."""
        with self._lock:
            message = self._find(message_id)
            if message is None or message.status != "queued":
                return False
            message.status = "cancelled"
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

    def list(self, status: QueueStatus | None = None) -> list[QueuedMessage]:
        """Return snapshots in submission order, optionally filtered by status."""
        if status is not None and status not in QUEUE_STATUSES:
            raise QueueError(f"unknown message status: {status}")
        with self._lock:
            return [
                self._snapshot(message)
                for message in self._messages
                if status is None or message.status == status
            ]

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
            return cleared


class SQLiteSessionQueue:
    """Durable queue. Pop and creation of a run are deliberately not atomic.

    A popped item is never replayed automatically after a crash: it may have
    caused side effects already. Conversely, a crash in the handoff can lose a
    delivery. Startup does not drain queued items.
    """

    def __init__(self, db_path: Path, session_id: str, max_size: int):
        self.db_path, self.session_id, self.max_size = db_path, session_id, max_size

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
        return bool(self._update("UPDATE queue_messages SET status='cancelled' WHERE session_id=? AND id=? AND status='queued'", (self.session_id, message_id)))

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
        return bool(self._update("UPDATE queue_messages SET status='failed', error=? WHERE session_id=? AND id=? AND status IN ('queued','sent')", (error, self.session_id, message_id)))

    def list(self, status: QueueStatus | None = None) -> list[QueuedMessage]:
        if status is not None and status not in QUEUE_STATUSES:
            raise QueueError(f'unknown message status: {status}')
        conn = connect(self.db_path)
        try:
            sql = 'SELECT * FROM queue_messages WHERE session_id=?'
            params = (self.session_id,)
            if status is not None:
                sql += ' AND status=?'
                params += (status,)
            return [self._message(row) for row in conn.execute(sql + ' ORDER BY ordinal', params)]
        finally:
            conn.close()

    def clear(self) -> int:
        return self._update("UPDATE queue_messages SET status='cancelled' WHERE session_id=? AND status='queued'", (self.session_id,))


class QueueRegistry:
    """Per-session ``SessionQueue`` instances created on first use."""

    def __init__(self, max_size: int = 20, *, db_path: Path | None = None):
        if isinstance(max_size, bool) or not isinstance(max_size, int) or max_size < 1:
            raise QueueError("max_size must be a positive integer")
        self.max_size = max_size
        self.db_path = db_path
        self._queues: dict[str, SessionQueue | SQLiteSessionQueue] = {}
        self._lock = threading.Lock()

    def get(self, session_id: str) -> SessionQueue | SQLiteSessionQueue:
        if not isinstance(session_id, str) or not session_id:
            raise QueueError("session_id must be a non-empty string")
        with self._lock:
            queue = self._queues.get(session_id)
            if queue is None:
                queue = (SQLiteSessionQueue(self.db_path, session_id, self.max_size)
                         if self.db_path is not None else SessionQueue(self.max_size))
                self._queues[session_id] = queue
            return queue

    def drop(self, session_id: str) -> bool:
        """Forget a session queue. Returns whether one existed."""
        with self._lock:
            return self._queues.pop(session_id, None) is not None
