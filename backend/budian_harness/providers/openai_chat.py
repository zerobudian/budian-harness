from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any, AsyncIterator

if TYPE_CHECKING:  # pragma: no cover - typing only
    import httpx

from .base import ChatRequest, Chunk, ProviderError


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
        if "opencode.ai" in str(getattr(self, "base_url", "")):
            headers["x-opencode-session"] = session_id
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        return headers

    def _body(self, request: ChatRequest) -> dict[str, Any]:
        messages: list[dict[str, Any]] = []
        for message in request.messages:
            item: dict[str, Any] = {"role": message.role, "content": message.content}
            if message.name:
                item["name"] = message.name
            if message.tool_call_id:
                item["tool_call_id"] = message.tool_call_id
            if message.tool_calls:
                item["tool_calls"] = message.tool_calls
            if self.reasoning_passthrough and message.reasoning_content:
                item["reasoning_content"] = message.reasoning_content
            messages.append(item)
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
                        yield Chunk(type="done")
                        return
                    try:
                        event = json.loads(payload)
                    except json.JSONDecodeError:
                        continue
                    if isinstance(event, dict) and event.get("error"):
                        error = event["error"]
                        message = error.get("message") if isinstance(error, dict) else str(error)
                        raise ProviderError(f"provider error: {message}", retryable=False)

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
                    finish_reason = choice.get("finish_reason")
                    if finish_reason:
                        yield Chunk(type="done", finish_reason=finish_reason)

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
        finally:
            if owns_client:
                await client.aclose()
