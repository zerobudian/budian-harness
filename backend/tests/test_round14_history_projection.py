from __future__ import annotations

import json
import random
from pathlib import Path

import pytest

from budian_harness.config import Settings
from budian_harness.context import SHELL_MODEL_VIEW_CHARS
from budian_harness.providers import MockProvider
from budian_harness.runtime import Runtime
from budian_harness.store import EventStore
from budian_harness.tools import ToolRegistry, ToolResult, ToolSpec


class _FixedTool:
    def __init__(self, name: str, content: str, data: dict | None = None):
        self.content = content
        self.data = data or {}
        self.spec = ToolSpec(
            name=name,
            description="fixed test output",
            parameters={"type": "object", "properties": {}},
        )

    async def run(self, args, ctx):  # noqa: ANN001 - test double
        return ToolResult(self.content, data=dict(self.data))


async def _run_and_history(tmp_path: Path, tool: _FixedTool):
    settings = Settings(data_dir=tmp_path / "data", provider="mock", serve_ui=False)
    settings.ensure_dirs()
    store = EventStore(settings.db_path)
    workspace = tmp_path / "ws"
    workspace.mkdir()
    session = store.create_session(title="history view", workspace=str(workspace), mode="full")
    runtime = Runtime(
        store,
        MockProvider(),
        settings,
        default_model="m",
        model_contexts={"m": 100_000},
    )
    runtime.tools = ToolRegistry([tool])
    store.append_event(session["id"], "user.message", {"text": "run tool"})
    store.append_event(
        session["id"],
        "assistant.message",
        {
            "text": "",
            "tool_calls": [
                {
                    "id": "call_fixed",
                    "type": "function",
                    "function": {"name": tool.spec.name, "arguments": "{}"},
                }
            ],
        },
    )
    model_content = await runtime._execute_tool_call(
        {
            "id": "call_fixed",
            "function": {"name": tool.spec.name, "arguments": json.dumps({})},
        },
        session_id=session["id"],
        run_id="run_fixed",
        workspace=workspace,
        mode="full",
        step=1,
    )
    history = runtime._history_messages(session["id"], "m")
    events = store.all_events(session["id"])
    event = next(e for e in events if e["type"] == "tool.result")
    return store, session, runtime, model_content, history, event


@pytest.mark.asyncio
async def test_generic_large_result_is_bounded_in_normal_history(tmp_path: Path):
    content = "H" * 1_500 + "M" * 6_000 + "T" * 1_500
    store, session, _, model_content, history, event = await _run_and_history(
        tmp_path, _FixedTool("fake_output", content)
    )
    tool_messages = [m for m in history if m.role == "tool"]
    assert tool_messages
    assert tool_messages[-1].content == model_content
    assert isinstance(model_content, str)
    assert len(model_content) <= SHELL_MODEL_VIEW_CHARS
    assert "read_history(event_id=" in model_content
    assert "M" * 6_000 not in model_content
    assert event["data"]["content"] == content
    # Public provider messages keep the stable shape; runtime-internal items
    # carry private projection metadata only for oversized results.
    public_tool = next(
        item for item in store.provider_messages(session["id"]) if item["role"] == "tool"
    )
    assert set(public_tool) == {"role", "tool_call_id", "content"}
    assert public_tool["content"] == content


@pytest.mark.asyncio
async def test_shell_result_is_bounded_in_normal_history(tmp_path: Path):
    output = "HEAD-SHELL\n" + "S" * 8_000 + "\nTAIL-SHELL"
    content = (
        "$ echo big\nstatus: completed · exit 0 · 12ms\n" + output
    )
    shell = {
        "command": "echo big",
        "status": "completed",
        "exit_code": 0,
        "duration_ms": 12,
        "output": output,
    }
    _, _, _, model_content, history, event = await _run_and_history(
        tmp_path, _FixedTool("shell", content, {"shell": shell})
    )
    tool_messages = [m for m in history if m.role == "tool"]
    assert tool_messages[-1].content == model_content
    assert isinstance(model_content, str)
    assert len(model_content) <= SHELL_MODEL_VIEW_CHARS
    assert "status: completed · exit 0" in model_content
    assert "HEAD-SHELL" in model_content and "TAIL-SHELL" in model_content
    assert "read_history(event_id=" in model_content
    assert event["data"]["content"] == content
    assert "shell_meta" in event["data"]


@pytest.mark.asyncio
async def test_small_result_remains_unchanged_in_history(tmp_path: Path):
    content = "small " * 100
    store, session, _, model_content, history, event = await _run_and_history(
        tmp_path, _FixedTool("fake_output", content)
    )
    assert model_content == content
    tool_messages = [m for m in history if m.role == "tool"]
    assert tool_messages[-1].content == content
    assert event["data"]["content"] == content


def test_random_large_tool_results_are_bounded_in_history(tmp_path: Path):
    rng = random.Random(20261224)
    settings = Settings(data_dir=tmp_path / "data", provider="mock", serve_ui=False)
    settings.ensure_dirs()
    store = EventStore(settings.db_path)
    session = store.create_session(title="random history", workspace=str(tmp_path), mode="full")
    runtime = Runtime(
        store,
        MockProvider(),
        settings,
        default_model="m",
        model_contexts={"m": 1_000_000},
    )
    for index in range(25):
        size = rng.randint(0, 7_000)
        content = "".join(rng.choice("ab\n中文XY") for _ in range(size))
        trace_id = f"trc-random-{index}"
        store.append_event(
            session["id"],
            "assistant.message",
            {
                "text": "",
                "tool_calls": [
                    {
                        "id": f"call_{index}",
                        "type": "function",
                        "function": {"name": "fake", "arguments": "{}"},
                    }
                ],
            },
        )
        data = {
            "tool_call_id": f"call_{index}",
            "content": content,
            "trace_id": trace_id,
        }
        if rng.random() < 0.5:
            data["shell_meta"] = {
                "command": "echo",
                "status": rng.choice(["completed", "failed"]),
                "exit_code": rng.choice([0, 1]),
                "duration_ms": 1,
                "output_chars": len(content),
            }
        if rng.random() < 0.2:
            data["storage_truncated"] = True
        store.append_event(session["id"], "tool.result", data)
        history = runtime._history_messages(session["id"], "m")
        tool = [m for m in history if m.role == "tool"][-1]
        if len(content) <= SHELL_MODEL_VIEW_CHARS:
            assert tool.content == content
        else:
            assert isinstance(tool.content, str)
            assert len(tool.content) <= SHELL_MODEL_VIEW_CHARS
            assert f"read_history(event_id={trace_id})" in tool.content
            assert "stored history was size-truncated" not in tool.content or data.get(
                "storage_truncated"
            )
        stored = next(
            e for e in store.all_events(session["id"])
            if e["type"] == "tool.result" and e["data"]["tool_call_id"] == f"call_{index}"
        )
        assert stored["data"]["content"] == content
