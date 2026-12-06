"""运行中重压缩：长工具循环必须能在中途压缩，而不是只在 run 开始时压一次。

审计实测：13 步工具循环把请求从 2KB 涨到 603KB，全程 0 次 context.compacted，
在 20k 上下文窗口下必然 400。现在每步用上一轮真实 prompt_tokens 判断是否越过阈值。
"""
from __future__ import annotations

import asyncio
import json
import tempfile
from pathlib import Path

import pytest

from budian_harness.config import Settings
from budian_harness.providers.base import ChatRequest, Chunk
from budian_harness.runtime import Runtime
from budian_harness.store import EventStore


class ToolLoopProvider:
    """连续多轮工具调用，每轮产出大块输出，逼出中途超限。"""

    name = "tool-loop"

    def __init__(self, rounds: int):
        self.rounds = rounds
        self.requests: list[ChatRequest] = []

    async def stream(self, request: ChatRequest):
        self.requests.append(request)
        index = len(self.requests) - 1
        # 让供应商如实报告"很大"的 prompt_tokens（模拟上下文已接近上限）
        yield Chunk(type="usage", usage={"prompt_tokens": 19_000, "completion_tokens": 20})
        if index < self.rounds:
            yield Chunk(type="tool_call", tool_call={
                "index": 0, "id": f"call_{index}", "type": "function",
                "function": {"name": "read_file",
                             "arguments": json.dumps({"path": f"f{index}.txt"})},
            })
        else:
            yield Chunk(type="text", text="完成")
        yield Chunk(type="done")


@pytest.mark.asyncio
async def test_long_tool_loop_recompacts_mid_run():
    with tempfile.TemporaryDirectory() as raw:
        tmp = Path(raw)
        for index in range(8):
            (tmp / f"f{index}.txt").write_text("数据" * 2000, encoding="utf-8")
        provider = ToolLoopProvider(rounds=8)
        settings = Settings(data_dir=tmp / "data", provider="mock", serve_ui=False)
        store = EventStore(settings.db_path)
        runtime = Runtime(store, provider, settings, default_model="m",
                          model_contexts={"m": 20_000})
        sid = store.create_session(title="midrun", workspace=str(tmp), mode="full")["id"]
        await runtime.start_run(sid, text="开始", model="m", effort="high", mode="full")
        deadline = asyncio.get_event_loop().time() + 60
        while asyncio.get_event_loop().time() < deadline:
            events = store.all_events(sid)
            if any(e["type"] in {"run.completed", "run.failed"} for e in events):
                break
            await asyncio.sleep(0.05)
        await runtime.shutdown()
        events = store.all_events(sid)
        types = [e["type"] for e in events]
        assert "run.completed" in types, types[-6:]
        # 关键：中途至少触发过一次压缩
        assert types.count("context.compacted") >= 1, "长工具循环没有中途压缩"
        recompacted = [e for e in events if e["type"] == "context.recompacted"]
        assert recompacted, "没有记录重压缩事件"
        assert recompacted[0]["data"]["step"] > 1
        assert recompacted[0]["data"]["prompt_tokens"] > recompacted[0]["data"]["context_limit"] * 0.85
