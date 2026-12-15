"""WS 层多订阅者重放：两个客户端同时连接、回放期间产生 live 事件。

每个订阅者必须拥有独立游标与队列：live 持久化事件按 seq 去重、顺序递增，
transient 不能丢也不能重复；一个订阅者断开不得影响另一个，且最后一个断开
后 bus 不残留订阅者。
"""
from __future__ import annotations

from fastapi.testclient import TestClient

from budian_harness.app import create_app
from budian_harness.config import Settings
from budian_harness.providers import MockProvider


def test_two_subscribers_replay_with_live_events_and_independent_disconnect(tmp_path):
    settings = Settings(data_dir=tmp_path / "data", provider="mock", serve_ui=False)
    with TestClient(create_app(settings, provider=MockProvider())) as client:
        session_id = client.post("/api/sessions", json={"title": "multi"}).json()["id"]
        store = client.app.state.store
        runtime = client.app.state.runtime
        # 回放历史：session.created(seq1) + 2 条 plan.updated(seq2, seq3)
        for index in range(2):
            store.append_event(session_id, "plan.updated", {
                "items": [{"id": f"p{index}", "text": "t", "status": "pending"}],
            })

        original_list_events = store.list_events
        calls: list[int] = []
        injected = {"done": False}

        def list_events_with_live(session_id_arg, *, after_seq=0, limit=500):
            if session_id_arg == session_id:
                calls.append(after_seq)
                # 第二个订阅者的回放进行期间注入 2 条持久化事件 + 1 条 transient。
                if len(calls) == 2 and not injected["done"]:
                    injected["done"] = True
                    for index in range(2):
                        event = store.append_event(session_id, "plan.updated", {
                            "items": [{"id": f"live{index}", "text": "t", "status": "pending"}],
                        })
                        runtime.bus.publish(session_id, event)
                    runtime.bus.publish(session_id, {
                        "type": "assistant.delta",
                        "session_id": session_id,
                        "transient": True,
                        "created_at": "2026-12-15T00:00:00+00:00",
                        "data": {"text": "live delta"},
                    })
            return original_list_events(
                session_id_arg, after_seq=after_seq, limit=limit
            )

        store.list_events = list_events_with_live
        try:
            with client.websocket_connect(f"/ws/sessions/{session_id}?after=0") as first:
                with client.websocket_connect(f"/ws/sessions/{session_id}?after=0") as second:
                    assert len(runtime.bus._subscribers.get(session_id, set())) == 2
                    stream1 = [first.receive_json() for _ in range(6)]
                    stream2 = [second.receive_json() for _ in range(6)]

                    assert injected["done"], "回放期间未触发 live 注入"
                    assert len(calls) == 2
                    for stream in (stream1, stream2):
                        assert [message["seq"] for message in stream
                                if isinstance(message.get("seq"), int)] == [1, 2, 3, 4, 5]
                        deltas = [m for m in stream if m["type"] == "assistant.delta"]
                        assert len(deltas) == 1, "transient 必须恰好送达一次"
                        assert deltas[0]["transient"] is True
                        assert deltas[0]["anchor_seq"] == 5
                        assert stream[-1]["type"] == "assistant.delta"
                # 第二个订阅者已断开，第一个仍收到后续 live 事件。
                assert len(runtime.bus._subscribers.get(session_id, set())) == 1
                extra = store.append_event(session_id, "plan.updated", {"items": []})
                runtime.bus.publish(session_id, extra)
                tail = first.receive_json()
                assert tail["type"] == "plan.updated" and tail["seq"] == 6
            # 最后一个订阅者断开后 bus 不残留状态。
            assert session_id not in runtime.bus._subscribers
            assert session_id not in runtime.bus._watermarks
        finally:
            store.list_events = original_list_events


def test_reconnect_after_last_subscriber_reheats_watermark(tmp_path):
    """全部 WS 断开后释放水位；重连从 store 预热，后续 live transient 不丢。"""
    settings = Settings(data_dir=tmp_path / "data", provider="mock", serve_ui=False)
    with TestClient(create_app(settings, provider=MockProvider())) as client:
        session_id = client.post("/api/sessions", json={"title": "ws-reconnect"}).json()["id"]
        store = client.app.state.store
        runtime = client.app.state.runtime
        with client.websocket_connect(f"/ws/sessions/{session_id}?after=0") as socket:
            first = socket.receive_json()
            assert first["seq"] == 1 and first["type"] == "session.created"
        assert session_id not in runtime.bus._subscribers
        assert session_id not in runtime.bus._watermarks

        # 无订阅者期间：直接落库和 transient 发布都不能缓存水位。
        persisted = store.append_event(session_id, "plan.updated", {"items": []})
        assert persisted["seq"] == 2
        runtime.bus.publish(session_id, {
            "type": "assistant.delta",
            "session_id": session_id,
            "transient": True,
            "data": {"text": "dropped-while-offline"},
        })
        assert session_id not in runtime.bus._watermarks

        with client.websocket_connect(f"/ws/sessions/{session_id}?after=0") as socket:
            replayed = [socket.receive_json(), socket.receive_json()]
            assert [(item["seq"], item["type"]) for item in replayed] == [
                (1, "session.created"),
                (2, "plan.updated"),
            ]
            assert runtime.bus._watermarks[session_id] == store.last_seq(session_id) == 2

            runtime.bus.publish(session_id, {
                "type": "assistant.delta",
                "session_id": session_id,
                "transient": True,
                "data": {"text": "fresh"},
            })
            fresh = socket.receive_json()
            assert fresh["type"] == "assistant.delta" and fresh["anchor_seq"] == 2

            live = store.append_event(session_id, "plan.updated", {"items": []})
            runtime.bus.publish(session_id, live)
            tail = socket.receive_json()
            assert tail["type"] == "plan.updated" and tail["seq"] == 3

        assert session_id not in runtime.bus._subscribers
        assert session_id not in runtime.bus._watermarks
