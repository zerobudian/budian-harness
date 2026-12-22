"""Round 10: 75% compaction threshold and bounded shell model views."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from budian_harness.config import Settings
from budian_harness.context import (
    SHELL_MODEL_VIEW_CHARS,
    _project_tool_result_content,
    compact_events,
    compact_shell_model_view,
    shell_projection_meta,
)
from budian_harness.providers import MockProvider
from budian_harness.prompt_guidance import build_guidance
from budian_harness.runtime import Runtime
from budian_harness.runtime import build_system_prompt
from budian_harness.store import EventStore
from budian_harness.tools.base import ToolContext
from budian_harness.tools.history import ReadHistoryTool
from budian_harness.tools.registry import default_registry
from budian_harness.tools.shell import ShellManager
from budian_harness.context import estimate_tokens


def _shell_content(command: str, status: str, exit_code: int, output: str) -> tuple[str, int]:
    header = f"$ {command}\nstatus: {status} · exit {exit_code} · 12ms\n"
    return header + output, len(header)


def test_default_compact_threshold_is_075_and_env_override(monkeypatch) -> None:
    monkeypatch.delenv("BUDIAN_COMPACT_THRESHOLD", raising=False)
    settings = Settings(data_dir=Path("."), provider="mock", serve_ui=False)
    assert settings.compact_threshold == 0.75
    monkeypatch.setenv("BUDIAN_COMPACT_THRESHOLD", "0.8")
    assert Settings(data_dir=Path("."), provider="mock", serve_ui=False).compact_threshold == 0.8


def test_fixed_token_audit_baseline(tmp_path: Path) -> None:
    specs = default_registry(ShellManager()).specs()
    encoded = json.dumps(specs, ensure_ascii=False)
    assert len(specs) == 44
    assert len(encoded.encode("utf-8")) <= 22_300
    assert estimate_tokens(encoded) <= 5_220

    guidance = build_guidance(model="deepseek-v4.1-flash", effort="medium")
    system = build_system_prompt(
        tmp_path, model="deepseek-v4.1-flash", effort="medium"
    )
    assert len(guidance) <= 19_200
    assert estimate_tokens(guidance) <= 4_800
    assert len(system) <= 19_950
    assert estimate_tokens(system) <= 5_000
    assert "On failure or fix, state impact, recovery/fix, verification, and current status." in guidance


def test_compact_shell_model_view_is_bounded_and_preserves_facts() -> None:
    limit = SHELL_MODEL_VIEW_CHARS
    tiny = "ok\n"
    tiny_content, tiny_offset = _shell_content("echo ok", "completed", 0, tiny)
    tiny_meta = shell_projection_meta({
        "command": "echo ok",
        "status": "completed",
        "exit_code": 0,
        "duration_ms": 12,
        "output": tiny,
    })
    tiny_meta["output_offset"] = tiny_offset
    assert compact_shell_model_view(tiny_content, tiny_meta, trace_id="trc_small") == tiny_content

    for status, exit_code in (("completed", 0), ("failed", 7), ("timeout", -9)):
        output = "HEAD-MARK\n" + ("X" * 12_000) + "\nTAIL-ERROR"
        content, offset = _shell_content("python3 build.py", status, exit_code, output)
        meta = shell_projection_meta({
            "command": "python3 build.py",
            "status": status,
            "exit_code": exit_code,
            "duration_ms": 12,
            "output": output,
            "truncated": True,
            "dropped_bytes": 42,
            "incomplete": True,
            "reader_timed_out": True,
        })
        meta["output_offset"] = offset
        view = compact_shell_model_view(
            content, meta, trace_id="trc_bound", storage_truncated=True
        )
        assert len(view) <= limit
        assert f"status: {status} · exit {exit_code}" in view
        assert "HEAD-MARK" in view and "TAIL-ERROR" in view
        assert "capture truncated (dropped_bytes=42)" in view
        assert "output incomplete (reader timed out" in view
        assert "read_history(event_id=trc_bound)" in view
        assert "stored history was size-truncated" in view
        assert "chars omitted" in view
        assert estimate_tokens(view) <= estimate_tokens(content) * 0.34

    long_command = "prefix\n" + ("C" * 5_000) + "\nend"
    output = "TAIL-ONLY\n" + ("Y" * 8_000)
    content, offset = _shell_content(long_command, "failed", 2, output)
    meta = shell_projection_meta({
        "command": long_command,
        "status": "failed",
        "exit_code": 2,
        "duration_ms": 12,
        "output": output,
    })
    meta["output_offset"] = offset
    view = compact_shell_model_view(content, meta, trace_id="trc_cmd")
    assert len(view) <= limit
    assert view.startswith("$ prefix\n")
    assert "…" in view.split("\nstatus: ", 1)[0]
    assert "status: failed · exit 2" in view
    assert "TAIL-ONLY" in view and "read_history(event_id=trc_cmd)" in view

    bg_output = "BG-head\n" + ("B" * 9_000) + "\nBG-tail"
    bg_header = (
        "$ " + ("bg-command " * 100) + "\n"
        "用户已将该命令转入后台，任务 ID=sh_bg1；可用 shell_read 查询，任务结束会通知。\n"
    )
    bg_content = bg_header + bg_output
    bg_meta = shell_projection_meta({
        "command": "bg-command " * 100,
        "status": "backgrounded",
        "shell_id": "sh_bg1",
        "output": bg_output,
    })
    bg_meta["output_offset"] = len(bg_header)
    bg_view = compact_shell_model_view(
        bg_content,
        bg_meta,
        trace_id="trc_bg",
    )
    assert len(bg_view) <= limit
    assert bg_view.startswith("$ ")
    assert "用户已将该命令转入后台，任务 ID=sh_bg1；可用 shell_read 查询" in bg_view
    assert "BG-head" in bg_view and "BG-tail" in bg_view
    assert f"output {len(bg_output)} chars" in bg_view
    assert "read_history(event_id=trc_bg)" in bg_view

    exact = "E" * limit
    assert compact_shell_model_view(
        exact, shell_projection_meta({"status": "completed"}), trace_id="trc_eq"
    ) == exact

    # Non-shell oversized results use the generic bounded view; the full body
    # remains available through the read-back pointer.
    plain = {"content": "P" * (limit + 100), "tool_call_id": "call_plain"}
    plain_view = _project_tool_result_content(plain, "evt_plain")
    assert len(plain_view) <= limit
    assert plain_view.startswith("P" * 100)
    assert "read_history(event_id=evt_plain)" in plain_view
    truncated_event = {
        "content": "HEAD\n" + ("Z" * limit),
        "shell_meta": meta,
        "storage_truncated": True,
        "trace_id": "trc_trunc",
    }
    truncated_view = _project_tool_result_content(truncated_event, "evt_trunc")
    assert len(truncated_view) <= limit
    assert "stored history was size-truncated" in truncated_view
    assert "read_history(event_id=trc_trunc)" in truncated_view


@pytest.mark.asyncio
async def test_large_shell_result_keeps_full_event_and_compacts_next_turn(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path / "data", provider="mock", serve_ui=False)
    settings.ensure_dirs()
    store = EventStore(settings.db_path)
    workspace = tmp_path / "ws"
    workspace.mkdir(exist_ok=True)
    session = store.create_session(title="shell-compact", workspace=str(workspace), mode="full")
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
                "id": "call_shell_big",
                "function": {
                    "name": "shell",
                    "arguments": json.dumps({"command": command}),
                },
            },
            session_id=session["id"],
            run_id="run_shell_big",
            workspace=workspace,
            mode="full",
            step=1,
        )
    finally:
        await runtime.shutdown()

    events = store.all_events(session["id"])
    event = next(item for item in events if item["type"] == "tool.result")
    data = event["data"]
    assert data["is_error"] is True
    assert "X" * 12_000 in data["content"]
    assert data["content_chars"] > 12_000
    assert "shell_meta" in data and "model_content" not in data
    assert isinstance(model_content, str) and len(model_content) <= SHELL_MODEL_VIEW_CHARS
    assert "status: failed · exit 7" in model_content
    assert "HEAD-MARK" in model_content and "TAIL-MARK" in model_content
    assert data["trace_id"] in model_content
    assert "read_history(event_id=" in model_content

    projected = compact_events(events, context_limit=10_000_000)
    assert projected.triggered is False
    tool_messages = [m for m in projected.messages if m.get("role") == "tool"]
    assert tool_messages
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
    assert "HEAD-MARK" in read.content and "X" * 12_000 in read.content
    assert "TAIL-MARK" in read.content
