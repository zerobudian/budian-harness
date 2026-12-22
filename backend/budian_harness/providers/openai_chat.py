from __future__ import annotations

import copy
import json
from typing import TYPE_CHECKING, Any, AsyncIterator

if TYPE_CHECKING:  # pragma: no cover - typing only
    import httpx

from .base import ChatRequest, Chunk, ProviderError
from .effort import is_opencode_go_base_url


def _content_text(value: Any) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        parts = []
        for item in value:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict):
                text = item.get("text")
                if isinstance(text, str):
                    parts.append(text)
        return "".join(parts)
    return ""


def _image_parts(value: Any) -> list[dict[str, Any]]:
    """Return Chat-compatible image parts found in a content list."""

    if not isinstance(value, list):
        return []
    images: list[dict[str, Any]] = []
    for part in value:
        if not isinstance(part, dict) or part.get("type") != "image_url":
            continue
        image = part.get("image_url")
        if isinstance(image, str):
            image = {"url": image}
        if not isinstance(image, dict) or not image.get("url"):
            continue
        images.append({"type": "image_url", "image_url": copy.deepcopy(image)})
    return images


_RETRYABLE_CHAT_ERROR_MARKERS = (
    "rate_limit",
    "rate limit",
    "too many requests",
    "overloaded",
    "server_error",
    "internal_error",
    "api_error",
    "timeout",
    "timed out",
    "temporar",
    "unavailable",
)

# Labels that carry no actionable classification beyond "something failed";
# free-text message markers may still classify these payloads.
_NON_INFORMATIVE_ERROR_LABELS = frozenset({
    "",
    "error",
    "unknown",
    "none",
    "null",
    "generic",
    "failure",
    "failed",
})


def _http_status_value(value: Any) -> int | None:
    """Parse numeric/string HTTP status codes (``502`` / ``"503"``)."""

    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        if isinstance(value, float) and not value.is_integer():
            return None
        return int(value)
    if isinstance(value, str):
        text = value.strip()
        if text.isdigit():
            return int(text)
    return None


def _chat_error_is_retryable(error: Any, event: dict[str, Any]) -> bool:
    """Classify a Chat Completions SSE error payload like Responses does.

    HTTP 429/5xx responses are already retryable; error *events* delivered
    inside a 200 SSE stream must follow the same policy.  An explicit
    ``retryable`` flag always wins so gateways can override the heuristic.
    Numeric/string HTTP status codes (``429``, ``"503"``) in ``status`` or
    ``code`` are honoured, and free-text ``message`` markers are consulted
    only when no informative error type/code is present.
    """

    nested = error if isinstance(error, dict) else {}
    explicit = nested.get("retryable")
    if explicit is None:
        explicit = event.get("retryable")
    if isinstance(explicit, bool):
        return explicit

    http_statuses = [
        parsed
        for parsed in (
            _http_status_value(value)
            for value in (
                nested.get("status"),
                event.get("status"),
                nested.get("code"),
                event.get("code"),
            )
        )
        if parsed is not None
    ]
    if any(status == 429 or status >= 500 for status in http_statuses):
        return True

    code = nested.get("code")
    if code is None:
        code = event.get("code")
    error_type = nested.get("type")
    if error_type is None:
        error_type = event.get("error_type")

    label_text = " ".join(
        value for value in (code, error_type) if isinstance(value, str)
    ).lower()
    if any(marker in label_text for marker in _RETRYABLE_CHAT_ERROR_MARKERS):
        return True
    if any(400 <= status < 500 for status in http_statuses):
        return False
    informative_labels = [
        value.strip().lower()
        for value in (code, error_type)
        if isinstance(value, str)
        and value.strip().lower() not in _NON_INFORMATIVE_ERROR_LABELS
    ]
    if informative_labels:
        # An explicit non-retryable type/code (e.g. invalid_request_error,
        # insufficient_quota) wins over loose message wording.
        return False

    message_parts: list[str] = []
    if isinstance(error, str):
        message_parts.append(error)
    else:
        for key in ("message", "detail"):
            value = nested.get(key)
            if isinstance(value, str):
                message_parts.append(value)
    for key in ("message", "detail"):
        value = event.get(key)
        if isinstance(value, str):
            message_parts.append(value)
    message_text = " ".join(message_parts).lower()
    return any(marker in message_text for marker in _RETRYABLE_CHAT_ERROR_MARKERS)


class OpenAIChatProvider:
    """OpenAI Chat Completions adapter.

    Defaults to OpenCode Go's native route:
    https://opencode.ai/inference/go/openai/v1/chat/completions
    """

    name = "openai-chat"

    def __init__(
        self,
        *,
        api_key: str | None,
        base_url: str = "https://opencode.ai/inference/go",
        user_agent: str = "budian-harness/1.0",
        timeout: float = 600,
        chat_path: str = "/openai/v1/chat/completions",
        effort_field: str | None = None,
        extra_body: dict[str, Any] | None = None,
        reasoning_passthrough: bool = False,
        client: httpx.AsyncClient | None = None,
    ):
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.user_agent = user_agent
        self.timeout = timeout
        self.chat_path = chat_path if chat_path.startswith("/") else f"/{chat_path}"
        self.effort_field = effort_field
        self.extra_body = dict(extra_body or {})
        self.reasoning_passthrough = reasoning_passthrough
        self._client = client

    @property
    def endpoint(self) -> str:
        return f"{self.base_url}{self.chat_path}"

    def _headers(self, session_id: str) -> dict[str, str]:
        headers = {
            "Content-Type": "application/json",
            "Accept": "text/event-stream",
            "User-Agent": self.user_agent,
        }
        # 该头是 OpenCode Go 的客户端要求；其它端点（如 DeepSeek）不发送。
        if is_opencode_go_base_url(self.base_url):
            headers["x-opencode-session"] = session_id
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        return headers

    def _body(self, request: ChatRequest) -> dict[str, Any]:
        messages: list[dict[str, Any]] = []
        pending_tool_images: list[dict[str, Any]] = []

        def flush_tool_images() -> None:
            if not pending_tool_images:
                return
            messages.append({
                "role": "user",
                "content": [
                    {
                        "type": "text",
                        "text": "Images returned by the tool result:",
                    },
                    *pending_tool_images,
                ],
            })
            pending_tool_images.clear()

        for message in request.messages:
            if message.role != "tool":
                # Chat Completions requires all tool results to stay adjacent
                # to the assistant tool_calls message.  Flush collected images
                # only after the whole contiguous tool-result block.
                flush_tool_images()
            content = message.content
            if message.role == "tool":
                # Chat Completions rejects image blocks inside role=tool on
                # strict providers.  Keep the tool message text-only and carry
                # the screenshots in a synthetic user message after the block.
                pending_tool_images.extend(_image_parts(content))
                content = _content_text(content)
            item: dict[str, Any] = {"role": message.role, "content": content}
            if message.name:
                item["name"] = message.name
            if message.tool_call_id:
                item["tool_call_id"] = message.tool_call_id
            if message.tool_calls:
                item["tool_calls"] = message.tool_calls
            if self.reasoning_passthrough and message.reasoning_content:
                item["reasoning_content"] = message.reasoning_content
            messages.append(item)
        flush_tool_images()
        body: dict[str, Any] = {
            "model": request.model,
            "messages": messages,
            "stream": True,
            "stream_options": {"include_usage": True},
        }
        if request.max_tokens:
            body["max_tokens"] = request.max_tokens
        # Effort is model metadata in the catalog. Only send a transport field
        # when the adapter has been told the protocol's exact field name;
        # guessing one field for every API family is explicitly forbidden.
        if request.effort and self.effort_field:
            body[self.effort_field] = request.effort
        if request.tool_ir:
            from ..tool_ir import render_openai
            body["tools"] = render_openai(request.tool_ir, request.model) + list(request.server_tools or [])
        elif request.tools or request.server_tools:
            body["tools"] = list(request.tools or []) + list(request.server_tools or [])
        if body.get("tools"):
            body["tool_choice"] = request.tool_choice or "auto"
        if self.extra_body:
            body.update(self.extra_body)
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

                finish_reason: str | None = None
                completed = False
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
                            yield Chunk(type="done", finish_reason=finish_reason)
                        return
                    try:
                        event = json.loads(payload)
                    except json.JSONDecodeError:
                        continue
                    if isinstance(event, dict) and event.get("error"):
                        error = event["error"]
                        message = error.get("message") if isinstance(error, dict) else str(error)
                        raise ProviderError(
                            f"provider error: {message}",
                            retryable=_chat_error_is_retryable(error, event),
                        )

                    usage = event.get("usage") if isinstance(event, dict) else None
                    if isinstance(usage, dict):
                        normalized = dict(usage)
                        if isinstance(usage.get("opencode"), dict):
                            normalized["opencode"] = usage["opencode"]
                        yield Chunk(type="usage", usage=normalized)

                    choices = event.get("choices") if isinstance(event, dict) else None
                    if not choices:
                        continue
                    choice = choices[0] or {}
                    delta = choice.get("delta") or choice.get("message") or {}
                    choice_finish_reason = choice.get("finish_reason")
                    if choice_finish_reason:
                        finish_reason = choice_finish_reason

                    reasoning = delta.get("reasoning_content") or delta.get("reasoning")
                    if isinstance(reasoning, str) and reasoning:
                        yield Chunk(type="reasoning", text=reasoning)

                    text = _content_text(delta.get("content"))
                    if text:
                        yield Chunk(type="text", text=text)

                    tool_calls = delta.get("tool_calls")
                    if isinstance(tool_calls, list):
                        for call in tool_calls:
                            if isinstance(call, dict):
                                yield Chunk(type="tool_call", tool_call=call)
                if not completed:
                    if finish_reason is not None:
                        # Some compatible gateways omit [DONE] once they have
                        # sent a finish_reason; treat that as a clean terminal.
                        completed = True
                        yield Chunk(type="done", finish_reason=finish_reason)
                    else:
                        raise ProviderError(
                            "OpenAI chat stream ended before completion",
                            retryable=True,
                        )
        finally:
            if owns_client:
                await client.aclose()
