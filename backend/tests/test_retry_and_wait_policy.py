from __future__ import annotations

import httpx
import pytest

from budian_harness.providers import (
    ChatRequest,
    Chunk,
    OpenAIChatProvider,
    ProviderError,
    RetryingProvider,
)


def _request() -> ChatRequest:
    return ChatRequest(model="glm-5.3", messages=[], session_id="ses_retry")


class _FlakyProvider:
    name = "flaky"

    def __init__(self, failures: int):
        self.failures = failures
        self.models: list[str] = []

    async def stream(self, request: ChatRequest):
        self.models.append(request.model)
        if len(self.models) <= self.failures:
            raise ProviderError("temporary", retryable=True)
        yield Chunk(type="text", text="ok")
        yield Chunk(type="done")


@pytest.mark.asyncio
async def test_retry_uses_the_same_selected_model_five_attempts():
    inner = _FlakyProvider(failures=4)
    provider = RetryingProvider(inner, attempts=5, delay=0)
    chunks = [chunk async for chunk in provider.stream(_request())]
    assert inner.models == ["glm-5.3"] * 5
    assert [chunk.text for chunk in chunks if chunk.type == "text"] == ["ok"]


class _NonRetryableProvider:
    name = "no-retry"

    def __init__(self):
        self.calls = 0

    async def stream(self, request: ChatRequest):
        self.calls += 1
        raise ProviderError("bad key", status_code=401, retryable=False)
        yield  # pragma: no cover


@pytest.mark.asyncio
async def test_non_retryable_model_failure_is_not_retried():
    inner = _NonRetryableProvider()
    provider = RetryingProvider(inner, attempts=5, delay=0)
    with pytest.raises(ProviderError):
        _ = [chunk async for chunk in provider.stream(_request())]
    assert inner.calls == 1


@pytest.mark.asyncio
async def test_keepalive_and_empty_content_deltas_just_wait():
    # DeepSeek documents empty lines / SSE keep-alive comments while a request
    # waits; empty content deltas must be ignored rather than treated as failure.
    stream = (
        ": keep-alive\n\n"
        "\n\n"
        'data: {"choices":[{"delta":{"content":""}}]}\n\n'
        'data: {"choices":[{"delta":{"content":null}}]}\n\n'
        'data: {"choices":[{"delta":{"content":"ok"}}]}\n\n'
        "data: [DONE]\n\n"
    )
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(
            200,
            content=stream.encode(),
            headers={"content-type": "text/event-stream"},
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    inner = OpenAIChatProvider(api_key="test-key", client=client)
    provider = RetryingProvider(inner, attempts=5, delay=0)
    chunks = [chunk async for chunk in provider.stream(_request())]
    assert calls == 1
    assert [chunk.text for chunk in chunks if chunk.type == "text"] == ["ok"]
