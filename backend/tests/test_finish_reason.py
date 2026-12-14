"""finish_reason 必须被消费并持久化（审计 2026-12-14）。

此前适配器一直产出 `Chunk(type="done", finish_reason="length")`，runtime 的流循环
只处理 text/reasoning/tool_call/usage：被 max_tokens 截断的回复照样落
`assistant.message` + `run.completed`，用户看到半截答案却没有任何提示。
"""
from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from budian_harness.config import Settings
from budian_harness.providers.base import ChatRequest, Chunk
from budian_harness.runtime import Runtime
from budian_harness.store import EventStore


class _TruncatingProvider:
    name = "truncating"

    def __init__(self, finish_reason: str | None = "length"):
        self.finish_reason = finish_reason

    async def stream(self, request: ChatRequest):
        yield Chunk(type="text", text="写到一半")
        yield Chunk(type="done", finish_reason=self.finish_reason)


def _runtime(tmp: Path, finish_reason: str | None):
    store = EventStore(tmp / "h.sqlite3")
    runtime = Runtime(
        store, _TruncatingProvider(finish_reason),
        Settings(data_dir=tmp, provider="mock", serve_ui=False),
        default_model="m", model_contexts={"m": 100_000},
    )
    session = store.create_session(title="t", workspace=str(tmp), mode="full")
    return store, runtime, session


async def _run_to_completion(runtime, session_id: str, text: str) -> None:
    result = await runtime.start_run(session_id, text=text)
    run_id = (result.get("run") or {}).get("id")
    task = runtime._tasks.get(run_id)
    if task is not None:
        await asyncio.wait_for(task, timeout=15)


@pytest.mark.asyncio
async def test_truncated_finish_reason_is_persisted(tmp_path: Path):
    store, runtime, session = _runtime(tmp_path, "length")
    await _run_to_completion(runtime, session["id"], "写个长文件")

    messages = store.events_of_type(session["id"], "assistant.message")
    assert messages, "应当落一条 assistant.message"
    assert messages[-1]["data"]["finish_reason"] == "length"


@pytest.mark.asyncio
async def test_normal_finish_reason_is_persisted(tmp_path: Path):
    store, runtime, session = _runtime(tmp_path, "stop")
    await _run_to_completion(runtime, session["id"], "你好")
    messages = store.events_of_type(session["id"], "assistant.message")
    assert messages[-1]["data"]["finish_reason"] == "stop"
