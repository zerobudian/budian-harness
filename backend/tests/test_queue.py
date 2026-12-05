from __future__ import annotations

from datetime import datetime

import pytest

from budian_harness.queue import QueueError, QueueRegistry, SessionQueue


def test_fifo_order_and_metadata():
    queue = SessionQueue()
    assert queue.max_size == 20

    first = queue.enqueue("第一条", model="deepseek-v4", effort="high", mode="approval")
    second = queue.enqueue("第二条")

    assert first.id != second.id
    assert first.text == "第一条"
    assert first.model == "deepseek-v4"
    assert first.effort == "high"
    assert first.mode == "approval"
    assert first.status == "queued"
    assert first.error is None
    assert datetime.fromisoformat(first.created_at)

    assert queue.peek().id == first.id
    popped = queue.pop_next()
    assert popped.id == first.id
    assert popped.status == "sent"

    assert queue.peek().id == second.id
    assert queue.pop_next().id == second.id
    assert queue.peek() is None
    assert queue.pop_next() is None
    assert [message.status for message in queue.list()] == ["sent", "sent"]


def test_cancel_is_limited_to_queued_and_prevents_dequeue():
    queue = SessionQueue()
    first = queue.enqueue("A")
    second = queue.enqueue("B")
    third = queue.enqueue("C")

    assert queue.cancel(second.id) is True
    assert queue.cancel(second.id) is False
    assert queue.cancel("msg_missing") is False

    # The cancelled message is skipped and stays out of the send path.
    assert queue.peek().id == first.id
    assert queue.pop_next().id == first.id
    assert queue.cancel(first.id) is False  # already sent
    assert queue.peek().id == third.id

    assert [message.id for message in queue.list("cancelled")] == [second.id]
    assert [message.text for message in queue.list()] == ["A", "B", "C"]


def test_capacity_counts_only_queued_messages():
    queue = SessionQueue(max_size=2)
    first = queue.enqueue("A")
    second = queue.enqueue("B")

    with pytest.raises(QueueError, match="full"):
        queue.enqueue("C")

    # Cancelling frees a slot without losing the historical entry.
    assert queue.cancel(first.id) is True
    third = queue.enqueue("C")
    with pytest.raises(QueueError, match="full"):
        queue.enqueue("D")

    # Sending also frees a slot.
    assert queue.pop_next().id == second.id
    fourth = queue.enqueue("D")
    assert [message.id for message in queue.list("queued")] == [third.id, fourth.id]


def test_enqueue_rejects_empty_text_and_invalid_limits():
    queue = SessionQueue()

    for text in ("", "   ", "\n\t"):
        with pytest.raises(QueueError, match="empty"):
            queue.enqueue(text)
    with pytest.raises(QueueError, match="string"):
        queue.enqueue(None)  # type: ignore[arg-type]

    assert queue.list() == []
    assert queue.peek() is None

    with pytest.raises(QueueError, match="max_size"):
        SessionQueue(max_size=0)
    with pytest.raises(QueueError, match="max_size"):
        QueueRegistry(max_size=0)


def test_mark_failed_records_error_and_skips_dequeue():
    queue = SessionQueue()
    failed = queue.enqueue("A")
    sent_later = queue.enqueue("B")
    queued = queue.enqueue("C")

    assert queue.mark_failed(failed.id, "provider disconnected") is True
    assert queue.mark_failed(failed.id, "second error") is False
    assert queue.mark_failed("msg_missing", "no such message") is False
    assert queue.cancel(failed.id) is False

    failed_entry = queue.list("failed")[0]
    assert failed_entry.id == failed.id
    assert failed_entry.status == "failed"
    assert failed_entry.error == "provider disconnected"
    assert queue.peek().id == sent_later.id

    # A message that was already sent can fail too, for example while dispatching.
    sent = queue.pop_next()
    assert queue.mark_failed(sent.id, "dispatch failed") is True
    assert [message.status for message in queue.list()] == ["failed", "failed", "queued"]
    assert queue.pop_next().id == queued.id


def test_list_filters_by_status_in_submission_order():
    queue = SessionQueue()
    sent = queue.enqueue("sent")
    cancelled = queue.enqueue("cancelled")
    failed = queue.enqueue("failed")
    queued = queue.enqueue("queued")

    assert queue.cancel(cancelled.id) is True
    assert queue.pop_next().id == sent.id
    assert queue.mark_failed(failed.id, "boom") is True

    assert [message.id for message in queue.list("queued")] == [queued.id]
    assert [message.id for message in queue.list("sent")] == [sent.id]
    assert [message.id for message in queue.list("cancelled")] == [cancelled.id]
    assert [message.id for message in queue.list("failed")] == [failed.id]
    assert [message.id for message in queue.list()] == [
        sent.id,
        cancelled.id,
        failed.id,
        queued.id,
    ]

    with pytest.raises(QueueError, match="status"):
        queue.list("unknown")  # type: ignore[arg-type]


def test_clear_cancels_pending_messages_and_frees_capacity():
    queue = SessionQueue(max_size=3)
    first = queue.enqueue("A")
    second = queue.enqueue("B")
    third = queue.enqueue("C")
    assert queue.pop_next().id == first.id

    assert queue.clear() == 2
    assert queue.list("queued") == []
    assert queue.peek() is None
    assert queue.pop_next() is None
    assert [message.status for message in queue.list()] == ["sent", "cancelled", "cancelled"]
    assert [message.id for message in queue.list("cancelled")] == [second.id, third.id]
    assert queue.clear() == 0

    # Cleared messages no longer count against max_size.
    fourth = queue.enqueue("D")
    assert fourth.status == "queued"
    assert queue.peek().id == fourth.id
    assert len(queue.list()) == 4


def test_registry_isolates_sessions_and_drop_recreates_queue():
    registry = QueueRegistry(max_size=1)
    session_a = registry.get("ses_a")
    assert registry.get("ses_a") is session_a
    session_b = registry.get("ses_b")
    assert session_b is not session_a

    session_a.enqueue("A1")
    with pytest.raises(QueueError, match="full"):
        session_a.enqueue("A2")
    session_b.enqueue("B1")

    assert session_a.peek().text == "A1"
    assert session_b.peek().text == "B1"
    assert session_a.cancel(session_b.peek().id) is False

    assert registry.drop("ses_a") is True
    assert registry.drop("ses_a") is False
    fresh_a = registry.get("ses_a")
    assert fresh_a is not session_a
    assert fresh_a.list() == []
    assert fresh_a.enqueue("A2").status == "queued"
    assert registry.get("ses_b") is session_b
    assert session_b.peek().text == "B1"

    with pytest.raises(QueueError, match="session_id"):
        registry.get("")
