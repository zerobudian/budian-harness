"""Round 29: distinguish approval failures and expose finished sub-agents."""

from __future__ import annotations

import asyncio
import time
from pathlib import Path
from typing import Any

import pytest

from budian_harness.config import Settings
from budian_harness.providers.mock import MockProvider
from budian_harness.runtime import Runtime
from budian_harness.store import EventStore
from budian_harness.tools.agents import ListAgentsTool, SpawnAgentTool
from budian_harness.tools.base import ToolContext, ToolResult, ToolSpec
from budian_harness.tools.registry import ToolRegistry


def _runtime(tmp_path: Path) -> Runtime:
    runtime = Runtime(
        EventStore(tmp_path / "h.sqlite3"),
        MockProvider(),
        Settings(data_dir=tmp_path, provider="mock", serve_ui=False),
    )
    runtime.store.create_session(session_id="s", workspace=str(tmp_path))
    return runtime


def _call(call_id: str = "write-1") -> dict[str, Any]:
    return {
        "id": call_id,
        "type": "function",
        "function": {"name": "write_disk", "arguments": "{}"},
    }


def _kwargs(tmp_path: Path, **extra: Any) -> dict[str, Any]:
    return {
        "session_id": "s",
        "run_id": "r",
        "workspace": tmp_path,
        "mode": "approval",
        "step": 1,
        "allowed_tools": None,
        **extra,
    }


class _WriteTool:
    spec = ToolSpec(
        name="write_disk",
        description="test write tool",
        parameters={"type": "object", "properties": {}},
        sensitive=True,
    )

    async def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        return ToolResult("executed")


def _tool_result(runtime: Runtime, call_id: str = "write-1") -> dict[str, Any]:
    return next(
        event["data"]
        for event in runtime.store.list_events("s")
        if event["type"] == "tool.result"
        and event["data"].get("tool_call_id") == call_id
    )


async def _approval_id(runtime: Runtime, timeout: float = 2.0) -> str:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        events = runtime.store.events_of_type("s", "approval.requested")
        if events:
            return str(events[0]["data"]["approval_id"])
        await asyncio.sleep(0.005)
    raise AssertionError("approval.requested not found")


@pytest.mark.asyncio
async def test_plan_mode_denial_is_distinct_and_actionable(tmp_path: Path) -> None:
    runtime = _runtime(tmp_path)
    runtime.tools = ToolRegistry([_WriteTool()])
    try:
        results = await runtime._execute_tool_calls(
            [_call()], **_kwargs(tmp_path, plan_mode=True)
        )
        assert len(results) == 1
        content = str(results[0])
        assert "计划模式" in content
        assert "用户未允许" not in content
        data = _tool_result(runtime)
        assert data["is_error"] is True
        assert data["error_code"] == "plan_mode_blocked"
        assert data["next_step"]
        assert not any(
            event["type"] == "approval.requested"
            for event in runtime.store.list_events("s")
        )
    finally:
        await runtime.shutdown()


@pytest.mark.asyncio
async def test_approval_timeout_is_distinct_from_user_denial(tmp_path: Path) -> None:
    runtime = _runtime(tmp_path)
    runtime.tools = ToolRegistry([_WriteTool()])
    runtime.permissions.timeout = 0.02
    try:
        results = await runtime._execute_tool_calls([_call()], **_kwargs(tmp_path))
        content = str(results[0])
        assert "审批超时" in content
        assert "不要原样重试" in content
        assert "用户未允许" not in content
        data = _tool_result(runtime)
        assert data["error_code"] == "approval_timeout"
        assert data["next_step"] == "ask_user_before_retry"
    finally:
        await runtime.shutdown()


@pytest.mark.asyncio
async def test_user_denial_keeps_legacy_wording_and_structured_code(tmp_path: Path) -> None:
    runtime = _runtime(tmp_path)
    runtime.tools = ToolRegistry([_WriteTool()])
    try:
        task = asyncio.create_task(
            runtime._execute_tool_calls([_call()], **_kwargs(tmp_path))
        )
        approval_id = await _approval_id(runtime)
        assert runtime.permissions.resolve(approval_id, "deny") is True
        results = await asyncio.wait_for(task, timeout=2)
        assert results == ["用户未允许该工具调用（deny）。"]
        data = _tool_result(runtime)
        assert data["error_code"] == "user_denied"
        assert data["next_step"]
    finally:
        await runtime.shutdown()


def test_spawn_schema_required_matches_runtime_contract() -> None:
    required = SpawnAgentTool.spec.parameters["required"]
    assert set(required) == {"name", "prompt"}
    properties = SpawnAgentTool.spec.parameters["properties"]
    assert {"name", "prompt", "description", "background", "role", "context", "delivery_conditions"} <= set(properties)


@pytest.mark.asyncio
async def test_list_agents_can_expose_finished_children_and_result_event(
    tmp_path: Path,
) -> None:
    runtime = _runtime(tmp_path)
    parent_id = "s"
    child = runtime.store.create_session(
        title="finished-worker",
        workspace=str(tmp_path),
        mode="full",
        parent_session_id=parent_id,
        agent_name="finished-worker",
        agent_permission="read-only",
        agent_status="completed",
    )
    result_event = runtime.store.append_event(
        parent_id,
        "agent.completed",
        {"agent_id": child["id"], "name": "finished-worker", "output": "done"},
    )
    ctx = ToolContext(
        session_id=parent_id,
        run_id="r",
        workspace=tmp_path,
        store=runtime.store,
        runtime=runtime,
    )
    try:
        assert runtime.list_agents(parent_id) == []
        finished = runtime.list_agents(parent_id, include_finished=True)
        assert len(finished) == 1
        assert finished[0]["status"] == "completed"
        assert finished[0]["result_event_id"] == result_event["id"]

        tool = ListAgentsTool()
        active_only = await tool.run({}, ctx)
        assert active_only.is_error is False
        assert active_only.content == "当前没有子代理。"

        result = await tool.run({"include_finished": True}, ctx)
        assert result.is_error is False
        assert "finished-worker" in result.content
        assert result_event["id"] in result.content
        assert result.data["agents"][0]["result_event_id"] == result_event["id"]

        invalid = await tool.run({"include_finished": "yes"}, ctx)
        assert invalid.is_error is True
    finally:
        await runtime.shutdown()


@pytest.mark.asyncio
async def test_message_to_finished_child_points_to_result_event(tmp_path: Path) -> None:
    runtime = _runtime(tmp_path)
    parent_id = "s"
    child = runtime.store.create_session(
        title="finished-worker",
        workspace=str(tmp_path),
        mode="full",
        parent_session_id=parent_id,
        agent_name="finished-worker",
        agent_permission="read-only",
        agent_status="failed",
    )
    result_event = runtime.store.append_event(
        parent_id,
        "agent.failed",
        {"agent_id": child["id"], "name": "finished-worker", "output": "boom"},
    )
    try:
        with pytest.raises(RuntimeError) as excinfo:
            await runtime.send_agent_message(
                parent_id, target=child["id"], message="please continue"
            )
        message = str(excinfo.value)
        assert "已结束，不能唤醒" in message
        assert result_event["id"] in message
    finally:
        await runtime.shutdown()


@pytest.mark.asyncio
async def test_finished_agent_lookup_survives_corrupt_event_json(tmp_path: Path) -> None:
    runtime = _runtime(tmp_path)
    parent_id = "s"
    child = runtime.store.create_session(
        title="finished-worker",
        workspace=str(tmp_path),
        mode="full",
        parent_session_id=parent_id,
        agent_name="finished-worker",
        agent_permission="read-only",
        agent_status="completed",
    )
    valid_event = runtime.store.append_event(
        parent_id,
        "agent.completed",
        {"agent_id": child["id"], "name": "finished-worker", "output": "done"},
    )
    with runtime.store.write_transaction() as conn:
        row = conn.execute(
            "SELECT COALESCE(MAX(seq), 0) + 1 AS seq FROM events WHERE session_id=?",
            (parent_id,),
        ).fetchone()
        conn.execute(
            "INSERT INTO events(session_id, seq, id, type, data, created_at) "
            "VALUES(?,?,?,?,?,?)",
            (
                parent_id,
                int(row["seq"]),
                "evt_corrupt",
                "agent.completed",
                "{not valid json",
                "2026-12-22T00:00:00+00:00",
            ),
        )
    try:
        finished = runtime.list_agents(parent_id, include_finished=True)
        assert len(finished) == 1
        assert finished[0]["result_event_id"] == valid_event["id"]
    finally:
        await runtime.shutdown()
