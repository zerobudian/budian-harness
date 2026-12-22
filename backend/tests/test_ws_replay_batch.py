"""WS 可选批量回放：batch=1 时历史按帧打包且顺序/完整性不丢。

旧客户端不带 batch=1 仍走逐条协议；新前端带 batch=1 每帧最多 200 条。
"""
from __future__ import annotations

from fastapi.testclient import TestClient

from budian_harness.app import create_app
from budian_harness.config import Settings
from budian_harness.providers import MockProvider


def _app(tmp_path):
    settings = Settings(data_dir=tmp_path / "data", provider="mock", serve_ui=False)
    return create_app(settings, provider=MockProvider())


def test_batch_replay_delivers_all_events_in_order(tmp_path):
    with TestClient(_app(tmp_path)) as client:
        sid = client.post("/api/sessions", json={"title": "batch"}).json()["id"]
        store = client.app.state.store
        for index in range(2100):
            store.append_event(sid, "plan.updated", {"items": [{"id": f"p{index}", "text": f"t{index}", "status": "pending"}]})
        with client.websocket_connect(f"/ws/sessions/{sid}?after=0&batch=1") as socket:
            seqs: list[int] = []
            frames: list[dict] = []
            replay_done = False
            while True:
                message = socket.receive_json()
                if message.get("type") == "replay.completed":
                    replay_done = True
                    break
                assert message.get("type") == "replay.batch", message.get("type")
                frames.append(message)
                events = message["data"]["events"]
                assert 0 < len(events) <= 200
                for event in events:
                    assert isinstance(event.get("seq"), int)
                    seqs.append(event["seq"])
        assert replay_done
        # 比逐条少得多的帧数；所有历史事件恰好一次且严格递增。
        assert len(frames) <= 20, len(frames)
        assert seqs == sorted(seqs)
        assert len(seqs) == len(set(seqs))
        assert seqs[-1] == store.last_event_seq(sid)
        assert len(seqs) > 2000


def test_batch_param_absent_keeps_legacy_per_event_protocol(tmp_path):
    with TestClient(_app(tmp_path)) as client:
        sid = client.post("/api/sessions", json={"title": "legacy"}).json()["id"]
        store = client.app.state.store
        store.append_event(sid, "session.language", {"language": "zh"})
        store.append_event(sid, "session.language", {"language": "en"})
        with client.websocket_connect(f"/ws/sessions/{sid}?after=0") as socket:
            first = socket.receive_json()
            second = socket.receive_json()
            third = socket.receive_json()
        assert first["type"] == "session.created"
        assert second["type"] == "session.language"
        assert third["type"] == "session.language"
        assert "replay.batch" not in {first["type"], second["type"], third["type"]}
