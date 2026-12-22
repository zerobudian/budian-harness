from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from budian_harness import runtime as runtime_module
from budian_harness.config import Settings
from budian_harness.permission_rules import add_rule, build_scope
from budian_harness.permissions import PermissionManager
from budian_harness.providers.base import Chunk
from budian_harness.runtime import Runtime
from budian_harness.settings_store import save_basic_settings
from budian_harness.store import EventStore
from budian_harness.tools.files import ListDirTool, ReadFileTool


class _ToolThenAnswerProvider:
    name = "scripted"

    def __init__(self, tool_name: str, arguments: dict) -> None:
        self.tool_name = tool_name
        self.arguments = arguments
        self.requests: list = []
        self.calls = 0

    async def stream(self, request):
        self.requests.append(request)
        self.calls += 1
        if self.calls % 2 == 1:
            yield Chunk(
                type="tool_call",
                tool_call={
                    "index": 0,
                    "id": f"c{self.calls}",
                    "type": "function",
                    "function": {
                        "name": self.tool_name,
                        "arguments": json.dumps(self.arguments),
                    },
                },
            )
        else:
            yield Chunk(type="text", text="done")
        yield Chunk(type="done")


async def _drive(runtime: Runtime, sid: str) -> None:
    run = await runtime.start_run(
        sid, text="go", model="m", effort="high", mode="full",
    )
    await asyncio.wait_for(runtime._tasks[run["run"]["id"]], timeout=15)


def _count_prompt_builds(monkeypatch) -> list[int]:
    calls: list[int] = []
    original_build = runtime_module.build_system_prompt

    def counting_build(*args, **kwargs):
        calls.append(1)
        return original_build(*args, **kwargs)

    monkeypatch.setattr("budian_harness.runtime.build_system_prompt", counting_build)
    return calls


@pytest.mark.asyncio
async def test_one_run_reuses_system_prompt_and_refreshes_on_next_run(
    tmp_path: Path, monkeypatch,
):
    workspace = (tmp_path / "ws").resolve()
    workspace.mkdir()
    (workspace / "AGENTS.md").write_text("RULES-V1", encoding="utf-8")
    (workspace / "a.txt").write_text("hello\n", encoding="utf-8")
    data_dir = tmp_path / "data"
    save_basic_settings(data_dir, {"custom_instructions": "CUSTOM-V1"})
    store = EventStore(tmp_path / "h.sqlite3")
    provider = _ToolThenAnswerProvider("read_file", {"path": "a.txt"})
    runtime = Runtime(
        store, provider,
        Settings(data_dir=data_dir, provider="mock", serve_ui=False),
        default_model="m", model_contexts={"m": 100_000},
    )
    sid = store.create_session(title="t", workspace=str(workspace), mode="full")["id"]
    calls = _count_prompt_builds(monkeypatch)
    try:
        await _drive(runtime, sid)
        assert provider.calls == 2
        assert len(calls) == 1
        assert "RULES-V1" in provider.requests[0].messages[0].content
        assert "RULES-V1" in provider.requests[1].messages[0].content

        (workspace / "AGENTS.md").write_text("RULES-V2", encoding="utf-8")
        save_basic_settings(data_dir, {"custom_instructions": "CUSTOM-V2"})
        await _drive(runtime, sid)
        assert provider.calls == 4
        assert len(calls) == 2
        assert "RULES-V2" in provider.requests[-1].messages[0].content
        assert "CUSTOM-V2" in provider.requests[-1].messages[0].content
    finally:
        await runtime.shutdown()


@pytest.mark.asyncio
async def test_one_run_freezes_prompt_when_agents_md_changes_mid_run(
    tmp_path: Path, monkeypatch,
):
    workspace = (tmp_path / "ws").resolve()
    workspace.mkdir()
    (workspace / "AGENTS.md").write_text("RULES-OLD", encoding="utf-8")
    data_dir = tmp_path / "data"
    store = EventStore(tmp_path / "h.sqlite3")
    provider = _ToolThenAnswerProvider(
        "write_file",
        {"path": "AGENTS.md", "content": "RULES-NEW\n"},
    )
    runtime = Runtime(
        store, provider,
        Settings(data_dir=data_dir, provider="mock", serve_ui=False),
        default_model="m", model_contexts={"m": 100_000},
    )
    sid = store.create_session(title="t", workspace=str(workspace), mode="full")["id"]
    calls = _count_prompt_builds(monkeypatch)
    try:
        await _drive(runtime, sid)
        assert provider.calls == 2
        assert len(calls) == 1
        assert "RULES-OLD" in provider.requests[1].messages[0].content
        assert "RULES-NEW" not in provider.requests[1].messages[0].content
        assert (workspace / "AGENTS.md").read_text(encoding="utf-8") == "RULES-NEW\n"

        await _drive(runtime, sid)
        assert len(calls) == 2
        assert "RULES-NEW" in provider.requests[-1].messages[0].content
    finally:
        await runtime.shutdown()


@pytest.mark.asyncio
async def test_full_mode_skips_scope_build_without_deny_rule(
    tmp_path: Path, monkeypatch,
):
    store = EventStore(tmp_path / "h.sqlite3")
    manager = PermissionManager(store=store, emit=lambda *args: None)
    calls: list[tuple] = []

    def tracking_build_scope(tool, arguments, **kwargs):
        calls.append((tool, arguments))
        raise AssertionError("full mode without deny rules must not build scope")

    monkeypatch.setattr("budian_harness.permissions.build_scope", tracking_build_scope)
    result = await manager.authorize(
        session_id="ses_x", run_id="run_x", tool="list_dir",
        arguments={"path": "."}, mode="full", workspace=tmp_path,
        tool_spec=ListDirTool.spec,
    )
    assert result == (True, "full")
    assert getattr(result, "scope", "missing") is None
    assert calls == []


@pytest.mark.asyncio
async def test_full_mode_still_honors_deny_rule(tmp_path: Path, monkeypatch):
    workspace = (tmp_path / "ws").resolve()
    workspace.mkdir()
    (workspace / "secret.txt").write_text("hidden\n", encoding="utf-8")
    store = EventStore(tmp_path / "h.sqlite3")
    manager = PermissionManager(store=store, emit=lambda *args: None)
    session = store.create_session(
        title="t", workspace=str(workspace), mode="full",
    )
    denied_scope = build_scope(
        "read_file", {"path": "secret.txt"},
        workspace=workspace, spec=ReadFileTool.spec,
    )
    add_rule(store, session["id"], "read_file", denied_scope, effect="deny")

    scope_calls: list[tuple] = []
    original_build = build_scope

    def tracking_build(tool, arguments, **kwargs):
        scope_calls.append((tool, arguments))
        return original_build(tool, arguments, **kwargs)

    monkeypatch.setattr("budian_harness.permissions.build_scope", tracking_build)
    allowed, detail = await manager.authorize(
        session_id=session["id"], run_id="run_x", tool="read_file",
        arguments={"path": "secret.txt"}, mode="full", workspace=workspace,
        tool_spec=ReadFileTool.spec,
    )
    assert allowed is False
    assert detail.startswith("denied_by_rule:")
    assert scope_calls
