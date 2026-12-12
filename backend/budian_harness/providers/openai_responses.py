from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any, AsyncIterator

if TYPE_CHECKING:  # pragma: no cover - typing only
    import httpx

from .base import ChatRequest, Chunk, ProviderError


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
    return normalized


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
        if "opencode.ai" in str(getattr(self, "base_url", "")):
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
                    if event_type == "response.output_text.delta":
                        text = event.get("delta")
                        if not isinstance(text, str):
                            text = event.get("text")
                        if isinstance(text, str) and text:
                            yield Chunk(type="text", text=text)
                    elif event_type == "response.output_item.done":
                        item = event.get("item") or {}
                        if item.get("type") == "function_call":
                            yield Chunk(type="tool_call", tool_call={"index": event.get("output_index", 0), "id": item.get("call_id"), "type": "function", "function": {"name": item.get("name", ""), "arguments": item.get("arguments", "{}")}})
                    elif event_type == "response.completed":
                        raw = event.get("response")
                        raw_usage = raw.get("usage") if isinstance(raw, dict) else None
                        if isinstance(raw_usage, dict):
                            yield Chunk(type="usage", usage=_normalize_usage(raw_usage))
                        completed = True
                        yield Chunk(type="done")
                    elif event_type == "response.failed":
                        raw = event.get("response")
                        error = raw.get("error") if isinstance(raw, dict) else None
                        if not isinstance(error, dict):
                            error = {}
                        message = error.get("message") or json.dumps(
                            error or raw or event, ensure_ascii=False
                        )
                        raise ProviderError(f"provider error: {message}", retryable=False)
                    elif event_type == "response.incomplete":
                        raw = event.get("response")
                        details = raw.get("incomplete_details") if isinstance(raw, dict) else None
                        finish_reason = details.get("reason") if isinstance(details, dict) else None
                        completed = True
                        yield Chunk(type="done", finish_reason=finish_reason)
                    elif event_type == "error":
                        error = event.get("error")
                        if not isinstance(error, dict):
                            error = {}
                        message = error.get("message") or json.dumps(error, ensure_ascii=False)
                        raise ProviderError(
                            f"provider error: {message}",
                            retryable=bool(error.get("retryable")),
                        )

                if not completed:
                    yield Chunk(type="done")
        finally:
            if owns_client:
                await client.aclose()
