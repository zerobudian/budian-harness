from __future__ import annotations

import asyncio
import io
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from budian_harness.config import Settings
from budian_harness.exec import (
    EXIT_CANCELLED,
    EXIT_CONFIG,
    EXIT_LIMIT,
    EXIT_NEEDS,
    EXIT_OK,
    EXIT_RUN_FAILED,
    EXIT_TIMEOUT,
    build_exec_parser,
    run_exec,
    run_exec_cli,
)
from budian_harness.providers.base import Chunk
from budian_harness.store import EventStore

BACKEND_ROOT = Path(__file__).resolve().parents[1]


class SeqProvider:
    name = "script-seq"

    def __init__(self, responses: list[list[Chunk]]) -> None:
        self.responses = responses
        self.calls = 0

    async def stream(self, request):
        index = min(self.calls, len(self.responses) - 1)
        self.calls += 1
        for chunk in self.responses[index]:
            yield chunk


class SlowProvider:
    name = "script-slow"

    async def stream(self, request):
        await asyncio.sleep(30)
        yield Chunk(type="text", text="late")
        yield Chunk(type="done")


class BoomProvider:
    name = "script-boom"

    async def stream(self, request):
        raise RuntimeError("boom from fake provider")
        yield Chunk(type="done")  # pragma: no cover - makes this an async generator


def _text(text: str = "ok", *, finish_reason: str | None = None) -> list[Chunk]:
    chunks = [Chunk(type="text", text=text), Chunk(type="usage", usage={"prompt_tokens": 2, "completion_tokens": 1})]
    chunks.append(Chunk(type="done", finish_reason=finish_reason) if finish_reason else Chunk(type="done"))
    return chunks


def _tool(name: str, arguments: dict, call_id: str | None = None) -> list[Chunk]:
    return [
        Chunk(type="tool_call", tool_call={
            "index": 0,
            "id": call_id or f"call_{name}_1",
            "type": "function",
            "function": {"name": name, "arguments": json.dumps(arguments)},
        }),
        Chunk(type="done"),
    ]


def _settings(tmp_path: Path, **overrides) -> Settings:
    values = {
        "data_dir": tmp_path / "data",
        "provider": "mock",
        "serve_ui": False,
        "retry_attempts": 1,
        "retry_delay": 0,
    }
    values.update(overrides)
    return Settings(**values)


def _assert_protocol(events: list[dict], *, turns: int | None = None) -> None:
    assert events, "stdout did not contain any events"
    assert events[-1]["type"] == "exec.completed"
    assert sum(event["type"] == "exec.completed" for event in events) == 1
    for index, event in enumerate(events, start=1):
        assert event["schemaVersion"] == 1
        assert event["sequence"] == index
        assert isinstance(event["sessionId"], str)
        assert isinstance(event["turnId"], str) and event["turnId"]
        assert isinstance(event["data"], dict)
    created_tools = [
        event["data"]["itemId"] for event in events
        if event["type"] == "item.created"
        and event["data"].get("itemType") == "tool_call"
    ]
    assert len(created_tools) == len(set(created_tools))
    for call_id in created_tools:
        terminals = [
            event for event in events
            if event["type"] == "item.completed"
            and event["data"].get("itemType") == "tool_call"
            and event["data"].get("itemId") == call_id
        ]
        assert len(terminals) == 1, f"{call_id} got {len(terminals)} terminals"
    if turns is not None:
        assert sum(event["type"] == "turn.started" for event in events) == turns
        assert sum(event["type"] == "turn.completed" for event in events) == turns


async def _run(
    tmp_path: Path,
    provider,
    prompts: list[str],
    *,
    wait: float = 20.0,
    settings: Settings | None = None,
    **kwargs,
):
    out = io.StringIO()
    err = io.StringIO()
    workspace = kwargs.pop("workspace", tmp_path)
    settings = settings or _settings(tmp_path)
    code = await asyncio.wait_for(
        run_exec(
            settings,
            prompts,
            workspace=workspace,
            provider=provider,
            stdout=out,
            stderr=err,
            **kwargs,
        ),
        timeout=wait,
    )
    lines = [line for line in out.getvalue().splitlines() if line.strip()]
    events = [json.loads(line) for line in lines]
    return code, events, err.getvalue()


def _tool_terminals(events: list[dict]) -> dict[str, list[dict]]:
    result: dict[str, list[dict]] = {}
    for event in events:
        if event["type"] != "item.completed":
            continue
        data = event["data"]
        if data.get("itemType") == "tool_call":
            result.setdefault(data["itemId"], []).append(data)
    return result


async def test_exec_success_jsonl_and_exit_code(tmp_path):
    provider = SeqProvider([_text("你好，世界")])
    code, events, stderr = await _run(tmp_path, provider, ["hello"])
    assert code == EXIT_OK
    _assert_protocol(events, turns=1)
    assert events[0]["type"] == "turn.started"
    assert events[0]["data"]["prompt"] == "hello"
    assert events[0]["data"]["workspace"] == str(tmp_path.resolve())
    assert events[-1]["data"]["status"] == "success"
    assert events[-1]["data"]["exit_code"] == 0
    assert events[-1]["data"]["turns"] == 1
    assistant = [
        event["data"] for event in events
        if event["type"] == "item.completed"
        and event["data"].get("itemType") == "assistant_message"
    ]
    assert assistant and assistant[-1]["text"] == "你好，世界"
    assert stderr == ""


async def test_exec_tool_call_gets_one_completed_result(tmp_path):
    (tmp_path / "note.txt").write_text("file-body", encoding="utf-8")
    provider = SeqProvider([
        _tool("read_file", {"path": "note.txt"}, "call_read_1"),
        _text("finished"),
    ])
    code, events, _ = await _run(tmp_path, provider, ["read note"])
    assert code == EXIT_OK
    _assert_protocol(events, turns=1)
    terminals = _tool_terminals(events)
    assert list(terminals) == ["call_read_1"]
    assert len(terminals["call_read_1"]) == 1
    item = terminals["call_read_1"][0]
    assert item["status"] == "completed"
    assert item["synthetic"] is False
    assert item["name"] == "read_file"
    assert "file-body" in item["result"]
    assert events[-1]["data"]["status"] == "success"


async def test_exec_needs_approval_returns_3_without_hanging(tmp_path):
    provider = SeqProvider([
        _tool("write_file", {"path": "out.txt", "content": "hello"}, "call_write_1"),
        _text("should not run"),
    ])
    started = time.monotonic()
    code, events, _ = await _run(tmp_path, provider, ["write it"])
    elapsed = time.monotonic() - started
    assert elapsed < 8, "non-interactive approval waited for a human"
    assert code == EXIT_NEEDS
    _assert_protocol(events, turns=1)
    assert events[-1]["data"]["status"] == "needs_approval"
    assert events[-1]["data"]["error"]["code"] == "needs_approval"
    assert events[-1]["data"]["error"]["retryable"] is False
    assert events[-1]["data"]["exit_code"] == EXIT_NEEDS
    assert events[-1]["data"]["needs"]["tool"] == "write_file"
    turn = [event for event in events if event["type"] == "turn.completed"]
    assert turn and turn[-1]["data"]["status"] == "needs_approval"
    terminals = _tool_terminals(events)
    assert len(terminals["call_write_1"]) == 1
    assert terminals["call_write_1"][0]["synthetic"] is True
    assert not (tmp_path / "out.txt").exists()
    assert provider.calls == 1


async def test_exec_needs_input_returns_3_without_hanging(tmp_path):
    provider = SeqProvider([
        _tool("ask_user", {
            "questions": [{
                "question": "选哪个？",
                "options": [{"label": "A"}, {"label": "B"}],
                "allow_custom": False,
            }],
        }, "call_question_1"),
        _text("should not matter"),
    ])
    code, events, _ = await _run(tmp_path, provider, ["ask me"])
    assert code == EXIT_NEEDS
    _assert_protocol(events, turns=1)
    assert events[-1]["data"]["status"] == "needs_input"
    assert events[-1]["data"]["error"]["code"] == "needs_input"
    assert events[-1]["data"]["error"]["retryable"] is False
    assert events[-1]["data"]["needs"]["question_id"]
    terminals = _tool_terminals(events)
    assert len(terminals["call_question_1"]) == 1


async def test_exec_cancel_returns_130(tmp_path):
    cancel_event = asyncio.Event()

    async def trigger() -> None:
        await asyncio.sleep(0.1)
        cancel_event.set()

    trigger_task = asyncio.create_task(trigger())
    started = time.monotonic()
    try:
        code, events, _ = await _run(
            tmp_path, SlowProvider(), ["slow"], wait=5.0, cancel_event=cancel_event
        )
    finally:
        await trigger_task
    elapsed = time.monotonic() - started
    assert elapsed < 4
    assert code == EXIT_CANCELLED
    _assert_protocol(events, turns=1)
    assert events[-1]["data"]["status"] == "cancelled"
    assert events[-1]["data"]["exit_code"] == 130
    assert events[-1]["data"]["error"]["code"] == "cancelled"
    turn = [event for event in events if event["type"] == "turn.completed"]
    assert turn[-1]["data"]["status"] == "cancelled"


async def test_exec_timeout_returns_5(tmp_path):
    started = time.monotonic()
    code, events, _ = await _run(
        tmp_path, SlowProvider(), ["slow"], wait=5.0, timeout=0.15
    )
    elapsed = time.monotonic() - started
    assert elapsed < 4
    assert code == EXIT_TIMEOUT
    _assert_protocol(events, turns=1)
    assert events[-1]["data"]["status"] == "timeout"
    assert events[-1]["data"]["exit_code"] == 5
    assert events[-1]["data"]["error"]["code"] == "timeout"
    turn = [event for event in events if event["type"] == "turn.completed"]
    assert turn[-1]["data"]["status"] == "timeout"


async def test_exec_run_failure_returns_4(tmp_path):
    code, events, _ = await _run(tmp_path, BoomProvider(), ["boom"])
    assert code == EXIT_RUN_FAILED
    _assert_protocol(events, turns=1)
    assert events[-1]["data"]["status"] == "failed"
    assert events[-1]["data"]["exit_code"] == 4
    assert events[-1]["data"]["error"]["code"] == "run_failed"
    assert "boom from fake provider" in events[-1]["data"]["error"]["message"]
    turn = [event for event in events if event["type"] == "turn.completed"]
    assert turn[-1]["data"]["status"] == "failed"


async def test_exec_max_steps_returns_6_and_closes_pending_tools(tmp_path):
    provider = SeqProvider([
        _tool("read_file", {"path": "note.txt"}, "call_step_1"),
        _text("never reached"),
    ])
    code, events, _ = await _run(tmp_path, provider, ["step"], max_steps=1)
    assert code == EXIT_LIMIT
    _assert_protocol(events, turns=1)
    assert events[-1]["data"]["status"] == "limit_exceeded"
    assert events[-1]["data"]["exit_code"] == 6
    assert events[-1]["data"]["error"]["code"] == "max_tool_steps"
    assert events[-1]["data"]["limit_exceeded"] == {"kind": "max_tool_steps"}
    assert len(_tool_terminals(events)["call_step_1"]) == 1


async def test_exec_output_limit_returns_6(tmp_path):
    settings = _settings(tmp_path, max_length_continuations=0)
    provider = SeqProvider([_text("truncated", finish_reason="length")])
    code, events, _ = await _run(
        tmp_path, provider, ["long answer"], settings=settings
    )
    assert code == EXIT_LIMIT
    _assert_protocol(events, turns=1)
    assert events[-1]["data"]["status"] == "limit_exceeded"
    assert events[-1]["data"]["error"]["code"] == "output_limit"
    assert events[-1]["data"]["limit_exceeded"] == {"kind": "output_limit"}
    assert provider.calls == 1


async def test_exec_tool_loop_returns_6(tmp_path):
    settings = _settings(
        tmp_path,
        tool_loop_abort_at=2,
        tool_loop_reminder_at=1,
        max_tool_steps=10,
    )
    (tmp_path / "note.txt").write_text("loop", encoding="utf-8")
    provider = SeqProvider([
        _tool("read_file", {"path": "note.txt"}, "call_loop_1"),
    ])
    code, events, _ = await _run(tmp_path, provider, ["loop"], settings=settings)
    assert code == EXIT_LIMIT
    _assert_protocol(events, turns=1)
    assert events[-1]["data"]["status"] == "limit_exceeded"
    assert events[-1]["data"]["error"]["code"] == "tool_loop"
    assert events[-1]["data"]["limit_exceeded"] == {"kind": "tool_loop"}
    assert provider.calls >= 2


async def test_exec_invalid_config_returns_2_with_terminal_event(tmp_path):
    cases = [
        (["hi"], {"max_steps": 0}, "invalid_max_steps"),
        (["hi"], {"timeout": -1}, "invalid_timeout"),
        ([], {}, "empty_prompt"),
        (["hi"], {"mode": "bogus"}, "invalid_mode"),
        (["hi"], {"workspace": str(tmp_path / "missing")}, "invalid_workspace"),
    ]
    for prompts, kwargs, code_name in cases:
        out = io.StringIO()
        err = io.StringIO()
        # Run with a provider that would never be called on validation errors.
        code = await asyncio.wait_for(
            run_exec(
                _settings(tmp_path),
                prompts,
                provider=BoomProvider(),
                stdout=out,
                stderr=err,
                **({"workspace": tmp_path} | kwargs),
            ),
            timeout=5,
        )
        assert code == EXIT_CONFIG, code_name
        events = [json.loads(line) for line in out.getvalue().splitlines()]
        _assert_protocol(events, turns=0)
        assert events[-1]["data"]["status"] == "error"
        assert events[-1]["data"]["error"]["code"] == code_name
        assert events[-1]["data"]["error"]["retryable"] is False


async def test_exec_workspace_binding_rejects_changed_cwd(tmp_path):
    ws1 = tmp_path / "ws1"
    ws2 = tmp_path / "ws2"
    ws1.mkdir()
    ws2.mkdir()
    settings = _settings(tmp_path)
    first_provider = SeqProvider([_text("first")])
    code, first_events, _ = await _run(
        tmp_path, first_provider, ["first"], workspace=ws1, settings=settings
    )
    assert code == EXIT_OK
    session_id = first_events[0]["sessionId"]
    before_seq = EventStore(settings.db_path).last_event_seq(session_id)

    out = io.StringIO()
    code2 = await asyncio.wait_for(
        run_exec(
            settings,
            ["second"],
            session_id=session_id,
            workspace=ws2,
            provider=SeqProvider([_text("second")]),
            stdout=out,
            stderr=io.StringIO(),
        ),
        timeout=10,
    )
    assert code2 == EXIT_CONFIG
    events = [json.loads(line) for line in out.getvalue().splitlines()]
    _assert_protocol(events, turns=0)
    assert events[-1]["data"]["status"] == "error"
    assert events[-1]["data"]["error"]["code"] == "workspace_mismatch"
    assert events[-1]["data"]["error"]["retryable"] is False
    assert events[-1]["sessionId"] == session_id
    # Rejected before any run/message was appended to the session.
    assert EventStore(settings.db_path).last_event_seq(session_id) == before_seq

    # Missing session is also a non-retryable config error.
    out2 = io.StringIO()
    code3 = await asyncio.wait_for(
        run_exec(
            settings,
            ["x"],
            session_id="ses_missing",
            workspace=ws1,
            provider=SeqProvider([_text("x")]),
            stdout=out2,
            stderr=io.StringIO(),
        ),
        timeout=10,
    )
    assert code3 == EXIT_CONFIG
    events2 = [json.loads(line) for line in out2.getvalue().splitlines()]
    assert events2[-1]["data"]["error"]["code"] == "session_not_found"
    assert events2[-1]["data"]["error"]["retryable"] is False


async def test_exec_multiple_prompts_share_one_exec_completed(tmp_path):
    provider = SeqProvider([_text("one"), _text("two")])
    code, events, _ = await _run(tmp_path, provider, ["one", "two"])
    assert code == EXIT_OK
    _assert_protocol(events, turns=2)
    assert events[-1]["type"] == "exec.completed"
    assert events[-1]["data"]["turns"] == 2
    assert events[-1]["data"]["status"] == "success"
    turn_ids = {event["turnId"] for event in events}
    assert len(turn_ids) == 2
    assert [event["sequence"] for event in events] == list(range(1, len(events) + 1))


def test_exec_cli_reads_one_prompt_per_stdin_line_with_single_terminal(tmp_path):
    provider = SeqProvider([_text("one"), _text("two")])
    parser = build_exec_parser()
    args = parser.parse_args(["--json"])
    out = io.StringIO()
    err = io.StringIO()
    code = run_exec_cli(
        args,
        _settings(tmp_path),
        provider=provider,
        stdin=io.StringIO("one\ntwo\n"),
        stdout=out,
        stderr=err,
    )
    assert code == EXIT_OK
    events = [json.loads(line) for line in out.getvalue().splitlines()]
    _assert_protocol(events, turns=2)
    assert [event["data"]["prompt"] for event in events if event["type"] == "turn.started"] == ["one", "two"]
    assert events[-1]["data"]["turns"] == 2


def test_exec_cli_empty_stdin_is_config_error(tmp_path):
    parser = build_exec_parser()
    args = parser.parse_args([])
    out = io.StringIO()
    code = run_exec_cli(
        args,
        _settings(tmp_path),
        provider=BoomProvider(),
        stdin=io.StringIO(""),
        stdout=out,
        stderr=io.StringIO(),
    )
    assert code == EXIT_CONFIG
    events = [json.loads(line) for line in out.getvalue().splitlines()]
    _assert_protocol(events, turns=0)
    assert events[-1]["data"]["error"]["code"] == "empty_prompt"


def _subprocess_exec(tmp_path: Path, *args: str, stdin: str | None = None) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ)
    env["PYTHONPATH"] = str(BACKEND_ROOT) + os.pathsep + env.get("PYTHONPATH", "")
    for name in [key for key in env if key.startswith("BUDIAN_")]:
        env.pop(name, None)
    return subprocess.run(
        [sys.executable, "-m", "budian_harness.main", *args],
        cwd=str(tmp_path),
        env=env,
        input=stdin,
        text=True,
        capture_output=True,
        timeout=30,
    )


def test_main_exec_subcommand_runs_offline_and_is_jsonl(tmp_path):
    ws = tmp_path / "ws"
    ws.mkdir()
    data_dir = tmp_path / "data"
    completed = _subprocess_exec(
        tmp_path,
        "exec",
        "--cwd", str(ws),
        "--data-dir", str(data_dir),
        "--mock",
        "--json",
        "hello",
    )
    assert completed.returncode == EXIT_OK, completed.stderr
    events = [json.loads(line) for line in completed.stdout.splitlines() if line.strip()]
    _assert_protocol(events, turns=1)
    assert events[-1]["data"]["status"] == "success"
    assert events[0]["data"]["workspace"] == str(ws.resolve())
    assert "hello" in events[0]["data"]["prompt"]
    # Offline mock really was used (no real provider key exists in tests).
    assert any(
        event["type"] == "item.completed"
        and event["data"].get("itemType") == "assistant_message"
        for event in events
    )


def test_main_exec_question_returns_exit_3_via_subprocess(tmp_path):
    ws = tmp_path / "ws"
    ws.mkdir()
    completed = _subprocess_exec(
        tmp_path,
        "--data-dir", str(tmp_path / "data"),
        "--mock",
        "exec",
        "--cwd", str(ws),
        "演示提问",
    )
    assert completed.returncode == EXIT_NEEDS, completed.stderr
    events = [json.loads(line) for line in completed.stdout.splitlines() if line.strip()]
    _assert_protocol(events, turns=1)
    assert events[-1]["data"]["status"] == "needs_input"
    assert events[-1]["data"]["exit_code"] == EXIT_NEEDS


def test_main_exec_stdin_multiple_prompts_via_subprocess(tmp_path):
    ws = tmp_path / "ws"
    ws.mkdir()
    completed = _subprocess_exec(
        tmp_path,
        "exec",
        "--data-dir", str(tmp_path / "data"),
        "--mock",
        "--cwd", str(ws),
        "--json",
        stdin="first\nsecond\n",
    )
    assert completed.returncode == EXIT_OK, completed.stderr
    events = [json.loads(line) for line in completed.stdout.splitlines() if line.strip()]
    _assert_protocol(events, turns=2)
    assert events[-1]["data"]["turns"] == 2
