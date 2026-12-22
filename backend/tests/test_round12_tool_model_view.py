from __future__ import annotations

import json
import random
from pathlib import Path

import pytest

from budian_harness.config import Settings
from budian_harness.context import (
    SHELL_MODEL_VIEW_CHARS,
    _project_tool_result_content,
    compact_events,
    compact_shell_model_view,
    compact_tool_model_view,
    shell_projection_meta,
)
from budian_harness.providers import MockProvider
from budian_harness.runtime import Runtime
from budian_harness.store import EventStore
from budian_harness.tools import (
    ToolContext,
    ToolRegistry,
    ToolResult,
    ToolSpec,
)
from budian_harness.tools.history import ReadHistoryTool


class _FixedOutputTool:
    def __init__(self, content: str, data: dict | None = None):
        self.content = content
        self.data = data or {}
        self.spec = ToolSpec(
            name="fake_output",
            description="返回固定内容（测试用）",
            parameters={"type": "object", "properties": {}},
        )

    async def run(self, args, ctx):  # noqa: ANN001 - test double
        return ToolResult(self.content, data=dict(self.data))


async def _run_tool(
    tmp_path: Path,
    content: str,
    *,
    threshold: int | None = None,
    stored_limit: int | None = None,
):
    settings = Settings(data_dir=tmp_path / "data", provider="mock", serve_ui=False)
    if threshold is not None:
        settings.tool_output_externalize_threshold = threshold
    if stored_limit is not None:
        settings.max_stored_tool_chars = stored_limit
    settings.ensure_dirs()
    store = EventStore(settings.db_path)
    workspace = tmp_path / "ws"
    workspace.mkdir(exist_ok=True)
    session = store.create_session(title="model view", workspace=str(workspace), mode="full")
    runtime = Runtime(
        store,
        MockProvider(),
        settings,
        default_model="m",
        model_contexts={"m": 100_000},
    )
    runtime.tools = ToolRegistry([_FixedOutputTool(content)])
    try:
        model_content = await runtime._execute_tool_call(
            {
                "id": "call_fixed",
                "function": {
                    "name": "fake_output",
                    "arguments": json.dumps({}),
                },
            },
            session_id=session["id"],
            run_id="run_fixed",
            workspace=workspace,
            mode="full",
            step=1,
        )
    finally:
        await runtime.shutdown()
    events = store.all_events(session["id"])
    event = next(e for e in events if e["type"] == "tool.result")
    return store, settings, session, workspace, model_content, event, events


@pytest.mark.asyncio
async def test_generic_large_tool_result_is_bounded_and_full_readable(tmp_path: Path):
    content = "H" * 1_600 + "M" * 5_000 + "T" * 1_600
    store, _, session, workspace, model_content, event, events = await _run_tool(
        tmp_path, content
    )
    data = event["data"]
    assert isinstance(model_content, str)
    assert len(model_content) <= SHELL_MODEL_VIEW_CHARS
    assert model_content.startswith("H" * 100)
    assert model_content.endswith("T" * 100)
    assert "chars omitted" in model_content
    assert f"read_history(event_id={data['trace_id']})" in model_content
    assert data["content"] == content
    assert data["content_chars"] == len(content)
    assert data["storage_truncated"] is False
    assert "externalized" not in data
    assert "shell_meta" not in data

    projected = compact_events(events, context_limit=10_000_000)
    assert projected.triggered is False
    tool_messages = [m for m in projected.messages if m.get("role") == "tool"]
    assert tool_messages[-1]["content"] == model_content
    assert len(tool_messages[-1]["content"]) <= SHELL_MODEL_VIEW_CHARS

    ctx = ToolContext(
        session_id=session["id"],
        run_id="run_read",
        workspace=workspace,
        store=store,
        mode="full",
        tool_call_id="call_read",
    )
    read = await ReadHistoryTool().run({"event_id": data["trace_id"]}, ctx)
    assert read.is_error is False
    assert "M" * 5_000 in read.content
    assert "H" * 100 in read.content and "T" * 100 in read.content


@pytest.mark.asyncio
async def test_generic_small_result_is_unchanged(tmp_path: Path):
    content = "S" * SHELL_MODEL_VIEW_CHARS
    _, _, _, _, model_content, event, _ = await _run_tool(tmp_path, content)
    assert model_content == content
    assert event["data"]["content"] == content


@pytest.mark.asyncio
async def test_generic_storage_truncated_current_and_history_agree(tmp_path: Path):
    content = "A" * 1_000 + "B" * 13_000 + "C" * 1_000
    _, _, _, _, model_content, event, events = await _run_tool(
        tmp_path, content, threshold=0, stored_limit=6_000
    )
    data = event["data"]
    assert data["storage_truncated"] is True
    assert data["content_chars"] == len(content)
    assert len(data["content"]) < len(content)
    assert "storage truncated at 6000 chars" in data["content"]
    assert isinstance(model_content, str)
    assert len(model_content) <= SHELL_MODEL_VIEW_CHARS
    assert "stored history was size-truncated" in model_content
    assert "read_history(event_id=" in model_content

    projected = compact_events(events, context_limit=10_000_000)
    tool_messages = [m for m in projected.messages if m.get("role") == "tool"]
    assert tool_messages[-1]["content"] == model_content


@pytest.mark.asyncio
async def test_shell_storage_truncated_current_and_history_agree(tmp_path: Path):
    settings = Settings(data_dir=tmp_path / "data", provider="mock", serve_ui=False)
    settings.tool_output_externalize_threshold = 0
    settings.max_stored_tool_chars = 6_000
    settings.ensure_dirs()
    store = EventStore(settings.db_path)
    workspace = tmp_path / "ws"
    workspace.mkdir(exist_ok=True)
    session = store.create_session(
        title="shell model view", workspace=str(workspace), mode="full",
    )
    runtime = Runtime(
        store,
        MockProvider(),
        settings,
        default_model="m",
        model_contexts={"m": 100_000},
    )
    command = (
        "python3 -c \"import sys; print('HEAD-MARK'); "
        "print('X' * 12000); print('TAIL-MARK'); sys.exit(7)\""
    )
    try:
        model_content = await runtime._execute_tool_call(
            {
                "id": "call_shell_trunc",
                "function": {
                    "name": "shell",
                    "arguments": json.dumps({"command": command}),
                },
            },
            session_id=session["id"],
            run_id="run_shell_trunc",
            workspace=workspace,
            mode="full",
            step=1,
        )
    finally:
        await runtime.shutdown()
    events = store.all_events(session["id"])
    event = next(e for e in events if e["type"] == "tool.result")
    data = event["data"]
    assert data["storage_truncated"] is True
    assert "shell_meta" in data and "model_content" not in data
    assert isinstance(model_content, str)
    assert len(model_content) <= SHELL_MODEL_VIEW_CHARS
    assert "status: failed · exit 7" in model_content
    assert "HEAD-MARK" in model_content
    assert "stored history was size-truncated" in model_content
    assert f"read_history(event_id={data['trace_id']})" in model_content

    projected = compact_events(events, context_limit=10_000_000)
    assert projected.triggered is False
    tool_messages = [m for m in projected.messages if m.get("role") == "tool"]
    assert tool_messages[-1]["content"] == model_content


def test_shell_storage_truncated_projection_keeps_header_and_flags() -> None:
    meta = shell_projection_meta({
        "command": "python3 build.py",
        "status": "failed",
        "exit_code": 7,
        "duration_ms": 12,
        "truncated": True,
        "dropped_bytes": 42,
        "incomplete": True,
        "reader_timed_out": True,
        "output": "X" * 12_000,
    })
    content = (
        "$ python3 build.py\nstatus: failed · exit 7 · 12ms\n"
        "flags: capture truncated (dropped_bytes=42)\n"
        + "HEAD-MARK\n" + "X" * 12_000 + "\nTAIL-ERROR"
        + "\n\n[storage truncated at 6000 chars]"
    )
    data = {
        "content": content,
        "shell_meta": meta,
        "storage_truncated": True,
        "trace_id": "trc_shell_trunc",
        "tool_call_id": "call_shell_trunc",
    }

    view = _project_tool_result_content(data, "evt_shell")
    expected = compact_shell_model_view(
        content, meta, trace_id="trc_shell_trunc", storage_truncated=True,
    )

    assert view == expected
    assert len(view) <= SHELL_MODEL_VIEW_CHARS
    assert "status: failed · exit 7" in view
    assert "capture truncated (dropped_bytes=42)" in view
    assert "output incomplete (reader timed out" in view
    assert "stored history was size-truncated" in view
    assert "read_history(event_id=trc_shell_trunc)" in view


def test_model_views_preserve_bounds_and_markers_for_random_inputs():
    rng = random.Random(20261222)
    for _ in range(1_000):
        content = "".join(
            rng.choice("ab 中文\nXYZ") for _ in range(rng.randint(0, 9_000))
        )
        meta = shell_projection_meta(
            {
                "command": "".join(
                    rng.choice("cmd 中文\n") for _ in range(rng.randint(0, 900))
                ),
                "status": rng.choice(["completed", "failed", "backgrounded"]),
                "exit_code": rng.choice([0, 1, 7]),
                "duration_ms": rng.choice([0, 12, 99]),
                "shell_id": "sh-1",
                "truncated": rng.choice([False, True]),
                "dropped_bytes": rng.choice([0, 9]),
                "incomplete": rng.choice([False, True]),
                "output": content,
            }
        )
        if rng.random() < 0.5:
            meta["output_offset"] = len(content) - len(content)
        truncated = rng.choice([False, True])
        view = compact_tool_model_view(
            content,
            trace_id="tr-tool",
            limit=SHELL_MODEL_VIEW_CHARS,
            storage_truncated=truncated,
        )
        assert len(view) <= SHELL_MODEL_VIEW_CHARS
        if len(content) <= SHELL_MODEL_VIEW_CHARS:
            assert view == content
        else:
            assert "read_history(event_id=tr-tool)" in view
            if truncated:
                assert "stored history was size-truncated" in view
        shell = compact_shell_model_view(
            content,
            meta,
            trace_id="tr-shell",
            limit=SHELL_MODEL_VIEW_CHARS,
            storage_truncated=truncated,
        )
        assert len(shell) <= SHELL_MODEL_VIEW_CHARS
        if len(content) > 4_500:
            assert "read_history(event_id=tr-shell)" in shell
