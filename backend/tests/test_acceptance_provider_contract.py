"""Acceptance tests for the three provider wire contracts.

Every assertion runs through httpx.MockTransport, so no real network request is
made. Covers the identity headers (User-Agent / x-opencode-session), protocol
specific bodies, and the runtime's ``ultra`` -> transport ``high`` mapping.
"""

from __future__ import annotations

import asyncio
import json

import httpx

from budian_harness.config import Settings
from budian_harness.providers.anthropic_messages import AnthropicMessagesProvider
from budian_harness.providers.base import ChatRequest, Message
from budian_harness.providers.openai_chat import OpenAIChatProvider
from budian_harness.providers.openai_responses import OpenAIResponsesProvider
from budian_harness.providers.router import Route
from budian_harness.runtime import Runtime
from budian_harness.settings_store import ModelConfig, ProviderConfig
from budian_harness.store import EventStore

UA = "budian-harness-acceptance/9.9"
SESSION_ID = "ses_contract_1"

CHAT_SSE = (
    'data: {"choices":[{"delta":{"content":"你"}}]}\n\n'
    'data: {"choices":[{"delta":{"content":"好"}}]}\n\n'
    'data: {"choices":[],"usage":{"prompt_tokens":3,"completion_tokens":2}}\n\n'
    "data: [DONE]\n\n"
)

RESPONSES_SSE = (
    'data: {"type":"response.output_text.delta","delta":"你好"}\n\n'
    'data: {"type":"response.completed","response":{"usage":'
    '{"input_tokens":4,"output_tokens":2}}}\n\n'
)

ANTHROPIC_SSE = (
    "event: message_start\n"
    'data: {"type":"message_start","message":{"usage":'
    '{"input_tokens":5,"output_tokens":0}}}\n\n'
    "event: content_block_delta\n"
    'data: {"type":"content_block_delta","index":0,"delta":'
    '{"type":"text_delta","text":"你好"}}\n\n'
    "event: message_stop\n"
    'data: {"type":"message_stop"}\n\n'
)

TOOLS = [{
    "type": "function",
    "function": {
        "name": "read_file",
        "description": "读取文件",
        "parameters": {"type": "object", "properties": {"path": {"type": "string"}}},
    },
}]


def _capturing_client(handler: dict) -> httpx.AsyncClient:
    def _handler(request: httpx.Request) -> httpx.Response:
        handler["url"] = str(request.url)
        handler["headers"] = dict(request.headers)
        handler["body"] = json.loads(request.content)
        return httpx.Response(
            200,
            content=handler["sse"].encode(),
            headers={"content-type": "text/event-stream"},
        )

    return httpx.AsyncClient(transport=httpx.MockTransport(_handler))


async def test_openai_chat_sends_identity_headers_and_chat_body():
    captured: dict = {"sse": CHAT_SSE}
    async with _capturing_client(captured) as client:
        provider = OpenAIChatProvider(
            api_key="key-1", user_agent=UA, effort_field="reasoning_effort", client=client,
        )
        request = ChatRequest(
            model="deepseek-v4.1-flash",
            messages=[
                Message(role="system", content="系统规则"),
                Message(role="user", content="你好"),
            ],
            session_id=SESSION_ID,
            effort="max",
            max_tokens=256,
            tools=TOOLS,
        )
        chunks = [chunk async for chunk in provider.stream(request)]

    headers = captured["headers"]
    body = captured["body"]
    assert captured["url"] == "https://opencode.ai/inference/go/openai/v1/chat/completions"
    assert headers["user-agent"] == UA
    assert headers["x-opencode-session"] == SESSION_ID
    assert headers["authorization"] == "Bearer key-1"
    assert headers["content-type"] == "application/json"
    assert headers["accept"] == "text/event-stream"
    assert body["model"] == "deepseek-v4.1-flash"
    assert body["stream"] is True
    assert body["stream_options"] == {"include_usage": True}
    assert body["messages"] == [
        {"role": "system", "content": "系统规则"},
        {"role": "user", "content": "你好"},
    ]
    assert body["max_tokens"] == 256
    assert body["reasoning_effort"] == "max"
    assert body["tools"] == TOOLS
    assert body["tool_choice"] == "auto"
    assert "".join(c.text or "" for c in chunks if c.type == "text") == "你好"


async def test_openai_chat_does_not_guess_an_effort_field():
    captured: dict = {"sse": CHAT_SSE}
    async with _capturing_client(captured) as client:
        provider = OpenAIChatProvider(api_key="key-1", client=client)
        await _drain(provider, ChatRequest(
            model="glm-5.3",
            messages=[Message(role="user", content="hi")],
            session_id=SESSION_ID,
            effort="high",
        ))

    # Catalog metadata must not be guessed into a transport parameter.
    assert "reasoning_effort" not in captured["body"]
    assert "effort" not in captured["body"]
    assert captured["headers"]["user-agent"] == "budian-harness/1.0"
    assert captured["headers"]["x-opencode-session"] == SESSION_ID


async def test_openai_responses_sends_identity_headers_and_responses_body():
    captured: dict = {"sse": RESPONSES_SSE}
    async with _capturing_client(captured) as client:
        provider = OpenAIResponsesProvider(api_key="key-1", user_agent=UA, client=client)
        request = ChatRequest(
            model="gpt-6-luna",
            messages=[
                Message(role="system", content="系统规则"),
                Message(role="user", content="你好"),
            ],
            session_id=SESSION_ID,
            effort="high",
            max_tokens=512,
            tools=TOOLS,
        )
        chunks = [chunk async for chunk in provider.stream(request)]

    headers = captured["headers"]
    body = captured["body"]
    assert captured["url"] == "https://opencode.ai/inference/go/openai/v1/responses"
    assert headers["user-agent"] == UA
    assert headers["x-opencode-session"] == SESSION_ID
    assert headers["authorization"] == "Bearer key-1"
    assert headers["accept"] == "text/event-stream"
    assert body["model"] == "gpt-6-luna"
    assert body["stream"] is True
    assert body["instructions"] == "系统规则"
    assert body["input"] == [{"role": "user", "content": "你好"}]
    assert body["reasoning"] == {"effort": "high"}
    assert body["max_output_tokens"] == 512
    assert body["tools"] == [{"type": "function", "name": "read_file", "description": "读取文件", "parameters": {"type": "object", "properties": {"path": {"type": "string"}}}}]
    assert "".join(c.text or "" for c in chunks if c.type == "text") == "你好"


async def test_anthropic_messages_sends_identity_headers_and_messages_body():
    captured: dict = {"sse": ANTHROPIC_SSE}
    async with _capturing_client(captured) as client:
        provider = AnthropicMessagesProvider(api_key="key-1", user_agent=UA, client=client)
        request = ChatRequest(
            model="claude-haiku-5-5",
            messages=[
                Message(role="system", content="规则一"),
                Message(role="system", content="规则二"),
                Message(role="user", content="你好"),
            ],
            session_id=SESSION_ID,
            effort="high",
            tools=TOOLS,
        )
        chunks = [chunk async for chunk in provider.stream(request)]

    headers = captured["headers"]
    body = captured["body"]
    assert captured["url"] == "https://opencode.ai/inference/go/anthropic/v1/messages"
    assert headers["user-agent"] == UA
    assert headers["x-opencode-session"] == SESSION_ID
    assert headers["x-api-key"] == "key-1"
    assert headers["anthropic-version"] == "2023-06-01"
    assert headers["accept"] == "text/event-stream"
    assert body["model"] == "claude-haiku-5-5"
    assert body["stream"] is True
    assert body["max_tokens"] == 4096  # protocol default
    assert body["system"] == [{
        "type": "text",
        "text": "规则一\n\n规则二",
        "cache_control": {"type": "ephemeral"},
    }]
    assert body["messages"] == [{"role": "user", "content": "你好"}]
    assert body["output_config"] == {"effort": "high"}
    assert body["tools"] == [{
        "name": "read_file",
        "description": "读取文件",
        "input_schema": {"type": "object", "properties": {"path": {"type": "string"}}},
    }]
    assert "".join(c.text or "" for c in chunks if c.type == "text") == "你好"


class _RecordingProvider:
    """Delegates to a real adapter while recording the ChatRequest it saw."""

    name = "recording"

    def __init__(self, inner):
        self.inner = inner
        self.requests: list[ChatRequest] = []

    async def stream(self, request: ChatRequest):
        self.requests.append(request)
        async for chunk in self.inner.stream(request):
            yield chunk


class _StubRouterStore:
    def __init__(self, providers):
        self._providers = providers

    def list_providers(self):
        return list(self._providers)


class _StubRouter:
    def __init__(self, adapter, efforts):
        self.adapter = adapter
        self.store = _StubRouterStore([
            ProviderConfig(
                id="stub", name="Stub", protocol="openai-chat",
                base_url="https://api.example.com", enabled=True,
                models=[ModelConfig(
                    id="m1", name="M1", context=1_000_000,
                    efforts=efforts, default_effort="high",
                    effort_field="reasoning_effort",
                )],
            )
        ])

    def resolve(self, model_id: str) -> Route:
        return Route(
            model_id=model_id, provider_id="stub", protocol="openai-chat",
            base_url="https://api.example.com", adapter=self.adapter,
        )

    def output_limit(self, model_id: str):
        return None


async def test_runtime_ultra_transports_high_with_session_headers(tmp_path):
    captured: dict = {"sse": CHAT_SSE}
    store = EventStore(tmp_path / "harness.sqlite3")
    session = store.create_session(
        title="ultra-wire", workspace=str(tmp_path), mode="full",
    )
    settings = Settings(
        data_dir=tmp_path, provider="mock", serve_ui=False, goal_auto_continue=False,
    )
    async with _capturing_client(captured) as client:
        inner = OpenAIChatProvider(
            api_key="key-1", effort_field="reasoning_effort", client=client,
        )
        provider = _RecordingProvider(inner)
        runtime = Runtime(
            store,
            provider,
            settings,
            default_model="deepseek-v4.1-flash",
            model_contexts={"deepseek-v4.1-flash": 1_000_000},
        )
        queue = runtime.bus.subscribe(session["id"])
        try:
            await runtime.start_run(
                session["id"],
                text="ultra 请求契约",
                model="deepseek-v4.1-flash",
                effort="ultra",
                mode="full",
            )
            while True:
                event = await asyncio.wait_for(queue.get(), timeout=10)
                if event["type"] == "run.completed":
                    break
                if event["type"] == "run.failed":
                    raise AssertionError(event["data"])
        finally:
            runtime.bus.unsubscribe(session["id"], queue)
            await runtime.shutdown()

    request = provider.requests[0]
    assert request.effort == "high"  # Ultra 是行为档，API 侧只发 high（避免过度思考/超支）
    headers = captured["headers"]
    body = captured["body"]
    assert headers["user-agent"] == "budian-harness/1.0"
    assert headers["x-opencode-session"] == session["id"]
    assert headers["authorization"] == "Bearer key-1"
    assert body["model"] == "deepseek-v4.1-flash"
    assert body["reasoning_effort"] == "high"
    system = next(message for message in request.messages if message.role == "system")
    assert "Ultra" in system.content
    assert "wire value: high" in system.content

    events = store.all_events(session["id"])
    assert [e["data"].get("effort") for e in events if e["type"] == "user.message"] == ["ultra"]
    assert [e["data"].get("effort") for e in events if e["type"] == "assistant.message"] == ["ultra"]


async def test_runtime_persistent_transports_max_and_injects_budget(tmp_path):
    captured: dict = {"sse": CHAT_SSE}
    store = EventStore(tmp_path / "harness.sqlite3")
    session = store.create_session(
        title="persistent-wire", workspace=str(tmp_path), mode="full",
    )
    settings = Settings(
        data_dir=tmp_path, provider="mock", serve_ui=False, goal_auto_continue=False,
    )
    async with _capturing_client(captured) as client:
        inner = OpenAIChatProvider(
            api_key="key-1", effort_field="reasoning_effort", client=client,
        )
        provider = _RecordingProvider(inner)
        router = _StubRouter(provider, ["low", "high", "max"])
        runtime = Runtime(
            store,
            provider,
            settings,
            default_model="m1",
            model_contexts={"m1": 1_000_000},
            provider_router=router,
        )
        queue = runtime.bus.subscribe(session["id"])
        try:
            await runtime.start_run(
                session["id"],
                text="persistent 请求契约",
                model="m1",
                effort="persistent",
                mode="full",
            )
            while True:
                event = await asyncio.wait_for(queue.get(), timeout=10)
                if event["type"] == "run.completed":
                    break
                if event["type"] == "run.failed":
                    raise AssertionError(event["data"])
        finally:
            runtime.bus.unsubscribe(session["id"], queue)
            await runtime.shutdown()

    request = provider.requests[0]
    assert request.effort == "max"  # Persistent 在 Ultra 之上，传输最大思考档
    assert captured["body"]["reasoning_effort"] == "max"
    system = next(message for message in request.messages if message.role == "system")
    assert "Persistent Mode" in system.content
    assert "wire value: max" in system.content
    assert "requires you to create the goal yourself" in system.content
    assert "call set_goal and then start_goal before doing the work" in system.content
    assert "update pending/in_progress/completed" in system.content
    assert any(
        isinstance(message.content, str)
        and "Persistent mode time budget" in message.content
        for message in request.messages
    )
    events = store.all_events(session["id"])
    assert [e["data"].get("effort") for e in events if e["type"] == "user.message"] == ["persistent"]


async def _drain(provider, request: ChatRequest) -> list:
    return [chunk async for chunk in provider.stream(request)]
