from __future__ import annotations

import json
from itertools import combinations
from typing import TYPE_CHECKING, Any, AsyncIterator

if TYPE_CHECKING:  # pragma: no cover - typing only
    import httpx

from .base import ChatRequest, Chunk, ProviderError
from .effort import is_opencode_go_base_url


def _normalize_usage(usage: dict[str, Any]) -> dict[str, Any]:
    """Expose Responses token counters under the shared reporting names."""

    normalized = dict(usage)
    input_tokens = usage.get("input_tokens")
    output_tokens = usage.get("output_tokens")
    if isinstance(input_tokens, int) and "prompt_tokens" not in normalized:
        normalized["prompt_tokens"] = input_tokens
    if isinstance(output_tokens, int) and "completion_tokens" not in normalized:
        normalized["completion_tokens"] = output_tokens
    if "total_tokens" not in normalized and isinstance(input_tokens, int) and isinstance(output_tokens, int):
        normalized["total_tokens"] = input_tokens + output_tokens
    input_details = usage.get("input_tokens_details")
    if isinstance(input_details, dict):
        cached = input_details.get("cached_tokens")
        prompt_details = normalized.get("prompt_tokens_details")
        prompt_details = (
            dict(prompt_details) if isinstance(prompt_details, dict) else {}
        )
        if isinstance(cached, (int, float)) and "cached_tokens" not in prompt_details:
            prompt_details["cached_tokens"] = cached
        if prompt_details:
            normalized["prompt_tokens_details"] = prompt_details
    # Responses 把推理计数放在 output_tokens_details 下；runtime 的
    # _merge_usage/_publish_context 统一读 completion_tokens_details，这里对齐。
    output_details = usage.get("output_tokens_details")
    if isinstance(output_details, dict):
        reasoning = output_details.get("reasoning_tokens")
        completion_details = normalized.get("completion_tokens_details")
        completion_details = dict(completion_details) if isinstance(completion_details, dict) else {}
        if isinstance(reasoning, (int, float)) and "reasoning_tokens" not in completion_details:
            completion_details["reasoning_tokens"] = reasoning
        if completion_details:
            normalized["completion_tokens_details"] = completion_details
    return normalized


_RETRYABLE_RESPONSES_ERRORS = (
    "rate_limit",
    "overloaded",
    "server_error",
    "internal_error",
    "api_error",
    "timeout",
    "temporar",
    "unavailable",
)


def _responses_error_details(
    event: dict[str, Any],
) -> tuple[Any, Any, Any, bool]:
    """Extract code/message/status and classify retryability.

    Some compatible gateways put the useful fields at the event top level while
    others nest them under ``response.error``.  Keep both.
    """

    raw = event.get("response")
    raw = raw if isinstance(raw, dict) else {}
    raw_error = raw.get("error")
    nested = raw_error
    nested = nested if isinstance(nested, dict) else {}
    nested_text = (
        raw_error.strip() if isinstance(raw_error, str) and raw_error.strip() else ""
    )
    top_error = event.get("error")
    top = top_error
    top = top if isinstance(top, dict) else {}
    top_text = (
        top_error.strip() if isinstance(top_error, str) and top_error.strip() else ""
    )

    code = (
        nested.get("code")
        or top.get("code")
        or event.get("code")
        or nested_text
        or top_text
    )
    error_type = (
        nested.get("type")
        or top.get("type")
        or event.get("error_type")
    )
    if code is None and error_type is None:
        code = event.get("type")
    message = (
        nested.get("message")
        or top.get("message")
        or event.get("message")
        or event.get("detail")
    )
    status = (
        nested.get("status")
        or top.get("status")
        or raw.get("status")
        or event.get("status")
    )
    explicit = nested.get("retryable")
    if explicit is None:
        explicit = top.get("retryable")
    if explicit is None:
        explicit = event.get("retryable")
    if isinstance(explicit, bool):
        retryable = explicit
    elif isinstance(status, int) and (status == 429 or status >= 500):
        retryable = True
    else:
        marker_text = f"{code or ''} {error_type or ''}".lower()
        retryable = any(marker in marker_text for marker in _RETRYABLE_RESPONSES_ERRORS)
    return code, message, status, retryable


def _responses_error_message(
    event: dict[str, Any],
    *,
    code: Any,
    message: Any,
) -> str:
    if message:
        return str(message)
    if code:
        return str(code)
    return json.dumps(event or {}, ensure_ascii=False)


def _text_event_keys(event: dict[str, Any]) -> list[str]:
    """Candidate keys for matching output-text deltas with their terminal event.

    The terminal ``response.output_text.done`` event is not required to carry
    exactly the same addressing fields as its deltas.  Build all combinations
    from ``item_id``, ``output_index`` and ``content_index``, most specific
    first, and index deltas under every alias.
    """

    item_id = event.get("item_id")
    output_index = event.get("output_index")
    content_index = event.get("content_index")
    pairs: list[tuple[str, str]] = []
    if isinstance(item_id, str) and item_id:
        pairs.append(("item", item_id))
    if isinstance(output_index, int):
        pairs.append(("index", str(output_index)))
    if isinstance(content_index, int):
        pairs.append(("content", str(content_index)))
    keys: list[str] = []
    for size in range(len(pairs), 0, -1):
        for combo in combinations(pairs, size):
            keys.append("|".join(f"{name}:{value}" for name, value in combo))
    return keys or ["default"]


def _reasoning_keys(event: dict[str, Any]) -> list[str]:
    """Stable keys for de-duplicating reasoning deltas vs. the final item.

    Providers may address the same reasoning item by ``item_id`` or only by
    ``output_index``; track both so a terminal event never repeats text that
    already streamed as a delta.
    """

    keys: list[str] = []
    item_id = event.get("item_id")
    if isinstance(item_id, str) and item_id:
        keys.append("item:" + item_id)
    output_index = event.get("output_index")
    if isinstance(output_index, int):
        keys.append("index:" + str(output_index))
    return keys


def _reasoning_text_from_item(item: dict[str, Any]) -> tuple[str, str]:
    """Return (summary_text, reasoning_text) carried by a reasoning item."""

    summary_parts: list[str] = []
    text_parts: list[str] = []

    summary = item.get("summary")
    if isinstance(summary, list):
        for part in summary:
            if not isinstance(part, dict):
                continue
            text = part.get("text")
            if isinstance(text, str) and text:
                summary_parts.append(text)

    content = item.get("content")
    if isinstance(content, list):
        for part in content:
            if not isinstance(part, dict):
                continue
            if part.get("type") != "reasoning_text":
                continue
            text = part.get("text")
            if isinstance(text, str) and text:
                text_parts.append(text)

    return "".join(summary_parts), "".join(text_parts)


def _message_text_from_item(item: dict[str, Any]) -> str:
    """Return assistant text carried by a completed message item."""

    content = item.get("content")
    if not isinstance(content, list):
        return ""
    parts: list[str] = []
    for part in content:
        if not isinstance(part, dict):
            continue
        if part.get("type") not in ("output_text", "text"):
            continue
        text = part.get("text")
        if isinstance(text, str) and text:
            parts.append(text)
    return "".join(parts)


def _reconcile_final_text(
    streamed: dict[str, str],
    keys: list[str],
    text: str,
) -> str | None:
    """Return the not-yet-streamed tail of a terminal text event.

    ``output_text.delta`` chunks accumulate per address key. Terminal text is
    delivered by ``output_text.done`` or only by a completed ``message`` item.
    Avoid duplicating an already streamed prefix, but do not drop terminal text
    when a compatible gateway's deltas do not match it exactly.
    """

    if not text:
        return None
    previous = ""
    for key in keys:
        value = streamed.get(key, "")
        if len(value) > len(previous):
            previous = value
    if not previous:
        for key in keys:
            streamed[key] = text
        return text
    if text.startswith(previous):
        remainder = text[len(previous):]
        for key in keys:
            streamed[key] = text
        return remainder or None
    if previous.startswith(text):
        # Deltas already delivered the terminal text; nothing new to emit.
        return None
    # Divergent terminal text: preserve the streamed prefix and emit the
    # final text's unseen tail beyond the shared prefix.
    shared = 0
    limit = min(len(previous), len(text))
    while shared < limit and previous[shared] == text[shared]:
        shared += 1
    remainder = text[shared:]
    if remainder:
        for key in keys:
            streamed[key] = text
        return remainder
    for key in keys:
        streamed[key] = text
    return None


def _input_items(request: ChatRequest) -> tuple[list[dict[str, Any]], str | None]:
    """Convert chat messages to Responses input items.

    System messages become top-level ``instructions``; conversation turns stay
    as easy input messages with string content.
    """

    instructions: list[str] = []
    items: list[dict[str, Any]] = []
    for message in request.messages:
        if message.role == "system":
            if message.content:
                instructions.append(message.content)
            continue
        if message.role == "tool":
            content = message.content
            if isinstance(content, list):
                content = [
                    {"type": "input_image", "image_url": part["image_url"]["url"]}
                    if part.get("type") == "image_url" else
                    {"type": "input_text", "text": part.get("text", "")}
                    if part.get("type") == "text" else part
                    for part in content
                ]
            items.append({"type": "function_call_output", "call_id": message.tool_call_id, "output": content})
            continue
        role = "assistant" if message.role == "assistant" else "user"
        content = message.content
        if isinstance(content, list):
            content = [
                {"type": "input_image", "image_url": part["image_url"]["url"]}
                if part.get("type") == "image_url" else
                {"type": "input_text", "text": part.get("text", "")}
                if part.get("type") == "text" else part
                for part in content
            ]
        if content:
            items.append({"role": role, "content": content})
        for call in message.tool_calls or []:
            function = call.get("function") or {}
            items.append({"type": "function_call", "call_id": call["id"], "name": function.get("name", ""), "arguments": function.get("arguments", "{}")})
    return items, ("\n\n".join(instructions) if instructions else None)


class OpenAIResponsesProvider:
    """OpenAI Responses adapter.

    Defaults to OpenCode Go's native route:
    https://opencode.ai/inference/go/openai/v1/responses
    """

    name = "openai-responses"

    def __init__(
        self,
        *,
        api_key: str | None,
        base_url: str = "https://opencode.ai/inference/go",
        user_agent: str = "budian-harness/1.0",
        timeout: float = 600,
        responses_path: str = "/openai/v1/responses",
        client: httpx.AsyncClient | None = None,
    ):
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.user_agent = user_agent
        self.timeout = timeout
        self.responses_path = responses_path if responses_path.startswith("/") else f"/{responses_path}"
        self._client = client

    @property
    def endpoint(self) -> str:
        return f"{self.base_url}{self.responses_path}"

    def _headers(self, session_id: str) -> dict[str, str]:
        headers = {
            "Content-Type": "application/json",
            "Accept": "text/event-stream",
            "User-Agent": self.user_agent,

        }
        # 该头是 OpenCode Go 的客户端要求；其它端点不发送（P2-17，与 chat 适配器一致）。
        if is_opencode_go_base_url(self.base_url):
            headers["x-opencode-session"] = session_id
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        return headers

    def _body(self, request: ChatRequest) -> dict[str, Any]:
        items, instructions = _input_items(request)
        body: dict[str, Any] = {
            "model": request.model,
            "input": items,
            "stream": True,
        }
        if instructions:
            body["instructions"] = instructions
        if request.effort:
            body["reasoning"] = {"effort": request.effort}
        if request.max_tokens:
            body["max_output_tokens"] = request.max_tokens
        if request.tool_ir:
            from ..tool_ir import render_responses
            body["tools"] = render_responses(request.tool_ir, request.model)
        elif request.tools:
            body["tools"] = [{"type": "function", **tool["function"]} for tool in request.tools if tool.get("type") == "function"]
        if body.get("tools"):
            body["tool_choice"] = request.tool_choice or "auto"
        if request.extra:
            body.update(request.extra)
        return body

    async def stream(self, request: ChatRequest) -> AsyncIterator[Chunk]:
        import httpx  # deferred: mock-only starts never load the HTTP stack

        if not self.api_key:
            raise ProviderError("provider API key is not configured", status_code=401)
        owns_client = self._client is None
        client = self._client or httpx.AsyncClient(timeout=self.timeout)
        try:
            async with client.stream(
                "POST",
                self.endpoint,
                headers=self._headers(request.session_id),
                json=self._body(request),
                timeout=self.timeout,
            ) as response:
                if response.status_code >= 400:
                    body = (await response.aread()).decode("utf-8", errors="replace")
                    retryable = response.status_code == 429 or response.status_code >= 500
                    raise ProviderError(
                        f"provider returned HTTP {response.status_code}: {body[:500]}",
                        status_code=response.status_code,
                        retryable=retryable,
                    )

                completed = False
                # 推理去重：summary 与 reasoning_text 是两条独立文本流，分别记账。
                reasoning_seen: dict[str, set[str]] = {"summary": set(), "text": set()}
                output_text_streamed: dict[str, str] = {}

                def emit_reasoning(kind: str, text: Any, keys: list[str], *, terminal: bool = False) -> Chunk | None:
                    if not isinstance(text, str) or not text:
                        return None
                    seen = reasoning_seen[kind]
                    if terminal and any(key in seen for key in keys):
                        return None
                    seen.update(keys)
                    return Chunk(type="reasoning", text=text)

                async for line in response.aiter_lines():
                    if not line:
                        continue
                    if line.startswith(":"):
                        continue
                    if not line.startswith("data:"):
                        continue
                    payload = line[5:].strip()
                    if not payload:
                        continue
                    if payload == "[DONE]":
                        if not completed:
                            completed = True
                            yield Chunk(type="done")
                        continue
                    try:
                        event = json.loads(payload)
                    except json.JSONDecodeError:
                        continue
                    if not isinstance(event, dict):
                        continue

                    event_type = event.get("type")
                    if event_type in (
                        "response.reasoning_summary_text.delta",
                        "response.reasoning_text.delta",
                    ):
                        kind = "summary" if "summary" in event_type else "text"
                        chunk = emit_reasoning(kind, event.get("delta"), _reasoning_keys(event))
                        if chunk is not None:
                            yield chunk
                    elif event_type in (
                        "response.reasoning_summary_text.done",
                        "response.reasoning_text.done",
                    ):
                        # 有些兼容实现只发 done 不发 delta：终态文本兜底，
                        # 已流式发过则跳过，避免重复。
                        kind = "summary" if "summary" in event_type else "text"
                        chunk = emit_reasoning(
                            kind,
                            event.get("text") or event.get("delta"),
                            _reasoning_keys(event),
                            terminal=True,
                        )
                        if chunk is not None:
                            yield chunk
                    elif event_type == "response.content_part.done":
                        part = event.get("part") or {}
                        part_type = part.get("type")
                        if part_type in ("summary_text", "reasoning_summary_text", "reasoning_text"):
                            kind = "summary" if part_type != "reasoning_text" else "text"
                            chunk = emit_reasoning(
                                kind,
                                part.get("text"),
                                _reasoning_keys(event),
                                terminal=True,
                            )
                            if chunk is not None:
                                yield chunk
                    elif event_type == "response.output_text.delta":
                        text = event.get("delta")
                        if not isinstance(text, str):
                            text = event.get("text")
                        if isinstance(text, str) and text:
                            for key in _text_event_keys(event):
                                output_text_streamed[key] = (
                                    output_text_streamed.get(key, "") + text
                                )
                            yield Chunk(type="text", text=text)
                    elif event_type == "response.output_text.done":
                        text = event.get("text")
                        if not isinstance(text, str):
                            text = event.get("delta")
                        if isinstance(text, str) and text:
                            remainder = _reconcile_final_text(
                                output_text_streamed,
                                _text_event_keys(event),
                                text,
                            )
                            if remainder:
                                yield Chunk(type="text", text=remainder)
                    elif event_type == "response.output_item.done":
                        item = event.get("item") or {}
                        if item.get("type") == "reasoning":
                            summary_text, reasoning_text = _reasoning_text_from_item(item)
                            keys = _reasoning_keys(event)
                            item_id = item.get("id")
                            if isinstance(item_id, str) and item_id:
                                keys.append("item:" + item_id)
                            # 只有该 item 没有对应的增量事件时才补发终态文本。
                            for kind, text in (("summary", summary_text), ("text", reasoning_text)):
                                chunk = emit_reasoning(kind, text, keys, terminal=True)
                                if chunk is not None:
                                    yield chunk
                        elif item.get("type") == "message":
                            message_text = _message_text_from_item(item)
                            if message_text:
                                keys_event = dict(event)
                                item_id = item.get("id")
                                if isinstance(item_id, str) and item_id:
                                    keys_event.setdefault("item_id", item_id)
                                remainder = _reconcile_final_text(
                                    output_text_streamed,
                                    _text_event_keys(keys_event),
                                    message_text,
                                )
                                if remainder:
                                    yield Chunk(type="text", text=remainder)
                        elif item.get("type") == "function_call":
                            yield Chunk(type="tool_call", tool_call={"index": event.get("output_index", 0), "id": item.get("call_id"), "type": "function", "function": {"name": item.get("name", ""), "arguments": item.get("arguments", "{}")}})
                    elif event_type == "response.completed":
                        raw = event.get("response")
                        raw_usage = raw.get("usage") if isinstance(raw, dict) else None
                        if isinstance(raw_usage, dict):
                            yield Chunk(type="usage", usage=_normalize_usage(raw_usage))
                        completed = True
                        yield Chunk(type="done")
                    elif event_type == "response.failed":
                        code, message, _status, retryable = _responses_error_details(event)
                        raise ProviderError(
                            "provider error: "
                            + _responses_error_message(
                                event, code=code, message=message
                            ),
                            retryable=retryable,
                        )
                    elif event_type == "response.incomplete":
                        raw = event.get("response")
                        details = raw.get("incomplete_details") if isinstance(raw, dict) else None
                        raw_usage = raw.get("usage") if isinstance(raw, dict) else None
                        if isinstance(raw_usage, dict):
                            yield Chunk(type="usage", usage=_normalize_usage(raw_usage))
                        finish_reason = details.get("reason") if isinstance(details, dict) else None
                        completed = True
                        yield Chunk(type="done", finish_reason=finish_reason)
                    elif event_type == "error":
                        code, message, _status, retryable = _responses_error_details(event)
                        raise ProviderError(
                            "provider error: "
                            + _responses_error_message(
                                event, code=code, message=message
                            ),
                            retryable=retryable,
                        )

                if not completed:
                    raise ProviderError(
                        "OpenAI Responses stream ended before completion",
                        retryable=True,
                    )
        finally:
            if owns_client:
                await client.aclose()
