from __future__ import annotations

import json

import httpx
import pytest

from budian_harness.providers import (
    ChatRequest,
    Chunk,
    Message,
    MockProvider,
    OpenAIChatProvider,
    ProviderError,
    RetryingProvider,
)
from budian_harness.providers.catalog import (
    normalize_deepseek_model,
    normalize_live_model,
    preset_models,
)


SSE = (
    'data: {"choices":[{"delta":{"content":"你"}}]}\n\n'
    'data: {"choices":[{"delta":{"content":"好"}}]}\n\n'
    'data: {"choices":[],"usage":{"prompt_tokens":3,"completion_tokens":2,"cost":0}}\n\n'
    'data: [DONE]\n\n'
)


@pytest.mark.asyncio
async def test_openai_chat_contract_and_sse_parsing():
    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["headers"] = dict(request.headers)
        captured["body"] = json.loads(request.content)
        return httpx.Response(
            200,
            content=SSE.encode(),
            headers={"content-type": "text/event-stream"},
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    provider = OpenAIChatProvider(api_key="test-key", client=client)
    request = ChatRequest(
        model="kimi-k3.1-pro",
        messages=[Message(role="user", content="你好")],
        session_id="ses_123",
        effort="high",
    )

    chunks = [chunk async for chunk in provider.stream(request)]

    assert captured["url"].endswith("/openai/v1/chat/completions")
    assert captured["headers"]["user-agent"] == "budian-harness/1.0"
    assert captured["headers"]["x-opencode-session"] == "ses_123"
    assert captured["headers"]["authorization"] == "Bearer test-key"
    assert captured["body"]["model"] == "kimi-k3.1-pro"
    assert captured["body"]["stream"] is True
    # Effort is catalog metadata; without an explicit adapter field it must not
    # be guessed into a transport parameter.
    assert "reasoning_effort" not in captured["body"]
    assert "".join(chunk.text or "" for chunk in chunks if chunk.type == "text") == "你好"
    usage = next(chunk.usage for chunk in chunks if chunk.type == "usage")
    assert usage["prompt_tokens"] == 3
    assert chunks[-1].type == "done"


@pytest.mark.asyncio
async def test_openai_chat_reasoning_deltas_are_forwarded():
    """DeepSeek/GLM/Kimi 等会发 reasoning_content，部分兼容层只发 reasoning。"""

    sse = (
        'data: {"choices":[{"delta":{"reasoning_content":"先想"}}]}\n\n'
        'data: {"choices":[{"delta":{"reasoning":"一想"}}]}\n\n'
        'data: {"choices":[{"delta":{"content":"答案"}}]}\n\n'
        'data: {"choices":[],"usage":{"prompt_tokens":2,"completion_tokens":3,'
        '"completion_tokens_details":{"reasoning_tokens":2}}}\n\n'
        'data: [DONE]\n\n'
    )

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=sse.encode())

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    provider = OpenAIChatProvider(api_key="test-key", client=client)
    request = ChatRequest(
        model="deepseek-v4.1-flash",
        messages=[Message(role="user", content="hi")],
        session_id="ses_r",
    )

    chunks = [chunk async for chunk in provider.stream(request)]

    assert "".join(c.text or "" for c in chunks if c.type == "reasoning") == "先想一想"
    assert "".join(c.text or "" for c in chunks if c.type == "text") == "答案"
    usage = next(c.usage for c in chunks if c.type == "usage")
    assert usage["completion_tokens_details"]["reasoning_tokens"] == 2


@pytest.mark.asyncio
async def test_explicit_effort_field_is_forwarded():
    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["body"] = json.loads(request.content)
        return httpx.Response(200, content=SSE.encode())

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    provider = OpenAIChatProvider(
        api_key="test-key", client=client, effort_field="reasoning_effort",
    )
    request = ChatRequest(
        model="deepseek-v4.1-flash",
        messages=[Message(role="user", content="hi")],
        session_id="ses_1",
        effort="max",
    )
    _ = [chunk async for chunk in provider.stream(request)]
    assert captured["body"]["reasoning_effort"] == "max"


@pytest.mark.asyncio
async def test_openai_chat_error_is_not_retryable_for_401():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, content=b'{"error":{"message":"bad key"}}')

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    provider = OpenAIChatProvider(api_key="bad", client=client)
    request = ChatRequest(model="glm-5.3", messages=[], session_id="ses_1")

    with pytest.raises(ProviderError) as caught:
        _ = [chunk async for chunk in provider.stream(request)]
    assert caught.value.status_code == 401
    assert caught.value.retryable is False


@pytest.mark.asyncio
async def test_retry_stops_after_first_emitted_chunk():
    class Flaky:
        name = "flaky"

        def __init__(self):
            self.calls = 0

        async def stream(self, request):
            self.calls += 1
            if self.calls < 3:
                raise ProviderError("temporary", retryable=True)
            yield Chunk(type="text", text="ok")
            yield Chunk(type="done")

    inner = Flaky()
    provider = RetryingProvider(inner, attempts=5, delay=0)
    chunks = [chunk async for chunk in provider.stream(
        ChatRequest(model="m", messages=[], session_id="ses_1")
    )]
    assert inner.calls == 3
    assert chunks[0].text == "ok"

    class Partial:
        name = "partial"

        def __init__(self) -> None:
            self.calls = 0

        async def stream(self, request):
            self.calls += 1
            yield Chunk(type="text", text="half")
            raise ProviderError("late failure", retryable=True)

    partial = Partial()
    seen = []
    with pytest.raises(ProviderError):
        async for chunk in RetryingProvider(partial, delay=0).stream(
            ChatRequest(model="m", messages=[], session_id="ses_1")
        ):
            seen.append(chunk)
    assert partial.calls == 1
    assert [chunk.text for chunk in seen if chunk.type == "text"] == ["half"]


@pytest.mark.asyncio
async def test_mock_provider_streams_text_and_usage():
    provider = MockProvider(text="你好，世界")
    chunks = [chunk async for chunk in provider.stream(
        ChatRequest(model="mock", messages=[Message(role="user", content="hi")], session_id="ses_1")
    )]
    assert "".join(chunk.text or "" for chunk in chunks if chunk.type == "text") == "你好，世界"
    assert any(chunk.type == "usage" for chunk in chunks)
    assert chunks[-1].type == "done"


def test_catalog_presets_match_the_handoff():
    models = {model["id"]: model for model in preset_models()}
    assert set(models) == {
        "deepseek-v4.1-flash",
        "glm-5.3",
        "kimi-k3.1-pro",
        "minimax-m4",
        "glm-5.4",
        "claude-haiku-5-5",
        "gpt-6-luna",
    }
    assert models["kimi-k3.1-pro"]["context"] == 1_048_576
    assert models["claude-haiku-5-5"]["protocol"] == "messages"
    assert models["gpt-6-luna"]["efforts"][0] == "none"


def test_normalize_live_catalog_record():
    record = {
        "id": "kimi-k3.1-pro",
        "name": "Kimi K3.1 Pro",
        "limit": {"context": 1048576, "output": 1048576},
        "modalities": {"input": ["text", "image"]},
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {"supported": True, "effort": ["low", "high", "max"]},
        },
        "api": {"chat-completions": {"base_url": "https://opencode.ai/inference/go/openai/v1"}},
    }
    normalized = normalize_live_model(record)
    assert normalized["protocol"] == "chat-completions"
    assert normalized["base_url"] == "https://opencode.ai/inference/go/openai/v1"
    assert normalized["efforts"] == ["low", "high", "max"]


def test_deepseek_catalog_normalization():
    record = {
        "id": "deepseek-flash",
        "name": "DeepSeek-V4.1-Flash",
        "context_window": 1048576,
        "max_output_tokens": 393216,
        "input_modalities": ["text", "image"],
        "effort": {"supported_levels": ["low", "high", "max"], "default_level": "high"},
    }
    normalized = normalize_deepseek_model(record)
    assert normalized["provider"] == "deepseek"
    assert normalized["base_url"] == "https://api.deepseek.com"
    assert normalized["context"] == 1048576
    assert normalized["efforts"] == ["low", "high", "max"]
    assert normalized["default_effort"] == "high"


@pytest.mark.asyncio
async def test_deepseek_adapter_sends_thinking_and_reasoning_effort():
    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["body"] = json.loads(request.content)
        return httpx.Response(200, content=SSE.encode())

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    provider = OpenAIChatProvider(
        api_key="test-key",
        base_url="https://api.deepseek.com",
        chat_path="/chat/completions",
        effort_field="reasoning_effort",
        extra_body={"thinking": {"type": "enabled"}},
        client=client,
    )
    request = ChatRequest(
        model="deepseek-flash",
        messages=[Message(role="user", content="你好")],
        session_id="ses_1",
        effort="max",
    )
    _ = [chunk async for chunk in provider.stream(request)]
    assert captured["url"] == "https://api.deepseek.com/chat/completions"
    assert captured["body"]["model"] == "deepseek-flash"
    assert captured["body"]["reasoning_effort"] == "max"
    assert captured["body"]["thinking"] == {"type": "enabled"}


def test_opencode_go_provider_forwards_reasoning_effort():
    from budian_harness.app import make_provider
    from budian_harness.config import Settings

    provider = make_provider(Settings(provider="opencode-go", opencode_api_key="test-key"))
    assert provider.inner.effort_field == "reasoning_effort"


@pytest.mark.asyncio
async def test_retry_error_without_detail_has_no_trailing_colon():
    """传输异常自身没有消息时，运行失败文案不应以空冒号结尾。"""
    import httpx

    class Offline:
        name = "offline"

        async def stream(self, request):
            raise httpx.ConnectError("")
            yield  # pragma: no cover

    provider = RetryingProvider(Offline(), attempts=1, delay=0)
    with pytest.raises(ProviderError) as caught:
        _ = [chunk async for chunk in provider.stream(
            ChatRequest(model="m", messages=[], session_id="ses_1")
        )]
    assert str(caught.value) == "network error after 1 attempt(s)"
