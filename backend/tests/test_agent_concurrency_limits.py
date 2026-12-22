from __future__ import annotations

import asyncio
import time

import pytest

from budian_harness.config import Settings
from budian_harness.providers.base import Chunk
from budian_harness.runtime import Runtime
from budian_harness.store import EventStore


class _GatedProvider:
    name = "gated-team"

    def __init__(self) -> None:
        self.release = asyncio.Event()
        self.started = 0

    async def stream(self, request):
        self.started += 1
        yield Chunk(type="text", text="ok")
        await self.release.wait()
        yield Chunk(type="done")


def _runtime(tmp_path, provider, max_subagents: int) -> Runtime:
    store = EventStore(tmp_path / "h.sqlite3")
    settings = Settings(
        data_dir=tmp_path,
        provider="mock",
        serve_ui=False,
        goal_auto_continue=False,
        max_subagents=max_subagents,
    )
    return Runtime(
        store, provider, settings,
        default_model="mock-model",
        model_contexts={"mock-model": 1_000_000},
    )


def test_count_active_descendants_includes_nested_runs(tmp_path):
    store = EventStore(tmp_path / "h.sqlite3")
    root = store.create_session(title="root", workspace=str(tmp_path), mode="full")["id"]
    child = store.create_session(
        title="child", parent_session_id=root, agent_name="child",
        agent_permission="full", agent_status="running",
    )["id"]
    grand = store.create_session(
        title="grand", parent_session_id=child, agent_name="grand",
        agent_permission="read-only", agent_status="running",
    )["id"]
    sibling = store.create_session(
        title="sibling", parent_session_id=root, agent_name="sibling",
        agent_permission="read-only", agent_status="running",
    )["id"]
    reserved = store.create_session(
        title="reserved", parent_session_id=root, agent_name="reserved",
        agent_permission="read-only", agent_status="running",
    )["id"]
    runs = {
        item: store.create_run(item, model="m", effort="high")["id"]
        for item in (child, grand, sibling)
    }
    assert store.count_active_children(root) == 2
    assert store.count_active_descendants(root) == 4
    assert store.count_active_descendants(child) == 1
    store.update_session(reserved, agent_status="completed")
    assert store.count_active_descendants(root) == 3

    store.finish_run(runs[grand], status="completed")
    store.update_session(grand, agent_status="completed")
    assert store.count_active_descendants(root) == 2
    store.finish_run(runs[child], status="completed")
    store.update_session(child, agent_status="completed")
    store.finish_run(runs[sibling], status="completed")
    store.update_session(sibling, agent_status="completed")
    assert store.count_active_descendants(root) == 0


def test_acp_reconcile_stale_runs_updates_child_agent_status(tmp_path):
    from budian_harness.acp import _reconcile_stale_runs

    store = EventStore(tmp_path / "h.sqlite3")
    root = store.create_session(title="root", workspace=str(tmp_path), mode="full")["id"]
    completed = store.create_session(
        session_id="ses_completed_child",
        title="completed",
        workspace=str(tmp_path),
        parent_session_id=root,
        agent_name="completed",
        agent_permission="read-only",
        agent_status="running",
    )["id"]
    failed = store.create_session(
        session_id="ses_failed_child",
        title="failed",
        workspace=str(tmp_path),
        parent_session_id=root,
        agent_name="failed",
        agent_permission="read-only",
        agent_status="running",
    )["id"]
    interrupted = store.create_session(
        session_id="ses_interrupted_child",
        title="interrupted",
        workspace=str(tmp_path),
        parent_session_id=root,
        agent_name="interrupted",
        agent_permission="read-only",
        agent_status="running",
    )["id"]

    root_run = store.create_run(root, model="m", effort="high")
    completed_run = store.create_run(completed, model="m", effort="high")
    failed_run = store.create_run(failed, model="m", effort="high")
    interrupted_run = store.create_run(interrupted, model="m", effort="high")
    # completed/failed crashed after persisting their terminal event but
    # before finish_run; the interrupted child has no terminal event.
    store.append_event(completed, "run.completed", {
        "run_id": completed_run["id"], "usage": {"total_tokens": 3},
    })
    store.append_event(failed, "run.failed", {
        "run_id": failed_run["id"], "error": "boom",
    })
    assert store.count_active_descendants(root) == 3

    class _RuntimeStub:
        def _append(self, session_id, event_type, data):
            return store.append_event(session_id, event_type, data)

    _reconcile_stale_runs(store, _RuntimeStub())

    assert store.get_run(root_run["id"])["status"] == "interrupted"
    assert store.get_run(completed_run["id"])["status"] == "completed"
    assert store.get_run(failed_run["id"])["status"] == "failed"
    assert store.get_run(interrupted_run["id"])["status"] == "interrupted"
    assert store.get_session(completed)["agent_status"] == "completed"
    assert store.get_session(failed)["agent_status"] == "failed"
    assert store.get_session(interrupted)["agent_status"] == "failed"
    # Root sessions are not agents; only agent children update their status.
    assert store.get_session(root)["agent_status"] is None
    assert store.count_active_descendants(root) == 0
    # Only the child without a persisted terminal event gets run.interrupted.
    assert not [
        event for event in store.all_events(completed)
        if event["type"] == "run.interrupted"
    ]
    assert not [
        event for event in store.all_events(failed)
        if event["type"] == "run.interrupted"
    ]
    interrupted_events = [
        event for event in store.all_events(interrupted)
        if event["type"] == "run.interrupted"
    ]
    assert len(interrupted_events) == 1
    assert interrupted_events[0]["data"]["run_id"] == interrupted_run["id"]


@pytest.mark.asyncio
async def test_nested_spawn_cannot_bypass_root_team_limit(tmp_path):
    provider = _GatedProvider()
    runtime = _runtime(tmp_path, provider, max_subagents=2)
    store = runtime.store
    root = store.create_session(title="root", workspace=str(tmp_path), mode="full")["id"]
    try:
        lead = await runtime.spawn_agent(
            root, name="lead", description="lead", prompt="work",
            permission="full",
        )
        grand = await runtime.spawn_agent(
            lead["agent_id"], name="worker", description="nested",
            prompt="subtask", permission="read-only",
        )
        assert lead["status"] == "running" and grand["status"] == "running"
        assert store.count_active_descendants(root) == 2

        with pytest.raises(RuntimeError, match="2") as caught:
            await runtime.spawn_agent(
                root, name="extra", description="blocked", prompt="blocked",
                permission="read-only",
            )
        assert "含嵌套" in str(caught.value)
        with pytest.raises(RuntimeError, match="2"):
            await runtime.spawn_agent(
                lead["agent_id"], name="extra-nested", description="blocked",
                prompt="blocked", permission="read-only",
            )

        provider.release.set()
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            if store.count_active_descendants(root) == 0:
                break
            await asyncio.sleep(0.02)
        else:
            raise AssertionError("nested team did not release slots")

        replacement = await runtime.spawn_agent(
            root, name="replacement", description="after release",
            prompt="again", permission="read-only",
        )
        assert replacement["status"] == "running"
        assert store.count_active_descendants(root) == 1
    finally:
        provider.release.set()
        await runtime.shutdown()


@pytest.mark.asyncio
async def test_separate_root_teams_have_independent_limits(tmp_path):
    provider = _GatedProvider()
    runtime = _runtime(tmp_path, provider, max_subagents=1)
    store = runtime.store
    root_a = store.create_session(title="a", workspace=str(tmp_path), mode="full")["id"]
    root_b = store.create_session(title="b", workspace=str(tmp_path), mode="full")["id"]
    try:
        first = await runtime.spawn_agent(
            root_a, name="a-worker", description="a", prompt="a",
            permission="read-only",
        )
        second = await runtime.spawn_agent(
            root_b, name="b-worker", description="b", prompt="b",
            permission="read-only",
        )
        assert first["status"] == second["status"] == "running"
        with pytest.raises(RuntimeError, match="1"):
            await runtime.spawn_agent(
                root_a, name="a-extra", description="blocked", prompt="no",
                permission="read-only",
            )
        assert store.count_active_descendants(root_a) == 1
        assert store.count_active_descendants(root_b) == 1
    finally:
        provider.release.set()
        await runtime.shutdown()
