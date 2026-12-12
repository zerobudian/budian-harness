from __future__ import annotations

import asyncio
import time
import tempfile
from pathlib import Path

import pytest

from budian_harness.config import Settings
from budian_harness.providers.mock import MockProvider
from budian_harness.runtime import Runtime
from budian_harness.store import EventStore


def _runtime(tmp: Path) -> Runtime:
    return Runtime(EventStore(tmp / "h.sqlite3"), MockProvider(),
                   Settings(data_dir=tmp, provider="mock", serve_ui=False))


def _call(name: str, cid: str) -> dict:
    return {"id": cid, "type": "function", "function": {"name": name, "arguments": "{}"}}


@pytest.mark.asyncio
async def test_read_only_calls_run_concurrently_in_order(tmp_path: Path):
    runtime = _runtime(tmp_path)
    seen: list[str] = []

    async def fake(call, **kwargs):
        seen.append(call["id"])
        await asyncio.sleep(0.2)
        return "out:" + call["id"]

    runtime._execute_tool_call = fake  # type: ignore[method-assign]
    started = time.perf_counter()
    results = await runtime._execute_tool_calls(
        [_call("read_file", "a"), _call("read_file", "b")], session_id="s", run_id="r",
        workspace=tmp_path, mode="full", step=1, allowed_tools=None,
    )
    elapsed = time.perf_counter() - started
    assert results == ["out:a", "out:b"]
    assert elapsed < 0.35, f"expected concurrent execution, took {elapsed:.2f}s"


@pytest.mark.asyncio
async def test_mixed_round_stays_sequential(tmp_path: Path):
    runtime = _runtime(tmp_path)

    async def fake(call, **kwargs):
        await asyncio.sleep(0.1)
        return call["id"]

    runtime._execute_tool_call = fake  # type: ignore[method-assign]
    started = time.perf_counter()
    results = await runtime._execute_tool_calls(
        [_call("write_file", "w"), _call("read_file", "r")], session_id="s", run_id="r",
        workspace=tmp_path, mode="full", step=1, allowed_tools=None,
    )
    assert results == ["w", "r"]
    assert time.perf_counter() - started >= 0.18


def test_shell_is_not_parallel_safe(tmp_path: Path):
    runtime = _runtime(tmp_path)
    assert runtime._tool_is_parallel_safe(_call("read_file", "a")) is True
    assert runtime._tool_is_parallel_safe(_call("shell", "s")) is False
    assert runtime._tool_is_parallel_safe(_call("no_such_tool", "x")) is False
