from __future__ import annotations

import json

import httpx
import pytest

from budian_harness.providers.anthropic_messages import AnthropicMessagesProvider
from budian_harness.providers.base import ChatRequest, Message, ProviderError
from budian_harness.providers.openai_responses import OpenAIResponsesProvider


ANTHROPIC_SSE = (
    "event: message_start\n"
    'data: {"type":"message_start","message":{"id":"msg_1","usage":'
    '{"input_tokens":5,"output_tokens":0,"cache_read_input_tokens":2}}}\n\n'
    "event: content_block_start\n"
    'data: {"type":"content_block_start","index":0,"content_block":{"type":"text","text":""}}\n\n'
    "event: content_block_delta\n"
    'data: {"type":"content_block_delta","index":0,"delta":'
    '{"type":"thinking_delta","thinking":"内部思考"}}\n\n'
    "event: content_block_delta\n"
    'data: {"type":"content_block_delta","index":0,"delta":'
    '{"type":"text_delta","text":"你"}}\n\n'
    "event: content_block_delta\n"
    'data: {"type":"content_block_delta","index":0,"delta":'
    '{"type":"text_delta","text":"好"}}\n\n'
    "event: message_delta\n"
    'data: {"type":"message_delta","delta":{"stop_reason":"end_turn"},'
    '"usage":{"output_tokens":2}}\n\n'
    "event: message_stop\n"
    'data: {"type":"message_stop"}\n\n'
)


RESPONSES_SSE = (
    "event: response.created\n"
    'data: {"type":"response.created","response":{"id":"resp_1","status":"in_progress"}}\n\n'
    "event: response.output_text.delta\n"
    'data: {"type":"response.output_text.delta","item_id":"msg_1","delta":"你"}\n\n'
    "event: response.output_text.delta\n"
    'data: {"type":"response.output_text.delta","item_id":"msg_1","delta":"好"}\n\n'
    "event: response.completed\n"
    'data: {"type":"response.completed","response":{"id":"resp_1","status":"completed",'
    '"usage":{"input_tokens":4,"output_tokens":2,"total_tokens":6}}}\n\n'
)


@pytest.mark.asyncio
async def test_anthropic_messages_contract_and_sse_parsing():
    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["headers"] = dict(request.headers)
        captured["body"] = json.loads(request.content)
        return httpx.Response(
            200,
            content=ANTHROPIC_SSE.encode(),
            headers={"content-type": "text/event-stream"},
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    provider = AnthropicMessagesProvider(api_key="test-key", client=client)
    request = ChatRequest(
        model="claude-haiku-5-5",
        messages=[
            Message(role="system", content="规则一"),
            Message(role="system", content="规则二"),
            Message(role="user", content="你好"),
        ],
        session_id="ses_abc",
    )

    chunks = [chunk async for chunk in provider.stream(request)]

    assert captured["url"].endswith("/anthropic/v1/messages")
    assert captured["headers"]["x-api-key"] == "test-key"
    assert captured["headers"]["anthropic-version"] == "2023-06-01"
    assert captured["headers"]["content-type"] == "application/json"
    assert captured["headers"]["user-agent"] == "budian-harness/1.0"
    assert captured["headers"]["x-opencode-session"] == "ses_abc"

    assert captured["body"]["model"] == "claude-haiku-5-5"
    assert captured["body"]["max_tokens"] == 4096
    assert captured["body"]["stream"] is True
    assert captured["body"]["system"] == "规则一\n\n规则二"
    assert captured["body"]["messages"] == [{"role": "user", "content": "你好"}]

    assert "".join(c.text or "" for c in chunks if c.type == "text") == "你好"
    assert [c.text for c in chunks if c.type == "reasoning"] == ["内部思考"]

    usage = [c.usage for c in chunks if c.type == "usage"][-1]
    assert usage["prompt_tokens"] == 5
    assert usage["completion_tokens"] == 2
    assert usage["total_tokens"] == 7
    assert usage["cache_read_input_tokens"] == 2

    assert chunks[-1].type == "done"
    assert chunks[-1].finish_reason == "end_turn"


@pytest.mark.asyncio
async def test_anthropic_uses_request_max_tokens():
    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["body"] = json.loads(request.content)
        return httpx.Response(
            200,
            content=b'data: {"type":"message_stop"}\n\n',
            headers={"content-type": "text/event-stream"},
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    provider = AnthropicMessagesProvider(api_key="test-key", client=client)
    request = ChatRequest(
        model="claude-haiku-5-5",
        messages=[Message(role="user", content="hi")],
        session_id="ses_1",
        max_tokens=123,
    )

    chunks = [chunk async for chunk in provider.stream(request)]

    assert captured["body"]["max_tokens"] == 123
    assert chunks[-1].type == "done"


@pytest.mark.asyncio
async def test_anthropic_401_is_not_retryable():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            401,
            content=b'{"type":"error","error":{"type":"authentication_error","message":"bad key"}}',
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    provider = AnthropicMessagesProvider(api_key="bad", client=client)
    request = ChatRequest(model="claude-haiku-5-5", messages=[], session_id="ses_1")

    with pytest.raises(ProviderError) as caught:
        _ = [chunk async for chunk in provider.stream(request)]
    assert caught.value.status_code == 401
    assert caught.value.retryable is False


@pytest.mark.asyncio
async def test_openai_responses_contract_and_sse_parsing():
    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["headers"] = dict(request.headers)
        captured["body"] = json.loads(request.content)
        return httpx.Response(
            200,
            content=RESPONSES_SSE.encode(),
            headers={"content-type": "text/event-stream"},
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    provider = OpenAIResponsesProvider(api_key="test-key", client=client)
    request = ChatRequest(
        model="gpt-6-luna",
        messages=[
            Message(role="system", content="系统规则"),
            Message(role="user", content="你好"),
        ],
        session_id="ses_def",
    )

    chunks = [chunk async for chunk in provider.stream(request)]

    assert captured["url"].endswith("/openai/v1/responses")
    assert captured["headers"]["authorization"] == "Bearer test-key"
    assert captured["headers"]["content-type"] == "application/json"
    assert captured["headers"]["user-agent"] == "budian-harness/1.0"
    assert captured["headers"]["x-opencode-session"] == "ses_def"

    assert captured["body"]["model"] == "gpt-6-luna"
    assert captured["body"]["stream"] is True
    assert captured["body"]["instructions"] == "系统规则"
    assert captured["body"]["input"] == [{"role": "user", "content": "你好"}]

    assert "".join(c.text or "" for c in chunks if c.type == "text") == "你好"

    usage = [c.usage for c in chunks if c.type == "usage"][-1]
    assert usage["input_tokens"] == 4
    assert usage["output_tokens"] == 2
    assert usage["total_tokens"] == 6
    assert usage["prompt_tokens"] == 4
    assert usage["completion_tokens"] == 2

    assert chunks[-1].type == "done"


@pytest.mark.asyncio
async def test_openai_responses_401_is_not_retryable():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, content=b'{"error":{"message":"bad key"}}')

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    provider = OpenAIResponsesProvider(api_key="bad", client=client)
    request = ChatRequest(model="gpt-6-luna", messages=[], session_id="ses_1")

    with pytest.raises(ProviderError) as caught:
        _ = [chunk async for chunk in provider.stream(request)]
    assert caught.value.status_code == 401
    assert caught.value.retryable is False


@pytest.mark.asyncio
async def test_openai_responses_failed_event_raises():
    sse = (
        "event: response.failed\n"
        'data: {"type":"response.failed","response":{"id":"resp_1","status":"failed",'
        '"error":{"message":"boom"}}}\n\n'
    )

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            content=sse.encode(),
            headers={"content-type": "text/event-stream"},
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    provider = OpenAIResponsesProvider(api_key="test-key", client=client)
    request = ChatRequest(model="gpt-6-luna", messages=[], session_id="ses_1")

    with pytest.raises(ProviderError) as caught:
        _ = [chunk async for chunk in provider.stream(request)]
    assert "boom" in str(caught.value)
    assert caught.value.retryable is False
