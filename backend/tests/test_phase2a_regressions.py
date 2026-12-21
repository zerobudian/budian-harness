"""Phase 2A regression tests: provider protocol hardening.

Covers audit items H1, H2, H17, M1, M2, M3, L1, L2 and M4.  All network
access is mocked with ``httpx.MockTransport`` and every credential is a fake
test key.
"""

from __future__ import annotations

import base64
import copy
import json
import re
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from budian_harness.app import create_app
from budian_harness.config import Settings
from budian_harness.context import _build_messages, compact_events
from budian_harness.providers.anthropic_messages import AnthropicMessagesProvider
from budian_harness.providers.base import ChatRequest, Chunk, Message, ProviderError
from budian_harness.providers.catalog import preset_models
from budian_harness.providers.mock import MockProvider
from budian_harness.providers.openai_chat import OpenAIChatProvider
from budian_harness.providers.openai_responses import (
    OpenAIResponsesProvider,
    _normalize_usage,
)
from budian_harness.providers.opencode_go import OpenCodeGoProvider
from budian_harness.providers.retry import RetryingProvider
from budian_harness.providers.router import ProviderRouter
from budian_harness.settings_store import (
    MemorySecretStore,
    ModelConfig,
    ProviderConfig,
    SettingsStore,
    default_settings,
)
from budian_harness.store import EventStore

ROOT = Path(__file__).resolve().parents[2]

# A 1x1 transparent PNG; enough for media sniffing/encoding in tool results.
PNG_BYTES = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)


def _app(tmp_path):
    return create_app(
        Settings(data_dir=tmp_path, provider="mock", serve_ui=False),
        provider=MockProvider(),
    )


def _sse_bytes(events: list[dict]) -> bytes:
    return "".join(
        f"event: {event.get('type', 'message')}\n"
        f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
        for event in events
    ).encode()


def _model(model_id: str = "model-1", **overrides) -> ModelConfig:
    values = {
        "id": model_id,
        "name": f"{model_id} name",
        "context": 128_000,
        "output": 8_192,
        "image": False,
        "native_search": False,
        "efforts": ["low", "high"],
        "default_effort": "high",
    }
    values.update(overrides)
    return ModelConfig(**values)


def _provider(
    provider_id: str = "custom",
    models: list[ModelConfig] | None = None,
    **overrides,
) -> ProviderConfig:
    values = {
        "id": provider_id,
        "name": f"{provider_id} provider",
        "protocol": "openai-chat",
        "base_url": "https://api.example.com",
        "enabled": True,
        "models": [_model()] if models is None else models,
        "api_key_ref": provider_id,
    }
    values.update(overrides)
    return ProviderConfig(**values)


def _router(tmp_path, providers: list[ProviderConfig]) -> ProviderRouter:
    secrets = MemorySecretStore()
    for provider in providers:
        if provider.api_key_ref:
            secrets.set(provider.api_key_ref, f"fake-key-{provider.id}")
    store = SettingsStore(tmp_path / "settings.json", secrets)
    store.save(providers)
    return ProviderRouter(store, secrets)


# ---------------------------------------------------------------------------
# H1: Anthropic provider_state replay and persistence
# ---------------------------------------------------------------------------


ANTHROPIC_STATE_EVENTS = [
    {
        "type": "message_start",
        "message": {"id": "msg_1", "usage": {"input_tokens": 10, "output_tokens": 0}},
    },
    {
        "type": "content_block_start",
        "index": 0,
        "content_block": {"type": "thinking", "thinking": ""},
    },
    {
        "type": "content_block_delta",
        "index": 0,
        "delta": {"type": "thinking_delta", "thinking": "先想一步"},
    },
    {
        "type": "content_block_delta",
        "index": 0,
        "delta": {"type": "signature_delta", "signature": "sig-abc-123"},
    },
    {"type": "content_block_stop", "index": 0},
    {
        "type": "content_block_start",
        "index": 1,
        "content_block": {
            "type": "tool_use",
            "id": "toolu_1",
            "name": "read_file",
            "input": {},
        },
    },
    {
        "type": "content_block_delta",
        "index": 1,
        "delta": {
            "type": "input_json_delta",
            "partial_json": '{"path":"a.txt"}',
        },
    },
    {"type": "content_block_stop", "index": 1},
    {
        "type": "content_block_start",
        "index": 2,
        "content_block": {"type": "text", "text": ""},
    },
    {
        "type": "content_block_delta",
        "index": 2,
        "delta": {"type": "text_delta", "text": "完成"},
    },
    {"type": "content_block_stop", "index": 2},
    {
        "type": "message_delta",
        "delta": {"stop_reason": "tool_use"},
        "usage": {"output_tokens": 3},
    },
    {"type": "message_stop"},
]


@pytest.mark.asyncio
async def test_anthropic_collects_thinking_signature_tool_and_text_state():
    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["body"] = json.loads(request.content)
        return httpx.Response(
            200,
            content=_sse_bytes(ANTHROPIC_STATE_EVENTS),
            headers={"content-type": "text/event-stream"},
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    provider = AnthropicMessagesProvider(api_key="fake-anthropic-key", client=client)
    request = ChatRequest(
        model="claude-haiku-5-5",
        messages=[Message(role="user", content="读文件")],
        session_id="ses_state",
    )

    chunks = [chunk async for chunk in provider.stream(request)]

    state_chunks = [c for c in chunks if c.type == "provider_state"]
    assert len(state_chunks) == 1
    state_chunk = state_chunks[0]
    done_index = max(i for i, c in enumerate(chunks) if c.type == "done")
    state_index = chunks.index(state_chunk)
    assert state_index < done_index
    assert state_chunk.provider_state == {
        "anthropic": {
            "blocks": [
                {
                    "type": "thinking",
                    "thinking": "先想一步",
                    "signature": "sig-abc-123",
                },
                {
                    "type": "tool_use",
                    "id": "toolu_1",
                    "name": "read_file",
                    "input": {"path": "a.txt"},
                },
                {"type": "text", "text": "完成"},
            ]
        }
    }
    # Streaming chunks are still emitted in their original order.
    assert [c.text for c in chunks if c.type == "reasoning"] == ["先想一步"]
    assert [c.text for c in chunks if c.type == "text"] == ["完成"]
    assert [c.tool_call["id"] for c in chunks if c.type == "tool_call"] == ["toolu_1"]

    # The next turn replays the opaque blocks verbatim, preserving order and
    # the thinking signature instead of rebuilding from content/tool_calls.
    follow_up = ChatRequest(
        model="claude-haiku-5-5",
        messages=[
            Message(role="user", content="读文件"),
            Message(
                role="assistant",
                content="完成",
                tool_calls=[{
                    "id": "toolu_1",
                    "type": "function",
                    "function": {"name": "read_file", "arguments": '{"path":"a.txt"}'},
                }],
                provider_state=state_chunk.provider_state,
            ),
            Message(role="tool", content="文件内容", tool_call_id="toolu_1"),
        ],
        session_id="ses_state_follow",
    )
    body = provider._body(follow_up)
    assistant = body["messages"][1]
    assert assistant["role"] == "assistant"
    assert assistant["content"] == state_chunk.provider_state["anthropic"]["blocks"]
    assert [block["type"] for block in assistant["content"]] == [
        "thinking",
        "tool_use",
        "text",
    ]
    assert assistant["content"][0]["signature"] == "sig-abc-123"
    assert assistant["content"][1]["input"] == {"path": "a.txt"}


@pytest.mark.asyncio
async def test_anthropic_redacted_thinking_block_is_preserved():
    events = [
        {
            "type": "content_block_start",
            "index": 0,
            "content_block": {
                "type": "redacted_thinking",
                "data": "opaque-redacted",
            },
        },
        {"type": "content_block_stop", "index": 0},
        {"type": "message_stop"},
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            content=_sse_bytes(events),
            headers={"content-type": "text/event-stream"},
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    provider = AnthropicMessagesProvider(api_key="fake-anthropic-key", client=client)
    chunks = [
        chunk
        async for chunk in provider.stream(
            ChatRequest(
                model="claude-haiku-5-5",
                messages=[Message(role="user", content="hi")],
                session_id="ses_redacted",
            )
        )
    ]

    state = next(c.provider_state for c in chunks if c.type == "provider_state")
    assert state == {
        "anthropic": {
            "blocks": [
                {"type": "redacted_thinking", "data": "opaque-redacted"}
            ]
        }
    }
    assert chunks[-1].type == "done"


@pytest.mark.asyncio
async def test_anthropic_without_provider_state_rebuilds_from_content_and_calls():
    provider = AnthropicMessagesProvider(api_key="fake-anthropic-key")
    request = ChatRequest(
        model="claude-haiku-5-5",
        messages=[
            Message(role="user", content="hi"),
            Message(
                role="assistant",
                content="旧消息",
                tool_calls=[{
                    "id": "call_legacy",
                    "type": "function",
                    "function": {
                        "name": "read_file",
                        "arguments": '{"path":"b.txt"}',
                    },
                }],
            ),
        ],
        session_id="ses_legacy",
    )

    body = provider._body(request)

    assistant = body["messages"][1]
    assert assistant["role"] == "assistant"
    assert assistant["content"] == [
        {"type": "text", "text": "旧消息"},
        {
            "type": "tool_use",
            "id": "call_legacy",
            "name": "read_file",
            "input": {"path": "b.txt"},
        },
    ]


def test_event_store_and_compaction_project_provider_state(tmp_path):
    store = EventStore(tmp_path / "events.db")
    session = store.create_session(
        title="provider state", workspace=str(tmp_path), mode="full"
    )
    provider_state = {
        "anthropic": {
            "blocks": [
                {
                    "type": "thinking",
                    "thinking": "想",
                    "signature": "sig-store",
                }
            ]
        }
    }
    store.append_event(
        session["id"],
        "assistant.message",
        {"text": "", "provider_state": provider_state},
    )

    items, _seq = store.provider_messages_since(session["id"], 0)
    assert any(item.get("provider_state") == provider_state for item in items)

    events = store.list_events(session["id"])
    result = compact_events(events, context_limit=10**9)
    projected = [
        message
        for message in result.messages
        if message.get("role") == "assistant"
        and message.get("provider_state") == provider_state
    ]
    assert projected, "compact_events dropped provider_state from assistant.message"


# ---------------------------------------------------------------------------
# H2: sync-models is restricted to OpenCode Go
# ---------------------------------------------------------------------------


def test_sync_models_rejects_non_go_providers_without_touching_config(
    tmp_path, monkeypatch
):
    called: list = []

    async def fake_list(self, api_key=None):
        called.append(api_key)
        return [], "live"

    monkeypatch.setattr(
        "budian_harness.providers.catalog.ModelCatalog.list_models", fake_list
    )

    cases = [
        ("glm", "openai-chat", "https://open.bigmodel.cn/api/paas/v4", "glm-4.5"),
        ("minimax", "openai-chat", "https://api.minimax.cn/v1", "MiniMax-M4"),
        (
            "minimax-anthropic",
            "anthropic-messages",
            "https://api.minimax.cn/anthropic",
            "claude-minimax",
        ),
    ]

    with TestClient(_app(tmp_path)) as client:
        store = client.app.state.settings_store
        for provider_id, protocol, base_url, model_id in cases:
            store.upsert_provider(
                ProviderConfig(
                    id=provider_id,
                    name=provider_id,
                    protocol=protocol,
                    base_url=base_url,
                    enabled=True,
                    models=[
                        ModelConfig(
                            id=model_id,
                            name=f"Original {model_id}",
                            context=128_000,
                            output=8_192,
                            efforts=["low", "high"],
                            default_effort="high",
                            protocol=protocol,
                        )
                    ],
                    api_key_ref=provider_id,
                ),
                api_key=f"fake-key-{provider_id}",
            )
            before = copy.deepcopy(store.get_provider(provider_id))
            response = client.post(f"/api/providers/{provider_id}/sync-models")
            assert response.status_code == 400
            assert "OpenCode Go" in response.json()["detail"]
            assert store.get_provider(provider_id) == before
        assert called == []


def test_sync_models_go_preset_fallback_only_updates_go(tmp_path, monkeypatch):
    async def fake_list(self, api_key=None):
        return preset_models(), "preset-fallback"

    monkeypatch.setattr(
        "budian_harness.providers.catalog.ModelCatalog.list_models", fake_list
    )

    with TestClient(_app(tmp_path)) as client:
        store = client.app.state.settings_store
        store.upsert_provider(
            _provider(
                "glm",
                base_url="https://open.bigmodel.cn/api/paas/v4",
                models=[_model("glm-4.5")],
            ),
            api_key="fake-key-glm",
        )
        store.upsert_provider(
            store.get_provider("opencode-go"), api_key="fake-key-go"
        )
        before_others = {
            provider.id: copy.deepcopy(provider)
            for provider in store.list_providers()
            if provider.id != "opencode-go"
        }

        response = client.post("/api/providers/opencode-go/sync-models")
        assert response.status_code == 200
        data = response.json()
        assert data["source"] == "preset-fallback"
        assert data["provider"]["id"] == "opencode-go"

        after_others = {
            provider.id: provider
            for provider in store.list_providers()
            if provider.id != "opencode-go"
        }
        assert after_others == before_others

        go_ids = {
            model.id for model in store.get_provider("opencode-go").models
        }
        assert {model["id"] for model in preset_models()} <= go_ids


# ---------------------------------------------------------------------------
# H17: effort_field defaults and persistence
# ---------------------------------------------------------------------------


def test_router_uses_declared_effort_field_and_never_guesses_unknown(tmp_path):
    declared = _provider(
        "declared",
        base_url="https://api.example.com",
        models=[
            _model(
                "declared-model",
                protocol="openai-chat",
                effort_field="reasoning_effort",
            )
        ],
    )
    plain = _provider(
        "plain",
        base_url="https://api.example.com",
        models=[_model("plain-model", protocol="openai-chat")],
    )

    router = _router(tmp_path, [declared, plain])

    declared_route = router.resolve("declared-model")
    assert isinstance(declared_route.adapter, OpenAIChatProvider)
    assert declared_route.adapter.effort_field == "reasoning_effort"

    plain_route = router.resolve("plain-model")
    assert isinstance(plain_route.adapter, OpenAIChatProvider)
    assert plain_route.adapter.effort_field is None


def test_router_known_providers_get_reasoning_effort_automatically(tmp_path):
    providers = default_settings()
    for provider in providers:
        provider.api_key_ref = provider.id
    deepseek = next(p for p in providers if p.id == "deepseek")
    opencode = next(p for p in providers if p.id == "opencode-go")
    assert deepseek.models[0].effort_field == "reasoning_effort"
    glm = next(m for m in opencode.models if m.id == "glm-5.3")
    assert glm.effort_field == "reasoning_effort"

    # A DeepSeek-hosted custom model without a declared field still gets it.
    custom_deepseek = _provider(
        "custom-deepseek",
        base_url="https://api.deepseek.com",
        models=[_model("custom-ds-model", protocol="openai-chat")],
    )
    router = _router(tmp_path, providers + [custom_deepseek])

    deepseek_route = router.resolve("deepseek-flash")
    assert isinstance(deepseek_route.adapter, OpenAIChatProvider)
    assert deepseek_route.adapter.effort_field == "reasoning_effort"

    custom_route = router.resolve("custom-ds-model")
    assert isinstance(custom_route.adapter, OpenAIChatProvider)
    assert custom_route.adapter.effort_field == "reasoning_effort"

    go_route = router.resolve("glm-5.3")
    assert isinstance(go_route.adapter, OpenCodeGoProvider)
    assert go_route.adapter.effort_field == "reasoning_effort"


def test_anthropic_and_responses_keep_protocol_effort_encoding():
    anthropic = AnthropicMessagesProvider(api_key="fake-anthropic-key")
    anthropic_body = anthropic._body(
        ChatRequest(
            model="claude-x",
            messages=[],
            session_id="ses_anthropic_effort",
            effort="high",
        )
    )
    assert anthropic_body["output_config"] == {"effort": "high"}
    assert "reasoning_effort" not in anthropic_body

    responses = OpenAIResponsesProvider(api_key="fake-responses-key")
    responses_body = responses._body(
        ChatRequest(
            model="gpt-x",
            messages=[],
            session_id="ses_responses_effort",
            effort="high",
        )
    )
    assert responses_body["reasoning"] == {"effort": "high"}
    assert "reasoning_effort" not in responses_body


def test_effort_field_roundtrips_through_settings_api(tmp_path):
    data_dir = tmp_path / "data"
    settings = Settings(
        data_dir=data_dir,
        provider="router",
        serve_ui=False,
    )
    with TestClient(create_app(settings, secrets=MemorySecretStore())) as client:
        response = client.put(
            "/api/providers/custom-glm",
            json={
                "name": "Custom GLM",
                "protocol": "openai-chat",
                "base_url": "https://api.example.com",
                "enabled": True,
                "models": [
                    {
                        "id": "custom-model",
                        "name": "Custom Model",
                        "context": 128_000,
                        "output": 8_192,
                        "image": False,
                        "native_search": False,
                        "efforts": ["low", "high"],
                        "default_effort": "high",
                        "protocol": "openai-chat",
                        "effort_field": "reasoning_effort",
                        "enabled": True,
                    }
                ],
                "api_key": "fake-key-h17",
            },
        )
        assert response.status_code == 200
        assert response.json()["models"][0]["effort_field"] == "reasoning_effort"

        listed = client.get("/api/providers").json()["providers"]
        stored = next(p for p in listed if p["id"] == "custom-glm")
        assert stored["models"][0]["effort_field"] == "reasoning_effort"

    reloaded = SettingsStore(
        data_dir / "settings.json", MemorySecretStore()
    )
    model = reloaded.get_provider("custom-glm").models[0]
    assert model.effort_field == "reasoning_effort"


# ---------------------------------------------------------------------------
# M1: tool-result images move to a synthetic user message
# ---------------------------------------------------------------------------


def test_openai_chat_splits_tool_images_into_following_user_message():
    image_url = "data:image/png;base64,AAAA"
    provider = OpenAIChatProvider(api_key="fake-key")
    request = ChatRequest(
        model="m",
        messages=[
            Message(role="user", content="看看截图"),
            Message(
                role="assistant",
                content="",
                tool_calls=[{
                    "id": "call_1",
                    "type": "function",
                    "function": {"name": "screenshot", "arguments": "{}"},
                }],
            ),
            Message(
                role="tool",
                tool_call_id="call_1",
                content=[
                    {"type": "text", "text": "截图如下"},
                    {"type": "image_url", "image_url": {"url": image_url}},
                ],
            ),
        ],
        session_id="ses_m1_chat",
    )

    body = provider._body(request)

    assert [m["role"] for m in body["messages"]] == [
        "user",
        "assistant",
        "tool",
        "user",
    ]
    tool_message = body["messages"][2]
    assert tool_message["tool_call_id"] == "call_1"
    assert tool_message["content"] == "截图如下"

    synthetic = body["messages"][3]
    assert synthetic["role"] == "user"
    assert isinstance(synthetic["content"], list)
    assert synthetic["content"][0]["type"] == "text"
    images = [p for p in synthetic["content"] if p["type"] == "image_url"]
    assert len(images) == 1
    assert images[0]["image_url"]["url"] == image_url


def test_compaction_keeps_tool_result_images_in_content_list(tmp_path):
    image_path = tmp_path / "shot.png"
    image_path.write_bytes(PNG_BYTES)
    events = [
        {
            "id": "evt_user",
            "type": "user.message",
            "seq": 1,
            "data": {"text": "看截图"},
        },
        {
            "id": "evt_assistant",
            "type": "assistant.message",
            "seq": 2,
            "data": {
                "text": "截图",
                "tool_calls": [{
                    "id": "call_1",
                    "type": "function",
                    "function": {"name": "screenshot", "arguments": "{}"},
                }],
            },
        },
        {
            "id": "evt_tool",
            "type": "tool.result",
            "seq": 3,
            "data": {
                "tool_call_id": "call_1",
                "name": "screenshot",
                "content": "图片见下",
                "images": [str(image_path)],
            },
        },
    ]

    result = compact_events(events, context_limit=10**9)

    tool_messages = [
        message for message in result.messages if message.get("role") == "tool"
    ]
    assert len(tool_messages) == 1
    content = tool_messages[0]["content"]
    assert isinstance(content, list)
    assert content[0] == {"type": "text", "text": "图片见下"}
    assert any(
        part.get("type") == "image_url"
        and part["image_url"]["url"].startswith("data:image/png;base64,")
        for part in content
    )


# ---------------------------------------------------------------------------
# M2: Responses error code/message/retryability
# ---------------------------------------------------------------------------


async def _responses_error(event_type: str, event: dict) -> ProviderError:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            content=_sse_bytes([event]),
            headers={"content-type": "text/event-stream"},
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    provider = OpenAIResponsesProvider(api_key="fake-key", client=client)
    request = ChatRequest(model="gpt-6-luna", messages=[], session_id="ses_err")
    with pytest.raises(ProviderError) as caught:
        _ = [chunk async for chunk in provider.stream(request)]
    return caught.value


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("event_type", "event", "expected_message", "retryable"),
    [
        (
            "response.failed",
            {
                "type": "response.failed",
                "code": "rate_limit_exceeded",
                "message": "顶层限流",
            },
            "顶层限流",
            True,
        ),
        (
            "response.failed",
            {
                "type": "response.failed",
                "code": "server_error",
                "message": "服务错误",
            },
            "服务错误",
            True,
        ),
        (
            "response.failed",
            {
                "type": "response.failed",
                "code": "overloaded",
                "message": "过载",
            },
            "过载",
            True,
        ),
        (
            "response.failed",
            {
                "type": "response.failed",
                "code": "invalid_request_error",
                "message": "参数错误",
            },
            "参数错误",
            False,
        ),
        (
            "response.failed",
            {
                "type": "response.failed",
                "response": {
                    "status": "failed",
                    "error": {
                        "code": "rate_limit_exceeded",
                        "message": "嵌套限流",
                    },
                },
            },
            "嵌套限流",
            True,
        ),
        (
            "error",
            {
                "type": "error",
                "code": "server_error",
                "message": "错误事件顶层",
            },
            "错误事件顶层",
            True,
        ),
        (
            "error",
            {
                "type": "error",
                "error": {
                    "type": "invalid_request_error",
                    "message": "错误事件普通错误",
                },
            },
            "错误事件普通错误",
            False,
        ),
    ],
)
async def test_responses_errors_preserve_code_message_and_retryability(
    event_type, event, expected_message, retryable
):
    error = await _responses_error(event_type, event)
    assert str(error) == f"provider error: {expected_message}"
    assert error.retryable is retryable


# ---------------------------------------------------------------------------
# M3/L1: Responses output_text.done, incomplete usage, cached tokens
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_responses_output_text_done_backfills_without_duplication():
    backfill_sse = _sse_bytes([
        {"type": "response.output_text.done", "text": "没有增量"},
        {"type": "response.completed", "response": {}},
    ])
    chunks = [
        chunk
        async for chunk in OpenAIResponsesProvider(
            api_key="fake-key",
            client=httpx.AsyncClient(
                transport=httpx.MockTransport(
                    lambda request: httpx.Response(
                        200,
                        content=backfill_sse,
                        headers={"content-type": "text/event-stream"},
                    )
                )
            ),
        ).stream(
            ChatRequest(model="gpt-6-luna", messages=[], session_id="ses_done1")
        )
    ]
    assert [c.text for c in chunks if c.type == "text"] == ["没有增量"]

    delta_sse = _sse_bytes([
        {
            "type": "response.output_text.delta",
            "item_id": "msg_1",
            "delta": "你",
        },
        {
            "type": "response.output_text.delta",
            "item_id": "msg_1",
            "delta": "好",
        },
        {
            "type": "response.output_text.done",
            "item_id": "msg_1",
            "text": "你好",
        },
        {"type": "response.completed", "response": {}},
    ])
    chunks = [
        chunk
        async for chunk in OpenAIResponsesProvider(
            api_key="fake-key",
            client=httpx.AsyncClient(
                transport=httpx.MockTransport(
                    lambda request: httpx.Response(
                        200,
                        content=delta_sse,
                        headers={"content-type": "text/event-stream"},
                    )
                )
            ),
        ).stream(
            ChatRequest(model="gpt-6-luna", messages=[], session_id="ses_done2")
        )
    ]
    assert [c.text for c in chunks if c.type == "text"] == ["你", "好"]


@pytest.mark.asyncio
async def test_responses_incomplete_emits_usage_and_finish_reason():
    sse = _sse_bytes([
        {
            "type": "response.incomplete",
            "response": {
                "incomplete_details": {"reason": "max_output_tokens"},
                "usage": {
                    "input_tokens": 10,
                    "output_tokens": 4,
                    "total_tokens": 14,
                },
            },
        }
    ])

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200, content=sse, headers={"content-type": "text/event-stream"}
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    provider = OpenAIResponsesProvider(api_key="fake-key", client=client)
    chunks = [
        chunk
        async for chunk in provider.stream(
            ChatRequest(model="gpt-6-luna", messages=[], session_id="ses_incomplete")
        )
    ]

    usage = next(c.usage for c in chunks if c.type == "usage")
    assert usage["prompt_tokens"] == 10
    assert usage["completion_tokens"] == 4
    assert usage["total_tokens"] == 14
    done = chunks[-1]
    assert done.type == "done"
    assert done.finish_reason == "max_output_tokens"


def test_responses_normalize_usage_maps_cached_tokens():
    usage = _normalize_usage({
        "input_tokens": 12,
        "output_tokens": 3,
        "input_tokens_details": {"cached_tokens": 8},
    })
    assert usage["prompt_tokens"] == 12
    assert usage["completion_tokens"] == 3
    assert usage["prompt_tokens_details"]["cached_tokens"] == 8


# ---------------------------------------------------------------------------
# L2: retry only stops after visible content; truncated Anthropic streams retry
# ---------------------------------------------------------------------------


class _FlakyInner:
    name = "flaky-inner"

    def __init__(self, first_chunks: list[Chunk], *, fail_after: bool = True):
        self.first_chunks = first_chunks
        self.fail_after = fail_after
        self.calls = 0

    async def stream(self, request: ChatRequest):
        self.calls += 1
        if self.calls == 1:
            for chunk in self.first_chunks:
                yield chunk
            if self.fail_after:
                raise ProviderError("temporary failure", retryable=True)
            return
        yield Chunk(type="text", text="after-retry")
        yield Chunk(type="done")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "first_chunks",
    [
        [Chunk(type="usage", usage={"prompt_tokens": 1})],
        [Chunk(type="provider_state", provider_state={"anthropic": {"blocks": []}})],
        [
            Chunk(type="usage", usage={"prompt_tokens": 1}),
            Chunk(
                type="provider_state",
                provider_state={"anthropic": {"blocks": []}},
            ),
        ],
    ],
)
async def test_retry_after_non_visible_chunks_only(first_chunks):
    inner = _FlakyInner(first_chunks)
    provider = RetryingProvider(inner, attempts=3, delay=0)
    chunks = [
        chunk
        async for chunk in provider.stream(
            ChatRequest(model="m", messages=[], session_id="ses_retry")
        )
    ]
    assert inner.calls == 2
    # 失败尝试的非可见 chunk 只透传一次，随后成功尝试的文本与 done 顺序到达；
    # 既不能吞掉/重复 usage/provider_state，也不能把它们混进重试后的可见输出。
    expected_types = [c.type for c in first_chunks] + ["text", "done"]
    assert [c.type for c in chunks] == expected_types
    for original, received in zip(first_chunks, chunks):
        assert received == original
    assert chunks[-2].text == "after-retry"
    assert chunks[-1].type == "done"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "visible_chunk",
    [
        Chunk(type="text", text="visible"),
        Chunk(type="reasoning", text="visible-reasoning"),
        Chunk(type="tool_call", tool_call={"index": 0, "id": "call_1"}),
        Chunk(type="done"),
    ],
)
async def test_retry_stops_after_visible_content(visible_chunk):
    inner = _FlakyInner([visible_chunk])
    provider = RetryingProvider(inner, attempts=3, delay=0)
    with pytest.raises(ProviderError):
        _ = [
            chunk
            async for chunk in provider.stream(
                ChatRequest(model="m", messages=[], session_id="ses_retry_visible")
            )
        ]
    assert inner.calls == 1


@pytest.mark.asyncio
async def test_anthropic_truncated_stream_is_retryable_and_retried():
    message_start_only = _sse_bytes([
        {
            "type": "message_start",
            "message": {
                "id": "msg_1",
                "usage": {"input_tokens": 5, "output_tokens": 0},
            },
        }
    ])
    complete = _sse_bytes([
        {
            "type": "message_start",
            "message": {
                "id": "msg_2",
                "usage": {"input_tokens": 5, "output_tokens": 0},
            },
        },
        {
            "type": "content_block_start",
            "index": 0,
            "content_block": {"type": "text", "text": ""},
        },
        {
            "type": "content_block_delta",
            "index": 0,
            "delta": {"type": "text_delta", "text": "重试成功"},
        },
        {"type": "content_block_stop", "index": 0},
        {"type": "message_stop"},
    ])
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        content = message_start_only if len(calls) == 1 else complete
        return httpx.Response(
            200, content=content, headers={"content-type": "text/event-stream"}
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    anthropic = AnthropicMessagesProvider(api_key="fake-key", client=client)
    request = ChatRequest(
        model="claude-haiku-5-5",
        messages=[Message(role="user", content="hi")],
        session_id="ses_truncated",
    )

    # Direct call surfaces a retryable, clearly described error.
    with pytest.raises(ProviderError) as caught:
        _ = [chunk async for chunk in anthropic.stream(request)]
    assert caught.value.retryable is True
    assert str(caught.value) == "Anthropic stream ended before completion"

    calls.clear()
    retrying = RetryingProvider(anthropic, attempts=2, delay=0)
    chunks = [chunk async for chunk in retrying.stream(request)]
    assert len(calls) == 2
    assert "".join(c.text or "" for c in chunks if c.type == "text") == "重试成功"
    assert chunks[-1].type == "done"


# ---------------------------------------------------------------------------
# M4: GLM-5.3 image support across preset, migration, API and frontend
# ---------------------------------------------------------------------------


def test_glm_53_image_capability_in_presets():
    opencode = next(
        provider for provider in default_settings() if provider.id == "opencode-go"
    )
    glm = next(model for model in opencode.models if model.id == "glm-5.3")
    assert glm.image is False
    assert glm.effort_field == "reasoning_effort"

    catalog_glm = next(
        model for model in preset_models() if model["id"] == "glm-5.3"
    )
    assert "image" not in catalog_glm["input_modalities"]
    glm54 = next(model for model in opencode.models if model.id == "glm-5.4")
    assert glm54.image is True
    catalog_glm54 = next(
        model for model in preset_models() if model["id"] == "glm-5.4"
    )
    assert "image" in catalog_glm54["input_modalities"]


def test_settings_migration_updates_glm_53_image_without_touching_enabled(tmp_path):
    settings_path = tmp_path / "settings.json"
    store = SettingsStore(settings_path, MemorySecretStore())
    store.save(default_settings())

    data = json.loads(settings_path.read_text(encoding="utf-8"))
    data["version"] = 2  # pre-v3 settings: no capability sync yet
    for provider in data["providers"]:
        for model in provider["models"]:
            model.pop("effort_field", None)
            if provider["id"] == "opencode-go" and model["id"] == "glm-5.3":
                # 故意写成与 v4 修复相反的值，迁移必须把它纠正回 text-only。
                model["image"] = True
                model["enabled"] = False
            if provider["id"] == "opencode-go" and model["id"] == "glm-5.4":
                model["image"] = False
                model["enabled"] = True
    settings_path.write_text(json.dumps(data), encoding="utf-8")

    migrated = SettingsStore(settings_path, MemorySecretStore())
    assert migrated.migrate_presets() is True

    opencode = next(
        provider for provider in migrated.load() if provider.id == "opencode-go"
    )
    models = {model.id: model for model in opencode.models}
    assert models["glm-5.3"].image is False
    assert models["glm-5.4"].image is True
    assert models["glm-5.3"].enabled is False
    assert models["glm-5.4"].enabled is True
    assert models["glm-5.3"].effort_field == "reasoning_effort"


def test_router_models_api_reports_glm_53_image_modality(tmp_path):
    settings = Settings(
        data_dir=tmp_path / "data",
        provider="router",
        serve_ui=False,
    )
    app = create_app(settings, secrets=MemorySecretStore())
    with TestClient(app) as client:
        payload = client.get("/api/models").json()
        assert payload["source"] == "settings"
        glm = next(
            model for model in payload["models"] if model["id"] == "glm-5.3"
        )
        assert "image" not in glm["input_modalities"]
        assert glm["effort_field"] == "reasoning_effort"


def test_frontend_glm_53_metadata_declares_image():
    app_js = (ROOT / "dist" / "app.js").read_text(encoding="utf-8")
    match = re.search(r"'glm-5\.3'\s*:\s*\{([^}]*)\}", app_js)
    assert match is not None, "opencodeGoModelMetadata['glm-5.3'] not found"
    assert re.search(r"\bimage\s*:\s*false\b", match.group(1))


# ---------------------------------------------------------------------------
# Review follow-ups: tool-result ordering, fallback preservation, empty state,
# text-done aliases, old image compaction, Go effort override, URL migration
# ---------------------------------------------------------------------------


def test_openai_chat_keeps_tool_results_contiguous_before_tool_images():
    image_a = "data:image/png;base64,AAAA"
    image_b = "data:image/png;base64,BBBB"
    provider = OpenAIChatProvider(api_key="fake-key")
    body = provider._body(ChatRequest(
        model="m",
        session_id="ses_multi_tool_images",
        messages=[
            Message(
                role="assistant",
                content="",
                tool_calls=[
                    {
                        "id": "call_1",
                        "type": "function",
                        "function": {"name": "read_image", "arguments": "{}"},
                    },
                    {
                        "id": "call_2",
                        "type": "function",
                        "function": {"name": "read_image", "arguments": "{}"},
                    },
                ],
            ),
            Message(
                role="tool",
                tool_call_id="call_1",
                content=[
                    {"type": "text", "text": "第一张"},
                    {"type": "image_url", "image_url": {"url": image_a}},
                ],
            ),
            Message(
                role="tool",
                tool_call_id="call_2",
                content=[
                    {"type": "text", "text": "第二张"},
                    {"type": "image_url", "image_url": {"url": image_b}},
                ],
            ),
            Message(role="user", content="继续"),
        ],
    ))

    assert [m["role"] for m in body["messages"]] == [
        "assistant",
        "tool",
        "tool",
        "user",
        "user",
    ]
    assert body["messages"][1]["content"] == "第一张"
    assert body["messages"][2]["content"] == "第二张"
    synthetic = body["messages"][3]
    assert synthetic["content"][0]["type"] == "text"
    images = [part for part in synthetic["content"] if part["type"] == "image_url"]
    assert [part["image_url"]["url"] for part in images] == [image_a, image_b]
    assert body["messages"][4]["content"] == "继续"


def test_sync_models_preset_fallback_preserves_existing_custom_fields(
    tmp_path, monkeypatch
):
    async def fake_list(self, api_key=None):
        return preset_models(), "preset-fallback"

    monkeypatch.setattr(
        "budian_harness.providers.catalog.ModelCatalog.list_models", fake_list
    )

    with TestClient(_app(tmp_path)) as client:
        store = client.app.state.settings_store
        go = store.get_provider("opencode-go")
        go.models[0].name = "我改过的名字"
        go.models[0].context = 12345
        go.models[0].enabled = False
        target_id = go.models[0].id
        store.upsert_provider(go, api_key="fake-key-go")

        response = client.post("/api/providers/opencode-go/sync-models")
        assert response.status_code == 200
        assert response.json()["source"] == "preset-fallback"

        saved = store.get_provider("opencode-go")
        model = next(model for model in saved.models if model.id == target_id)
        assert model.name == "我改过的名字"
        assert model.context == 12345
        assert model.enabled is False
        assert {item["id"] for item in preset_models()} <= {
            model.id for model in saved.models
        }


@pytest.mark.asyncio
async def test_anthropic_empty_text_block_does_not_emit_provider_state():
    events = [
        {
            "type": "message_start",
            "message": {
                "id": "msg_empty",
                "usage": {"input_tokens": 3, "output_tokens": 0},
            },
        },
        {
            "type": "content_block_start",
            "index": 0,
            "content_block": {"type": "text", "text": ""},
        },
        {"type": "content_block_stop", "index": 0},
        {"type": "message_stop"},
    ]
    client = httpx.AsyncClient(
        transport=httpx.MockTransport(
            lambda request: httpx.Response(
                200,
                content=_sse_bytes(events),
                headers={"content-type": "text/event-stream"},
            )
        )
    )
    provider = AnthropicMessagesProvider(api_key="fake-key", client=client)
    chunks = [
        chunk
        async for chunk in provider.stream(
            ChatRequest(model="claude-haiku-5-5", messages=[], session_id="ses_empty")
        )
    ]
    assert not any(chunk.type == "provider_state" for chunk in chunks)
    assert chunks[-1].type == "done"


@pytest.mark.asyncio
async def test_responses_text_done_matches_delta_with_different_address_fields():
    def make_sse(delta_fields, done_fields):
        return _sse_bytes([
            {
                "type": "response.output_text.delta",
                **delta_fields,
                "delta": "你",
            },
            {
                "type": "response.output_text.delta",
                **delta_fields,
                "delta": "好",
            },
            {"type": "response.output_text.done", **done_fields, "text": "你好"},
            {"type": "response.completed", "response": {}},
        ])

    cases = [
        (
            {"item_id": "msg_1", "output_index": 0},
            {"item_id": "msg_1"},
        ),
        (
            {"item_id": "msg_1", "output_index": 0, "content_index": 0},
            {"item_id": "msg_1", "content_index": 0},
        ),
    ]
    for index, (delta_fields, done_fields) in enumerate(cases):
        sse = make_sse(delta_fields, done_fields)
        client = httpx.AsyncClient(
            transport=httpx.MockTransport(
                lambda request, body=sse: httpx.Response(
                    200, content=body, headers={"content-type": "text/event-stream"}
                )
            )
        )
        provider = OpenAIResponsesProvider(api_key="fake-key", client=client)
        chunks = [
            chunk
            async for chunk in provider.stream(
                ChatRequest(
                    model="gpt-6-luna", messages=[], session_id=f"ses_alias_{index}"
                )
            )
        ]
        assert [chunk.text for chunk in chunks if chunk.type == "text"] == ["你", "好"]


def test_old_tool_result_images_become_references_and_truncate_text():
    events = [
        {
            "type": "assistant.message",
            "data": {
                "text": "",
                "tool_calls": [
                    {
                        "id": "call_old_image",
                        "type": "function",
                        "function": {"name": "read_image", "arguments": "{}"},
                    }
                ],
            },
        },
        {
            "type": "tool.result",
            "data": {
                "tool_call_id": "call_old_image",
                "content": "STARTMARK" + "x" * 100 + "TAILMARK",
                "images": ["/tmp/old-tool-image.png"],
            },
        },
        {"type": "user.message", "data": {"text": "后续问题"}},
    ]
    messages = _build_messages(
        events, triggered=True, cutoff=2, max_tool_chars=20
    )
    tool = next(message for message in messages if message["role"] == "tool")
    assert isinstance(tool["content"], str)
    assert "TAILMARK" not in tool["content"]
    assert "[Image reference]" in tool["content"]
    assert "/tmp/old-tool-image.png" in tool["content"]
    assert "data:image" not in tool["content"]


def test_router_go_honors_declared_effort_field(tmp_path):
    provider = _provider(
        "go-custom",
        base_url="https://opencode.ai/inference/go",
        models=[
            _model(
                "go-model",
                protocol="openai-chat",
                effort_field="custom_effort",
            )
        ],
    )
    route = _router(tmp_path, [provider]).resolve("go-model")
    assert isinstance(route.adapter, OpenCodeGoProvider)
    assert route.adapter.effort_field == "custom_effort"


def test_settings_migration_recognizes_go_by_base_url(tmp_path):
    settings_path = tmp_path / "settings.json"
    store = SettingsStore(settings_path, MemorySecretStore())
    store.save([
        _provider(
            "my-go",
            base_url="https://opencode.ai/inference/go",
            models=[
                _model(
                    "glm-5.3",
                    image=False,
                    enabled=False,
                    protocol="openai-chat",
                )
            ],
        )
    ])

    data = json.loads(settings_path.read_text(encoding="utf-8"))
    data["version"] = 2
    for provider in data["providers"]:
        for model in provider["models"]:
            model.pop("effort_field", None)
    settings_path.write_text(json.dumps(data), encoding="utf-8")

    migrated = SettingsStore(settings_path, MemorySecretStore())
    assert migrated.migrate_presets() is True
    saved = migrated.load()
    glm = saved[0].models[0]
    assert glm.image is False
    assert glm.enabled is False
    assert glm.effort_field == "reasoning_effort"
