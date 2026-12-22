"""Round 23 provider property regressions.

Two wire-contract defects:

* OpenAI Chat SSE ``error`` events were always raised as non-retryable, even
  for rate-limit / overload / server errors, while HTTP 429/5xx and the
  Responses/Anthropic adapters retry them.
* ``ChatRequest.tool_choice`` was dropped when tools were supplied via
  ``tool_ir`` (OpenAI Chat/Responses), and the Anthropic adapter ignored
  ``tool_choice`` entirely.  Anthropic also required legacy ``request.tools``
  before rendering ``tool_ir``.
"""

from __future__ import annotations

import copy
import json
import random

import httpx
import pytest

from budian_harness.providers.anthropic_messages import (
    AnthropicMessagesProvider,
    _anthropic_tool_choice,
)
from budian_harness.providers.base import ChatRequest, Message, ProviderError
from budian_harness.providers.openai_chat import (
    OpenAIChatProvider,
    _chat_error_is_retryable,
)
from budian_harness.providers.openai_responses import (
    OpenAIResponsesProvider,
    _responses_error_details,
)
from budian_harness.providers.retry import RetryingProvider
from budian_harness.tool_ir import ToolIR


def _sse(events: list[dict | str]) -> bytes:
    parts: list[str] = []
    for event in events:
        if isinstance(event, str):
            parts.append(f"data: {event}\n\n")
        else:
            parts.append(f"data: {json.dumps(event, ensure_ascii=False)}\n\n")
    return "".join(parts).encode("utf-8")


def _transport(payload: bytes):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            content=payload,
            headers={"content-type": "text/event-stream"},
        )

    return httpx.MockTransport(handler)


def _chat_request(**kwargs) -> ChatRequest:
    return ChatRequest(
        model="deepseek-flash",
        messages=[Message(role="user", content="hi")],
        session_id="ses_round23",
        **kwargs,
    )


def _tool_ir(count: int, offset: int = 0) -> list[ToolIR]:
    return [
        ToolIR(
            name=f"tool_{offset + i}",
            description=f"tool {offset + i}",
            parameters={
                "type": "object",
                "properties": {"arg": {"type": "string"}},
                "required": ["arg"],
            },
        )
        for i in range(count)
    ]


def _legacy_tools(irs: list[ToolIR]) -> list[dict]:
    return [tool.as_openai() for tool in irs]


def _expected_anthropic_tool_choice(choice) -> dict | None:
    """Independent expected wire mapping (not calling the production helper)."""

    if choice is None:
        return None
    if choice == "auto":
        return {"type": "auto"}
    if choice == "none":
        return {"type": "none"}
    if choice in {"any", "required"}:
        return {"type": "any"}
    return {"type": "tool", "name": choice}


# ---------------------------------------------------------------------------
# Chat SSE error retryability
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("event", "expected_message", "retryable"),
    [
        (
            {"error": {"type": "server_error", "message": "boom"}},
            "boom",
            True,
        ),
        (
            {
                "error": {
                    "type": "rate_limit_error",
                    "code": "rate_limit_exceeded",
                    "message": "slow down",
                }
            },
            "slow down",
            True,
        ),
        (
            {"error": {"type": "overloaded_error", "message": "busy"}},
            "busy",
            True,
        ),
        (
            {"error": {"type": "invalid_request_error", "message": "bad"}},
            "bad",
            False,
        ),
        (
            {
                "error": {
                    "type": "invalid_request_error",
                    "message": "retry anyway",
                    "retryable": True,
                }
            },
            "retry anyway",
            True,
        ),
        (
            {
                "error": {
                    "type": "server_error",
                    "message": "do not retry",
                    "retryable": False,
                }
            },
            "do not retry",
            False,
        ),
        (
            {"error": {"message": "status 503", "status": 503}},
            "status 503",
            True,
        ),
        (
            {"error": {"message": "Rate limit reached for requests"}},
            "Rate limit reached for requests",
            True,
        ),
        (
            {"error": {"message": "Request timed out"}},
            "Request timed out",
            True,
        ),
        (
            {"error": {"code": 502, "message": "bad gateway"}},
            "bad gateway",
            True,
        ),
        (
            {"error": {"status": "503", "message": "service unavailable"}},
            "service unavailable",
            True,
        ),
        (
            {
                "error": {
                    "status": 503,
                    "message": "override to false",
                    "retryable": False,
                }
            },
            "override to false",
            False,
        ),
        (
            {
                "error": {
                    "status": 400,
                    "message": "invalid request",
                }
            },
            "invalid request",
            False,
        ),
        (
            {"error": "temporarily unavailable"},
            "temporarily unavailable",
            True,
        ),
        (
            {"error": {"type": "insufficient_quota", "message": "no quota"}},
            "no quota",
            False,
        ),
    ],
)
async def test_openai_chat_sse_error_retryability(
    event, expected_message, retryable
):
    async with httpx.AsyncClient(
        transport=_transport(_sse([event]))
    ) as client:
        provider = OpenAIChatProvider(api_key="k", client=client)
        with pytest.raises(ProviderError) as caught:
            _ = [chunk async for chunk in provider.stream(_chat_request())]

    assert str(caught.value) == f"provider error: {expected_message}"
    assert caught.value.retryable is retryable


def test_openai_chat_retryability_uses_event_message_and_ignores_generic_label():
    assert _chat_error_is_retryable(
        {"type": "error"},
        {"message": "Request timed out"},
    ) is True
    assert _chat_error_is_retryable(
        {"type": "error"},
        {"message": "invalid request"},
    ) is False
    assert _chat_error_is_retryable(
        {"type": "invalid_request_error"},
        {"message": "Rate limit reached"},
    ) is False


@pytest.mark.asyncio
async def test_openai_chat_retries_sse_server_error_before_visible_output():
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            payload = _sse([
                {"error": {"type": "server_error", "message": "overloaded"}}
            ])
        else:
            payload = _sse([
                {"choices": [{"delta": {"content": "完成"}}]},
                "[DONE]",
            ])
        return httpx.Response(
            200,
            content=payload,
            headers={"content-type": "text/event-stream"},
        )

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handler)
    ) as client:
        provider = RetryingProvider(
            OpenAIChatProvider(api_key="k", client=client),
            attempts=3,
            delay=0,
        )
        chunks = [chunk async for chunk in provider.stream(_chat_request())]

    assert calls == 2
    assert "".join(c.text or "" for c in chunks if c.type == "text") == "完成"
    assert [c.type for c in chunks if c.type == "done"] == ["done"]


@pytest.mark.asyncio
async def test_openai_chat_does_not_retry_non_retryable_sse_error():
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(
            200,
            content=_sse([
                {"error": {"type": "invalid_request_error", "message": "bad"}}
            ]),
            headers={"content-type": "text/event-stream"},
        )

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handler)
    ) as client:
        provider = RetryingProvider(
            OpenAIChatProvider(api_key="k", client=client),
            attempts=3,
            delay=0,
        )
        with pytest.raises(ProviderError) as caught:
            _ = [chunk async for chunk in provider.stream(_chat_request())]

    assert calls == 1
    assert caught.value.retryable is False


@pytest.mark.asyncio
async def test_openai_chat_does_not_retry_retryable_error_after_visible_text():
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(
            200,
            content=_sse([
                {"choices": [{"delta": {"content": "半截"}}]},
                {"error": {"type": "server_error", "message": "later failure"}},
            ]),
            headers={"content-type": "text/event-stream"},
        )

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handler)
    ) as client:
        provider = RetryingProvider(
            OpenAIChatProvider(api_key="k", client=client),
            attempts=3,
            delay=0,
        )
        seen = []
        with pytest.raises(ProviderError) as caught:
            async for chunk in provider.stream(_chat_request()):
                seen.append(chunk)

    assert calls == 1
    assert caught.value.retryable is True
    assert [c.text for c in seen if c.type == "text"] == ["半截"]
    assert not any(c.type == "done" for c in seen)


def test_chat_and_responses_classify_random_errors_identically():
    rng = random.Random(20261222)
    codes = [
        None,
        "rate_limit_exceeded",
        "server_error",
        "invalid_request_error",
        "overloaded",
        "insufficient_quota",
        "api_error",
        "timeout",
        "temporarily_unavailable",
        "unknown",
    ]
    types = [
        None,
        "rate_limit_error",
        "server_error",
        "invalid_request_error",
        "overloaded_error",
        "insufficient_quota",
        "api_error",
        "timeout",
        "bad_request",
    ]
    statuses = [None, 400, 401, 403, 404, 422, 429, 500, 502, 503, 504]
    retryables = [None, True, False]

    for _ in range(400):
        error: dict = {}
        for key, choices in (
            ("code", codes),
            ("type", types),
            ("status", statuses),
            ("retryable", retryables),
        ):
            value = rng.choice(choices)
            if value is not None:
                error[key] = value
        if rng.random() < 0.5:
            error["message"] = rng.choice(["boom", "bad", "slow down"])
        if rng.random() < 0.15:
            error = rng.choice(
                [
                    "temporarily unavailable",
                    "rate_limit exceeded",
                    "invalid request",
                ]
            )

        chat_event = {"error": error}
        chat_retryable = _chat_error_is_retryable(error, chat_event)

        responses_event = {"type": "error", "error": error}
        responses_retryable = _responses_error_details(responses_event)[3]

        assert chat_retryable is responses_retryable, (
            error,
            chat_retryable,
            responses_retryable,
        )
        if isinstance(error, dict):
            explicit = error.get("retryable")
            if isinstance(explicit, bool):
                assert chat_retryable is explicit
            elif isinstance(error.get("status"), int) and (
                error["status"] == 429 or error["status"] >= 500
            ):
                assert chat_retryable is True
            else:
                markers = [
                    str(error.get(k) or "")
                    for k in ("code", "type")
                ]
                expected = any(
                    marker in f"{markers[0]} {markers[1]}".lower()
                    for marker in (
                        "rate_limit",
                        "overloaded",
                        "server_error",
                        "internal_error",
                        "api_error",
                        "timeout",
                        "temporar",
                        "unavailable",
                    )
                )
                assert chat_retryable is expected


# ---------------------------------------------------------------------------
# tool_choice / tool_ir forwarding
# ---------------------------------------------------------------------------


def test_openai_chat_forwards_tool_choice_with_tool_ir():
    provider = OpenAIChatProvider(api_key="k")
    irs = _tool_ir(2)

    for choice in (None, "auto", "none", "required"):
        body = provider._body(
            _chat_request(
                tool_ir=irs,
                tools=_legacy_tools(irs),
                tool_choice=choice,
            )
        )
        assert len(body["tools"]) == 2
        assert body["tool_choice"] == (choice or "auto")

    body = provider._body(
        _chat_request(
            tool_ir=irs,
            server_tools=[{"type": "deepseek_web_search", "name": "deepseek_web_search"}],
            tool_choice="required",
        )
    )
    assert [tool["type"] for tool in body["tools"]] == [
        "function",
        "function",
        "deepseek_web_search",
    ]
    assert body["tool_choice"] == "required"


def test_openai_chat_server_tools_only_honors_tool_choice():
    provider = OpenAIChatProvider(api_key="k")
    body = provider._body(
        _chat_request(
            server_tools=[{"type": "deepseek_read_url", "name": "deepseek_read_url"}],
            tool_choice="none",
        )
    )
    assert body["tools"] == [
        {"type": "deepseek_read_url", "name": "deepseek_read_url"}
    ]
    assert body["tool_choice"] == "none"


def test_openai_responses_forwards_tool_choice_with_tool_ir():
    provider = OpenAIResponsesProvider(api_key="k")
    irs = _tool_ir(2)

    for choice in (None, "auto", "none", "required"):
        body = provider._body(
            _chat_request(
                tool_ir=irs,
                tools=_legacy_tools(irs),
                tool_choice=choice,
            )
        )
        assert len(body["tools"]) == 2
        assert body["tool_choice"] == (choice or "auto")


def test_anthropic_maps_tool_choice_with_tool_ir_only():
    provider = AnthropicMessagesProvider(api_key="k")
    irs = _tool_ir(2)

    expected = {
        "auto": {"type": "auto"},
        "none": {"type": "none"},
        "required": {"type": "any"},
        "any": {"type": "any"},
        "tool_0": {"type": "tool", "name": "tool_0"},
    }
    for choice, wire in expected.items():
        body = provider._body(
            _chat_request(tool_ir=irs, tool_choice=choice)
        )
        assert [tool["name"] for tool in body["tools"]] == ["tool_0", "tool_1"]
        assert body["tool_choice"] == wire

    body = provider._body(_chat_request(tool_ir=irs))
    assert [tool["name"] for tool in body["tools"]] == ["tool_0", "tool_1"]
    assert "tool_choice" not in body

    assert _anthropic_tool_choice({"type": "tool", "name": "x"}) == {
        "type": "tool",
        "name": "x",
    }
    assert _anthropic_tool_choice("") is None
    assert _anthropic_tool_choice(None) is None


def test_anthropic_legacy_tools_omit_tool_choice_by_default():
    provider = AnthropicMessagesProvider(api_key="k")
    body = provider._body(_chat_request(tools=_legacy_tools(_tool_ir(1))))
    assert len(body["tools"]) == 1
    assert "tool_choice" not in body


def test_tool_choice_payload_invariants_randomized():
    rng = random.Random(20261224)
    choices = [None, "auto", "none", "required", "any", "tool_0", "tool_1", "custom"]
    processors = (OpenAIChatProvider, OpenAIResponsesProvider, AnthropicMessagesProvider)

    for _ in range(120):
        irs = _tool_ir(rng.randint(1, 4))
        legacy = _legacy_tools(irs) if rng.random() < 0.5 else None
        choice = rng.choice(choices)
        server_tools = (
            [{"type": "deepseek_web_search", "name": "deepseek_web_search"}]
            if rng.random() < 0.3
            else None
        )

        for provider_cls in processors:
            irs_before = copy.deepcopy(irs)
            provider = provider_cls(api_key="k")
            with_choice = provider._body(
                _chat_request(
                    tool_ir=irs,
                    tools=legacy,
                    server_tools=server_tools,
                    tool_choice=choice,
                )
            )
            default = provider._body(
                _chat_request(
                    tool_ir=irs,
                    tools=legacy,
                    server_tools=server_tools,
                )
            )

            rendered_names = {tool.name for tool in irs}
            if provider_cls is OpenAIChatProvider:
                wire_names = {
                    tool["function"]["name"]
                    for tool in with_choice["tools"]
                    if tool.get("type") == "function"
                }
            else:
                wire_names = {
                    tool.get("name")
                    for tool in with_choice["tools"]
                    if tool.get("type") != "deepseek_web_search"
                }
            assert wire_names == rendered_names
            # Selection policy must never mutate the rendered tool definitions.
            assert with_choice["tools"] == default["tools"]

            if provider_cls is AnthropicMessagesProvider:
                expected_choice = _expected_anthropic_tool_choice(choice)
                if expected_choice is None:
                    assert "tool_choice" not in with_choice
                else:
                    assert with_choice["tool_choice"] == expected_choice
            else:
                assert with_choice["tool_choice"] == (choice or "auto")
                assert default["tool_choice"] == "auto"

            # Tool selection/rendering must not mutate any original IR object.
            assert irs == irs_before
