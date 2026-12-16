"""Mode must stay with the session/run that owns the work (audit 2026-12-14)."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from budian_harness.config import Settings
from budian_harness.providers.base import Chunk
from budian_harness.providers.mock import MockProvider
from budian_harness.runtime import Runtime
from budian_harness.store import EventStore


def _runtime(tmp_path: Path, provider=None):
    store = EventStore(tmp_path / "h.sqlite3")
    runtime = Runtime(
        store,
        provider or MockProvider(),
        Settings(data_dir=tmp_path, provider="mock", serve_ui=False, goal_auto_continue=False),
        default_model="m",
        model_contexts={"m": 100_000},
    )
    return store, runtime


@pytest.mark.asyncio
async def test_question_answer_uses_parents_last_run_mode(tmp_path: Path):
    store, runtime = _runtime(tmp_path)
    parent = store.create_session(title="p", workspace=str(tmp_path), mode="full")
    store.append_event(parent["id"], "run.started", {"run_id": "r1", "mode": "approval"})
    captured: dict[str, object] = {}

    async def fake_start(session_id, text, **kwargs):
        captured.update(kwargs, session_id=session_id)
        return {"run": {"id": "r2"}}

    runtime.start_run = fake_start  # type: ignore[method-assign]
    try:
        assert await runtime.on_question_answered(
            parent["id"], "q1", [{"id": "a1", "answer": "yes"}],
        ) == "woken"
        assert captured["mode"] == "approval"
    finally:
        await runtime.shutdown()


@pytest.mark.asyncio
async def test_child_completion_does_not_use_childs_mode_for_parent(tmp_path: Path):
    store, runtime = _runtime(tmp_path)
    parent = store.create_session(title="p", workspace=str(tmp_path), mode="full")
    child = store.create_session(
        title="c", workspace=str(tmp_path), mode="full",
        parent_session_id=parent["id"], agent_name="worker",
    )
    store.append_event(parent["id"], "run.started", {"run_id": "r1", "mode": "approval"})
    captured: dict[str, object] = {}

    async def fake_start(session_id, text, **kwargs):
        captured.update(kwargs, session_id=session_id)
        return {"run": {"id": "r2"}}

    runtime.start_run = fake_start  # type: ignore[method-assign]
    try:
        await runtime._notify_parent(
            child, final_text="done", usage={}, model="m", effort=None,
        )
        assert captured["session_id"] == parent["id"]
        assert captured["mode"] == "approval"
    finally:
        await runtime.shutdown()


@pytest.mark.asyncio
async def test_child_message_queued_for_parent_uses_parents_mode(tmp_path: Path, monkeypatch):
    store, runtime = _runtime(tmp_path)
    parent = store.create_session(title="p", workspace=str(tmp_path), mode="full")
    child = store.create_session(
        title="c", workspace=str(tmp_path), mode="full",
        parent_session_id=parent["id"], agent_name="worker",
    )
    store.append_event(parent["id"], "run.started", {"run_id": "r1", "mode": "approval"})
    captured: dict[str, object] = {}

    monkeypatch.setattr(
        store, "active_run",
        lambda sid: {"id": "r1"} if sid == parent["id"] else None,
    )
    monkeypatch.setattr(
        runtime, "enqueue_message",
        lambda sid, **kwargs: captured.update(kwargs, session_id=sid) or {"id": "q1"},
    )
    try:
        result = await runtime.send_agent_message(
            child["id"], target="parent", message="report",
        )
        assert result == {"status": "queued", "target": "parent"}
        assert captured["session_id"] == parent["id"]
        assert captured["mode"] == "approval"
    finally:
        await runtime.shutdown()


class _SpawnModeProvider:
    name = "spawn-mode-script"

    def __init__(self, parent_id: str):
        self.parent_id = parent_id

    async def stream(self, request):
        if request.session_id == self.parent_id:
            has_tool = any(message.role == "tool" for message in request.messages)
            if not has_tool:
                yield Chunk(type="tool_call", tool_call={
                    "index": 0,
                    "id": "call_spawn",
                    "type": "function",
                    "function": {
                        "name": "spawn_agent",
                        "arguments": json.dumps({
                            "name": "worker",
                            "description": "test",
                            "prompt": "do work",
                            "permission": "full",
                        }),
                    },
                })
            else:
                yield Chunk(type="text", text="done")
        else:
            yield Chunk(type="text", text="child done")
        yield Chunk(type="done")


@pytest.mark.asyncio
async def test_spawned_child_inherits_current_run_mode_not_stale_session_mode(tmp_path: Path):
    store = EventStore(tmp_path / "h.sqlite3")
    parent = store.create_session(title="p", workspace=str(tmp_path), mode="full")
    runtime = Runtime(
        store,
        _SpawnModeProvider(parent["id"]),
        Settings(data_dir=tmp_path, provider="mock", serve_ui=False, goal_auto_continue=False),
        default_model="m",
        model_contexts={"m": 100_000},
    )
    authorized: list[tuple[object, object]] = []

    async def allow(**kwargs):
        authorized.append((kwargs.get("tool"), kwargs.get("mode")))
        return True, "test"

    runtime.permissions.authorize = allow  # type: ignore[method-assign]
    try:
        run = await runtime.start_run(
            parent["id"], text="spawn", model="m", effort="high", mode="approval",
        )
        await asyncio.wait_for(runtime._tasks[run["run"]["id"]], timeout=10)

        children = store.list_children(parent["id"])
        assert len(children) == 1
        child = children[0]
        assert child["agent_permission"] == "full"
        assert child["mode"] == "approval"
        child_modes = [
            event["data"].get("mode")
            for event in store.list_events(child["id"])
            if event["type"] == "run.started"
        ]
        assert child_modes and all(mode == "approval" for mode in child_modes)
        parent_modes = [
            event["data"].get("mode")
            for event in store.list_events(parent["id"])
            if event["type"] == "run.started"
        ]
        assert parent_modes and all(mode == "approval" for mode in parent_modes)
        assert store.get_session(parent["id"])["mode"] == "full"
        assert ("spawn_agent", "approval") in authorized
    finally:
        await runtime.shutdown()
