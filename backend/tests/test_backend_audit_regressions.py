"""后端审查回归：transient 锚点水位与启动终态对账。"""
from __future__ import annotations

import gc
import weakref

from fastapi.testclient import TestClient

from budian_harness.app import create_app, should_forward_live_event
from budian_harness.config import Settings
from budian_harness.providers import MockProvider
from budian_harness.runtime import Runtime
from budian_harness.store import EventStore


def test_direct_store_append_advances_transient_anchor(tmp_path):
    """指令 / 定时触发等直接写 store 的事件也必须推进 transient 水位。

    修复前 EventBus 只在 bus.publish 的持久化事件里更新水深，直接 append
    的事件会让 anchor_seq 滞后；客户端重连回放到该事件后，新发布的
    transient 会被 should_forward_live_event 误判为过期而丢弃。
    """
    store = EventStore(tmp_path / "harness.sqlite3")
    settings = Settings(data_dir=tmp_path, provider="mock", serve_ui=False)
    runtime = Runtime(store, None, settings)
    session_id = store.create_session(title="watermark")["id"]
    queue = runtime.bus.subscribe(session_id)

    # 模拟 PUT /api/sessions/{id}/directives 与 schedule.fire 的直写路径。
    store.append_event(session_id, "session.directives", {"user_instruction": "x"})
    runtime.bus.publish(session_id, {
        "type": "assistant.delta", "transient": True, "data": {"text": "fresh"},
    })

    event = queue.get_nowait()
    assert event["anchor_seq"] == store.last_seq(session_id) == 2
    # 以重放游标 = 最新已落库序号模拟回放结束，刚发布的 transient 必须仍可发送。
    assert should_forward_live_event(event, cursor=store.last_seq(session_id))


def test_old_transient_before_direct_append_is_still_stale(tmp_path):
    """修复不能把所有 transient 都放行：直写事件之前的旧 transient 仍应判过期。"""
    store = EventStore(tmp_path / "harness.sqlite3")
    settings = Settings(data_dir=tmp_path, provider="mock", serve_ui=False)
    runtime = Runtime(store, None, settings)
    session_id = store.create_session(title="stale")["id"]
    queue = runtime.bus.subscribe(session_id)

    runtime.bus.publish(session_id, {
        "type": "assistant.delta", "transient": True, "data": {"text": "old"},
    })
    old = queue.get_nowait()
    store.append_event(session_id, "session.directives", {"user_instruction": "x"})

    assert old["anchor_seq"] == 1
    assert not should_forward_live_event(old, cursor=store.last_seq(session_id))


def test_directives_api_append_advances_transient_anchor(tmp_path):
    """PUT directives 的真实写入路径也必须通过 store 监听推进 transient 水位。"""
    settings = Settings(data_dir=tmp_path / "data", provider="mock", serve_ui=False)
    with TestClient(create_app(settings, provider=MockProvider())) as client:
        session_id = client.post(
            "/api/sessions", json={"title": "directives-watermark"}
        ).json()["id"]
        store = client.app.state.store
        runtime = client.app.state.runtime
        queue = runtime.bus.subscribe(session_id)

        response = client.put(
            f"/api/sessions/{session_id}/directives",
            json={"user_instruction": "保持中文回复"},
        )
        assert response.status_code == 200

        expected = store.last_seq(session_id)
        runtime.bus.publish(session_id, {
            "type": "assistant.delta",
            "session_id": session_id,
            "transient": True,
            "data": {"text": "fresh"},
        })
        assert queue.get_nowait()["anchor_seq"] == expected


def test_startup_reconciliation_prefers_persisted_terminal_event(tmp_path):
    """崩溃在终态事件落库之后、finish_run 之前：启动时不得再补 run.interrupted。"""
    settings = Settings(data_dir=tmp_path / "data", provider="mock", serve_ui=False)
    store = EventStore(settings.db_path)
    session_id = store.create_session(title="crash", workspace=str(tmp_path), mode="full")["id"]
    run = store.create_run(session_id, model="m", effort="high")
    store.append_event(session_id, "run.completed", {
        "run_id": run["id"], "usage": {"total_tokens": 12},
    })

    with TestClient(create_app(settings, provider=MockProvider())) as client:
        row = client.app.state.store.get_run(run["id"])
        assert row["status"] == "completed", row
        events = client.get(f"/api/sessions/{session_id}/events").json()["events"]
        terminals = [
            event["type"] for event in events
            if event["type"] in {"run.completed", "run.failed", "run.cancelled", "run.interrupted"}
            and (event.get("data") or {}).get("run_id") == run["id"]
        ]
        assert terminals == ["run.completed"], terminals
        assert client.app.state.reconciled_runs == 1
        # 会话保持可用。
        assert client.post(f"/api/sessions/{session_id}/messages", json={"text": "继续"}).status_code == 200


def test_store_event_listeners_are_weak(tmp_path):
    """监听器必须是弱引用，否则共享 store 的旧 Runtime/EventBus 永远不会被回收。"""
    store = EventStore(tmp_path / "harness.sqlite3")
    calls: list[int] = []

    class Sink:
        def observe(self, session_id: str, seq: int) -> None:
            calls.append(seq)

    sink = Sink()
    store.add_event_listener(sink.observe)
    session_id = store.create_session(title="weak-listener")["id"]
    assert calls == [1]
    ref = weakref.ref(sink)
    del sink
    gc.collect()
    assert ref() is None, "EventStore 用强引用钉住了监听者（EventBus）"
    # 已回收的监听器被跳过并清理，不影响后续落库。
    store.append_event(session_id, "plan.updated", {})
    assert len(store._event_listeners) == 0


def test_eventbus_releases_watermarks_with_last_subscriber(tmp_path):
    """水位只对活跃订阅者有含义：最后一个订阅者离开后释放，重新订阅可预热。"""
    store = EventStore(tmp_path / "harness.sqlite3")
    settings = Settings(data_dir=tmp_path, provider="mock", serve_ui=False)
    runtime = Runtime(store, None, settings)
    session_id = store.create_session(title="watermark-lifecycle")["id"]
    first = runtime.bus.subscribe(session_id)
    second = runtime.bus.subscribe(session_id)
    store.append_event(session_id, "plan.updated", {})
    assert runtime.bus._watermarks[session_id] == store.last_seq(session_id) == 2

    runtime.bus.unsubscribe(session_id, first)
    assert session_id in runtime.bus._watermarks
    runtime.bus.unsubscribe(session_id, second)
    assert session_id not in runtime.bus._subscribers
    assert session_id not in runtime.bus._watermarks

    # 无订阅者时发布不创建水位记录。
    runtime.bus.publish(session_id, {
        "type": "assistant.delta", "transient": True, "data": {},
    })
    assert session_id not in runtime.bus._watermarks

    # 重新订阅时从 store 预热，历史序号不丢。
    third = runtime.bus.subscribe(session_id)
    assert runtime.bus._watermarks[session_id] == store.last_seq(session_id)
    runtime.bus.unsubscribe(session_id, third)


def test_runtime_event_listener_is_not_collected_while_runtime_is_alive(tmp_path):
    """Runtime 持有 EventBus，GC 后弱监听仍必须继续推进水位。"""
    store = EventStore(tmp_path / "harness.sqlite3")
    settings = Settings(data_dir=tmp_path, provider="mock", serve_ui=False)
    runtime = Runtime(store, None, settings)
    session_id = store.create_session(title="listener-alive")["id"]
    queue = runtime.bus.subscribe(session_id)
    assert runtime.bus._watermarks[session_id] == store.last_seq(session_id) == 1

    gc.collect()
    store.append_event(session_id, "plan.updated", {"items": []})
    assert runtime.bus._watermarks[session_id] == store.last_seq(session_id) == 2
    runtime.bus.unsubscribe(session_id, queue)


def test_shared_store_drops_dead_runtime_listener_but_keeps_active_runtime(tmp_path):
    """共享 store 上旧 Runtime 的监听可回收，存活 Runtime 仍能推进水位。"""
    store = EventStore(tmp_path / "harness.sqlite3")
    settings = Settings(data_dir=tmp_path, provider="mock", serve_ui=False)
    active = Runtime(store, None, settings)
    retired = Runtime(store, None, settings)
    session_id = store.create_session(title="multi-runtime")["id"]
    queue = active.bus.subscribe(session_id)
    retired_bus = weakref.ref(retired.bus)
    del retired
    gc.collect()
    assert retired_bus() is None

    store.append_event(session_id, "plan.updated", {"items": []})
    assert active.bus._watermarks[session_id] == store.last_seq(session_id) == 2
    live_listeners = [ref for ref in store._event_listeners if ref() is not None]
    assert len(live_listeners) == 1
    active.bus.unsubscribe(session_id, queue)
