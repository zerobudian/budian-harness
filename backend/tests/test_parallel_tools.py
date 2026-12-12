from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path
from typing import Any

import pytest

from budian_harness.config import Settings
from budian_harness.providers.mock import MockProvider
from budian_harness.runtime import MAX_PARALLEL_READ_ONLY_TOOL_CALLS, Runtime
from budian_harness.store import EventStore
from budian_harness.tools.base import ToolResult, ToolSpec
from budian_harness.tools.registry import ToolRegistry


def _runtime(tmp: Path) -> Runtime:
    tmp.mkdir(parents=True, exist_ok=True)
    runtime = Runtime(EventStore(tmp / "h.sqlite3"), MockProvider(),
                      Settings(data_dir=tmp, provider="mock", serve_ui=False))
    # 事件表对 sessions 有外键；真实运行时 session 一定存在，测试里显式建一条。
    runtime.store.create_session(session_id="s", workspace=str(tmp))
    return runtime


def _call(name: str, cid: str, **arguments: Any) -> dict:
    return {
        "id": cid,
        "type": "function",
        "function": {"name": name, "arguments": json.dumps(arguments)},
    }


def _kwargs(tmp: Path, mode: str = "full") -> dict[str, Any]:
    return {
        "session_id": "s",
        "run_id": "r",
        "workspace": tmp,
        "mode": mode,
        "step": 1,
        "allowed_tools": None,
    }


class _FakeTool:
    """记录 start/end 时间戳的假工具，用于观察真实并发与顺序。"""

    def __init__(
        self,
        name: str,
        *,
        delay: float = 0.0,
        read_only: bool = False,
        sensitive: bool = False,
        log: list[tuple[str, str, float]] | None = None,
    ) -> None:
        self.spec = ToolSpec(
            name=name,
            description=name,
            parameters={"type": "object", "properties": {}},
            read_only=read_only,
            sensitive=sensitive,
        )
        self.delay = delay
        self.log = log if log is not None else []

    async def run(self, args: dict[str, Any], ctx: Any) -> ToolResult:
        self.log.append(("start", self.spec.name, time.perf_counter()))
        await asyncio.sleep(self.delay)
        self.log.append(("end", self.spec.name, time.perf_counter()))
        return ToolResult(f"out:{self.spec.name}")


def _tool_events(runtime: Runtime, session_id: str = "s") -> list[tuple[str, str]]:
    return [
        (event["type"], str(event["data"].get("tool_call_id")))
        for event in runtime.store.list_events(session_id)
        if event["type"] in ("tool.call", "tool.result")
    ]


async def _wait_for_event(runtime: Runtime, event_type: str, timeout: float = 2.0) -> dict:
    deadline = time.perf_counter() + timeout
    while time.perf_counter() < deadline:
        for event in runtime.store.list_events("s"):
            if event["type"] == event_type:
                return event
        await asyncio.sleep(0.005)
    raise AssertionError(f"event {event_type} not found")


@pytest.mark.asyncio
async def test_three_read_only_parallel_next_to_sensitive(tmp_path: Path):
    """3 个只读 + 1 个敏感：只读组并发，敏感组同时流水，整轮远快于串行。"""
    runtime = _runtime(tmp_path)
    spans: dict[str, list[tuple[float, float]]] = {}

    async def fake(call, **kwargs):
        name = call["function"]["name"]
        delay = 0.02 if name == "write_file" else 0.15
        started = time.perf_counter()
        await asyncio.sleep(delay)
        spans.setdefault(call["id"], []).append((started, time.perf_counter()))
        return call["id"]

    runtime._execute_tool_call = fake  # type: ignore[method-assign]
    calls = [
        _call("read_file", "a"),
        _call("read_file", "b"),
        _call("read_file", "c"),
        _call("write_file", "w"),
    ]
    started = time.perf_counter()
    results = await runtime._execute_tool_calls(calls, **_kwargs(tmp_path))
    elapsed = time.perf_counter() - started

    assert results == ["a", "b", "c", "w"]
    serial_total = 0.15 * 3 + 0.02
    assert elapsed < serial_total * 0.6, f"mixed round not parallel: {elapsed:.3f}s"

    # 三个只读调用确实重叠：最晚的开始早于最早的结束。
    read_spans = [spans[cid][0] for cid in ("a", "b", "c")]
    assert max(start for start, _ in read_spans) < min(end for _, end in read_spans)
    # 敏感调用与只读调用也在流水执行（不是等只读组全部结束才开始）。
    write_start, write_end = spans["w"][0]
    assert write_start < max(end for _, end in read_spans)
    assert write_end > min(start for start, _ in read_spans)


@pytest.mark.asyncio
async def test_result_and_event_order_are_deterministic(tmp_path: Path):
    """完成顺序被打乱，返回数组与 tool.call/tool.result 事件序列仍按模型顺序。"""
    first = _runtime(tmp_path / "one")
    first.tools = ToolRegistry([
        _FakeTool("read_slow", delay=0.12, read_only=True),
        _FakeTool("write_x", delay=0.01, sensitive=True),
        _FakeTool("read_fast", delay=0.01, read_only=True),
    ])
    calls = [
        _call("read_slow", "a"),
        _call("write_x", "w"),
        _call("read_fast", "b"),
    ]
    results = await first._execute_tool_calls(calls, **_kwargs(tmp_path / "one"))
    assert results == ["out:read_slow", "out:write_x", "out:read_fast"]
    # 敏感组实时落盘；只读组事件在敏感组结束后按模型顺序冲刷。顺序固定。
    assert _tool_events(first) == [
        ("tool.call", "a"),
        ("tool.call", "w"),
        ("tool.call", "b"),
        ("tool.result", "w"),
        ("tool.result", "a"),
        ("tool.result", "b"),
    ]

    # 第二次运行把慢/快对调，完成顺序完全相反；事件序列必须完全一致。
    second = _runtime(tmp_path / "two")
    second.tools = ToolRegistry([
        _FakeTool("read_slow", delay=0.01, read_only=True),
        _FakeTool("write_x", delay=0.01, sensitive=True),
        _FakeTool("read_fast", delay=0.12, read_only=True),
    ])
    results2 = await second._execute_tool_calls(calls, **_kwargs(tmp_path / "two"))
    assert results2 == results
    assert _tool_events(second) == _tool_events(first)


@pytest.mark.asyncio
async def test_sensitive_tool_still_asks_while_read_only_finishes(tmp_path: Path):
    """敏感工具照常走审批；审批挂起期间只读工具已经并行跑完。"""
    runtime = _runtime(tmp_path)
    log: list[tuple[str, str, float]] = []
    runtime.tools = ToolRegistry([
        _FakeTool("read_net", delay=0.05, read_only=True, log=log),
        _FakeTool("write_disk", delay=0.0, sensitive=True, log=log),
    ])
    calls = [_call("read_net", "r1"), _call("write_disk", "w1")]
    task = asyncio.create_task(
        runtime._execute_tool_calls(calls, **_kwargs(tmp_path, mode="approval"))
    )

    approval = await _wait_for_event(runtime, "approval.requested")
    # 审批还挂起：写入尚未开始，但只读调用已经完成。
    await asyncio.sleep(0.1)
    assert ("end", "read_net") in [(kind, name) for kind, name, _ in log]
    assert not any(name == "write_disk" and kind == "start" for kind, name, _ in log)

    assert runtime.permissions.resolve(approval["data"]["approval_id"], "allow") is True
    results = await asyncio.wait_for(task, timeout=2)
    assert results == ["out:read_net", "out:write_disk"]
    assert any(kind == "end" and name == "write_disk" for kind, name, _ in log)


@pytest.mark.asyncio
async def test_denied_approval_still_returns_read_only_results(tmp_path: Path):
    """审批被拒绝：敏感调用得到错误结果，已完成的只读结果不丢、顺序不变。"""
    runtime = _runtime(tmp_path)
    runtime.tools = ToolRegistry([
        _FakeTool("read_net", delay=0.02, read_only=True),
        _FakeTool("write_disk", delay=0.0, sensitive=True),
    ])
    calls = [_call("read_net", "r1"), _call("write_disk", "w1")]
    task = asyncio.create_task(
        runtime._execute_tool_calls(calls, **_kwargs(tmp_path, mode="approval"))
    )
    approval = await _wait_for_event(runtime, "approval.requested")
    assert runtime.permissions.resolve(approval["data"]["approval_id"], "deny") is True
    results = await asyncio.wait_for(task, timeout=2)
    assert results == ["out:read_net", "用户未允许该工具调用（deny）。"]


@pytest.mark.asyncio
async def test_cancelled_round_cleans_up_parallel_tasks(tmp_path: Path):
    """取消整轮：挂起的只读任务被撤回，不残留 task、不因事件缓冲死锁。"""
    runtime = _runtime(tmp_path)
    log: list[tuple[str, str, float]] = []
    runtime.tools = ToolRegistry([
        _FakeTool("read_slow", delay=5.0, read_only=True, log=log),
        _FakeTool("write_disk", delay=0.0, sensitive=True, log=log),
    ])
    calls = [_call("read_slow", "r1"), _call("write_disk", "w1")]
    task = asyncio.create_task(
        runtime._execute_tool_calls(calls, **_kwargs(tmp_path, mode="approval"))
    )
    await _wait_for_event(runtime, "approval.requested")
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await asyncio.wait_for(task, timeout=2)
    await asyncio.sleep(0)
    assert not any(kind == "end" and name == "read_slow" for kind, name, _ in log)
    # 收尾由 run 级取消逻辑负责；这里确认清理后没有悬挂审批。
    runtime.permissions.cancel_run("r")
    assert runtime.permissions.pending("s") == []


@pytest.mark.asyncio
async def test_all_read_only_still_parallel_and_ordered(tmp_path: Path):
    """全部只读的原有情形：仍然并发，顺序不变。"""
    runtime = _runtime(tmp_path)
    runtime.tools = ToolRegistry([
        _FakeTool("read_a", delay=0.1, read_only=True),
        _FakeTool("read_b", delay=0.1, read_only=True),
        _FakeTool("read_c", delay=0.1, read_only=True),
    ])
    calls = [_call("read_a", "a"), _call("read_b", "b"), _call("read_c", "c")]
    started = time.perf_counter()
    results = await runtime._execute_tool_calls(calls, **_kwargs(tmp_path))
    elapsed = time.perf_counter() - started
    assert results == ["out:read_a", "out:read_b", "out:read_c"]
    assert elapsed < 0.25, f"read-only round not parallel: {elapsed:.3f}s"
    assert _tool_events(runtime) == [
        ("tool.call", "a"),
        ("tool.call", "b"),
        ("tool.call", "c"),
        ("tool.result", "a"),
        ("tool.result", "b"),
        ("tool.result", "c"),
    ]


@pytest.mark.asyncio
async def test_all_sensitive_still_serial(tmp_path: Path):
    """全部敏感/写入的原有情形：严格串行，事件按 call→result 逐条交错。"""
    runtime = _runtime(tmp_path)
    runtime.tools = ToolRegistry([
        _FakeTool("write_a", delay=0.06, sensitive=True),
        _FakeTool("write_b", delay=0.06, sensitive=True),
        _FakeTool("write_c", delay=0.06, sensitive=True),
    ])
    calls = [_call("write_a", "a"), _call("write_b", "b"), _call("write_c", "c")]
    started = time.perf_counter()
    results = await runtime._execute_tool_calls(calls, **_kwargs(tmp_path))
    elapsed = time.perf_counter() - started
    assert results == ["out:write_a", "out:write_b", "out:write_c"]
    assert elapsed >= 0.15, f"sensitive round must stay serial: {elapsed:.3f}s"
    assert _tool_events(runtime) == [
        ("tool.call", "a"),
        ("tool.result", "a"),
        ("tool.call", "b"),
        ("tool.result", "b"),
        ("tool.call", "c"),
        ("tool.result", "c"),
    ]


@pytest.mark.asyncio
async def test_read_only_concurrency_capped_at_four(tmp_path: Path):
    runtime = _runtime(tmp_path)
    active = 0
    peak = 0

    async def fake(call, **kwargs):
        nonlocal active, peak
        active += 1
        peak = max(peak, active)
        try:
            await asyncio.sleep(0.05)
        finally:
            active -= 1
        return call["id"]

    runtime._execute_tool_call = fake  # type: ignore[method-assign]
    calls = [_call("read_file", f"r{i}") for i in range(8)]
    results = await runtime._execute_tool_calls(calls, **_kwargs(tmp_path))
    assert results == [f"r{i}" for i in range(8)]
    assert peak <= MAX_PARALLEL_READ_ONLY_TOOL_CALLS
    assert peak >= 2, "expected concurrent execution"


def test_shell_parallel_safety_follows_read_only_rules(tmp_path: Path):
    runtime = _runtime(tmp_path)
    assert runtime._tool_is_parallel_safe(_call("read_file", "a")) is True
    assert runtime._tool_is_parallel_safe(_call("write_file", "w")) is False
    assert runtime._tool_is_parallel_safe(_call("no_such_tool", "x")) is False
    # 可证明只读的 shell 命令 -> 可并行；写入/复合命令 -> 串行。
    assert runtime._tool_is_parallel_safe(_call("shell", "s1", command="ls -la")) is True
    assert runtime._tool_is_parallel_safe(_call("shell", "s2", command="git status")) is True
    assert runtime._tool_is_parallel_safe(_call("shell", "s3", command="rm -rf build")) is False
    assert runtime._tool_is_parallel_safe(_call("shell", "s4", command="ls; rm x")) is False
    # 参数不是合法 JSON -> 保守地不并行。
    bad = {"id": "s5", "function": {"name": "shell", "arguments": "{not json"}}
    assert runtime._tool_is_parallel_safe(bad) is False
