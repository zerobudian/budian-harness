"""WS 重连回放必须完整：以前固定 limit=2000，长会话尾部事件无声丢失。

审计实测：2501 个事件的会话重连后只回放 2000 条，501 条消失，且前端没有任何缺口检测。
"""
from __future__ import annotations

from fastapi.testclient import TestClient

from budian_harness.app import create_app
from budian_harness.config import Settings
from budian_harness.providers import MockProvider


def test_replay_delivers_every_event_beyond_2000(tmp_path):
    settings = Settings(data_dir=tmp_path / "data", provider="mock", serve_ui=False)
    with TestClient(create_app(settings, provider=MockProvider())) as client:
        sid = client.post("/api/sessions", json={"title": "long"}).json()["id"]
        store = client.app.state.store
        # 造 2100 个事件（超过旧的 2000 上限）
        for index in range(2100):
            store.append_event(sid, "plan.updated", {"items": [{"id": f"p{index}", "text": f"t{index}", "status": "pending"}]})
        with client.websocket_connect(f"/ws/sessions/{sid}?after=0") as socket:
            seen = 0
            replay_done = False
            while True:
                message = socket.receive_json()
                if message.get("type") == "replay.completed":
                    replay_done = True
                    assert message["data"]["events"] > 2000
                    break
                if isinstance(message.get("seq"), int):
                    seen += 1
            assert seen > 2000, f"只回放了 {seen} 条（旧实现停在 2000）"
            assert replay_done
