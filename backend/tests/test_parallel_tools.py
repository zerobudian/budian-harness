from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path
from typing import Any

import pytest
from budian_harness.approval_rules import classify, shell_explicit_approval_reason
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


class _CallbackTool:
    """由测试回调控制运行过程的工具，仍走 runtime 真实的调用/事件路径。"""

    def __init__(
        self,
        name: str,
        callback,
        *,
        read_only: bool = False,
        sensitive: bool = False,
    ) -> None:
        self.spec = ToolSpec(
            name=name,
            description=name,
            parameters={"type": "object", "properties": {}},
            read_only=read_only,
            sensitive=sensitive,
        )
        self.callback = callback

    async def run(self, args: dict[str, Any], ctx: Any) -> ToolResult:
        return ToolResult(await self.callback(self.spec.name))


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
    all_reads_started = asyncio.Event()
    write_started = asyncio.Event()
    started_reads = 0
    read_ends: list[float] = []
    write_start_at: list[float] = []

    async def fake(call, **kwargs):
        nonlocal started_reads
        name = call["function"]["name"]
        if name == "write_file":
            write_start_at.append(time.perf_counter())
            write_started.set()
            return call["id"]
        started_reads += 1
        if started_reads == 3:
            all_reads_started.set()
        # 三个只读必须同时进场，否则永远等不到 all_reads_started。
        await asyncio.wait_for(all_reads_started.wait(), 1.0)
        # 敏感调用必须在只读组结束前就开始（不是等只读全跑完才串行执行）。
        await asyncio.wait_for(write_started.wait(), 1.0)
        read_ends.append(time.perf_counter())
        return call["id"]

    runtime._execute_tool_call = fake  # type: ignore[method-assign]
    calls = [
        _call("read_file", "a"),
        _call("read_file", "b"),
        _call("read_file", "c"),
        _call("write_file", "w"),
    ]
    results = await runtime._execute_tool_calls(calls, **_kwargs(tmp_path))

    assert results == ["a", "b", "c", "w"]
    assert started_reads == 3
    assert len(read_ends) == 3
    assert write_start_at and write_start_at[0] < min(read_ends)


@pytest.mark.asyncio
async def test_read_only_after_sensitive_waits_for_prior_write(tmp_path: Path):
    runtime = _runtime(tmp_path)
    log: list[tuple[str, str, float]] = []
    target = tmp_path / "data.txt"
    target.write_text("old", encoding="utf-8")

    class WriteThenRead:
        def __init__(self, name: str, *, read_only: bool, sensitive: bool):
            self.spec = ToolSpec(
                name=name, description=name,
                parameters={"type": "object", "properties": {}},
                read_only=read_only, sensitive=sensitive,
            )

        async def run(self, args: dict[str, Any], ctx: Any) -> ToolResult:
            log.append(("start", self.spec.name, time.perf_counter()))
            if self.spec.name == "slow_write":
                await asyncio.sleep(0.05)
                target.write_text("new", encoding="utf-8")
                result = "written"
            else:
                result = target.read_text(encoding="utf-8")
            log.append(("end", self.spec.name, time.perf_counter()))
            return ToolResult(result)

    runtime.tools = ToolRegistry([
        WriteThenRead("slow_write", read_only=False, sensitive=True),
        WriteThenRead("read_after", read_only=True, sensitive=False),
    ])

    async def allow(**kwargs: Any) -> tuple[bool, str]:
        return True, "allowed"

    runtime.permissions.authorize = allow  # type: ignore[method-assign]

    calls = [
        _call("slow_write", "w"),
        _call("read_after", "r"),
    ]
    results = await runtime._execute_tool_calls(calls, **_kwargs(tmp_path))
    assert results == ["written", "new"]
    write_end = next(ts for kind, name, ts in log if kind == "end" and name == "slow_write")
    read_start = next(ts for kind, name, ts in log if kind == "start" and name == "read_after")
    assert read_start >= write_end


@pytest.mark.asyncio
async def test_read_only_between_sensitive_calls_finishes_before_next_write(tmp_path: Path):
    runtime = _runtime(tmp_path)
    log: list[tuple[str, str, float]] = []
    runtime.tools = ToolRegistry([
        _FakeTool("write_a", delay=0.02, sensitive=True, log=log),
        _FakeTool("read_mid", delay=0.02, read_only=True, log=log),
        _FakeTool("write_b", delay=0.0, sensitive=True, log=log),
    ])
    calls = [
        _call("write_a", "a"),
        _call("read_mid", "m"),
        _call("write_b", "b"),
    ]
    results = await runtime._execute_tool_calls(calls, **_kwargs(tmp_path))
    assert results == ["out:write_a", "out:read_mid", "out:write_b"]
    write_a_end = next(ts for kind, name, ts in log if kind == "end" and name == "write_a")
    read_start = next(ts for kind, name, ts in log if kind == "start" and name == "read_mid")
    read_end = next(ts for kind, name, ts in log if kind == "end" and name == "read_mid")
    write_b_start = next(ts for kind, name, ts in log if kind == "start" and name == "write_b")
    assert read_start >= write_a_end
    assert write_b_start >= read_end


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
    deadline = time.perf_counter() + 2.0
    while not any(kind == "end" and name == "read_net" for kind, name, _ in log):
        assert time.perf_counter() < deadline, "只读调用未在审批挂起期间完成"
        await asyncio.sleep(0.005)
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
    started = 0
    active = 0
    peak = 0
    all_started = asyncio.Event()

    async def run(name: str) -> str:
        nonlocal started, active, peak
        started += 1
        active += 1
        peak = max(peak, active)
        if started == 3:
            all_started.set()
        try:
            await asyncio.wait_for(all_started.wait(), 1.0)
        finally:
            active -= 1
        return "out:" + name

    runtime.tools = ToolRegistry([
        _CallbackTool(name, run, read_only=True)
        for name in ("read_a", "read_b", "read_c")
    ])
    calls = [_call("read_a", "a"), _call("read_b", "b"), _call("read_c", "c")]
    results = await runtime._execute_tool_calls(calls, **_kwargs(tmp_path))
    assert results == ["out:read_a", "out:read_b", "out:read_c"]
    assert peak == 3, "三个只读调用必须同时运行"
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
    active = 0
    peak = 0
    starts: list[tuple[str, str]] = []

    async def run(name: str) -> str:
        nonlocal active, peak
        active += 1
        peak = max(peak, active)
        starts.append(("start", name))
        await asyncio.sleep(0)
        starts.append(("end", name))
        active -= 1
        return "out:" + name

    runtime.tools = ToolRegistry([
        _CallbackTool(name, run, sensitive=True)
        for name in ("write_a", "write_b", "write_c")
    ])
    calls = [_call("write_a", "a"), _call("write_b", "b"), _call("write_c", "c")]
    results = await runtime._execute_tool_calls(calls, **_kwargs(tmp_path))
    assert results == ["out:write_a", "out:write_b", "out:write_c"]
    assert peak == 1, f"敏感调用不得并发，peak={peak}"
    assert starts == [
        ("start", "write_a"), ("end", "write_a"),
        ("start", "write_b"), ("end", "write_b"),
        ("start", "write_c"), ("end", "write_c"),
    ]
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
    four_full = asyncio.Event()

    async def fake(call, **kwargs):
        nonlocal active, peak
        active += 1
        peak = max(peak, active)
        try:
            if active == 4:
                # 若是 5 路并发，第五个会在这两次让出期间把 active 抬到 5。
                await asyncio.sleep(0)
                await asyncio.sleep(0)
                assert active == 4, f"只读并发超过上限 4：active={active}"
                four_full.set()
            await asyncio.wait_for(four_full.wait(), 1.0)
        finally:
            active -= 1
        return call["id"]

    runtime._execute_tool_call = fake  # type: ignore[method-assign]
    calls = [_call("read_file", f"r{i}") for i in range(8)]
    results = await runtime._execute_tool_calls(calls, **_kwargs(tmp_path))
    assert results == [f"r{i}" for i in range(8)]
    assert MAX_PARALLEL_READ_ONLY_TOOL_CALLS == 4
    assert peak == MAX_PARALLEL_READ_ONLY_TOOL_CALLS
    assert four_full.is_set()


def test_shell_parallel_safety_follows_read_only_rules(tmp_path: Path):
    runtime = _runtime(tmp_path)
    workspace = tmp_path
    assert runtime._tool_is_parallel_safe(_call("read_file", "a"), workspace=workspace) is True
    assert runtime._tool_is_parallel_safe(_call("write_file", "w"), workspace=workspace) is False
    assert runtime._tool_is_parallel_safe(_call("no_such_tool", "x"), workspace=workspace) is False
    # 可证明只读的 shell 命令 -> 可并行；写入/复合命令 -> 串行。
    assert runtime._tool_is_parallel_safe(
        _call("shell", "s1", command="ls -la"), workspace=workspace,
    ) is True
    assert runtime._tool_is_parallel_safe(
        _call("shell", "s2", command="git status"), workspace=workspace,
    ) is True, (
        shell_explicit_approval_reason("git status", workspace=workspace),
        classify("shell", {"command": "git status"}, workspace=workspace),
    )
    assert runtime._tool_is_parallel_safe(
        _call("shell", "s3", command="rm -rf build"), workspace=workspace,
    ) is False
    assert runtime._tool_is_parallel_safe(
        _call("shell", "s4", command="ls; rm x"), workspace=workspace,
    ) is False
    # 参数不是合法 JSON -> 保守地不并行。
    bad = {"id": "s5", "function": {"name": "shell", "arguments": "{not json"}}
    assert runtime._tool_is_parallel_safe(bad, workspace=workspace) is False
