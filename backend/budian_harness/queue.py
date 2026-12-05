from __future__ import annotations

import threading
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from typing import Literal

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

    def enqueue(
        self,
        text: str,
        model: str | None = None,
        effort: str | None = None,
        mode: str | None = None,
        images: list[str] | None = None,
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
            )
            self._messages.append(message)
            return replace(message)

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
                    return replace(message)
            return None

    def pop_next(self) -> QueuedMessage | None:
        """Take the oldest queued message, mark it sent, and return it."""
        with self._lock:
            for message in self._messages:
                if message.status == "queued":
                    message.status = "sent"
                    return replace(message)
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

    def list(self, status: QueueStatus | None = None) -> list[QueuedMessage]:
        """Return snapshots in submission order, optionally filtered by status."""
        if status is not None and status not in QUEUE_STATUSES:
            raise QueueError(f"unknown message status: {status}")
        with self._lock:
            return [
                replace(message)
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


class QueueRegistry:
    """Per-session ``SessionQueue`` instances created on first use."""

    def __init__(self, max_size: int = 20):
        if isinstance(max_size, bool) or not isinstance(max_size, int) or max_size < 1:
            raise QueueError("max_size must be a positive integer")
        self.max_size = max_size
        self._queues: dict[str, SessionQueue] = {}
        self._lock = threading.Lock()

    def get(self, session_id: str) -> SessionQueue:
        if not isinstance(session_id, str) or not session_id:
            raise QueueError("session_id must be a non-empty string")
        with self._lock:
            queue = self._queues.get(session_id)
            if queue is None:
                queue = SessionQueue(self.max_size)
                self._queues[session_id] = queue
            return queue

    def drop(self, session_id: str) -> bool:
        """Forget a session queue. Returns whether one existed."""
        with self._lock:
            return self._queues.pop(session_id, None) is not None
