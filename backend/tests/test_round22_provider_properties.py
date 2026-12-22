"""Round 22 provider property regressions (Anthropic stream truncation).

Bug: AnthropicMessagesProvider treated any EOF after visible output as a clean
completion when the stream carried neither ``message_stop`` nor a terminal
``message_delta.stop_reason``.  Chat/Responses raise a retryable
``ProviderError`` for the same truncation, and audit item L2 promises truncated
Anthropic streams are retryable.  The fake completion also dropped the pending
``provider_state`` chunk, losing thinking signatures / tool_use replay data.
"""

from __future__ import annotations

import json
import random

import httpx
import pytest

from budian_harness.providers.anthropic_messages import (
    AnthropicMessagesProvider,
    _normalize_usage,
)
from budian_harness.providers.base import ChatRequest, Message, ProviderError
from budian_harness.providers.retry import RetryingProvider


def _sse(events: list[dict | str]) -> bytes:
    parts: list[str] = []
    for event in events:
        if isinstance(event, str):
            parts.append(f"data: {event}\n\n")
        else:
            parts.append(
                f"event: {event.get('type', 'message')}\n"
                f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
            )
    return "".join(parts).encode("utf-8")


def _transport(payload: bytes):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            content=payload,
            headers={"content-type": "text/event-stream"},
        )

    return httpx.MockTransport(handler)


def _request() -> ChatRequest:
    return ChatRequest(
        model="claude-haiku-5-5",
        messages=[Message(role="user", content="hi")],
        session_id="ses_round22",
    )


async def _collect(events: list[dict | str]):
    chunks = []
    async with httpx.AsyncClient(transport=_transport(_sse(events))) as client:
        provider = AnthropicMessagesProvider(api_key="test-key", client=client)
        try:
            async for chunk in provider.stream(_request()):
                chunks.append(chunk)
        except ProviderError as exc:
            return chunks, exc
    return chunks, None


def _text_delta_stream(*, terminal: str) -> list[dict]:
    events: list[dict] = [
        {
            "type": "message_start",
            "message": {
                "id": "msg_1",
                "usage": {"input_tokens": 10, "output_tokens": 0},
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
            "delta": {"type": "text_delta", "text": "半截"},
        },
        {"type": "content_block_stop", "index": 0},
    ]
    if terminal in {"stop_reason_only", "message_stop"}:
        events.append({
            "type": "message_delta",
            "delta": {"stop_reason": "end_turn"},
            "usage": {"output_tokens": 2},
        })
    if terminal == "message_stop":
        events.append({"type": "message_stop"})
    if terminal == "done_sentinel":
        events.append("[DONE]")
    return events


@pytest.mark.asyncio
async def test_anthropic_truncated_after_visible_text_is_not_clean_completion():
    chunks: list = []
    with pytest.raises(ProviderError) as caught:
        async for chunk in AnthropicMessagesProvider(
            api_key="test-key",
            client=httpx.AsyncClient(
                transport=_transport(_sse(_text_delta_stream(terminal="none")))
            ),
        ).stream(_request()):
            chunks.append(chunk)

    assert caught.value.retryable is True
    assert "ended before completion" in str(caught.value)
    assert "".join(c.text or "" for c in chunks if c.type == "text") == "半截"
    assert not any(c.type == "done" for c in chunks)


@pytest.mark.asyncio
async def test_retry_wrapper_does_not_duplicate_partial_truncated_anthropic_text():
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, content=_sse(_text_delta_stream(terminal="none")))

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handler)
    ) as client:
        provider = RetryingProvider(
            AnthropicMessagesProvider(api_key="test-key", client=client),
            attempts=3,
            delay=0,
        )
        seen = []
        with pytest.raises(ProviderError) as caught:
            async for chunk in provider.stream(_request()):
                seen.append(chunk)

    assert calls == 1
    assert caught.value.retryable is True
    assert [c.text for c in seen if c.type == "text"] == ["半截"]
    assert not any(c.type == "done" for c in seen)


@pytest.mark.asyncio
async def test_anthropic_compat_eof_after_stop_reason_still_completes():
    chunks, error = await _collect(_text_delta_stream(terminal="stop_reason_only"))

    assert error is None
    assert "".join(c.text or "" for c in chunks if c.type == "text") == "半截"
    assert [c.type for c in chunks if c.type == "done"] == ["done"]
    assert chunks[-1].finish_reason == "end_turn"
    state_indices = [
        index for index, chunk in enumerate(chunks) if chunk.type == "provider_state"
    ]
    assert len(state_indices) == 1
    assert state_indices[0] < len(chunks) - 1


CANONICAL_EVENTS: list[dict] = [
    {
        "type": "message_start",
        "message": {
            "id": "msg_1",
            "usage": {"input_tokens": 10, "output_tokens": 0},
        },
    },
    {
        "type": "content_block_start",
        "index": 0,
        "content_block": {"type": "thinking", "thinking": "", "signature": ""},
    },
    {
        "type": "content_block_delta",
        "index": 0,
        "delta": {"type": "thinking_delta", "thinking": "想"},
    },
    {
        "type": "content_block_delta",
        "index": 0,
        "delta": {"type": "signature_delta", "signature": "sig-1"},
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
        "delta": {"type": "input_json_delta", "partial_json": '{"path":"a"}'},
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


def _has_terminal_signal(events: list[dict | str]) -> bool:
    for event in events:
        if event == "[DONE]":
            return True
        if not isinstance(event, dict):
            continue
        if event.get("type") == "message_stop":
            return True
        if event.get("type") == "message_delta":
            delta = event.get("delta")
            if isinstance(delta, dict) and delta.get("stop_reason"):
                return True
    return False


@pytest.mark.asyncio
async def test_anthropic_every_truncation_point_before_terminal_is_honest():
    """Every prefix without a terminal signal must fail; terminal prefixes
    must complete exactly once and still emit provider_state before done."""

    for end in range(len(CANONICAL_EVENTS) + 1):
        events = CANONICAL_EVENTS[:end]
        terminal = _has_terminal_signal(events)
        chunks, error = await _collect(events)

        if terminal:
            assert error is None, f"prefix {end} should complete"
            done = [c for c in chunks if c.type == "done"]
            assert len(done) == 1, f"prefix {end}: {done}"
            assert done[0].finish_reason == "tool_use"
            assert chunks[-1].type == "done"
            state_indices = [
                i for i, c in enumerate(chunks) if c.type == "provider_state"
            ]
            assert len(state_indices) == 1, f"prefix {end}"
            assert state_indices[0] < len(chunks) - 1
            blocks = chunks[state_indices[0]].provider_state["anthropic"]["blocks"]
            assert {"type": "thinking", "thinking": "想", "signature": "sig-1"} in blocks
        else:
            assert error is not None, f"prefix {end} should fail honestly"
            assert error.retryable is True
            assert not any(c.type == "done" for c in chunks), f"prefix {end}"


def _random_stream(rng: random.Random, terminal: str) -> tuple[list[dict | str], str]:
    events: list[dict | str] = [
        {
            "type": "message_start",
            "message": {
                "id": "msg_r",
                "usage": {"input_tokens": rng.randint(1, 50), "output_tokens": 0},
            },
        }
    ]
    block_count = rng.randint(1, 3)
    always_terminal = terminal in {"stop_reason_only", "message_stop", "done_sentinel"}
    for block_index in range(block_count):
        kind = rng.choice(["text", "thinking", "tool"])
        if kind == "text":
            events.append({
                "type": "content_block_start",
                "index": block_index,
                "content_block": {"type": "text", "text": ""},
            })
            for _ in range(rng.randint(1, 3)):
                piece = rng.choice(["甲", "乙", "丙", "丁"])
                events.append({
                    "type": "content_block_delta",
                    "index": block_index,
                    "delta": {"type": "text_delta", "text": piece},
                })
        elif kind == "thinking":
            events.append({
                "type": "content_block_start",
                "index": block_index,
                "content_block": {
                    "type": "thinking",
                    "thinking": "",
                    "signature": "",
                },
            })
            events.append({
                "type": "content_block_delta",
                "index": block_index,
                "delta": {"type": "thinking_delta", "thinking": "思"},
            })
            events.append({
                "type": "content_block_delta",
                "index": block_index,
                "delta": {"type": "signature_delta", "signature": f"sig-{block_index}"},
            })
        else:
            events.append({
                "type": "content_block_start",
                "index": block_index,
                "content_block": {
                    "type": "tool_use",
                    "id": f"toolu_{block_index}",
                    "name": "read_file",
                    "input": {},
                },
            })
            events.append({
                "type": "content_block_delta",
                "index": block_index,
                "delta": {"type": "input_json_delta", "partial_json": "{}"},
            })
        events.append({"type": "content_block_stop", "index": block_index})

    if terminal in {"stop_reason_only", "message_stop", "done_sentinel"}:
        events.append({
            "type": "message_delta",
            "delta": {"stop_reason": "end_turn"},
            "usage": {"output_tokens": rng.randint(1, 20)},
        })
    if terminal == "message_stop":
        events.append({"type": "message_stop"})
    if terminal == "done_sentinel":
        events.append("[DONE]")
    if not always_terminal:
        # Truncate at a randomized point before any terminal signal.
        cut = rng.randint(0, len(events))
        events = events[:cut]

    # Compute expected text from the retained events (the cut may drop blocks).
    kept_expected = "".join(
        event["delta"].get("text", "")
        for event in events
        if isinstance(event, dict)
        and event.get("type") == "content_block_delta"
        and isinstance(event.get("delta"), dict)
    )
    return events, kept_expected


@pytest.mark.asyncio
async def test_randomized_anthropic_stream_termination_property():
    rng = random.Random(20261222)
    terminals = ["none", "stop_reason_only", "message_stop", "done_sentinel"]
    for _ in range(120):
        terminal = rng.choice(terminals)
        events, expected_text = _random_stream(rng, terminal)
        has_terminal = _has_terminal_signal(events)
        chunks, error = await _collect(events)

        assert (
            "".join(c.text or "" for c in chunks if c.type == "text")
            == expected_text
        )
        if not has_terminal:
            assert error is not None
            assert error.retryable is True
            assert not any(c.type == "done" for c in chunks)
            continue

        assert error is None
        done = [c for c in chunks if c.type == "done"]
        assert len(done) == 1
        assert chunks[-1].type == "done"
        state_indices = [i for i, c in enumerate(chunks) if c.type == "provider_state"]
        # Every generated terminal stream carries at least one content block;
        # its replay state must be emitted exactly once before the terminal
        # done chunk (otherwise thinking signatures / tool_use blocks are lost
        # and deletion of the state-yield path would go unnoticed).
        assert len(state_indices) == 1, (terminal, events, chunks)
        assert state_indices[0] < len(chunks) - 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "tail",
    [
        [{"type": "message_stop"}],
        ["[DONE]"],
        ["[DONE]", {"type": "message_stop"}],
        ["[DONE]", "[DONE]"],
        [{"type": "message_stop"}, {"type": "message_stop"}],
    ],
)
async def test_anthropic_duplicate_terminal_events_complete_once(tail):
    events = CANONICAL_EVENTS + tail
    chunks, error = await _collect(events)

    assert error is None
    assert "".join(c.text or "" for c in chunks if c.type == "text") == "完成"
    done = [c for c in chunks if c.type == "done"]
    assert len(done) == 1
    assert done[0].finish_reason == "tool_use"
    assert chunks[-1].type == "done"
    state_indices = [
        index for index, chunk in enumerate(chunks) if chunk.type == "provider_state"
    ]
    assert len(state_indices) == 1
    assert state_indices[0] < len(chunks) - 1


def test_anthropic_normalize_usage_property_is_additive_and_idempotent():
    rng = random.Random(20261223)
    for _ in range(200):
        input_tokens = rng.randint(0, 10_000)
        output_tokens = rng.randint(0, 10_000)
        cache_read = rng.randint(0, 10_000)
        cache_write = rng.randint(0, 10_000)
        usage = {
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "cache_read_input_tokens": cache_read,
            "cache_creation_input_tokens": cache_write,
        }
        normalized = _normalize_usage(usage)
        assert normalized["prompt_tokens"] == input_tokens + cache_read + cache_write
        assert normalized["completion_tokens"] == output_tokens
        assert normalized["total_tokens"] == normalized["prompt_tokens"] + output_tokens
        assert (
            normalized["prompt_tokens_details"]["cached_tokens"] == cache_read
        )
        # Normalizing an already-normalized snapshot must not inflate counters.
        assert _normalize_usage(normalized) == normalized
