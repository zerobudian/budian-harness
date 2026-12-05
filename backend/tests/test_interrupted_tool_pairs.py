"""两个 P0 回归：会话被"砖化"的两种路径（审计实测发现）。

P0-A：取消发生在 assistant.message(tool_calls) 落库之后、tool.result 之前，
      留下悬空 tool_call；事件日志 append-only，之后每次请求都 400，会话永久不可用。
P0-B：create_run 之后抛异常（compact 失败 / 磁盘满 / DB 锁）留下 status='running'
      却没有 task 的进程内孤儿 run；之后所有消息被 ActiveRunError 拒绝且无法取消。
"""
from __future__ import annotations

import asyncio
import tempfile
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from budian_harness.app import create_app
from budian_harness.config import Settings
from budian_harness.providers.base import ChatRequest, Chunk
from budian_harness.store import EventStore, repair_tool_call_pairs
from budian_harness.runtime import Runtime


class Capture:
    name = "capture"

    def __init__(self):
        self.requests: list[ChatRequest] = []

    async def stream(self, request):
        self.requests.append(request)
        yield Chunk(type="text", text="ok")


def _assert_pairs_closed(messages):
    """每个 assistant.tool_calls 的每个 id 后面都必须有配对 tool 消息。"""
    for index, message in enumerate(messages):
        calls = getattr(message, "tool_calls", None)
        if not calls:
            continue
        following = messages[index + 1:]
        answered = {m.tool_call_id for m in following if m.role == "tool"}
        for call in calls:
            call_id = call.get("id") if isinstance(call, dict) else None
            if call_id:
                assert call_id in answered, f"dangling tool_call {call_id} would 400 the provider"


def test_repair_inserts_stub_for_every_missing_result():
    messages = [
        {"role": "user", "content": "go"},
        {"role": "assistant", "content": "", "tool_calls": [{"id": "a"}, {"id": "b"}]},
        {"role": "tool", "tool_call_id": "a", "content": "done"},
        {"role": "user", "content": "next"},
    ]
    repaired = repair_tool_call_pairs(messages)
    assert [m["role"] for m in repaired] == ["user", "assistant", "tool", "tool", "user"]
    assert repaired[2]["tool_call_id"] == "a"
    assert repaired[3]["tool_call_id"] == "b" and "interrupted" in repaired[3]["content"]
    # 幂等：再修一次不新增消息
    assert repair_tool_call_pairs(repaired) == repaired
    # 完整配对的历史不被改动
    complete = [
        {"role": "user", "content": "go"},
        {"role": "assistant", "content": "", "tool_calls": [{"id": "a"}]},
        {"role": "tool", "tool_call_id": "a", "content": "done"},
    ]
    assert repair_tool_call_pairs(complete) == complete


@pytest.mark.asyncio
async def test_cancelled_tool_call_does_not_brick_the_next_request():
    with tempfile.TemporaryDirectory() as raw:
        tmp = Path(raw)
        store = EventStore(tmp / "h.sqlite3")
        provider = Capture()
        runtime = Runtime(store, provider, Settings(data_dir=tmp, provider="mock", serve_ui=False),
                          default_model="m", model_contexts={"m": 100_000})
        sid = store.create_session(title="dangling", workspace=str(tmp), mode="full")["id"]
        # 复刻"取消在工具结果落库前"的事件序列
        store.append_event(sid, "user.message", {"message_id": "msg1", "text": "跑个长命令"})
        store.append_event(sid, "assistant.message", {
            "message_id": "msg2", "text": "",
            "tool_calls": [{"id": "call_x", "type": "function",
                            "function": {"name": "shell", "arguments": "{}"}}],
        })
        store.append_event(sid, "tool.call", {"tool_call_id": "call_x", "name": "shell"})
        store.append_event(sid, "run.cancelled", {"run_id": "run_old"})

        await runtime.start_run(sid, text="继续", model="m", effort="high", mode="full")
        await asyncio.sleep(0.4)
        await runtime.shutdown()

        assert provider.requests, "run never reached the provider"
        sent = provider.requests[0].messages
        _assert_pairs_closed(sent)


def test_compact_failure_finishes_run_and_keeps_session_usable(tmp_path):
    settings = Settings(data_dir=tmp_path / "data", provider="mock", serve_ui=False)

    def boom(self, session_id, model):  # noqa: ANN001
        raise RuntimeError("compaction blew up")

    # 内部异常按 500 返回而不是抛给测试（要验证的是“收尾 + 会话仍可用”）
    with TestClient(create_app(settings, provider=Capture()), raise_server_exceptions=False) as client:
        sid = client.post("/api/sessions", json={"title": "compact-boom", "mode": "full"}).json()["id"]
        runtime = client.app.state.runtime
        original = Runtime.compact_session
        Runtime.compact_session = boom
        try:
            response = client.post(f"/api/sessions/{sid}/messages", json={"text": "/compact"})
        finally:
            Runtime.compact_session = original
        assert response.status_code in {400, 500}, response.text
        # 关键：不能留下 running 的孤儿 run
        assert client.app.state.store.active_run(sid) is None
        runs = [r for r in client.app.state.store.list_runs() if r["session_id"] == sid]
        assert runs and runs[-1]["status"] == "failed"
        # 会话仍然可用
        again = client.post(f"/api/sessions/{sid}/messages", json={"text": "普通消息"})
        assert again.status_code == 200, again.text
