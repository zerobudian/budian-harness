from __future__ import annotations

import asyncio
import base64
import json
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from budian_harness.app import create_app
from budian_harness.config import Settings
from budian_harness.context import estimate_tokens
from budian_harness.providers.base import ChatRequest, Chunk
from budian_harness.providers.mock import MockProvider
from budian_harness.runtime import Runtime
from budian_harness.settings_store import MemorySecretStore
from budian_harness.store import EventStore


PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)


class ScriptedProvider:
    name = "scripted"

    def __init__(self, scripts):
        self.scripts = scripts
        self.requests: list[ChatRequest] = []

    async def stream(self, request: ChatRequest):
        self.requests.append(request)
        index = min(len(self.requests) - 1, len(self.scripts) - 1)
        for kind, value in self.scripts[index]:
            if kind == "text":
                yield Chunk(type="text", text=value)
            elif kind == "tool":
                yield Chunk(type="tool_call", tool_call=value)
        yield Chunk(type="done")


def _events(client: TestClient, session_id: str) -> list[dict]:
    return client.get(f"/api/sessions/{session_id}/events").json()["events"]


def _wait(client: TestClient, session_id: str, event_type: str, timeout: float = 5) -> list[dict]:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        events = _events(client, session_id)
        if any(event["type"] == event_type for event in events):
            return events
        time.sleep(0.02)
    raise AssertionError(f"timed out waiting for {event_type}")


def test_read_image_adds_multimodal_tool_message(tmp_path):
    image = tmp_path / "pixel.png"
    image.write_bytes(PNG)
    provider = ScriptedProvider([
        [("tool", {
            "index": 0, "id": "call_img", "type": "function",
            "function": {"name": "read_image", "arguments": json.dumps({"path": "pixel.png"})},
        })],
        [("text", "已看到图片。")],
    ])
    settings = Settings(data_dir=tmp_path / "data", provider="mock", serve_ui=False)
    with TestClient(create_app(settings, provider=provider, secrets=MemorySecretStore())) as client:
        session = client.post("/api/sessions", json={
            "title": "image", "workspace": str(tmp_path), "mode": "full",
        }).json()
        client.post(f"/api/sessions/{session['id']}/messages", json={"text": "看一下图片"})
        events = _wait(client, session["id"], "run.completed")
        result = next(event for event in events if event["type"] == "tool.result")
        assert result["data"]["images"] == [str(image)]
        second = provider.requests[1]
        tool_message = next(message for message in second.messages if message.role == "tool")
        assert isinstance(tool_message.content, list)
        assert any(part.get("type") == "image_url" for part in tool_message.content)
        assert tool_message.content[-1]["image_url"]["url"].startswith("data:image/png;base64,")


@pytest.mark.asyncio
async def test_background_shell_completion_wakes_idle_session(tmp_path):
    store = EventStore(tmp_path / "harness.sqlite3")
    session = store.create_session(title="shell", workspace=str(tmp_path), mode="full")
    settings = Settings(data_dir=tmp_path, provider="mock", serve_ui=False, goal_auto_continue=False)
    runtime = Runtime(
        store, MockProvider(), settings,
        default_model="mock-model", model_contexts={"mock-model": 1_000_000},
    )
    try:
        await runtime.shells.start_background(
            "printf shell-done", cwd=tmp_path, session_id=session["id"],
        )
        deadline = time.monotonic() + 6
        events = []
        while time.monotonic() < deadline:
            events = store.all_events(session["id"])
            if any(
                event["type"] == "user.message"
                and "[Background shell finished]" in event["data"].get("text", "")
                for event in events
            ) and any(event["type"] == "run.completed" for event in events):
                break
            await asyncio.sleep(0.05)
        else:
            raise AssertionError("shell completion did not wake session")
        assert any(event["type"] == "shell.background.completed" for event in events)
        assert any(
            "shell-done" in event["data"].get("text", "")
            for event in events if event["type"] == "user.message"
        )
    finally:
        await runtime.shutdown()


@pytest.mark.asyncio
async def test_agent_message_is_delivered_after_current_run(tmp_path):
    store = EventStore(tmp_path / "harness.sqlite3")
    session = store.create_session(title="parent", workspace=str(tmp_path), mode="full")
    settings = Settings(data_dir=tmp_path, provider="mock", serve_ui=False, goal_auto_continue=False)
    runtime = Runtime(
        store, MockProvider(delay=0.25), settings,
        default_model="mock-model", model_contexts={"mock-model": 1_000_000},
    )
    try:
        child = await runtime.spawn_agent(
            session["id"], name="worker", description="test",
            prompt="long task", permission="read-only",
        )
        sent = await runtime.send_agent_message(
            session["id"], target="worker", message="ping from parent",
        )
        assert sent["status"] == "queued"
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline:
            events = store.all_events(child["agent_id"])
            if any(
                event["type"] == "user.message"
                and event["data"].get("text") == "ping from parent"
                for event in events
            ):
                break
            await asyncio.sleep(0.05)
        else:
            raise AssertionError("agent message was not delivered")
        assert any(
            event["type"] == "user.message"
            and event["data"].get("text") == "ping from parent"
            for event in events
        )
    finally:
        await runtime.shutdown()


def test_context_updated_has_cache_and_speed(tmp_path):
    settings = Settings(data_dir=tmp_path / "data", provider="mock", serve_ui=False)
    with TestClient(create_app(settings, provider=MockProvider(), secrets=MemorySecretStore())) as client:
        session = client.post("/api/sessions", json={"title": "ctx"}).json()
        client.post(f"/api/sessions/{session['id']}/messages", json={"text": "hello"})
        events = _wait(client, session["id"], "context.updated")
        context = next(event for event in events if event["type"] == "context.updated")
        data = context["data"]
        assert "cache_hit_rate" in data
        assert "tokens_per_second" in data
        assert data["duration_ms"] >= 0
        assert data["completion_tokens"] > 0


class ReasoningProvider:
    """先吐 CoT 再吐正文；usage 由测试决定是否带 reasoning_tokens。"""

    name = "reasoning"

    def __init__(self, *, mode: str, text: str, reasoning: str):
        self.mode = mode
        self.text = text
        self.reasoning = reasoning

    async def stream(self, request: ChatRequest):
        for index in range(0, len(self.reasoning), 4):
            yield Chunk(type="reasoning", text=self.reasoning[index:index + 4])
        if self.text:
            yield Chunk(type="text", text=self.text)
        usage = {"prompt_tokens": 10, "completion_tokens": 5}
        if self.mode == "reported":
            usage["completion_tokens_details"] = {"reasoning_tokens": 3}
        yield Chunk(type="usage", usage=usage)
        yield Chunk(type="done")


def _run_reasoning_provider(tmp_path, provider: ReasoningProvider):
    settings = Settings(
        data_dir=tmp_path / "data", provider="mock", serve_ui=False,
        retry_attempts=0,
    )
    with TestClient(create_app(settings, provider=provider, secrets=MemorySecretStore())) as client:
        session = client.post("/api/sessions", json={"title": "cot"}).json()
        client.post(f"/api/sessions/{session['id']}/messages", json={"text": "请思考后回答"})
        events = _wait(client, session["id"], "context.updated")
    return events


class TextThenReasoningProvider:
    """先吐正文再吐 CoT，验证历史回放能保留这个顺序。"""

    name = "text-then-reasoning"

    async def stream(self, request: ChatRequest):
        yield Chunk(type="text", text="先说话。")
        yield Chunk(type="reasoning", text="再思考。")
        yield Chunk(type="usage", usage={"prompt_tokens": 10, "completion_tokens": 5})
        yield Chunk(type="done")


def test_reasoning_without_provider_reported_tokens_is_estimated(tmp_path):
    reasoning = "我要先认真想一下这个问题，再给出答案。"
    events = _run_reasoning_provider(
        tmp_path,
        ReasoningProvider(mode="estimated", text="答案。", reasoning=reasoning),
    )
    assistant = next(event for event in events if event["type"] == "assistant.message")
    data = assistant["data"]
    assert data["reasoning"] == reasoning
    assert data["text"] == "答案。"
    assert data["reasoning_after_text"] is False
    expected = max(1, estimate_tokens(reasoning))
    assert data["reasoning_tokens"] == expected
    assert data["usage"]["completion_tokens_details"]["reasoning_tokens"] == expected
    # 只补 reasoning 明细，不把估算值加进 completion_tokens。
    assert data["usage"]["completion_tokens"] == 5
    assert data["usage"].get("reasoning_tokens_estimated") is True

    context = next(event for event in events if event["type"] == "context.updated")
    assert context["data"]["reasoning_tokens"] == expected


def test_provider_reported_reasoning_tokens_win_over_estimate(tmp_path):
    events = _run_reasoning_provider(
        tmp_path,
        ReasoningProvider(mode="reported", text="答案。", reasoning="短思考。"),
    )
    assistant = next(event for event in events if event["type"] == "assistant.message")
    assert assistant["data"]["reasoning_tokens"] == 3
    assert assistant["data"]["usage"]["completion_tokens_details"]["reasoning_tokens"] == 3
    assert "reasoning_tokens_estimated" not in assistant["data"]["usage"]
    context = next(event for event in events if event["type"] == "context.updated")
    assert context["data"]["reasoning_tokens"] == 3


def test_reasoning_is_kept_when_assistant_text_is_empty(tmp_path):
    reasoning = "只思考，不输出正文。"
    events = _run_reasoning_provider(
        tmp_path,
        ReasoningProvider(mode="estimated", text="", reasoning=reasoning),
    )
    assistant = next(event for event in events if event["type"] == "assistant.message")
    assert assistant["data"]["text"] == ""
    assert assistant["data"]["reasoning"] == reasoning
    assert assistant["data"]["reasoning_tokens"] == max(1, estimate_tokens(reasoning))
    assert any(event["type"] == "run.completed" for event in events)


def test_text_before_reasoning_order_is_persisted_for_replay(tmp_path):
    events = _run_reasoning_provider(tmp_path, TextThenReasoningProvider())
    assistant = next(event for event in events if event["type"] == "assistant.message")
    data = assistant["data"]
    assert data["text"] == "先说话。"
    assert data["reasoning"] == "再思考。"
    assert data["reasoning_after_text"] is True


def test_tool_positions_around_text_are_persisted_for_replay(tmp_path):
    def call(call_id: str, index: int) -> dict:
        return {
            "index": index, "id": call_id, "type": "function",
            "function": {
                "name": "list_dir",
                "arguments": json.dumps({"path": "."}),
            },
        }

    provider = ScriptedProvider([
        [("tool", call("call_before", 0)), ("text", "先调用工具。"), ("tool", call("call_after", 1))],
        [("text", "工具已返回。")],
    ])
    settings = Settings(data_dir=tmp_path / "data", provider="mock", serve_ui=False)
    with TestClient(create_app(settings, provider=provider, secrets=MemorySecretStore())) as client:
        session = client.post("/api/sessions", json={
            "title": "tool-order", "workspace": str(tmp_path), "mode": "full",
        }).json()
        client.post(f"/api/sessions/{session['id']}/messages", json={"text": "按顺序检查"})
        events = _wait(client, session["id"], "run.completed")
    assistant = next(event for event in events if event["type"] == "assistant.message")
    data = assistant["data"]
    assert data["text"] == "先调用工具。"
    assert [item["id"] for item in data["tool_calls"]] == ["call_before", "call_after"]
    assert data["tool_calls_after_text"] == [False, True]


TERMINAL_EVENTS = {"run.completed", "run.failed", "run.cancelled", "run.interrupted"}


@pytest.mark.asyncio
async def test_post_completion_error_cannot_flip_a_completed_run(tmp_path):
    """run.completed is final: a later queue/goal side-effect error must not rewrite it."""
    store = EventStore(tmp_path / "harness.sqlite3")
    session = store.create_session(title="flip", workspace=str(tmp_path), mode="full")
    settings = Settings(data_dir=tmp_path, provider="mock", serve_ui=False, goal_auto_continue=False)
    runtime = Runtime(
        store, MockProvider(), settings,
        default_model="mock-model", model_contexts={"mock-model": 1_000_000},
    )

    async def explode(**_kwargs):
        raise RuntimeError("queue drain exploded after completion")

    runtime._drain_queue = explode  # type: ignore[assignment]
    try:
        launched = await runtime.start_run(session["id"], text="hello")
        run_id = launched["run"]["id"]
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            if store.get_run(run_id)["status"] != "running":
                break
            await asyncio.sleep(0.02)
        # Give the outer failure handler time to (incorrectly) write a second terminal state.
        await asyncio.sleep(0.2)
        run = store.get_run(run_id)
        events = store.all_events(session["id"])
        terminal = [
            event["type"] for event in events
            if event["type"] in TERMINAL_EVENTS
            and event["data"].get("run_id") == run_id
        ]
        assert run["status"] == "completed", run
        assert terminal == ["run.completed"], terminal
        assert not any(
            event["type"] == "run.failed" and event["data"].get("run_id") == run_id
            for event in events
        )
        assert run["error"] is None
    finally:
        await runtime.shutdown()
