"""唤醒路径的 TOCTOU 兜底。

审计（2026-12-14）真实缺陷：`active_run()` 检查与 `start_run()` 之间存在窗口
（每个 run 收尾时 finish_run 先落库、_flush_injections 后起下一个 run）。
抢占失败时问题答案抛 500、后台 Shell/子代理结果被 `except Exception: pass` 吞掉，
消息既不写 injection 账本也不报错，用户以为已送达。
"""
from __future__ import annotations

from pathlib import Path

import pytest

from budian_harness.config import Settings
from budian_harness.providers.mock import MockProvider
from budian_harness.runtime import ActiveRunError, Runtime
from budian_harness.store import EventStore


def _runtime(tmp: Path):
    store = EventStore(tmp / "h.sqlite3")
    runtime = Runtime(
        store, MockProvider(), Settings(data_dir=tmp, provider="mock", serve_ui=False),
        default_model="m", model_contexts={"m": 100_000},
    )
    session = store.create_session(title="p", workspace=str(tmp), mode="full")
    return store, runtime, session


@pytest.mark.asyncio
async def test_question_answer_falls_back_to_injection_when_lock_lost(tmp_path: Path):
    store, runtime, session = _runtime(tmp_path)

    async def busy_start(*args, **kwargs):
        raise ActiveRunError("run-busy")

    runtime.start_run = busy_start  # type: ignore[method-assign]
    result = await runtime.on_question_answered(
        session["id"], "q1", [{"id": "answer-1", "answer": "继续"}]
    )

    assert result == "queued"
    queued = store.events_of_type(session["id"], "injection.queued")
    assert queued, "抢占失败的消息必须落盘，不能只是抛错/吞掉"
    assert "继续" in queued[-1]["data"]["text"]
    assert runtime._pop_injections(session["id"]), "内存队列里也要能取到"


@pytest.mark.asyncio
async def test_shell_completion_falls_back_to_injection_when_lock_lost(tmp_path: Path):
    store, runtime, session = _runtime(tmp_path)

    async def busy_start(*args, **kwargs):
        raise ActiveRunError("run-busy")

    runtime.start_run = busy_start  # type: ignore[method-assign]
    await runtime._on_shell_completed(
        session["id"],
        {"shell_id": "sh1", "command": "npm run dev", "status": "completed", "exit_code": 0},
    )

    queued = store.events_of_type(session["id"], "injection.queued")
    assert queued and "[Background shell finished]" in queued[-1]["data"]["text"]


@pytest.mark.asyncio
async def test_unexpected_start_error_still_queues(tmp_path: Path):
    """即使不是 ActiveRunError（比如供应商路由报错），消息也不能消失。"""

    store, runtime, session = _runtime(tmp_path)

    async def broken_start(*args, **kwargs):
        raise RuntimeError("router exploded")

    runtime.start_run = broken_start  # type: ignore[method-assign]
    await runtime._wake_or_inject(session["id"], "hello", source="child")
    queued = store.events_of_type(session["id"], "injection.queued")
    assert queued and queued[-1]["data"]["text"] == "hello"
