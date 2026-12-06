"""注入持久化：后台 Shell 完成 / 子代理结果 / 问题答案不再因进程死亡而消失。

此前 _pending_injections 纯内存——引擎被杀（本环境高频事件）后，
父代理永远不知道子代理完成了、后台命令结束了、用户答了什么。
现在：入队即落 injection.queued 事件，投递后标 injection.delivered，
启动对账把未投递的放回内存队列。
"""
from __future__ import annotations

import asyncio
import tempfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from budian_harness.app import create_app
from budian_harness.config import Settings
from budian_harness.providers.base import ChatRequest, Chunk
from budian_harness.runtime import Runtime
from budian_harness.store import EventStore


class TwoStep:
    """第一步工具调用制造 active run，第二步收尾。"""

    name = "two-step"

    def __init__(self):
        self.requests: list[ChatRequest] = []

    async def stream(self, request: ChatRequest):
        self.requests.append(request)
        if len(self.requests) == 1:
            yield Chunk(type="tool_call", tool_call={
                "index": 0, "id": "call_bg", "type": "function",
                "function": {"name": "shell", "arguments": '{"command":"start_bg"}'},
            })
        else:
            yield Chunk(type="text", text="收到注入并收尾")
        yield Chunk(type="done")


def test_enqueue_writes_durable_event_and_restore_recovers(tmp_path):
    with tempfile.TemporaryDirectory() as raw:
        store = EventStore(Path(raw) / "h.sqlite3")
        provider = TwoStep()
        runtime = Runtime(store, provider, Settings(data_dir=Path(raw), provider="mock", serve_ui=False),
                          default_model="m", model_contexts={"m": 100_000})
        sid = store.create_session(title="inj", workspace=str(raw), mode="full")["id"]

        async def phase_one():
            # 起一个 run（活跃中直接入队走 _queue_injection）
            await runtime.start_run(sid, text="开始", model="m", effort="high", mode="full")
            await asyncio.sleep(1.2)  # 第一步工具调用后 run 仍活跃（start_bg 等待审批/执行中）
            runtime._queue_injection(sid, "[后台 Shell 完成] sh_test 结果在这里", source="shell")
            await runtime.shutdown()

        asyncio.run(phase_one())
        # 崩溃模拟：内存消失，账本上有 queued、无 delivered
        pending = store.undelivered_injections()
        assert len(pending) == 1 and "sh_test" in str(pending[0]["text"]), pending
        assert pending[0]["source"] == "shell"

        # 新进程（新 runtime）对账恢复
        provider2 = TwoStep()
        runtime2 = Runtime(store, provider2, Settings(data_dir=Path(raw), provider="mock", serve_ui=False),
                           default_model="m", model_contexts={"m": 100_000})
        restored = runtime2.restore_pending_injections()
        assert restored == 1
        assert runtime2._pending_injections.get(sid) and "sh_test" in runtime2._pending_injections[sid][0]

        async def phase_two():
            await runtime2.start_run(sid, text="继续", model="m", effort="high", mode="full")
            await asyncio.sleep(1.5)
            await runtime2.shutdown()

        asyncio.run(phase_two())
        events = store.all_events(sid)
        delivered_texts = [e["data"]["text"] for e in events
                           if e["type"] == "user.message" and e["data"].get("injection")]
        assert any("sh_test" in t for t in delivered_texts), "恢复的注入没有送达"
        assert not store.undelivered_injections(), "投递后账本未清"


def test_delivered_injections_are_not_restored(tmp_path):
    with TestClient(create_app(Settings(data_dir=tmp_path, provider="mock", serve_ui=False), provider=TwoStep())) as client:
        runtime = client.app.state.runtime
        sid = client.post("/api/sessions", json={"title": "done"}).json()["id"]
        runtime._queue_injection(sid, "[子代理完成] 结果", source="child")
        # 手动投递（模拟步内送达）
        for injection_id, text in runtime._pop_injections(sid):
            runtime._append(sid, "user.message", {"message_id": "m", "text": text, "synthetic": True, "injection": True})
            runtime._mark_injection_delivered(sid, injection_id)
        assert client.app.state.store.undelivered_injections() == []
        # 新 runtime 恢复：无残留可恢复
        runtime2 = Runtime(client.app.state.store, TwoStep(),
                           Settings(data_dir=tmp_path, provider="mock", serve_ui=False),
                           default_model="deepseek-v4.1-flash")
        assert runtime2.restore_pending_injections() == 0


def test_startup_lifespan_restores_seeded_injection(tmp_path):
    """app 启动即恢复：直接落一条 queued 事件（模拟上次崩溃），lifespan 应拾起。"""
    store_path = tmp_path / "data" / "harness.sqlite3"
    (tmp_path / "data").mkdir(parents=True, exist_ok=True)
    store = EventStore(store_path)
    sid = store.create_session(title="seeded")["id"]
    store.append_event(sid, "injection.queued", {
        "injection_id": "inj_seeded", "source": "child",
        "text": "[子代理完成] 崩溃前的结果",
    })
    with TestClient(create_app(Settings(data_dir=tmp_path / "data", provider="mock", serve_ui=False), provider=TwoStep())) as client:
        assert client.app.state.injected_restored == 1
        runtime = client.app.state.runtime
        assert "崩溃前的结果" in (runtime._pending_injections.get(sid) or [""])[0]
