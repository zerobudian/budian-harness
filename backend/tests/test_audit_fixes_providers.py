"""Regression tests for provider/MCP/path-policy audit fixes."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import httpx
import pytest

from budian_harness.mcp import MCPManager
from budian_harness.path_policy import (
    is_in_data_read_dir,
    is_pseudo_fs,
    is_under_data_dir,
)
from budian_harness.prewarm import CachePrewarmer
from budian_harness.providers.anthropic_messages import AnthropicMessagesProvider
from budian_harness.providers.base import ChatRequest, ProviderError
from budian_harness.providers.effort import is_opencode_go_base_url
from budian_harness.providers.openai_chat import OpenAIChatProvider
from budian_harness.providers.openai_responses import OpenAIResponsesProvider
from budian_harness.providers.retry import RetryingProvider


def _request(model: str = "m", session_id: str = "ses_test") -> ChatRequest:
    return ChatRequest(model=model, messages=[], session_id=session_id)


def _client(handler) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def _sse(events: list[dict | str]) -> bytes:
    lines = []
    for event in events:
        if isinstance(event, str):
            lines.append(f"data: {event}\n\n")
        else:
            lines.append(f"data: {json.dumps(event, ensure_ascii=False)}\n\n")
    return "".join(lines).encode("utf-8")


@pytest.mark.asyncio
async def test_openai_chat_truncated_stream_raises_retryable_and_retries():
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            # No finish_reason and no [DONE]: the upstream closed mid-stream
            # before any visible content.
            return httpx.Response(
                200,
                content=_sse([{"choices": []}]),
                headers={"content-type": "text/event-stream"},
            )
        return httpx.Response(
            200,
            content=_sse([
                {"choices": [{"delta": {"content": "complete"}}]},
                "[DONE]",
            ]),
            headers={"content-type": "text/event-stream"},
        )

    async with _client(handler) as client:
        provider = OpenAIChatProvider(api_key="k", client=client)
        retrying = RetryingProvider(provider, attempts=3, delay=0)
        chunks = [chunk async for chunk in retrying.stream(_request())]

    assert calls == 2
    assert "".join(c.text or "" for c in chunks if c.type == "text") == "complete"
    assert chunks[-1].type == "done"


@pytest.mark.asyncio
async def test_openai_chat_truncated_stream_after_partial_output_is_not_retried():
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(
            200,
            content=_sse([{"choices": [{"delta": {"content": "half"}}]}]),
            headers={"content-type": "text/event-stream"},
        )

    async with _client(handler) as client:
        provider = OpenAIChatProvider(api_key="k", client=client)
        retrying = RetryingProvider(provider, attempts=3, delay=0)
        seen = []
        with pytest.raises(ProviderError) as caught:
            async for chunk in retrying.stream(_request()):
                seen.append(chunk)

    assert calls == 1
    assert caught.value.retryable is True
    assert "stream ended before completion" in str(caught.value)
    assert "".join(c.text or "" for c in seen if c.type == "text") == "half"
    assert not any(c.type == "done" for c in seen)


@pytest.mark.asyncio
async def test_openai_chat_accepts_eof_after_finish_reason_with_usage_before_done():
    sse = _sse([
        {"choices": [{"delta": {"content": "tail"}, "finish_reason": "stop"}]},
        {"choices": [], "usage": {"prompt_tokens": 4, "completion_tokens": 2}},
    ])

    async with _client(lambda request: httpx.Response(200, content=sse)) as client:
        provider = OpenAIChatProvider(api_key="k", client=client)
        chunks = [chunk async for chunk in provider.stream(_request())]

    assert [c.type for c in chunks] == ["text", "usage", "done"]
    assert chunks[0].text == "tail"
    assert chunks[1].usage["prompt_tokens"] == 4
    assert chunks[-1].finish_reason == "stop"


@pytest.mark.asyncio
async def test_openai_chat_single_done_after_same_chunk_content_and_usage_tail():
    sse = _sse([
        {
            "choices": [{
                "delta": {
                    "reasoning_content": "think",
                    "content": "final-text",
                    "tool_calls": [{
                        "index": 0,
                        "id": "call_1",
                        "type": "function",
                        "function": {"name": "read_file", "arguments": "{}"},
                    }],
                },
                "finish_reason": "tool_calls",
            }]
        },
        {"choices": [], "usage": {"prompt_tokens": 5, "completion_tokens": 3}},
        "[DONE]",
    ])

    async with _client(lambda request: httpx.Response(200, content=sse)) as client:
        provider = OpenAIChatProvider(api_key="k", client=client)
        chunks = [chunk async for chunk in provider.stream(_request())]

    assert [c.type for c in chunks] == [
        "reasoning",
        "text",
        "tool_call",
        "usage",
        "done",
    ]
    assert [c.type for c in chunks if c.type == "done"] == ["done"]
    assert chunks[-1].finish_reason == "tool_calls"


@pytest.mark.asyncio
async def test_openai_responses_truncated_stream_raises_retryable_and_retries():
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            return httpx.Response(
                200,
                content=_sse([{"type": "response.created", "response": {"id": "r1"}}]),
                headers={"content-type": "text/event-stream"},
            )
        return httpx.Response(
            200,
            content=_sse([
                {"type": "response.output_text.delta", "delta": "complete"},
                {"type": "response.completed", "response": {}},
            ]),
            headers={"content-type": "text/event-stream"},
        )

    async with _client(handler) as client:
        provider = OpenAIResponsesProvider(api_key="k", client=client)
        retrying = RetryingProvider(provider, attempts=3, delay=0)
        chunks = [chunk async for chunk in retrying.stream(_request("gpt-6-luna"))]

    assert calls == 2
    assert "".join(c.text or "" for c in chunks if c.type == "text") == "complete"
    assert chunks[-1].type == "done"


@pytest.mark.asyncio
async def test_openai_responses_truncated_after_partial_output_is_not_retried():
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(
            200,
            content=_sse([{"type": "response.output_text.delta", "delta": "half"}]),
            headers={"content-type": "text/event-stream"},
        )

    async with _client(handler) as client:
        provider = OpenAIResponsesProvider(api_key="k", client=client)
        retrying = RetryingProvider(provider, attempts=3, delay=0)
        seen = []
        with pytest.raises(ProviderError) as caught:
            async for chunk in retrying.stream(_request("gpt-6-luna")):
                seen.append(chunk)

    assert calls == 1
    assert caught.value.retryable is True
    assert "stream ended before completion" in str(caught.value)
    assert "".join(c.text or "" for c in seen if c.type == "text") == "half"
    assert not any(c.type == "done" for c in seen)


@pytest.mark.asyncio
async def test_openai_responses_message_item_done_without_deltas_emits_text():
    sse = _sse([
        {
            "type": "response.output_item.done",
            "output_index": 0,
            "item": {
                "type": "message",
                "id": "msg_final",
                "role": "assistant",
                "content": [{"type": "output_text", "text": "完整回复"}],
            },
        },
        {"type": "response.completed", "response": {}},
    ])

    async with _client(lambda request: httpx.Response(200, content=sse)) as client:
        provider = OpenAIResponsesProvider(api_key="k", client=client)
        chunks = [chunk async for chunk in provider.stream(_request("gpt-6-luna"))]

    assert [c.text for c in chunks if c.type == "text"] == ["完整回复"]
    assert chunks[-1].type == "done"


@pytest.mark.asyncio
async def test_openai_responses_normal_stream_delivers_final_text_once():
    sse = _sse([
        {"type": "response.output_text.delta", "item_id": "msg_1", "output_index": 0, "delta": "你"},
        {"type": "response.output_text.delta", "item_id": "msg_1", "output_index": 0, "delta": "好"},
        {"type": "response.output_text.done", "item_id": "msg_1", "output_index": 0, "text": "你好"},
        {
            "type": "response.output_item.done",
            "output_index": 0,
            "item": {
                "type": "message",
                "id": "msg_1",
                "role": "assistant",
                "content": [{"type": "output_text", "text": "你好"}],
            },
        },
        {"type": "response.completed", "response": {}},
    ])

    async with _client(lambda request: httpx.Response(200, content=sse)) as client:
        provider = OpenAIResponsesProvider(api_key="k", client=client)
        chunks = [chunk async for chunk in provider.stream(_request("gpt-6-luna"))]

    assert [c.text for c in chunks if c.type == "text"] == ["你", "好"]


@pytest.mark.asyncio
async def test_openai_responses_divergent_output_text_done_is_not_dropped():
    sse = _sse([
        {"type": "response.output_text.delta", "item_id": "msg_1", "delta": "ab"},
        {"type": "response.output_text.done", "item_id": "msg_1", "text": "aXc"},
        {"type": "response.completed", "response": {}},
    ])

    async with _client(lambda request: httpx.Response(200, content=sse)) as client:
        provider = OpenAIResponsesProvider(api_key="k", client=client)
        chunks = [chunk async for chunk in provider.stream(_request("gpt-6-luna"))]

    text_chunks = [c.text for c in chunks if c.type == "text"]
    assert text_chunks == ["ab", "Xc"]
    assert "".join(text_chunks) == "abXc"


@pytest.mark.asyncio
async def test_prewarm_does_not_double_count_anthropic_cumulative_usage():
    sse = _sse([
        {
            "type": "message_start",
            "message": {
                "id": "msg_1",
                "usage": {
                    "input_tokens": 5,
                    "output_tokens": 0,
                    "cache_read_input_tokens": 2,
                },
            },
        },
        {
            "type": "content_block_delta",
            "index": 0,
            "delta": {"type": "text_delta", "text": "ok"},
        },
        {
            "type": "message_delta",
            "delta": {"stop_reason": "end_turn"},
            "usage": {"output_tokens": 2},
        },
        {"type": "message_stop"},
    ])

    async with _client(lambda request: httpx.Response(200, content=sse)) as client:
        provider = AnthropicMessagesProvider(api_key="k", client=client)
        chunks = [
            chunk
            async for chunk in provider.stream(_request("claude-haiku-5-5"))
        ]
        # Provider usage shape is preserved: both cumulative snapshots remain.
        usage_chunks = [c.usage for c in chunks if c.type == "usage"]
        assert len(usage_chunks) == 2
        assert usage_chunks[-1]["prompt_tokens"] == 7
        assert usage_chunks[-1]["completion_tokens"] == 2

        prewarmer = CachePrewarmer(object())
        await prewarmer._consume(provider, _request("claude-haiku-5-5"))

    stats = prewarmer.stats()
    assert stats["prompt_tokens"] == 7
    assert stats["cache_hit_tokens"] == 2


def test_path_policy_handles_symlink_loop_and_nul_without_raising(tmp_path: Path):
    a = tmp_path / "a"
    b = tmp_path / "b"
    a.symlink_to(b)
    b.symlink_to(a)

    data = tmp_path / "data"
    uploads = data / "uploads"
    uploads.mkdir(parents=True)
    (data / "tool-outputs").mkdir()
    ok_file = uploads / "ok.txt"
    ok_file.write_text("ok", encoding="utf-8")
    assert is_in_data_read_dir(ok_file, data) is True
    assert is_under_data_dir(ok_file, data) is True
    assert is_pseudo_fs(ok_file) is False

    loop_data = tmp_path / "loop_data"
    loop_data.mkdir()
    (loop_data / "uploads").symlink_to(loop_data / "uploads")

    for path in (a, str(tmp_path / "bad\x00name"), loop_data / "uploads" / "x"):
        assert isinstance(is_pseudo_fs(path), bool)
        assert isinstance(is_under_data_dir(path, data), bool)
        assert isinstance(is_in_data_read_dir(path, data), bool)
    # A symlink loop in the data read subdirectory is denied deterministically.
    assert is_in_data_read_dir(tmp_path / "x", loop_data) is False


@pytest.mark.asyncio
async def test_mcp_server_request_with_colliding_id_does_not_resolve_pending(tmp_path: Path):
    server = tmp_path / "collide_server.py"
    server.write_text(
        '''#!/usr/bin/env python3
import json, sys

def send(obj):
    sys.stdout.write(json.dumps(obj) + "\\n")
    sys.stdout.flush()

for line in sys.stdin:
    line = line.strip()
    if not line:
        continue
    msg = json.loads(line)
    method = msg.get("method")
    if method == "initialize":
        # Server-initiated request whose id collides with the pending client id.
        send({"jsonrpc": "2.0", "id": msg["id"], "method": "ping", "params": {}})
        send({"jsonrpc": "2.0", "id": msg["id"], "result": {
            "protocolVersion": "2024-11-05",
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "collide", "version": "1"},
        }})
    elif method == "tools/call":
        send({"jsonrpc": "2.0", "id": msg["id"], "method": "ping", "params": {}})
        send({"jsonrpc": "2.0", "id": msg["id"], "result": {
            "content": [{"type": "text", "text": "echo:ok"}],
        }})
''',
        encoding="utf-8",
    )
    (tmp_path / "mcp_servers.json").write_text(
        json.dumps({"servers": {"collide": {"command": "python3", "args": [str(server)]}}}),
        encoding="utf-8",
    )
    manager = MCPManager(tmp_path)
    try:
        result = await asyncio.wait_for(
            manager.client("collide").call_tool("echo", {"text": "ok"}),
            timeout=10,
        )
        assert result["content"][0]["text"] == "echo:ok"
    finally:
        await manager.close()


@pytest.mark.parametrize(
    "factory",
    [OpenAIChatProvider, OpenAIResponsesProvider, AnthropicMessagesProvider],
)
def test_opencode_session_header_only_for_official_opencode_endpoint(factory):
    def headers(base_url: str) -> dict[str, str]:
        return factory(api_key="k", base_url=base_url)._headers("ses_1")

    for official in (
        "https://opencode.ai/inference/go",
        "https://opencode.ai/inference/go/",
        "https://opencode.ai/inference/go/openai/v1",
        "https://opencode.ai/inference/go/anthropic/v1",
    ):
        assert headers(official).get("x-opencode-session") == "ses_1", official

    for lookalike in (
        "https://evil-opencode.ai/inference/go",
        "https://opencode.ai.evil.example/inference/go",
        "https://evil.example/opencode.ai/inference/go",
        "https://opencode.ai@evil.example/inference/go",
        "https://evil.example/?next=https://opencode.ai/inference/go",
        "https://opencode.ai/other",
        "https://opencode.ai/inference/goevil",
        "http://opencode.ai/inference/go",
    ):
        assert "x-opencode-session" not in headers(lookalike), lookalike


def test_is_opencode_go_base_url_requires_exact_official_host_and_path():
    assert is_opencode_go_base_url("https://opencode.ai/inference/go") is True
    assert is_opencode_go_base_url("https://opencode.ai/inference/go/openai/v1") is True
    assert is_opencode_go_base_url("https://evil-opencode.ai/inference/go") is False
    assert is_opencode_go_base_url("https://opencode.ai/inference/goevil") is False
    assert is_opencode_go_base_url("http://opencode.ai/inference/go") is False
