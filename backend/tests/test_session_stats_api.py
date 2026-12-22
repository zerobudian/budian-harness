from __future__ import annotations

from fastapi.testclient import TestClient


def test_stats_endpoint_404_for_missing_session(client: TestClient):
    response = client.get("/api/sessions/ses_missing/stats")
    assert response.status_code == 404
    assert response.json()["detail"] == "session not found"


def test_stats_endpoint_empty_session_contract(client: TestClient):
    session = client.post("/api/sessions", json={"title": "empty"}).json()
    body = client.get(f"/api/sessions/{session['id']}/stats").json()
    assert body["session_id"] == session["id"]
    assert body["input_tokens"] == 0
    assert body["output_tokens"] == 0
    assert body["total_tokens"] == 0
    assert body["cached_tokens"] == 0
    assert body["cache_hit_rate"] == 0.0
    assert body["duration_ms"] == 0
    assert body["generation_ms"] == 0
    assert body["steps"] == 0
    assert body["files_changed"] == 0
    assert body["tokens_per_second"] == 0.0
    assert body["context"] == {"used_tokens": 0, "limit": 0, "percent": 0.0}


def test_stats_endpoint_aggregates_events(client: TestClient):
    session = client.post("/api/sessions", json={"title": "usage"}).json()
    sid = session["id"]
    store = client.app.state.store
    store.append_event(sid, "run.started", {"run_id": "r1", "model": "deepseek-v4.1-flash"})
    store.append_event(sid, "tool.call", {"run_id": "r1", "tool_call_id": "c1"})
    store.append_event(sid, "tool.call", {"run_id": "r1", "tool_call_id": "c2"})
    store.append_event(sid, "assistant.message", {
        "run_id": "r1", "step": 1, "generation_ms": 2_000,
        "usage": {
            "prompt_tokens": 1_500, "completion_tokens": 300,
            "prompt_tokens_details": {"cached_tokens": 1_200},
        },
    })
    for path in ("a.py", "b.py", "a.py"):
        store.append_event(sid, "file.changed", {"run_id": "r1", "path": path})
    store.append_event(sid, "run.completed", {
        "run_id": "r1", "duration_ms": 10_000,
        "usage": {
            "prompt_tokens": 1_500, "completion_tokens": 300,
            "prompt_tokens_details": {"cached_tokens": 1_200},
        },
    })
    store.append_event(sid, "context.updated", {
        "used_tokens": 372_000, "context_limit": 1_000_000, "percent": 0.372,
    })

    body = client.get(f"/api/sessions/{sid}/stats").json()
    assert body["input_tokens"] == 1_500
    assert body["output_tokens"] == 300
    assert body["cached_tokens"] == 1_200
    assert body["cache_hit_rate"] == 0.8
    assert body["duration_ms"] == 10_000
    assert body["generation_ms"] == 2_000
    assert body["steps"] == 2
    assert body["files_changed"] == 2
    # 300 output / 2s 生成区间 = 150 tok/s；整轮 10s 中的工具/排队时间不计。
    assert body["tokens_per_second"] == 150.0
    assert body["context"] == {"used_tokens": 372_000, "limit": 1_000_000, "percent": 0.372}


def test_stats_endpoint_second_call_does_not_rescan(client: TestClient, monkeypatch):
    """面板轮询：没有新事件时不能每次全量重扫（长会话一次约 150ms）。"""
    session = client.post("/api/sessions", json={"title": "incremental"}).json()
    sid = session["id"]
    store = client.app.state.store
    store.append_event(sid, "run.started", {"run_id": "r1"})
    store.append_event(sid, "tool.call", {"run_id": "r1", "tool_call_id": "c1"})

    scans = {"all": 0, "tail": 0}
    original_all = store.all_events
    original_tail = store.list_events

    def counting_all(session_id):
        if session_id == sid:
            scans["all"] += 1
        return original_all(session_id)

    def counting_tail(session_id, **kwargs):
        if session_id == sid:
            scans["tail"] += 1
        return original_tail(session_id, **kwargs)

    monkeypatch.setattr(store, "all_events", counting_all)
    monkeypatch.setattr(store, "list_events", counting_tail)

    first = client.get(f"/api/sessions/{sid}/stats").json()
    second = client.get(f"/api/sessions/{sid}/stats").json()
    assert scans["all"] == 1, "第二次请求不应重新全量扫描"
    assert scans["tail"] == 0, "没有新事件时不应读尾巴"
    assert first == second

    # 追加事件后只喂尾巴，数字要跟着变
    store.append_event(sid, "tool.call", {"run_id": "r1", "tool_call_id": "c2"})
    third = client.get(f"/api/sessions/{sid}/stats").json()
    assert scans["all"] == 1
    assert scans["tail"] >= 1
    assert third["steps"] == first["steps"] + 1


def test_stats_accumulator_rebuilds_when_log_rewinds(client: TestClient):
    """库被重建（seq 倒退）时必须从头算，不能返回陈旧数字。"""

    class FakeStore:
        def __init__(self):
            self.events: list[dict] = []
            self.seq = 0
            self.all_calls = 0

        def append(self, kind, data):
            self.seq += 1
            self.events.append({
                "id": f"e{self.seq}", "seq": self.seq, "type": kind,
                "data": data, "created_at": f"2026-12-14T00:00:{self.seq:02d}.000Z",
            })

        def last_seq(self, session_id):
            return self.events[-1]["seq"] if self.events else 0

        def all_events(self, session_id):
            self.all_calls += 1
            return list(self.events)

        def list_events(self, session_id, *, after_seq=0, limit=500):
            return [e for e in self.events if e["seq"] > after_seq][:limit]

    from budian_harness.app import _session_stats_accumulator

    store = FakeStore()
    store.append("tool.call", {"run_id": "r1"})
    store.append("tool.call", {"run_id": "r1"})
    first = _session_stats_accumulator(client.app, store, "fake-session")
    assert first.result()["steps"] == 2
    assert store.all_calls == 1

    # 模拟数据库被替换：只剩一条事件，seq 从 1 重新开始
    store.events = [{"id": "n1", "seq": 1, "type": "tool.call", "data": {"run_id": "r2"},
                     "created_at": "2026-12-14T00:10:00.000Z"}]
    rebuilt = _session_stats_accumulator(client.app, store, "fake-session")
    assert store.all_calls == 2, "seq 倒退必须重建"
    assert rebuilt.result()["steps"] == 1
