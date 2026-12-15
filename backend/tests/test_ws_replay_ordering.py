"""重连回放期间 transient 事件不能排到已回放终态之后。

故障形态（P0）：assistant 最终文本/工具循环已结束，但 UI 仍显示运行中、发送键
仍是停止。根因之一是 WS 重放期间的乱序：

- 服务端先 subscribe 再回放历史；回放期间发布的事件同时进入 live 队列。
- transient 事件（assistant.delta / run.status）没有 seq，旧实现发送时不判断它与
  已回放事件的前后关系。
- 如果回放已经送达了 run.completed，live 队列里更早发布的 assistant.delta 随后
  还会被转发；前端收到后再次 setBusy(true)/streaming=true，而不会再有终态事件，
  页面就永久停在“运行中”。

修复：发布 transient 时记录发布瞬间已落库的最大 seq（anchor_seq），WS 发送端
按回放游标丢弃已被覆盖的旧 transient；前端再做一层 anchor 防御。
"""
from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from budian_harness.app import create_app, should_forward_live_event
from budian_harness.config import Settings
from budian_harness.providers import MockProvider
from budian_harness.runtime import EventBus


def test_transient_events_carry_publish_watermark():
    bus = EventBus(seq_provider=lambda session_id: 41)
    queue = bus.subscribe("ses_a")
    bus.publish("ses_a", {"type": "assistant.delta", "transient": True, "data": {}})
    first = queue.get_nowait()
    assert first["anchor_seq"] == 41, "transient 必须带上发布时已落库的最大序号"

    bus.publish("ses_a", {"type": "run.completed", "seq": 42, "data": {}})
    bus.publish("ses_a", {"type": "assistant.delta", "transient": True, "data": {}})
    queue.get_nowait()  # run.completed
    last = queue.get_nowait()
    assert last["anchor_seq"] == 42, "持久化事件必须推进 transient 锚点"


def test_stale_transient_is_dropped_after_replayed_terminal():
    stale_delta = {"type": "assistant.delta", "transient": True, "anchor_seq": 7}
    fresh_delta = {"type": "assistant.delta", "transient": True, "anchor_seq": 9}
    terminal = {"type": "run.completed", "seq": 9}
    later = {"type": "run.completed", "seq": 10}

    assert not should_forward_live_event(stale_delta, 9)
    assert should_forward_live_event(fresh_delta, 9), "同水位的新 delta 仍应转发"
    assert not should_forward_live_event(terminal, 9), "已回放的持久化事件不能重复发送"
    assert should_forward_live_event(later, 9)
    # 旧格式（没有 anchor_seq）的 transient 保持原样，不前向不兼容。
    assert should_forward_live_event({"type": "assistant.delta", "transient": True}, 9)


def _read_app_source() -> str:
    module = Path(__file__).resolve().parents[1] / "budian_harness" / "app.py"
    return module.read_text(encoding="utf-8")


def test_ws_sender_uses_live_forward_filter_and_advances_cursor():
    source = _read_app_source()
    assert "if not should_forward_live_event(event, cursor):" in source
    # live 持久化事件送达后也要推进游标，后续旧 transient 才能判断为过期。
    assert "if isinstance(seq, int):\n                    cursor = max(cursor, seq)" in source


def test_replayed_terminal_is_not_followed_by_stale_live_delta(tmp_path):
    """回放送达 run.completed 之后，回放期间排队的旧 assistant.delta 不得再发送。"""
    settings = Settings(data_dir=tmp_path / "data", provider="mock", serve_ui=False)
    with TestClient(create_app(settings, provider=MockProvider())) as client:
        sid = client.post("/api/sessions", json={"title": "ordering"}).json()["id"]
        store = client.app.state.store
        runtime = client.app.state.runtime
        original_list_events = store.list_events
        injected = {"done": False}

        def list_events_with_race(session_id, *, after_seq=0, limit=500):
            if session_id == sid and not injected["done"]:
                injected["done"] = True
                # 1) 回放期间发布一条旧 transient：锚点是当前已落库的 seq。
                runtime.bus.publish(sid, {
                    "type": "assistant.delta",
                    "session_id": sid,
                    "transient": True,
                    "created_at": "2026-12-15T00:00:00+00:00",
                    "data": {"text": "stale"},
                })
                # 2) 落库并发布 run.completed；随后的回放会把它发给客户端。
                terminal = store.append_event(sid, "run.completed", {
                    "run_id": "run_race", "message_id": None,
                })
                runtime.bus.publish(sid, terminal)
                batch = original_list_events(session_id, after_seq=after_seq, limit=limit)
                # 3) 回放批次返回后再发布一条新持久化事件：它不在本批回放里，
                #    作为 live 事件送达，用来确认发送端已经越过回放边界。
                sentinel = store.append_event(sid, "session.language", {"language": "zh"})
                runtime.bus.publish(sid, sentinel)
                return batch
            return original_list_events(session_id, after_seq=after_seq, limit=limit)

        store.list_events = list_events_with_race
        try:
            with client.websocket_connect(f"/ws/sessions/{sid}?after=0") as socket:
                first = socket.receive_json()
                second = socket.receive_json()
                third = socket.receive_json()
        finally:
            store.list_events = original_list_events

        assert injected["done"]
        assert first["type"] == "session.created"
        assert second["type"] == "run.completed", "终态应先随回放送达"
        assert third["type"] == "session.language", "回放结束后应直接收到新事件"
        assert all(message["type"] != "assistant.delta" for message in (first, second, third)), (
            "旧 transient 在 run.completed 之后补发会重新点亮 busy/streaming"
        )
