"""供应商失败矩阵 P2 两条回归（早期严苛验收审计点名、此前未修）：

1. 空流：供应商什么都不返回时，旧实现落一条空 assistant.message 并假装
   run.completed——UI 空白、无解释、不重试。现在必须是诚实的可重试失败。
2. 失败 run 的 usage 此前从不落库（finish_run 无 usage 参数），token 统计漏计。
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
from budian_harness.runtime import Runtime
from budian_harness.store import EventStore


class EmptyProvider:
    """一个字都不吐的供应商（模拟上游静默故障）。"""

    name = "empty"

    async def stream(self, request: ChatRequest):
        yield Chunk(type="usage", usage={"prompt_tokens": 100, "completion_tokens": 0})
        yield Chunk(type="done")


class BoomAfterUsage:
    """先吐 usage 再抛错（验证失败路径落 usage）。"""

    name = "boom"

    def __init__(self):
        self.calls = 0

    async def stream(self, request: ChatRequest):
        self.calls += 1
        yield Chunk(type="text", text="部分输出")
        yield Chunk(type="usage", usage={"prompt_tokens": 500, "completion_tokens": 50})
        raise RuntimeError("transport exploded mid-stream")


@pytest.mark.asyncio
async def test_empty_stream_fails_honestly_not_fake_completed():
    with tempfile.TemporaryDirectory() as raw:
        tmp = Path(raw)
        store = EventStore(tmp / "h.sqlite3")
        runtime = Runtime(
            store, EmptyProvider(),
            Settings(data_dir=tmp, provider="mock", serve_ui=False),
            default_model="m", model_contexts={"m": 100_000},
        )
        sid = store.create_session(title="empty", workspace=str(tmp), mode="full")["id"]
        await runtime.start_run(sid, text="你好", model="m", effort="high", mode="full")
        deadline = asyncio.get_event_loop().time() + 20
        while asyncio.get_event_loop().time() < deadline:
            events = store.all_events(sid)
            if any(e["type"] in ("run.completed", "run.failed") for e in events):
                break
            await asyncio.sleep(0.05)
        await runtime.shutdown()
        events = store.all_events(sid)
        types = [e["type"] for e in events]
        # 关键：不得出现假完成
        assert "run.completed" not in types, "空流被伪装成正常完成"
        failed = [e for e in events if e["type"] == "run.failed"]
        assert failed, types
        assert failed[0]["data"]["retryable"] is True
        assert "空响应" in failed[0]["data"]["error"]
        # 不落空 assistant.message
        assert not [e for e in events if e["type"] == "assistant.message"]


def test_failed_run_records_usage():
    provider = BoomAfterUsage()
    with TestClient(create_app(Settings(data_dir=Path(tempfile.mkdtemp()) / "d", provider="mock", serve_ui=False), provider=provider)) as client:
        sid = client.post("/api/sessions", json={"title": "boom"}).json()["id"]
        client.post(f"/api/sessions/{sid}/messages", json={"text": "hi"})
        # 0.05s 密集轮询会把 TestClient 的 app 线程饿死（后台 run 任务排不上
        # 事件循环），0.3s 是安全间隔——独立脚本与带打印复跑均已证明产品行为正确。
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            events = client.get(f"/api/sessions/{sid}/events?limit=100").json()["events"]
            if any(e["type"] == "run.failed" for e in events):
                break
            time.sleep(0.3)
        store = client.app.state.store
        run = store.list_runs()[0]
        assert run["status"] == "failed"
        usage = run.get("usage") or {}
        assert int(usage.get("prompt_tokens") or 0) >= 500, f"失败 run 未落 usage：{usage}"
        assert int(usage.get("completion_tokens") or 0) >= 50
