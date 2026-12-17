"""回归测试：队列 drain 抢锁恢复 + sent 行精确对账 + 终态/压缩一致性。

对应审计发现：
- F-01 `_drain_queue` 抢锁失败（ActiveRunError）必须回滚 queued，不得 mark_failed；
- F-04 sent 行对账改用 queue_id 精确匹配，老数据退回 text 精确相等（禁止 LIKE）；
- F-07 run.completed 落库后取消不得再发 run.cancelled；
- F-08 手动 compact_session 的 summary 必须进入下一次模型请求。
"""

from __future__ import annotations

import asyncio
import json
import threading
import time

from fastapi.testclient import TestClient

from budian_harness.app import create_app
from budian_harness.config import Settings
from budian_harness.providers.base import ChatRequest, Chunk
from budian_harness.providers import MockProvider
from budian_harness.queue import SQLiteSessionQueue
from budian_harness.runtime import Runtime
from budian_harness.store import EventStore
from budian_harness.db import connect


def _db_queue_rows(db_path, session_id):
    conn = connect(db_path)
    try:
        rows = conn.execute(
            "SELECT id, text, status, error FROM queue_messages "
            "WHERE session_id=? ORDER BY ordinal",
            (session_id,),
        ).fetchall()
    finally:
        conn.close()
    return [dict(row) for row in rows]


def _runtime(tmp_path, provider, *, model_contexts=None):
    store = EventStore(tmp_path / "harness.sqlite3")
    settings = Settings(
        data_dir=tmp_path,
        provider="mock",
        serve_ui=False,
        retry_delay=0,
        goal_auto_continue=False,
        approval_timeout=5,
    )
    runtime = Runtime(
        store,
        provider,
        settings,
        default_model="tiny",
        model_contexts=model_contexts or {"tiny": 10_000_000},
    )
    return store, runtime


async def _wait_until(predicate, *, timeout=5.0, interval=0.02):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = predicate()
        if value:
            return value
        await asyncio.sleep(interval)
    raise AssertionError("condition not met in time")


class GatedProvider:
    """第一次模型请求卡住（制造“run 进行中”），之后立即完成。"""

    name = "gated"

    def __init__(self):
        self.started = asyncio.Event()
        self.release = asyncio.Event()
        self.calls = 0

    async def stream(self, request: ChatRequest):
        self.calls += 1
        if self.calls == 1:
            self.started.set()
            await self.release.wait()
        yield Chunk(type="text", text="ok")
        yield Chunk(type="usage", usage={"prompt_tokens": 10, "completion_tokens": 1})
        yield Chunk(type="done")


def _queue_rows(runtime, session_id):
    return [(m.id, m.status, m.error) for m in runtime.queues.get(session_id).list()]


async def test_drain_queue_reverts_queued_message_on_active_run_race(tmp_path):
    """F-01：drain 的 pop→start 被并发 start_run 抢占时，消息必须回到 queued 并最终投递。"""
    provider = GatedProvider()
    store, runtime = _runtime(tmp_path, provider)
    session_id = store.create_session(title="drain", workspace=str(tmp_path), mode="full")["id"]
    item = runtime.enqueue_message(session_id, text="排队中的消息A", mode="full")

    lock = runtime._lock_for(session_id)
    await lock.acquire()
    sender = asyncio.create_task(
        runtime.start_run(session_id, text="并发消息B", model="tiny", mode="full")
    )
    await asyncio.sleep(0)
    drain = asyncio.create_task(
        runtime._drain_queue(session_id=session_id, model="tiny", effort=None, mode="full")
    )
    await asyncio.sleep(0.05)  # drain 已 pop 成 sent，正等会话锁
    assert ("sent", None) in [(status, error) for _, status, error in _queue_rows(runtime, session_id)]
    lock.release()

    # run B 拿到锁并开始（provider 卡住）→ drain 的 start_run 撞 ActiveRunError
    await asyncio.wait_for(provider.started.wait(), timeout=5)
    reverted = await _wait_until(
        lambda: any(status == "queued" and error is None
                    for _, status, error in _queue_rows(runtime, session_id))
    )
    assert reverted, "drain 抢占失败后必须回滚为 queued，而不是 failed"
    assert not any(status == "failed" for _, status, _ in _queue_rows(runtime, session_id))

    provider.release.set()
    await asyncio.wait_for(asyncio.gather(sender, drain, return_exceptions=True), timeout=5)

    # run B 收尾时会再次 drain，把消息 A 真正投递出去
    def delivered():
        events = store.all_events(session_id)
        return any(
            e["type"] == "user.message" and e["data"].get("text") == "排队中的消息A"
            for e in events
        )

    await _wait_until(delivered, timeout=5)
    await _wait_until(
        lambda: len([e for e in store.all_events(session_id) if e["type"] == "run.completed"]) >= 2,
        timeout=5,
    )
    row = next(m for m in runtime.queues.get(session_id).list() if m.id == item.id)
    assert row.status == "sent" and row.error is None
    message_event = next(
        e for e in store.all_events(session_id)
        if e["type"] == "user.message" and e["data"].get("text") == "排队中的消息A"
    )
    # 投递路径必须写入确定性 queue_id，供启动对账精确匹配（F-04 的写侧）。
    assert message_event["data"].get("queue_id") == item.id
    await runtime.shutdown()


def _seed_sent_row(db_path, session_id, text, row_id=None):
    row_id = row_id or f"msg_{abs(hash(text)) % 1_000_000:06d}"
    conn = connect(db_path)
    try:
        with conn:
            conn.execute(
                "INSERT INTO queue_messages (id, session_id, text, images, status, created_at) "
                "VALUES (?,?,?,?,?,?)",
                (row_id, session_id, text, json.dumps([]), "sent", "2026-01-01T00:00:00Z"),
            )
    finally:
        conn.close()
    return row_id


def test_reconcile_marks_truly_lost_row_failed_despite_similar_text(tmp_path):
    """F-04：相似文本/通配符不得把真正丢失的 sent 行误判为已投递。"""
    store = EventStore(tmp_path / "harness.sqlite3")
    session_id = store.create_session(title="recon")["id"]
    # 丢失行含 %；会话里已有另一条“看起来像”的已投递消息（旧 LIKE 会误判命中）
    lost_id = _seed_sent_row(store.db_path, session_id, "100% done")
    store.append_event(session_id, "user.message", {"text": "100 percent done"})

    lost = store.reconcile_sent_queue()
    assert [row["id"] for row in lost] == [lost_id]
    rows = {row["id"]: row for row in _db_queue_rows(store.db_path, session_id)}
    assert rows[lost_id]["status"] == "failed"
    assert "restart" in rows[lost_id]["error"]


def test_reconcile_keeps_delivered_row_matched_by_exact_text(tmp_path):
    """F-04：老数据（无 queue_id）退回 text 精确相等；子串/相似文本不算已投递。"""
    store = EventStore(tmp_path / "harness.sqlite3")
    session_id = store.create_session(title="recon")["id"]
    delivered_id = _seed_sent_row(store.db_path, session_id, "done")
    # 子串匹配会命中，但精确相等不成立 → 仍应判失败
    lost_id = _seed_sent_row(store.db_path, session_id, "done and more")
    store.append_event(session_id, "user.message", {"text": "done"})

    lost = store.reconcile_sent_queue()
    assert [row["id"] for row in lost] == [lost_id]
    rows = {row["id"]: row for row in _db_queue_rows(store.db_path, session_id)}
    assert rows[delivered_id]["status"] == "sent"
    assert rows[lost_id]["status"] == "failed"


async def test_promoted_delivery_writes_queue_id_and_survives_reconcile(tmp_path):
    """F-04：promote 投递写 queue_id，reconcile 精确命中、不误标失败。"""
    store, runtime = _runtime(tmp_path, MockProvider(text="ok"))
    session_id = store.create_session(title="promote", workspace=str(tmp_path), mode="full")["id"]
    item = runtime.enqueue_message(session_id, text="立即发送我", mode="full")

    result = await runtime.promote_queued(session_id, item.id)
    assert result["status"] == "sent"
    await _wait_until(
        lambda: any(e["type"] == "run.completed" for e in store.all_events(session_id)),
        timeout=5,
    )
    message = next(
        e for e in store.all_events(session_id) if e["type"] == "user.message"
    )
    assert message["data"].get("queue_id") == item.id

    assert store.reconcile_sent_queue() == []
    row = next(m for m in runtime.queues.get(session_id).list() if m.id == item.id)
    assert row.status == "sent"
    await runtime.shutdown()


async def test_cancelled_after_completion_keeps_single_terminal_event(tmp_path):
    """F-07：run.completed 落库后取消，不得再追加 run.cancelled。"""
    store, runtime = _runtime(tmp_path, MockProvider(text="完成"))
    session_id = store.create_session(title="terminal", workspace=str(tmp_path), mode="full")["id"]

    in_flush = asyncio.Event()
    hold = asyncio.Event()

    async def slow_flush(**_kwargs):
        in_flush.set()
        await hold.wait()
        return False

    runtime._flush_injections = slow_flush
    result = await runtime.start_run(session_id, text="跑一次", model="tiny", mode="full")
    run_id = result["run"]["id"]
    await asyncio.wait_for(in_flush.wait(), timeout=5)
    assert store.get_run(run_id)["status"] == "completed"

    assert await runtime.cancel(run_id) is True
    await asyncio.sleep(0.2)
    types = [e["type"] for e in store.all_events(session_id)]
    assert types.count("run.completed") == 1
    assert "run.cancelled" not in types
    assert store.get_run(run_id)["status"] == "completed"
    await runtime.shutdown()


class RecordingProvider:
    name = "recording"

    def __init__(self):
        self.requests: list[ChatRequest] = []

    async def stream(self, request: ChatRequest):
        self.requests.append(request)
        is_summary = any(
            "You maintain the compaction summary for Budian Harness"
            in str(message.content)
            for message in request.messages
        )
        text = (
            "## Decisions\n- COMPACTED-SUMMARY\n"
            "## Files changed\n- (none)\n"
            "## Current task and remaining work\n- (none)\n"
            "## Constraints and pitfalls\n- (none)\n"
            "## Key commands\n- (none)"
        ) if is_summary else "ok"
        yield Chunk(type="text", text=text)
        yield Chunk(type="usage", usage={"prompt_tokens": 10, "completion_tokens": 1})
        yield Chunk(type="done")


async def test_manual_compact_summary_is_injected_into_next_request(tmp_path):
    """F-08：手动 compact_session 后，下一次请求必须携带压缩摘要
    （前缀缓存改造后位于末尾合成的 <context-reminder>，不进 system）。"""
    provider = RecordingProvider()
    store, runtime = _runtime(tmp_path, provider, model_contexts={"tiny": 200_000})
    session_id = store.create_session(
        title="manual-compact", workspace=str(tmp_path), mode="full",
    )["id"]
    for index in range(6):
        store.append_event(session_id, "user.message", {"text": f"OLD-USER-{index}" + "u" * 400})
        store.append_event(session_id, "assistant.message", {"text": f"OLD-ASSISTANT-{index}" + "a" * 400})
        store.append_event(session_id, "tool.result", {
            "tool_call_id": f"c{index}", "content": "R" * 3000,
        })

    manual = await runtime.compact_session(session_id, "tiny")
    assert manual["triggered"] is True
    assert manual["after_tokens"] < manual["before_tokens"]

    queue = runtime.bus.subscribe(session_id)
    try:
        await runtime.start_run(session_id, text="继续", model="tiny", mode="full")
        while True:
            event = await asyncio.wait_for(queue.get(), timeout=10)
            if event["type"] in {"run.completed", "run.failed"}:
                break
    finally:
        runtime.bus.unsubscribe(session_id, queue)

    run_request = next(
        request for request in provider.requests
        if any(
            message.role == "user" and str(message.content) == "继续"
            for message in request.messages
        )
    )
    reminder = next(
        m for m in run_request.messages
        if m.role == "user" and "<context-reminder>" in str(m.content)
    )
    assert "Compaction handoff summary" in reminder.content
    assert "COMPACTED-SUMMARY" in reminder.content
    # 压缩摘要属于动态内容：system（前缀缓存静态段）不得再携带它。
    system = next(m for m in run_request.messages if m.role == "system")
    assert "Compaction handoff summary" not in system.content
    assert "COMPACTED-SUMMARY" not in system.content
    await runtime.shutdown()


def test_ws_replay_dedupes_live_events_written_during_replay(tmp_path):
    """F-02：先订阅再回放时，回放期间写入的事件不得在 live 阶段重复发送。"""
    settings = Settings(data_dir=tmp_path / "data", provider="mock", serve_ui=False)
    with TestClient(create_app(settings, provider=MockProvider())) as client:
        session_id = client.post("/api/sessions", json={"title": "ws-dedupe"}).json()["id"]
        store = client.app.state.store
        runtime = client.app.state.runtime
        for index in range(20):
            store.append_event(session_id, "plan.updated", {"items": [{"id": f"p{index}"}]})

        raced_box: dict[str, dict] = {}
        racer_started = threading.Lock()
        started_once = {"value": False}

        def start_racer():
            time.sleep(0.1)  # 订阅后、回放首次查询（0.3s 延迟）之前落库
            raced_box["event"] = runtime._append(
                session_id, "plan.updated", {"items": [{"id": "raced"}]},
            )

        original_subscribe = runtime.bus.subscribe

        def subscribe_and_start_racer(session_id, *args, **kwargs):
            queue = original_subscribe(session_id, *args, **kwargs)
            with racer_started:
                if not started_once["value"]:
                    started_once["value"] = True
                    threading.Thread(target=start_racer, daemon=True).start()
            return queue

        runtime.bus.subscribe = subscribe_and_start_racer

        original_list_events = store.list_events

        def delayed_first_page(session_id, *, after_seq=0, limit=500):
            if after_seq == 0:
                # 把「订阅之后、首次回放查询之前」的窗口放大到确定包含 racer 写入；
                # 只有一页数据，不会拖慢测试。
                time.sleep(0.3)
            return original_list_events(session_id, after_seq=after_seq, limit=limit)

        store.list_events = delayed_first_page

        collected = {"ws1": [], "ws2": []}

        def reader(name, socket):
            try:
                while True:
                    collected[name].append(socket.receive_json())
            except Exception:
                pass

        with client.websocket_connect(f"/ws/sessions/{session_id}?after=0") as ws1:
            t1 = threading.Thread(target=reader, args=("ws1", ws1), daemon=True)
            t1.start()
            with client.websocket_connect(f"/ws/sessions/{session_id}?after=0") as ws2:
                t2 = threading.Thread(target=reader, args=("ws2", ws2), daemon=True)
                t2.start()
                time.sleep(1.0)  # 回放 + live 队列都处理完
                try:
                    ws2.close()
                except Exception:
                    pass
            try:
                ws1.close()
            except Exception:
                pass
            t1.join(timeout=2)
            t2.join(timeout=2)

        raced = raced_box["event"]
        for name, messages in collected.items():
            seqs = [m["seq"] for m in messages if isinstance(m.get("seq"), int)]
            assert seqs == sorted(seqs), f"{name} seq 乱序"
            assert len(seqs) == len(set(seqs)), (
                f"{name} 出现重复 seq: {sorted({s for s in seqs if seqs.count(s) > 1})}"
            )
            assert seqs.count(raced["seq"]) == 1, f"{name} raced 事件应恰好收到 1 次"
            assert set(seqs) == set(range(1, raced["seq"] + 1)), f"{name} 回放不完整"


def test_reconcile_duplicate_text_claims_one_row_each(tmp_path):
    """重复文本：一条历史消息只能认领一条队列行，否则真丢失的行会停在 sent。

    审计（2026-12-14）：用户先后两次发送完全相同文本时，第一条已投递的消息会让
    第二条丢失行也被判定为“已投递”——既不失败也不重试，UI 永远显示已发送。
    """
    store = EventStore(tmp_path / "harness.sqlite3")
    session_id = store.create_session(title="recon-dup")["id"]
    delivered_id = _seed_sent_row(store.db_path, session_id, "重试一下", row_id="msg_dup_first")
    lost_id = _seed_sent_row(store.db_path, session_id, "重试一下", row_id="msg_dup_second")
    store.append_event(session_id, "user.message", {"text": "重试一下"})

    lost = store.reconcile_sent_queue()

    assert [row["id"] for row in lost] == [lost_id]
    rows = {row["id"]: row for row in _db_queue_rows(store.db_path, session_id)}
    assert rows[delivered_id]["status"] == "sent"
    assert rows[lost_id]["status"] == "failed"


def test_reconcile_text_fallback_disabled_once_queue_id_exists(tmp_path):
    """会话里已经出现 queue_id 投递记录时，不再用文本猜测（防止重复文本误判）。"""
    store = EventStore(tmp_path / "harness.sqlite3")
    session_id = store.create_session(title="recon-mixed")["id"]
    lost_id = _seed_sent_row(store.db_path, session_id, "同一句话")
    # 另一个队列行已经用 queue_id 精确投递过
    store.append_event(session_id, "user.message", {"text": "同一句话", "queue_id": "q_other"})

    lost = store.reconcile_sent_queue()

    assert [row["id"] for row in lost] == [lost_id]
