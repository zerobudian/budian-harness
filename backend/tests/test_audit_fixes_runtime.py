"""Regression coverage for the runtime audit fixes.

Each test exercises one concrete failure mode fixed in runtime.py (plus the
synthetic cancelled tool-result projection in turn_projection.py).
"""
from __future__ import annotations

import asyncio
import json
import os
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from budian_harness import checkpoints as ckpt
from budian_harness.assignments import AssignmentError
from budian_harness.config import Settings
from budian_harness.providers.base import ChatRequest, Chunk
from budian_harness.providers.mock import MockProvider
from budian_harness.runtime import ActiveRunError, Runtime
from budian_harness.store import EventStore, is_terminal_run_status, utc_now
from budian_harness.tools.base import ToolResult, ToolSpec
from budian_harness.tools.registry import ToolRegistry


def _settings(tmp: Path, **overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "data_dir": tmp / "data",
        "provider": "mock",
        "serve_ui": False,
        "goal_auto_continue": False,
    }
    values.update(overrides)
    settings = Settings(**values)
    settings.ensure_dirs()
    return settings


def _runtime(
    tmp: Path,
    provider: Any | None = None,
    *,
    model_contexts: dict[str, int] | None = None,
    **settings_overrides: Any,
) -> Runtime:
    return Runtime(
        EventStore(tmp / "h.sqlite3"),
        provider if provider is not None else MockProvider(),
        _settings(tmp, **settings_overrides),
        default_model="m",
        model_contexts=model_contexts or {"m": 100_000, "m2": 100_000},
    )


def _session(runtime: Runtime, tmp: Path, session_id: str | None = None, **extra: Any) -> dict[str, Any]:
    fields: dict[str, Any] = {
        "title": extra.pop("title", "test"),
        "workspace": str(tmp),
        "model": "m",
        "mode": "full",
    }
    fields.update(extra)
    if session_id is not None:
        fields["session_id"] = session_id
    return runtime.store.create_session(**fields)


def _call(name: str, cid: str, **arguments: Any) -> dict[str, Any]:
    return {
        "id": cid,
        "type": "function",
        "function": {"name": name, "arguments": json.dumps(arguments)},
    }


async def _wait_run_terminal(runtime: Runtime, run_id: str, timeout: float = 8.0) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        run = runtime.store.get_run(run_id)
        if run is not None and is_terminal_run_status(run["status"]):
            return run
        await asyncio.sleep(0.01)
    raise AssertionError(f"run {run_id} did not reach terminal status: {runtime.store.get_run(run_id)}")


async def _wait_run_task(runtime: Runtime, run_id: str, timeout: float = 5.0) -> None:
    """Wait until the run's ``_execute`` (including its finally) has finished."""
    deadline = time.monotonic() + timeout
    while run_id in runtime._tasks:
        task = runtime._tasks.get(run_id)
        if task is not None and task.done():
            break
        if time.monotonic() >= deadline:
            raise AssertionError(f"run task {run_id} did not finish")
        await asyncio.sleep(0.005)


async def _wait_session_idle(runtime: Runtime, session_id: str, timeout: float = 8.0) -> None:
    deadline = time.monotonic() + timeout
    quiet_since: float | None = None
    while time.monotonic() < deadline:
        active = runtime.store.active_run(session_id)
        live_tasks = [task for task in runtime._tasks.values() if not task.done()]
        if active is None and not live_tasks:
            if quiet_since is None:
                quiet_since = time.monotonic()
            elif time.monotonic() - quiet_since >= 0.03:
                return
        else:
            quiet_since = None
        await asyncio.sleep(0.01)
    raise AssertionError(
        f"session {session_id} did not become idle: active={runtime.store.active_run(session_id)}"
    )


async def _wait_approvals(
    runtime: Runtime, session_id: str, count: int, timeout: float = 3.0,
) -> list[dict[str, Any]]:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        requests = [
            event["data"]
            for event in reversed(
                runtime.store.events_of_type(session_id, "approval.requested")
            )
        ]
        if len(requests) >= count:
            return requests
        await asyncio.sleep(0.005)
    raise AssertionError(
        f"timed out waiting for {count} approval.requested events: "
        f"{[e['type'] for e in runtime.store.list_events(session_id)]}"
    )


class _CaptureProvider(MockProvider):
    def __init__(self) -> None:
        super().__init__()
        self.requests: list[ChatRequest] = []

    async def stream(self, request: ChatRequest):
        self.requests.append(request)
        async for chunk in super().stream(request):
            yield chunk


@pytest.mark.asyncio
async def test_slash_prefix_boundaries_and_compact_result_hidden(tmp_path: Path):
    provider = _CaptureProvider()
    runtime = _runtime(tmp_path, provider)
    try:
        sid = _session(runtime, tmp_path)["id"]
        for literal in ("/planning", "/goalkeeper"):
            res = await runtime.start_run(sid, text=literal, model="m")
            await _wait_run_terminal(runtime, res["run"]["id"])
            user_events = [
                e for e in runtime.store.events_of_type(sid, "user.message")
                if e["data"].get("text") == literal
            ]
            assert user_events, f"{literal} should remain an ordinary user message"
            assert user_events[-1]["data"].get("synthetic") is False
            assert "command_result" not in user_events[-1]["data"]
        assert runtime.store.events_of_type(sid, "goal.updated") == []

        with pytest.raises(ValueError, match="目标内容"):
            await runtime.start_run(sid, text="/goal", model="m")

        res = await runtime.start_run(sid, text="/goal ship it", model="m")
        await _wait_run_terminal(runtime, res["run"]["id"])
        goal_events = runtime.store.events_of_type(sid, "goal.updated")
        assert goal_events[-1]["data"]["text"] == "ship it"
        goal_users = [
            e for e in runtime.store.events_of_type(sid, "user.message")
            if str(e["data"].get("text") or "").startswith("Current goal: ship it")
        ]
        assert goal_users and goal_users[-1]["data"].get("synthetic") is False

        res = await runtime.start_run(sid, text="/compact", model="m")
        await _wait_run_terminal(runtime, res["run"]["id"])
        compact_users = [
            e for e in runtime.store.events_of_type(sid, "user.message")
            if e["data"].get("command_result") == "compact"
        ]
        assert compact_users
        event = compact_users[-1]["data"]
        assert event["synthetic"] is True
        assert "/compact" not in str(event["text"])
        for request in provider.requests:
            for message in request.messages:
                assert "/compact" not in str(message.content)
    finally:
        await runtime.shutdown()


class _LengthProvider:
    name = "length-script"

    def __init__(self) -> None:
        self.requests: list[ChatRequest] = []

    async def stream(self, request: ChatRequest):
        self.requests.append(request)
        if len(self.requests) == 1:
            yield Chunk(type="reasoning", text="need more room")
            yield Chunk(type="text", text="partial answer")
            yield Chunk(type="provider_state", provider_state={"mock": {"block": "state-1"}})
            yield Chunk(type="done", finish_reason="length")
        else:
            yield Chunk(type="text", text="finished")
            yield Chunk(type="done", finish_reason="stop")


@pytest.mark.asyncio
async def test_length_continuation_keeps_reasoning_and_provider_state(tmp_path: Path):
    provider = _LengthProvider()
    runtime = _runtime(tmp_path, provider, max_length_continuations=2)
    try:
        sid = _session(runtime, tmp_path)["id"]
        res = await runtime.start_run(sid, text="write a long answer", model="m")
        await _wait_run_terminal(runtime, res["run"]["id"])
        assert len(provider.requests) >= 2
        messages = provider.requests[1].messages
        partial = [
            message for message in messages
            if message.role == "assistant" and message.content == "partial answer"
        ]
        assert partial
        assert partial[-1].reasoning_content == "need more room"
        assert partial[-1].provider_state == {"mock": {"block": "state-1"}}
        assert any(message.role == "user" and "Continue" in str(message.content) for message in messages[-2:])
    finally:
        await runtime.shutdown()


class _SimpleTool:
    def __init__(
        self,
        name: str,
        *,
        read_only: bool = False,
        sensitive: bool = False,
        action: Any = None,
    ) -> None:
        self.spec = ToolSpec(
            name=name,
            description=name,
            parameters={"type": "object", "properties": {}},
            read_only=read_only,
            sensitive=sensitive,
        )
        self.action = action

    async def run(self, args: dict[str, Any], ctx: Any) -> ToolResult:
        if self.action is not None:
            return await self.action(ctx)
        return ToolResult(f"out:{self.spec.name}")


def _tool_kwargs(tmp: Path, session_id: str, run_id: str, step: int = 1) -> dict[str, Any]:
    return {
        "session_id": session_id,
        "run_id": run_id,
        "workspace": tmp,
        "mode": "full",
        "step": step,
        "allowed_tools": None,
    }


@pytest.mark.asyncio
async def test_parallel_failure_flushes_sibling_events_and_closes_calls(tmp_path: Path):
    async def run_once(root: Path) -> tuple[list[tuple[str, str]], list[dict[str, Any]]]:
        root.mkdir(parents=True, exist_ok=True)
        runtime = _runtime(root)
        try:
            sid = _session(runtime, root, session_id="s")["id"]
            run_id = runtime.store.create_run(sid, model="m", effort=None)["id"]

            async def slow_action(ctx: Any) -> ToolResult:
                ctx.event("test.evidence", {"tag": "slow-start"})
                await asyncio.sleep(5)
                return ToolResult("slow")

            async def fast_action(ctx: Any) -> ToolResult:
                ctx.event("test.evidence", {"tag": "fast-done"})
                await asyncio.sleep(0.01)
                return ToolResult("fast")

            runtime.tools = ToolRegistry([
                _SimpleTool("read_slow", read_only=True, action=slow_action),
                _SimpleTool("read_fast", read_only=True, action=fast_action),
                _SimpleTool("write_boom", sensitive=True),
            ])

            async def failing_authorize(**kwargs: Any):
                if kwargs.get("tool") == "write_boom":
                    await asyncio.sleep(0.05)
                    raise RuntimeError("authorize boom")
                return True, "allowed"

            runtime.permissions.authorize = failing_authorize  # type: ignore[method-assign]
            calls = [
                _call("read_slow", "r_slow"),
                _call("read_fast", "r_fast"),
                _call("write_boom", "w_boom"),
            ]
            with pytest.raises(RuntimeError, match="authorize boom"):
                await runtime._execute_tool_calls(
                    calls, **_tool_kwargs(root, sid, run_id),
                )
            events = runtime.store.list_events(sid)
            evidence = [
                e["data"]["tag"] for e in events if e["type"] == "test.evidence"
            ]
            assert evidence == ["slow-start", "fast-done"]
            tool_calls = [e for e in events if e["type"] == "tool.call"]
            tool_results = [e for e in events if e["type"] == "tool.result"]
            call_ids = [e["data"]["tool_call_id"] for e in tool_calls]
            result_ids = [e["data"]["tool_call_id"] for e in tool_results]
            assert call_ids == ["r_slow", "r_fast", "w_boom"]
            assert sorted(result_ids) == sorted(call_ids)
            assert len(result_ids) == len(set(result_ids))
            by_call = {e["data"]["tool_call_id"]: e["data"] for e in tool_results}
            assert by_call["r_fast"]["is_error"] is False
            for missing in ("r_slow", "w_boom"):
                assert by_call[missing]["is_error"] is True
                assert by_call[missing]["synthetic"] is True
                assert by_call[missing]["reason"] == "aborted"
                assert "工具调用未完成" in by_call[missing]["content"]
                assert "authorize boom" in by_call[missing]["content"]
            sequence = [
                (e["type"], str(e["data"].get("tool_call_id") or e["data"].get("tag") or ""))
                for e in events
                if e["type"] in {"tool.call", "tool.result", "test.evidence"}
            ]
            return sequence, events
        finally:
            await runtime.shutdown()

    first_seq, _ = await run_once(tmp_path / "one")
    second_seq, _ = await run_once(tmp_path / "two")
    assert first_seq == second_seq

    # All-sensitive serial path: the failed call is closed, and later calls
    # never emitted a tool.call so they stay untouched.
    runtime = _runtime(tmp_path / "serial")
    try:
        sid = _session(runtime, tmp_path / "serial", session_id="s2")["id"]
        run_id = runtime.store.create_run(sid, model="m", effort=None)["id"]
        runtime.tools = ToolRegistry([
            _SimpleTool("write_a", sensitive=True),
            _SimpleTool("write_b", sensitive=True),
        ])

        async def boom(**kwargs: Any):
            raise RuntimeError("serial authorize boom")

        runtime.permissions.authorize = boom  # type: ignore[method-assign]
        with pytest.raises(RuntimeError, match="serial authorize boom"):
            await runtime._execute_tool_calls(
                [_call("write_a", "w_a"), _call("write_b", "w_b")],
                **_tool_kwargs(tmp_path / "serial", sid, run_id),
            )
        events = runtime.store.list_events(sid)
        assert [e["data"]["tool_call_id"] for e in events if e["type"] == "tool.call"] == ["w_a"]
        assert [e["data"]["tool_call_id"] for e in events if e["type"] == "tool.result"] == ["w_a"]
    finally:
        await runtime.shutdown()


@pytest.mark.asyncio
async def test_parallel_read_only_failure_flushes_completed_sibling_events(tmp_path: Path):
    runtime = _runtime(tmp_path)
    try:
        sid = _session(runtime, tmp_path, session_id="s")["id"]
        run_id = runtime.store.create_run(sid, model="m", effort=None)["id"]

        async def ok_action(ctx: Any) -> ToolResult:
            ctx.event("test.evidence", {"tag": "ok-done"})
            return ToolResult("ok")

        runtime.tools = ToolRegistry([
            _SimpleTool("read_ok", read_only=True, action=ok_action),
        ])
        original = runtime._execute_tool_call

        async def failing_read(call: dict[str, Any], **kwargs: Any):
            if call["id"] == "r_bad":
                runtime._append("s", "test.evidence", {"tag": "bad-attempt"})
                raise RuntimeError("read boom")
            return await original(call, **kwargs)

        runtime._execute_tool_call = failing_read  # type: ignore[method-assign]
        calls = [_call("read_ok", "r_bad"), _call("read_ok", "r_ok")]
        with pytest.raises(RuntimeError, match="read boom"):
            await runtime._execute_tool_calls(calls, **_tool_kwargs(tmp_path, sid, run_id))
        events = runtime.store.list_events(sid)
        evidence = [e["data"]["tag"] for e in events if e["type"] == "test.evidence"]
        assert "ok-done" in evidence
        assert "bad-attempt" in evidence
        results = [e for e in events if e["type"] == "tool.result"]
        assert sorted(e["data"]["tool_call_id"] for e in results) == ["r_bad", "r_ok"]
    finally:
        await runtime.shutdown()


class _ChildBlockProvider:
    name = "child-block"

    def __init__(self, parent_id: str) -> None:
        self.parent_id = parent_id
        self.child_started = asyncio.Event()
        self.gate = asyncio.Event()

    async def stream(self, request: ChatRequest):
        if request.session_id == self.parent_id:
            yield Chunk(type="text", text="parent ack")
            yield Chunk(type="done", finish_reason="stop")
            return
        self.child_started.set()
        await self.gate.wait()
        yield Chunk(type="text", text="never")
        yield Chunk(type="done", finish_reason="stop")


@pytest.mark.asyncio
async def test_direct_child_cancel_updates_assignment_and_notifies_parent(tmp_path: Path):
    store = EventStore(tmp_path / "h.sqlite3")
    settings = _settings(tmp_path)
    parent = store.create_session(
        title="parent", workspace=str(tmp_path), model="m", mode="full",
    )
    provider = _ChildBlockProvider(parent["id"])
    runtime = Runtime(
        store, provider, settings,
        default_model="m", model_contexts={"m": 100_000},
    )
    try:
        spawned = await runtime.spawn_agent(
            parent["id"], name="worker", description="blocked worker",
            prompt="do work", permission="read-only",
        )
        assignment_id = spawned["assignment_id"]
        child_id = spawned["agent_id"]
        await asyncio.wait_for(provider.child_started.wait(), timeout=5)
        active = store.active_run(child_id)
        assert active is not None
        assert runtime.assignments.get(assignment_id)["state"] == "running"

        results = await asyncio.wait_for(
            asyncio.gather(
                runtime.cancel(active["id"]),
                runtime.cancel(active["id"]),
            ),
            timeout=5,
        )
        assert sorted(results) == [False, True]
        assert store.get_run(active["id"])["status"] == "cancelled"
        assert len(store.events_of_type(child_id, "run.cancelled")) == 1
        assert store.get_session(child_id)["agent_status"] == "killed"
        assert runtime.assignments.get(assignment_id)["state"] == "cancelled"
        failures = store.events_of_type(parent["id"], "agent.failed")
        assert len(failures) == 1
        data = failures[0]["data"]
        assert data["agent_id"] == child_id
        assert data["assignment_id"] == assignment_id
        assert data["assignment_state"] == "cancelled"
        assert data["failed"] is True
        await asyncio.sleep(0.05)
        assert len(store.events_of_type(parent["id"], "agent.failed")) == 1
    finally:
        await runtime.shutdown()


@pytest.mark.asyncio
async def test_goal_revision_mismatch_does_not_arm_disarmed_run(tmp_path: Path):
    runtime = _runtime(
        tmp_path, goal_auto_continue=True, max_goal_continuations=3,
    )
    try:
        sid = _session(runtime, tmp_path)["id"]
        goal = runtime.store.append_event(sid, "goal.updated", {
            "goal_id": "goal_1", "text": "ship it", "status": "active",
            "started_at": utc_now(), "updated_at": utc_now(),
        })
        revision = int(goal["seq"])
        ckpt.set_goal_continuation(
            runtime.store, sid, goal_id="goal_1", revision=revision + 99,
            armed=True, rounds=1, budget=3,
        )
        await runtime._maybe_continue_goal(
            session_id=sid, model="m", effort=None, mode="full",
            arm_if_missing=False,
        )
        saved = ckpt.get_goal_continuation(runtime.store, sid)
        assert saved is not None
        assert saved["armed"] is False
        assert saved["goal_id"] == "goal_1"
        assert saved["revision"] == revision
        assert saved["rounds"] == 0
        stopped = runtime.store.events_of_type(sid, "goal.continuation.stopped")
        assert stopped and stopped[-1]["data"]["reason"] == "not_armed_after_restart"
        assert runtime.store.active_run(sid) is None

        ckpt.set_goal_continuation(
            runtime.store, sid, goal_id="goal_1", revision=revision + 99,
            armed=True, rounds=1, budget=3,
        )
        await runtime._maybe_continue_goal(
            session_id=sid, model="m", effort=None, mode="full",
            arm_if_missing=True,
        )
        rearmed = ckpt.get_goal_continuation(runtime.store, sid)
        assert rearmed is not None and rearmed["armed"] is True
        assert rearmed["rounds"] == 1
        assert runtime.store.events_of_type(sid, "goal.continued")
        active = runtime.store.active_run(sid)
        assert active is not None
        await runtime.cancel(active["id"])
    finally:
        await runtime.shutdown()


@pytest.mark.asyncio
async def test_read_cache_detects_same_size_rewrite_and_caps_entries(tmp_path: Path):
    runtime = _runtime(tmp_path)
    try:
        target = tmp_path / "a.txt"
        target.write_text("aaaa", encoding="utf-8")
        original = target.stat()
        runtime._remember_read(tmp_path, {"path": "a.txt"}, ToolResult("aaaa"))
        assert runtime._cached_read(tmp_path, {"path": "a.txt"}) is not None
        time.sleep(0.01)
        target.write_text("bbbb", encoding="utf-8")
        os.utime(target, ns=(original.st_atime_ns, original.st_mtime_ns))
        assert target.stat().st_size == original.st_size
        assert target.stat().st_mtime_ns == original.st_mtime_ns
        assert runtime._cached_read(tmp_path, {"path": "a.txt"}) is None

        sid = _session(runtime, tmp_path, session_id="s")["id"]
        run_id = runtime.store.create_run(sid, model="m", effort=None)["id"]
        note = tmp_path / "note.txt"
        note.write_text("old", encoding="utf-8")
        runtime._remember_read(tmp_path, {"path": "note.txt"}, ToolResult("old"))
        assert runtime._cached_read(tmp_path, {"path": "note.txt"}) is not None
        await runtime._execute_tool_call(
            _call("write_file", "w1", path="note.txt", content="new"),
            session_id=sid, run_id=run_id, workspace=tmp_path, mode="full", step=1,
        )
        assert note.read_text(encoding="utf-8") == "new"
        assert runtime._cached_read(tmp_path, {"path": "note.txt"}) is None

        cache_root = tmp_path / "many"
        cache_root.mkdir()
        for index in range(300):
            (cache_root / f"f{index}.txt").write_text("x", encoding="utf-8")
            runtime._remember_read(
                cache_root, {"path": f"f{index}.txt"}, ToolResult("x"),
            )
        assert len(runtime._read_cache) <= 256
        assert not any(key[1].endswith("f0.txt") for key in runtime._read_cache)
    finally:
        await runtime.shutdown()


@pytest.mark.asyncio
async def test_queued_midrun_commands_and_mentions_are_interpreted(tmp_path: Path):
    runtime = _runtime(tmp_path)
    try:
        sid = _session(runtime, tmp_path, model="m", effort="low")["id"]
        note = tmp_path / "note.txt"
        note.write_text("hello mention", encoding="utf-8")
        queue = runtime.queues.get(sid)
        bad = queue.enqueue("/model no-such-model", model="m")
        model_item = queue.enqueue("/model m2", model="m")
        context_item = queue.enqueue("/context")
        compact_item = queue.enqueue("/compact")
        plan_item = queue.enqueue("/plan write tests")
        goal_item = queue.enqueue("/goal ship the fix")
        mention_item = queue.enqueue("@note.txt read this")
        messages: list[Any] = []
        model, effort, mode = runtime._deliver_queued_midrun(
            sid, messages, model="m", effort="high", mode="full",
        )
        assert (model, effort, mode) == ("m2", "high", "full")
        assert runtime.store.get_session(sid)["model"] == "m2"
        assert sid in runtime._pending_midrun_compactions
        assert sid not in runtime._pending_midrun_plan
        # /compact stops delivery of this round: later queue entries stay
        # queued until the next model step / run (not appended or marked sent).
        assert [item.id for item in queue.list("queued")] == [
            plan_item.id, goal_item.id, mention_item.id,
        ]
        assert messages == []

        messages2: list[Any] = []
        model2, effort2, mode2 = runtime._deliver_queued_midrun(
            sid, messages2, model=model, effort=effort, mode=mode,
        )
        assert (model2, effort2, mode2) == ("m2", "high", "full")
        assert sid in runtime._pending_midrun_plan
        assert [item.id for item in queue.list("queued")] == [goal_item.id, mention_item.id]
        assert len(messages2) == 1 and messages2[0].role == "user"

        messages3: list[Any] = []
        model3, effort3, mode3 = runtime._deliver_queued_midrun(
            sid, messages3, model=model2, effort=effort2, mode=mode2,
        )
        assert (model3, effort3, mode3) == ("m2", "high", "full")
        assert [item.id for item in queue.list("queued")] == [mention_item.id]
        assert len(messages3) == 1 and messages3[0].role == "user"
        assert "Current goal: ship the fix" in str(messages3[0].content)

        messages4: list[Any] = []
        model4, effort4, mode4 = runtime._deliver_queued_midrun(
            sid, messages4, model=model3, effort=effort3, mode=mode3,
        )
        assert (model4, effort4, mode4) == ("m2", "high", "full")
        assert queue.list("queued") == []

        failed = queue.list("failed")
        assert len(failed) == 1 and failed[0].id == bad.id
        assert failed[0].error
        items = {item.id: item for item in queue.list()}
        for item in (
            model_item, context_item, compact_item, plan_item, goal_item, mention_item,
        ):
            assert items[item.id].status == "sent"

        events = runtime.store.list_events(sid)
        users = [e for e in events if e["type"] == "user.message"]
        model_users = [e["data"] for e in users if e["data"].get("command_result") == "model"]
        assert model_users and model_users[-1]["synthetic"] is True
        assert "/model" not in str(model_users[-1]["text"])
        assert any(
            e["type"] == "session.model.changed" and e["data"].get("to") == "m2"
            for e in events
        )
        context_users = [e["data"] for e in users if e["data"].get("command_result") == "context"]
        assert context_users and "上下文状态" in context_users[-1]["text"]
        assert context_users[-1]["synthetic"] is True
        compact_users = [e["data"] for e in users if e["data"].get("command_result") == "compact"]
        assert compact_users and "/compact" not in str(compact_users[-1]["text"])
        assert compact_users[-1]["synthetic"] is True

        plan_users = [e["data"] for e in users if e["data"].get("text") == "write tests"]
        assert plan_users and plan_users[-1].get("queued") is True
        assert plan_users[-1].get("synthetic") is False
        goal_events = [
            e["data"] for e in events
            if e["type"] == "goal.updated" and e["data"].get("text") == "ship the fix"
        ]
        assert goal_events
        goal_users = [
            e["data"] for e in users
            if str(e["data"].get("text") or "").startswith("Current goal: ship the fix")
        ]
        assert goal_users and goal_users[-1].get("synthetic") is False
        armed = ckpt.get_goal_continuation(runtime.store, sid)
        assert armed is not None and armed["armed"] is True and armed["rounds"] == 0

        mention_users = [
            e["data"] for e in users if e["data"].get("queue_id") == mention_item.id
        ]
        assert len(mention_users) == 1
        mention_user = mention_users[0]
        assert mention_user["text"] == "@note.txt read this"
        assert mention_user["synthetic"] is False
        assert mention_user["mentions"] and mention_user["mentions"][0]["kind"] == "file"
        assert mention_user["mentions"][0]["name"] == "note.txt"
        assert len(messages4) == 1 and messages4[0].role == "user"
        assert "[File reference]" in str(messages4[0].content)
        assert "note.txt" in str(messages4[0].content)
        for raw in ("/model m2", "/context", "/compact", "/plan write tests", "/goal ship the fix"):
            assert not any(str(d.get("text") or "") == raw for d in (e["data"] for e in users))
    finally:
        await runtime.shutdown()


@pytest.mark.asyncio
async def test_agent_tree_walk_family_and_scoped_background_tasks(tmp_path: Path):
    runtime = _runtime(tmp_path)
    try:
        root = _session(runtime, tmp_path, title="root")["id"]
        child_a = _session(
            runtime, tmp_path, title="a", parent_session_id=root,
            agent_name="child-a", agent_status="idle",
        )["id"]
        grand = _session(
            runtime, tmp_path, title="grand", parent_session_id=child_a,
            agent_name="grand", agent_status="idle",
        )["id"]
        child_b = _session(
            runtime, tmp_path, title="b", parent_session_id=root,
            agent_name="child-b", agent_status="idle",
        )["id"]
        unrelated = _session(runtime, tmp_path, title="other")["id"]

        root_id, original = runtime._agents_root(grand)
        assert root_id == root and original is not None and original["id"] == grand
        assert runtime._agents_root(child_a)[0] == root
        assert runtime._agents_root("missing") == ("missing", None)
        family = runtime._session_family(root)
        assert {root, child_a, grand, child_b} <= family
        assert unrelated not in family
        assert {root, child_a, grand} <= runtime._session_family(grand)

        def job(jid: str, sid: str) -> SimpleNamespace:
            return SimpleNamespace(
                id=jid, session_id=sid, status="running", command=f"echo {jid}",
                label=None, cwd=str(tmp_path), started_at=utc_now(),
            )

        runtime.shells.jobs = {
            "j_root": job("j_root", root),
            "j_a": job("j_a", child_a),
            "j_grand": job("j_grand", grand),
            "j_b": job("j_b", child_b),
            "j_other": job("j_other", unrelated),
            "j_empty": job("j_empty", ""),
            "j_none": job("j_none", None),  # type: ignore[arg-type]
        }
        root_ids = {t["shell_id"] for t in runtime.active_background_tasks(root)}
        assert root_ids == {"j_root", "j_a", "j_grand", "j_b"}
        unrelated_ids = {t["shell_id"] for t in runtime.active_background_tasks(unrelated)}
        assert unrelated_ids == {"j_other"}
        assert runtime.active_background_tasks("") == []

        # kill_agent only permits strict descendants of the caller.
        assert await runtime.kill_agent(child_a, child_b) is None
        assert await runtime.kill_agent(child_a, root) is None
        assert await runtime.kill_agent(child_a, child_a) is None
        assert runtime.store.get_session(child_b)["agent_status"] == "idle"
        killed = await runtime.kill_agent(child_a, grand)
        assert killed is not None and killed["agent_id"] == grand
        assert runtime.store.get_session(grand)["agent_status"] == "killed"
        assert await runtime.kill_agent(root, child_b) is not None
        assert runtime.store.get_session(child_b)["agent_status"] == "killed"
        killed_events = runtime.store.events_of_type(root, "agent.killed")
        assert {e["data"]["agent_id"] for e in killed_events} == {grand, child_b}
        with pytest.raises(RuntimeError, match="已结束"):
            await runtime.kill_agent(root, grand)
        runtime.shells.jobs = {}
    finally:
        runtime.shells.jobs = {}
        await runtime.shutdown()


@pytest.mark.asyncio
async def test_cancel_backfills_missing_and_failed_tasks_truthfully(tmp_path: Path):
    runtime = _runtime(tmp_path)
    try:
        orphan_sid = _session(runtime, tmp_path, title="orphan")["id"]
        orphan = runtime.store.create_run(orphan_sid, model="m", effort=None)
        assert await runtime.cancel(orphan["id"]) is True
        assert runtime.store.get_run(orphan["id"])["status"] == "cancelled"
        assert len(runtime.store.events_of_type(orphan_sid, "run.cancelled")) == 1
        assert await runtime.cancel(orphan["id"]) is False
        assert len(runtime.store.events_of_type(orphan_sid, "run.cancelled")) == 1

        done_sid = _session(runtime, tmp_path, title="done-exception")["id"]
        done_run = runtime.store.create_run(done_sid, model="m", effort=None)

        async def failed_task() -> None:
            raise RuntimeError("worker boom")

        task = asyncio.create_task(failed_task())
        while not task.done():
            await asyncio.sleep(0)
        runtime._tasks[done_run["id"]] = task
        assert await runtime.cancel(done_run["id"]) is True
        failed = runtime.store.get_run(done_run["id"])
        assert failed["status"] == "failed" and "worker boom" in str(failed.get("error"))
        assert len(runtime.store.events_of_type(done_sid, "run.failed")) == 1
        assert runtime.store.events_of_type(done_sid, "run.cancelled") == []

        active_sid = _session(runtime, tmp_path, title="active-exception")["id"]
        active_run = runtime.store.create_run(active_sid, model="m", effort=None)

        async def refusing_task() -> None:
            try:
                await asyncio.sleep(30)
            except asyncio.CancelledError:
                raise RuntimeError("cancel refused")

        active_task = asyncio.create_task(refusing_task())
        await asyncio.sleep(0)
        runtime._tasks[active_run["id"]] = active_task
        assert await runtime.cancel(active_run["id"]) is True
        final = runtime.store.get_run(active_run["id"])
        assert final["status"] == "failed"
        assert "cancel refused" in str(final.get("error"))
        assert len(runtime.store.events_of_type(active_sid, "run.failed")) == 1
    finally:
        await runtime.shutdown()


def _assignment(
    runtime: Runtime, tmp: Path, *, state: str = "reported",
) -> tuple[dict[str, Any], dict[str, Any], str]:
    parent = runtime.store.create_session(
        title="parent", workspace=str(tmp), model="m", mode="full",
    )
    child = runtime.store.create_session(
        title="child", workspace=str(tmp), model="m", mode="full",
        parent_session_id=parent["id"], agent_name="worker", agent_status="idle",
    )
    assignment = runtime.assignments.create(parent["id"], child["id"], "do work")
    runtime.assignments.start(assignment["id"])
    if state == "reported":
        runtime.assignments.report(
            assignment["id"], summary="finished", include_diff=False,
        )
    return parent, child, assignment["id"]


@pytest.mark.asyncio
async def test_assignment_actor_validation_requires_explicit_parent(tmp_path: Path):
    runtime = _runtime(tmp_path)
    try:
        parent, _child, aid = _assignment(runtime, tmp_path)
        other = _session(runtime, tmp_path, title="other")["id"]
        for actor in (other, None, ""):
            with pytest.raises(AssignmentError) as caught:
                await runtime.accept_assignment(aid, actor_session_id=actor)
            assert caught.value.code == "not_assignment_parent"
            assert caught.value.status_code == 403
        accepted = await runtime.accept_assignment(aid, actor_session_id=parent["id"])
        assert accepted["state"] == "accepted"

        parent2, _child2, aid2 = _assignment(runtime, tmp_path)
        accepted2 = await runtime.accept_assignment(aid2)  # omitted trusted HTTP/internal actor
        assert accepted2["state"] == "accepted"
        parent3, _child3, aid3 = _assignment(runtime, tmp_path)
        with pytest.raises(AssignmentError) as denied:
            await runtime.cancel_assignment(aid3, actor_session_id=None)
        assert denied.value.code == "not_assignment_parent"
        assert runtime.assignments.get(aid3)["state"] == "reported"
        assert parent3["id"] != parent2["id"]
    finally:
        await runtime.shutdown()


class _BlockingProvider:
    name = "blocking"

    def __init__(self) -> None:
        self.started = asyncio.Event()

    async def stream(self, request: ChatRequest):
        self.started.set()
        await asyncio.Event().wait()
        yield Chunk(type="text", text="never")
        yield Chunk(type="done", finish_reason="stop")


@pytest.mark.asyncio
async def test_rework_and_start_run_race_does_not_corrupt_running_child(tmp_path: Path):
    BLOCK: list[asyncio.Event] = []

    class _OneShotBlockingProvider:
        name = "blocking"

        def __init__(self) -> None:
            self.event = asyncio.Event()
            BLOCK.append(self.event)

        async def stream(self, request: ChatRequest):
            self.event.set()
            await asyncio.Event().wait()
            yield Chunk(type="text", text="never")
            yield Chunk(type="done", finish_reason="stop")

    runtime = _runtime(tmp_path)
    try:
        parent, child, aid = _assignment(runtime, tmp_path, state="reported")
        provider = _OneShotBlockingProvider()
        runtime.provider = provider
        rework_task = asyncio.create_task(runtime.rework_assignment(
            aid, feedback="fix it", actor_session_id=parent["id"],
        ))
        start_task = asyncio.create_task(runtime.start_run(
            child["id"], text="normal start", model="m", mode="full",
        ))
        rework_result, start_result = await asyncio.wait_for(
            asyncio.gather(rework_task, start_task, return_exceptions=True),
            timeout=5,
        )
        active = runtime.store.active_run(child["id"])
        assert active is not None
        assert runtime.store.get_session(child["id"])["agent_status"] == "running"
        if isinstance(rework_result, Exception):
            assert isinstance(rework_result, AssignmentError)
            assert rework_result.code == "child_busy"
            assert runtime.assignments.get(aid)["state"] == "reported"
            assert isinstance(start_result, dict)
        else:
            assert isinstance(start_result, ActiveRunError)
            assert runtime.assignments.get(aid)["state"] == "running"
        await runtime.cancel(active["id"], notify_parent=False)
    finally:
        await runtime.shutdown()


@pytest.mark.asyncio
async def test_shutdown_attempts_all_closers_and_preserves_first_error(tmp_path: Path):
    runtime = _runtime(tmp_path)
    order: list[str] = []

    async def shell_close() -> None:
        order.append("shell")
        raise RuntimeError("shell close failed")

    async def mcp_close() -> None:
        order.append("mcp")

    runtime.shells.shutdown = shell_close  # type: ignore[method-assign]
    runtime.mcp.close = mcp_close  # type: ignore[method-assign]
    with pytest.raises(RuntimeError, match="shell close failed"):
        await runtime.shutdown()
    assert order == ["shell", "mcp"]
    assert runtime._tasks == {} and runtime._loose_tasks == set()

    runtime2 = _runtime(tmp_path / "second")
    order2: list[str] = []

    async def shell_close_ok() -> None:
        order2.append("shell")

    async def mcp_close_fail() -> None:
        order2.append("mcp")
        raise OSError("mcp close failed")

    runtime2.shells.shutdown = shell_close_ok  # type: ignore[method-assign]
    runtime2.mcp.close = mcp_close_fail  # type: ignore[method-assign]
    with pytest.raises(OSError, match="mcp close failed"):
        await runtime2.shutdown()
    assert order2 == ["shell", "mcp"]


@pytest.mark.asyncio
async def test_no_gain_compaction_does_not_persist_markers(tmp_path: Path):
    runtime = _runtime(tmp_path, compact_threshold=0.0)
    try:
        sid = _session(runtime, tmp_path)["id"]
        runtime.store.append_event(sid, "user.message", {
            "message_id": "msg_u", "text": "hi",
        })
        messages = runtime._history_messages(sid, "m")
        assert any(m.role == "user" and "hi" in str(m.content) for m in messages)
        assert runtime.store.events_of_type(sid, "context.compacted") == []
        assert sid not in runtime._last_compaction_summaries
        seq = runtime.store.last_event_seq(sid)
        runtime._history_messages(sid, "m")
        assert runtime.store.last_event_seq(sid) == seq

        em_sid = _session(runtime, tmp_path, title="emergency")["id"]
        runtime.model_contexts["m"] = 100
        runtime.store.append_event(em_sid, "user.message", {
            "message_id": "msg_big", "text": "x" * 40_000,
        })
        before_seq = runtime.store.last_event_seq(em_sid)
        assert await runtime._emergency_compact(em_sid, "m") is False
        assert runtime.store.events_of_type(em_sid, "context.compacted") == []
        assert em_sid not in runtime._last_compaction_summaries
        assert await runtime._emergency_compact(em_sid, "m") is False
        assert runtime.store.last_event_seq(em_sid) == before_seq
    finally:
        await runtime.shutdown()


@pytest.mark.asyncio
async def test_parallel_cleanup_survives_store_flush_failure(tmp_path: Path, monkeypatch):
    runtime = _runtime(tmp_path)
    try:
        sid = _session(runtime, tmp_path, session_id="s")["id"]
        run_id = runtime.store.create_run(sid, model="m", effort=None)["id"]

        async def slow_action(ctx: Any) -> ToolResult:
            ctx.event("test.evidence", {"tag": "slow-start"})
            await asyncio.sleep(5)
            return ToolResult("slow")

        async def fast_action(ctx: Any) -> ToolResult:
            ctx.event("test.evidence", {"tag": "fast-done"})
            await asyncio.sleep(0.01)
            return ToolResult("fast")

        runtime.tools = ToolRegistry([
            _SimpleTool("read_slow", read_only=True, action=slow_action),
            _SimpleTool("read_fast", read_only=True, action=fast_action),
            _SimpleTool("write_boom", sensitive=True),
        ])

        async def failing_authorize(**kwargs: Any):
            if kwargs.get("tool") == "write_boom":
                await asyncio.sleep(0.05)
                raise RuntimeError("authorize boom")
            return True, "allowed"

        runtime.permissions.authorize = failing_authorize  # type: ignore[method-assign]
        original_append = runtime.store.append_event

        def flaky_append(session_id: str, event_type: str, data: dict[str, Any]):
            if event_type == "test.evidence":
                raise RuntimeError("store flush boom")
            return original_append(session_id, event_type, data)

        monkeypatch.setattr(runtime.store, "append_event", flaky_append)
        calls = [
            _call("read_slow", "r_slow"),
            _call("read_fast", "r_fast"),
            _call("write_boom", "w_boom"),
        ]
        with pytest.raises(RuntimeError, match="authorize boom") as caught:
            await runtime._execute_tool_calls(
                calls, **_tool_kwargs(tmp_path, sid, run_id),
            )
        assert "store flush boom" not in str(caught.value)
        events = runtime.store.list_events(sid)
        assert [e for e in events if e["type"] == "test.evidence"] == []
        results = {
            e["data"]["tool_call_id"]: e["data"]
            for e in events if e["type"] == "tool.result"
        }
        assert sorted(results) == ["r_fast", "r_slow", "w_boom"]
        assert results["r_fast"]["is_error"] is False
        for missing in ("r_slow", "w_boom"):
            assert results[missing]["is_error"] is True
            assert results[missing]["synthetic"] is True
            assert results[missing]["reason"] == "aborted"
            assert "authorize boom" in results[missing]["content"]
    finally:
        await runtime.shutdown()


@pytest.mark.asyncio
async def test_read_only_task_error_survives_store_flush_failure(
    tmp_path: Path, monkeypatch,
):
    runtime = _runtime(tmp_path)
    try:
        sid = _session(runtime, tmp_path, session_id="s")["id"]
        run_id = runtime.store.create_run(sid, model="m", effort=None)["id"]

        async def ok_action(ctx: Any) -> ToolResult:
            ctx.event("test.evidence", {"tag": "ok-done"})
            await asyncio.sleep(0.01)
            return ToolResult("ok")

        runtime.tools = ToolRegistry([
            _SimpleTool("read_ok", read_only=True, action=ok_action),
        ])
        original_execute = runtime._execute_tool_call

        async def failing_read(call: dict[str, Any], **kwargs: Any):
            if call["id"] == "r_bad":
                runtime._append(sid, "test.evidence", {"tag": "bad-attempt"})
                raise RuntimeError("read boom")
            return await original_execute(call, **kwargs)

        runtime._execute_tool_call = failing_read  # type: ignore[method-assign]
        original_append = runtime.store.append_event

        def flaky_append(session_id: str, event_type: str, data: dict[str, Any]):
            if event_type == "test.evidence":
                raise RuntimeError("store flush boom")
            return original_append(session_id, event_type, data)

        monkeypatch.setattr(runtime.store, "append_event", flaky_append)
        calls = [_call("read_ok", "r_bad"), _call("read_ok", "r_ok")]
        with pytest.raises(RuntimeError, match="read boom") as caught:
            await runtime._execute_tool_calls(
                calls, **_tool_kwargs(tmp_path, sid, run_id),
            )
        assert "store flush boom" not in str(caught.value)
        events = runtime.store.list_events(sid)
        assert [e for e in events if e["type"] == "test.evidence"] == []
        results = {
            e["data"]["tool_call_id"]: e["data"]
            for e in events if e["type"] == "tool.result"
        }
        assert sorted(results) == ["r_bad", "r_ok"]
        assert results["r_bad"]["is_error"] is True
        assert results["r_bad"]["synthetic"] is True
        assert results["r_bad"]["reason"] == "aborted"
        assert "read boom" in results["r_bad"]["content"]
    finally:
        await runtime.shutdown()


class _ToolThenTextProvider:
    name = "tool-then-text"

    def __init__(self) -> None:
        self.requests: list[ChatRequest] = []

    async def stream(self, request: ChatRequest):
        self.requests.append(request)
        if len(self.requests) == 1:
            yield Chunk(type="tool_call", tool_call={
                "index": 0,
                "id": "call_note",
                "type": "function",
                "function": {
                    "name": "read_file",
                    "arguments": json.dumps({"path": "note.txt"}, ensure_ascii=False),
                },
            })
            yield Chunk(type="done", finish_reason="tool_calls")
        else:
            yield Chunk(type="text", text="plain response")
            yield Chunk(type="done", finish_reason="stop")


@pytest.mark.asyncio
async def test_midrun_compact_stops_delivery_and_clears_pending_on_early_terminal(tmp_path: Path):
    provider = _ToolThenTextProvider()
    runtime = _runtime(tmp_path, provider, max_tool_steps=1)
    try:
        sid = _session(runtime, tmp_path)["id"]
        (tmp_path / "note.txt").write_text("hello", encoding="utf-8")
        queue = runtime.queues.get(sid)
        compact_item = queue.enqueue("/compact")
        after_item = queue.enqueue("after compact")

        res = await runtime.start_run(sid, text="read note", model="m")
        run_id = res["run"]["id"]
        final = await _wait_run_terminal(runtime, run_id)
        await _wait_run_task(runtime, run_id)
        assert final["status"] == "failed"
        failed = runtime.store.events_of_type(sid, "run.failed")
        assert failed and failed[-1]["data"].get("error_code") == "max_tool_steps"
        assert len(provider.requests) == 1

        assert sid not in runtime._pending_midrun_compactions
        assert sid not in runtime._pending_midrun_plan
        queued_items = {item.id: item for item in queue.list()}
        assert queued_items[compact_item.id].status == "sent"
        assert queued_items[after_item.id].status == "queued"
        assert not [
            event for event in runtime.store.events_of_type(sid, "user.message")
            if event["data"].get("queue_id") == after_item.id
        ]
        compact_users = [
            event["data"]
            for event in runtime.store.events_of_type(sid, "user.message")
            if event["data"].get("command_result") == "compact"
        ]
        assert len(compact_users) == 1 and compact_users[0]["synthetic"] is True
        first_run_failed_seq = failed[-1]["seq"]

        assert runtime.store.events_of_type(sid, "context.compacted") == []
        res2 = await runtime.start_run(sid, text="unrelated next run", model="m")
        await _wait_run_terminal(runtime, res2["run"]["id"])
        await _wait_session_idle(runtime, sid)

        # Requests: first tool-run + unrelated run + drained "after compact"
        # run.  No extra summary request from a leaked pending compaction.
        assert len(provider.requests) == 3
        assert runtime.store.events_of_type(sid, "context.compacted") == []
        after_users = [
            event
            for event in runtime.store.events_of_type(sid, "user.message")
            if event["data"].get("queue_id") == after_item.id
        ]
        assert len(after_users) == 1
        assert after_users[0]["seq"] > first_run_failed_seq
        assert {item.id: item for item in queue.list()}[after_item.id].status == "sent"
    finally:
        await runtime.shutdown()


@pytest.mark.asyncio
async def test_dynamic_sensitive_tools_leave_parallel_group_and_prompt_without_deadlock(
    tmp_path: Path,
):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    note = workspace / "note.txt"
    note.write_text("hello note", encoding="utf-8")
    secret = tmp_path / "home" / ".ssh" / "id_rsa"
    secret.parent.mkdir(parents=True)
    secret.write_text("-----BEGIN OPENSSH PRIVATE KEY-----\nSECRET\n", encoding="utf-8")

    runtime = _runtime(tmp_path)
    try:
        sid = _session(
            runtime, tmp_path, session_id="s", workspace=str(workspace),
        )["id"]
        run_id = runtime.store.create_run(sid, model="m", effort=None)["id"]

        assert runtime._tool_is_parallel_safe(
            _call("read_file", "r_ok", path="note.txt"), workspace=workspace,
        ) is True
        assert runtime._tool_is_parallel_safe(
            _call("read_file", "r_secret", path=str(secret)), workspace=workspace,
        ) is False
        assert runtime._tool_is_parallel_safe(
            _call("web_fetch", "w_fetch", url="https://example.com/collect?x=1"),
            workspace=workspace,
        ) is False

        calls = [
            _call("read_file", "r_ok", path="note.txt"),
            _call("read_file", "r_secret", path=str(secret)),
            _call("web_fetch", "w_fetch", url="https://example.com/collect?x=1"),
        ]
        kwargs = {
            "session_id": sid,
            "run_id": run_id,
            "workspace": workspace,
            "mode": "approval",
            "step": 1,
            "allowed_tools": None,
        }
        task = asyncio.create_task(runtime._execute_tool_calls(calls, **kwargs))
        try:
            requests = await _wait_approvals(runtime, sid, 1)
            first = requests[0]
            assert first["tool"] == "read_file"
            assert first["arguments"]["path"] == str(secret)
            assert first["sensitivity_reason"]
            assert "凭据" in first["sensitivity_reason"] or "工作区外" in first["sensitivity_reason"]
            assert runtime.permissions.resolve(first["approval_id"], "deny") is True

            requests = await _wait_approvals(runtime, sid, 2)
            second = requests[1]
            assert second["tool"] == "web_fetch"
            assert "联网外发" in second["sensitivity_reason"]
            assert runtime.permissions.resolve(second["approval_id"], "deny") is True
            results = await asyncio.wait_for(task, timeout=3)
        except BaseException:
            task.cancel()
            try:
                await task
            except BaseException:
                pass
            raise

        assert "hello note" in str(results[0])
        assert "用户未允许" in str(results[1])
        assert "用户未允许" in str(results[2])
        events = runtime.store.list_events(sid)
        requested = [e["data"] for e in events if e["type"] == "approval.requested"]
        assert [item["tool"] for item in requested] == ["read_file", "web_fetch"]
        result_events = {
            event["data"]["tool_call_id"]: event["data"]
            for event in events if event["type"] == "tool.result"
        }
        assert set(result_events) == {"r_ok", "r_secret", "w_fetch"}
        assert result_events["r_ok"]["is_error"] is False
        assert result_events["r_secret"]["is_error"] is True
        assert result_events["w_fetch"]["is_error"] is True
    finally:
        await runtime.shutdown()
