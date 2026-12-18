from __future__ import annotations

import asyncio
import time
from pathlib import Path

import pytest

from budian_harness import checkpoints as ckpt
from budian_harness.assignments import AssignmentError
from budian_harness.config import Settings
from budian_harness.providers.base import ChatRequest, Chunk
from budian_harness.runtime import Runtime
from budian_harness.store import EventStore
from budian_harness.tools import default_registry
from budian_harness.tools.shell import ShellManager


class _TeamProvider:
    name = "team-script"

    def __init__(self, parent_id: str):
        self.parent_id = parent_id

    async def stream(self, request: ChatRequest):
        if request.session_id == self.parent_id:
            text = "parent ack"
        else:
            rework = any(
                "needs_rework" in str(message.content)
                for message in request.messages
            )
            text = "child report 2" if rework else "child report 1"
        yield Chunk(type="text", text=text)
        yield Chunk(type="done", finish_reason="stop")


async def _wait_state(runtime: Runtime, assignment_id: str, state: str, round_no: int | None = None):
    deadline = time.monotonic() + 8
    while time.monotonic() < deadline:
        assignment = runtime.assignments.get(assignment_id)
        if assignment["state"] == state and (
            round_no is None or int(assignment.get("round") or 0) == round_no
        ):
            return assignment
        await asyncio.sleep(0.01)
    raise AssertionError(
        f"assignment {assignment_id} did not reach {state}/{round_no}: "
        f"{runtime.assignments.get(assignment_id)}"
    )


@pytest.mark.asyncio
async def test_child_report_waits_for_parent_gate_and_rework_round_trip(tmp_path: Path):
    settings = Settings(
        data_dir=tmp_path / "data",
        provider="mock",
        serve_ui=False,
        goal_auto_continue=False,
        max_rework_rounds=2,
    )
    settings.ensure_dirs()
    store = EventStore(settings.data_dir / "harness.sqlite3")
    parent = store.create_session(title="parent", workspace=str(tmp_path), mode="full")
    provider = _TeamProvider(parent["id"])
    runtime = Runtime(
        store, provider, settings, default_model="mock-model",
        model_contexts={"mock-model": 100_000},
    )
    try:
        spawned = await runtime.spawn_agent(
            parent["id"], name="worker", description="implement a part",
            prompt="write the feature", permission="read-only",
            background="team task", role="builder and gate",
            context="ctx", delivery_conditions="tests and report",
        )
        assignment_id = spawned["assignment_id"]
        assert assignment_id
        assert runtime.assignments.get(assignment_id)["state"] == "running"

        reported = await _wait_state(runtime, assignment_id, "reported", 0)
        assert reported["round"] == 0
        assert reported["depth"] == 1
        assert "child report 1" in reported["result"]["summary"]
        assert reported["result"]["diff"] is None
        assert reported["parent_session_id"] == parent["id"]
        assert reported["child_session_id"] == spawned["agent_id"]

        events = store.list_events(parent["id"])
        completed = [
            event for event in events
            if event["type"] == "agent.completed"
            and event["data"].get("agent_id") == spawned["agent_id"]
        ]
        assert completed
        assert completed[-1]["data"]["assignment_id"] == assignment_id
        assert completed[-1]["data"]["assignment_state"] == "reported"
        assert any(
            "报告等待你验收" in str(event.get("data", {}).get("text", ""))
            and "accept_assignment" in str(event.get("data", {}).get("text", ""))
            for event in events
        )

        reworked = await runtime.rework_assignment(
            assignment_id, feedback="补测试并说明证据", actor_session_id=parent["id"]
        )
        assert reworked["state"] == "running"
        assert reworked["round"] == 1
        reported_again = await _wait_state(runtime, assignment_id, "reported", 1)
        assert "child report 2" in reported_again["result"]["summary"]
        child_events = store.list_events(spawned["agent_id"])
        assert any(
            "[验收打回 / needs_rework]" in str(event.get("data", {}).get("text", ""))
            for event in child_events
        )
        assert any(
            "child report 2" in str(event.get("data", {}).get("text", ""))
            for event in child_events
        )

        accepted = await runtime.accept_assignment(
            assignment_id, review="evidence verified", actor_session_id=parent["id"]
        )
        assert accepted["state"] == "accepted"
        assert accepted["review"]
        has_report_event = any(
            event["type"] == "assignment.reported"
            for event in store.list_events(parent["id"])
        )
        has_review_event = any(
            event["type"] == "assignment.reviewed"
            and event["data"].get("decision") == "accepted"
            for event in store.list_events(parent["id"])
        )
        assert has_report_event and has_review_event

        other = store.create_session(title="other", workspace=str(tmp_path), mode="full")
        with pytest.raises(AssignmentError) as caught:
            await runtime.accept_assignment(assignment_id, actor_session_id=other["id"])
        assert caught.value.code == "not_assignment_parent"
    finally:
        await runtime.shutdown()


@pytest.mark.asyncio
async def test_interrupted_child_assignment_is_failed_on_recovery(tmp_path: Path):
    settings = Settings(
        data_dir=tmp_path / "data",
        provider="mock",
        serve_ui=False,
        goal_auto_continue=False,
    )
    settings.ensure_dirs()
    store = EventStore(settings.data_dir / "harness.sqlite3")
    parent = store.create_session(title="parent", workspace=str(tmp_path), mode="full")
    child = store.create_session(
        title="worker",
        workspace=str(tmp_path),
        mode="full",
        parent_session_id=parent["id"],
        agent_name="worker",
        agent_permission="full",
        agent_status="running",
    )
    runtime = Runtime(
        store, _TeamProvider(parent["id"]), settings, default_model="mock-model",
        model_contexts={"mock-model": 100_000},
    )
    try:
        assignment = runtime.assignments.create(parent["id"], child["id"], "do work")
        runtime.assignments.start(assignment["id"])
        run = store.create_run(child["id"], model="mock-model", effort=None)
        ckpt.save_checkpoint(
            store,
            run_id=run["id"],
            session_id=child["id"],
            phase="model_request",
            open_call_ids=[],
            resume_count=0,
            plan_mode=False,
            mode="approval",
        )
        store.finish_run(run["id"], status="interrupted")

        report = await runtime.recover_interrupted_runs()
        failed = runtime.assignments.get(assignment["id"])
        assert failed["state"] == "failed"
        assert "重启" in failed["review"]["note"]
        assert any(item["session_id"] == child["id"] for item in report["skipped"])
    finally:
        await runtime.shutdown()


class _GateProvider:
    name = "gate-script"

    def __init__(self, parent_id: str):
        self.parent_id = parent_id

    async def stream(self, request: ChatRequest):
        if request.session_id == self.parent_id:
            yield Chunk(type="text", text="parent ack")
        else:
            yield Chunk(type="text", text="report while cancellation pending")
        yield Chunk(type="done", finish_reason="stop")


@pytest.mark.asyncio
async def test_cancel_assignment_cancels_active_child_and_tools_are_registered(tmp_path: Path):
    settings = Settings(data_dir=tmp_path / "data", provider="mock", serve_ui=False, goal_auto_continue=False)
    settings.ensure_dirs()
    store = EventStore(settings.data_dir / "harness.sqlite3")
    parent = store.create_session(title="parent", workspace=str(tmp_path), mode="full")
    runtime = Runtime(
        store, _GateProvider(parent["id"]), settings, default_model="mock-model",
        model_contexts={"mock-model": 100_000},
    )
    try:
        spawned = await runtime.spawn_agent(
            parent["id"], name="worker", description="cancel me",
            prompt="do work", permission="read-only",
        )
        cancelled = await runtime.cancel_assignment(
            spawned["assignment_id"], reason="scope changed",
            actor_session_id=parent["id"],
        )
        assert cancelled["state"] == "cancelled"
        wait_deadline = time.monotonic() + 5
        while time.monotonic() < wait_deadline:
            child = store.get_session(spawned["agent_id"])
            if child and child.get("agent_status") == "killed":
                break
            await asyncio.sleep(0.01)
        else:
            raise AssertionError("child was not killed by assignment cancel")
        assert store.active_run(spawned["agent_id"]) is None

        registry = default_registry(ShellManager())
        for name in (
            "list_assignments", "accept_assignment",
            "rework_assignment", "cancel_assignment",
        ):
            spec = registry.spec(name)
            assert spec is not None, name
        assert registry.spec("list_assignments").read_only is True
    finally:
        await runtime.shutdown()
