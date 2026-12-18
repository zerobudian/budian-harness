from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from budian_harness import checkpoints as ckpt
from budian_harness.app import create_app
from budian_harness.config import Settings
from budian_harness.providers.base import Chunk, ProviderError

MODEL = "deepseek-v4.1-flash"


class ScriptedProvider:
    name = "scripted"

    def __init__(self, steps: list[Any]):
        self.steps = steps
        self.requests: list[Any] = []

    async def stream(self, request: Any):
        self.requests.append(request)
        step = self.steps[min(len(self.requests) - 1, len(self.steps) - 1)]
        if isinstance(step, Exception):
            raise step
        for kind, value in step:
            if kind == "text":
                yield Chunk(type="text", text=value)
            elif kind == "reasoning":
                yield Chunk(type="reasoning", text=value)
            elif kind == "tool":
                yield Chunk(type="tool_call", tool_call=value)
            elif kind == "usage":
                yield Chunk(type="usage", usage=value)
            elif kind == "done":
                yield Chunk(type="done", finish_reason=value)


def _tool(name: str, arguments: dict, call_id: str) -> tuple[str, dict]:
    return ("tool", {
        "index": 0,
        "id": call_id,
        "type": "function",
        "function": {"name": name, "arguments": json.dumps(arguments, ensure_ascii=False)},
    })


def _events(client: TestClient, session_id: str) -> list[dict]:
    return client.get(f"/api/sessions/{session_id}/events").json()["events"]


def _wait(client: TestClient, session_id: str, predicate, timeout: float = 8.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        events = _events(client, session_id)
        if predicate(events):
            return events
        time.sleep(0.02)
    raise AssertionError("timed out waiting for event")


def _wait_type(client: TestClient, session_id: str, event_type: str):
    return _wait(client, session_id, lambda items: any(
        event["type"] == event_type for event in items
    ))


def _run(tmp_path: Path, provider: ScriptedProvider, *, mode: str = "full", **overrides):
    settings = Settings(
        data_dir=tmp_path / "data",
        provider="mock",
        serve_ui=False,
        retry_delay=0,
        approval_timeout=5,
        **overrides,
    )
    app = create_app(settings, provider=provider)
    client = TestClient(app)
    client.__enter__()
    session = client.post("/api/sessions", json={
        "title": "recovery", "workspace": str(tmp_path), "mode": mode, "model": MODEL,
    }).json()
    return client, session


def _finish(client: TestClient, session_id: str) -> None:
    try:
        client.__exit__(None, None, None)
    finally:
        pass


def test_length_finish_continues_hiddenly_and_caps(tmp_path):
    provider = ScriptedProvider([
        [("text", "Part one."), ("done", "length")],
        [("text", " Part two."), ("done", "length")],
        [("text", " Part three."), ("done", "length")],
        [("text", " Part four."), ("done", "length")],
    ])
    client, session = _run(tmp_path, provider)
    try:
        response = client.post(f"/api/sessions/{session['id']}/messages", json={"text": "write"})
        assert response.status_code == 200
        events = _wait_type(client, session["id"], "run.completed")
        messages = [event for event in events if event["type"] == "assistant.message"]
        assert len(messages) == 4
        assert all(item["data"]["finish_reason"] == "length" for item in messages)
        reminders = [
            event for event in events
            if event["type"] == "context.reminder"
            and event["data"].get("reason") == "length_continuation"
        ]
        assert len(reminders) == 3
        completed = next(event for event in events if event["type"] == "run.completed")
        assert completed["data"]["stop_reason"] == "output_limit"
        assert completed["data"]["limit_exceeded"] == {"kind": "output_limit"}
        assert len(provider.requests) == 4
    finally:
        _finish(client, session["id"])


def test_length_finish_with_tool_call_never_executes_truncated_call(tmp_path):
    provider = ScriptedProvider([
        [
            ("text", "partial"),
            _tool("write_file", {"path": "truncated.txt", "content": "no"}, "call_trunc"),
            ("done", "length"),
        ],
    ])
    client, session = _run(tmp_path, provider)
    try:
        response = client.post(f"/api/sessions/{session['id']}/messages", json={"text": "write"})
        assert response.status_code == 200
        events = _wait_type(client, session["id"], "run.completed")
        assert not (tmp_path / "truncated.txt").exists()
        assert not any(event["type"] == "tool.call" for event in events)
        assistant = next(event for event in events if event["type"] == "assistant.message")
        assert "tool_calls" not in assistant["data"]
        assert assistant["data"]["truncated_tool_calls"] == 1
        completed = next(event for event in events if event["type"] == "run.completed")
        assert completed["data"]["stop_reason"] == "output_limit"
        assert completed["data"]["limit_exceeded"] == {"kind": "output_limit"}
    finally:
        _finish(client, session["id"])


def test_repeated_identical_tool_loop_reminds_then_aborts(tmp_path):
    (tmp_path / "note.txt").write_text("same\n", encoding="utf-8")
    steps = []
    for index in range(5):
        steps.append([
            _tool("read_file", {"path": "note.txt"}, f"call_loop_{index}"),
            ("done", "stop"),
        ])
    provider = ScriptedProvider(steps)
    client, session = _run(tmp_path, provider)
    try:
        response = client.post(f"/api/sessions/{session['id']}/messages", json={"text": "read"})
        assert response.status_code == 200
        events = _wait_type(client, session["id"], "run.failed")
        failed = next(event for event in events if event["type"] == "run.failed")
        assert failed["data"]["error_code"] == "tool_loop"
        assert failed["data"]["limit_exceeded"] == {"kind": "tool_loop"}
        assert failed["data"]["retryable"] is False
        assert len([event for event in events if event["type"] == "tool.call"]) == 5
        assert len([event for event in events if event["type"] == "tool.result"]) == 5
        reminder = next(
            event for event in events
            if event["type"] == "context.reminder"
            and event["data"].get("reason") == "tool_loop"
        )
        assert reminder["data"]["count"] == 3
        assert len(provider.requests) == 5
    finally:
        _finish(client, session["id"])


def test_max_tool_steps_has_structured_limit(tmp_path):
    (tmp_path / "note.txt").write_text("same\n", encoding="utf-8")
    provider = ScriptedProvider([
        [_tool("read_file", {"path": "note.txt"}, "call_step"), ("done", "stop")],
        [("text", "unused"), ("done", "stop")],
    ])
    client, session = _run(tmp_path, provider, max_tool_steps=1)
    try:
        response = client.post(f"/api/sessions/{session['id']}/messages", json={"text": "read"})
        assert response.status_code == 200
        events = _wait_type(client, session["id"], "run.failed")
        failed = next(event for event in events if event["type"] == "run.failed")
        assert failed["data"]["error_code"] == "max_tool_steps"
        assert failed["data"]["limit_exceeded"] == {"kind": "max_tool_steps"}
        assert len(provider.requests) == 1
    finally:
        _finish(client, session["id"])


def test_context_overflow_compacts_and_retries_once(tmp_path):
    provider = ScriptedProvider([
        ProviderError("maximum context length exceeded", status_code=400, retryable=False),
        [("text", "recovered"), ("done", "stop")],
    ])
    client, session = _run(tmp_path, provider)
    try:
        runtime = client.app.state.runtime
        runtime.model_contexts[MODEL] = 1000
        response = client.post(f"/api/sessions/{session['id']}/messages", json={"text": "hello"})
        assert response.status_code == 200
        events = _wait_type(client, session["id"], "run.completed")
        assert any(event["type"] == "context.compacted" for event in events)
        retry = next(event for event in events if event["type"] == "context.overflow_retry")
        assert retry["data"]["attempt"] == 1
        assert any(
            event["type"] == "assistant.message"
            and event["data"].get("text") == "recovered"
            for event in events
        )
        assert len(provider.requests) == 2
        completed = next(event for event in events if event["type"] == "run.completed")
        assert completed["data"]["stop_reason"] == "completed"
    finally:
        _finish(client, session["id"])


def _interrupted_run(client: TestClient, session_id: str, *, phase: str = "model_request",
                     resume_count: int = 0, open_calls: list[str] | None = None,
                     dangling_call: str | None = None) -> str:
    store = client.app.state.store
    run = store.create_run(session_id, model=MODEL, effort=None)
    run_id = run["id"]
    store.append_event(session_id, "user.message", {
        "message_id": f"msg_{run_id}", "text": "unfinished work",
        "model": MODEL, "synthetic": False,
    })
    ckpt.save_checkpoint(
        store,
        run_id=run_id,
        session_id=session_id,
        phase=phase,
        open_call_ids=open_calls or [],
        resume_count=resume_count,
        plan_mode=False,
        mode="full",
    )
    if dangling_call:
        store.append_event(session_id, "tool.call", {
            "tool_call_id": dangling_call,
            "run_id": run_id,
            "name": "read_file",
            "arguments": "{}",
        })
    store.finish_run(run_id, status="interrupted")
    return run_id


def test_startup_recovery_resumes_safe_root_run(tmp_path):
    provider = ScriptedProvider([[("text", "resumed work"), ("done", "stop")]])
    client, session = _run(tmp_path, provider)
    try:
        old_run = _interrupted_run(client, session["id"])
        runtime = client.app.state.runtime
        report = client.portal.call(runtime.recover_interrupted_runs)
        assert report["resumed"][0]["run_id"] == old_run
        events = _wait(client, session["id"], lambda items: any(
            event["type"] == "run.completed"
            and event["data"].get("run_id") != old_run
            for event in items
        ))
        started = next(event for event in events if event["type"] == "run.started")
        assert started["data"]["resume_count"] == 1
        assert started["data"]["resume_of"] == old_run
        resumed_user = next(
            event for event in events
            if event["type"] == "user.message"
            and event["data"].get("resume_of") == old_run
        )
        assert resumed_user["data"]["recovery"] is True
        assert ckpt.get_checkpoint(client.app.state.store, old_run)["phase"] == "resumed"
        assert any(event["type"] == "run.recovery.started" for event in events)
    finally:
        _finish(client, session["id"])


def test_unsafe_interrupted_run_requires_manual_resume(tmp_path):
    provider = ScriptedProvider([[("text", "manual resume"), ("done", "stop")]])
    client, session = _run(tmp_path, provider)
    try:
        old_run = _interrupted_run(
            client, session["id"], phase="tool",
            open_calls=["call_dangling"], dangling_call="call_dangling",
        )
        runtime = client.app.state.runtime
        report = client.portal.call(runtime.recover_interrupted_runs)
        required = next(item for item in report["required"] if item["run_id"] == old_run)
        assert "dangling_tool_call" in required["reasons"]
        events = _events(client, session["id"])
        assert any(event["type"] == "run.recovery_required" for event in events)
        assert not any(
            event["type"] == "run.started"
            and event["data"].get("resume_of") == old_run
            for event in events
        )
        status = client.get(f"/api/sessions/{session['id']}/recovery").json()
        assert status["recoverable"] is True
        assert status["safe"] is False
        assert "dangling_tool_call" in status["blockers"]
        response = client.post(f"/api/sessions/{session['id']}/resume", json={})
        assert response.status_code == 200
        _wait(client, session["id"], lambda items: any(
            event["type"] == "run.completed"
            and event["data"].get("run_id") != old_run
            for event in items
        ))
        assert ckpt.get_checkpoint(client.app.state.store, old_run)["phase"] == "resumed_manual"
    finally:
        _finish(client, session["id"])


def test_recovery_policy_off_and_crash_loop_are_not_resumed(tmp_path):
    provider = ScriptedProvider([[("text", "should not run"), ("done", "stop")]])
    client, session = _run(tmp_path, provider)
    try:
        store = client.app.state.store
        runtime = client.app.state.runtime
        first = _interrupted_run(client, session["id"])
        ckpt.set_resume_policy(store, session["id"], "off")
        report = client.portal.call(runtime.recover_interrupted_runs)
        assert any(item["run_id"] == first for item in report["skipped"])
        second = _interrupted_run(client, session["id"], resume_count=1)
        ckpt.set_resume_policy(store, session["id"], "resume")
        report = client.portal.call(runtime.recover_interrupted_runs)
        assert any(item["run_id"] == second for item in report["required"])
        assert not provider.requests
        status = client.get(f"/api/sessions/{session['id']}/recovery").json()
        assert status["recoverable"] is True
    finally:
        _finish(client, session["id"])


def test_goal_arming_is_cleared_on_restart(tmp_path):
    provider = ScriptedProvider([[("text", "ok"), ("done", "stop")]])
    client, session = _run(tmp_path, provider)
    try:
        store = client.app.state.store
        ckpt.set_goal_continuation(
            store, session["id"], goal_id="goal_1", revision=1,
            armed=True, rounds=2, budget=3,
        )
        reset = ckpt.reset_goal_arming_on_restart(store)
        assert reset == 1
        row = ckpt.get_goal_continuation(store, session["id"])
        assert row["armed"] == 0
        assert row["rounds"] == 2
        assert ckpt.get_resume_policy(store, session["id"], default="resume") == "resume"
    finally:
        _finish(client, session["id"])
