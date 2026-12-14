from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any, AsyncIterator

if TYPE_CHECKING:  # pragma: no cover - typing only
    import httpx

from .base import ChatRequest, Chunk, ProviderError

DEFAULT_MAX_TOKENS = 4096


def _normalize_usage(usage: dict[str, Any]) -> dict[str, Any]:
    """Map Anthropic token counters onto the catalog/reporting field names."""

    normalized = dict(usage)
    input_tokens = usage.get("input_tokens")
    output_tokens = usage.get("output_tokens")
    # Anthropic 的 input_tokens 不含缓存：缓存读写单独上报。统计面板的
    # prompt_tokens 口径是「全部输入」，所以这里要补上，否则缓存命中率会算错，
    # 而且面板上缓存永远是 0（审计 2026-12-14）。
    cache_read = usage.get("cache_read_input_tokens")
    cache_write = usage.get("cache_creation_input_tokens")
    read_tokens = cache_read if isinstance(cache_read, int) and not isinstance(cache_read, bool) else 0
    write_tokens = cache_write if isinstance(cache_write, int) and not isinstance(cache_write, bool) else 0
    if isinstance(input_tokens, int) and not isinstance(input_tokens, bool):
        prompt_tokens = input_tokens + read_tokens + write_tokens
        normalized["prompt_tokens"] = prompt_tokens
        if read_tokens or write_tokens:
            details = dict(normalized.get("prompt_tokens_details") or {})
            details["cached_tokens"] = read_tokens
            normalized["prompt_tokens_details"] = details
    if isinstance(output_tokens, int) and not isinstance(output_tokens, bool):
        normalized["completion_tokens"] = output_tokens
    if isinstance(input_tokens, int) and isinstance(output_tokens, int):
        normalized["total_tokens"] = (
            normalized.get("prompt_tokens", input_tokens) + output_tokens
        )
    return normalized


def _error_is_retryable(error_type: Any) -> bool:
    return error_type in {"overloaded_error", "rate_limit_error", "api_error"}


def _content_blocks(content: list[dict[str, Any]]) -> list[dict[str, Any]]:
    blocks = []
    for part in content:
        if part.get("type") == "image_url":
            url = part.get("image_url", {}).get("url", "")
            if not url.startswith("data:") or ";base64," not in url:
                raise ProviderError("Anthropic image must be a base64 data URL")
            media_type, data = url[5:].split(";base64,", 1)
            blocks.append({"type": "image", "source": {"type": "base64", "media_type": media_type, "data": data}})
        elif part.get("type") == "text":
            blocks.append({"type": "text", "text": part.get("text", "")})
    return blocks


class AnthropicMessagesProvider:
    """Anthropic Messages adapter.

    Defaults to OpenCode Go's native route:
    https://opencode.ai/inference/go/anthropic/v1/messages
    """

    name = "anthropic-messages"

    def __init__(
        self,
        *,
        api_key: str | None,
        base_url: str = "https://opencode.ai/inference/go",
        user_agent: str = "budian-harness/1.0",
        timeout: float = 600,
        messages_path: str = "/anthropic/v1/messages",
        client: httpx.AsyncClient | None = None,
        bearer_auth: bool = False,
    ):
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.user_agent = user_agent
        self.timeout = timeout
        self.messages_path = messages_path if messages_path.startswith("/") else f"/{messages_path}"
        self._client = client
        self.bearer_auth = bearer_auth

    @property
    def endpoint(self) -> str:
        return f"{self.base_url}{self.messages_path}"

    def _headers(self, session_id: str) -> dict[str, str]:
        headers = {
            "Content-Type": "application/json",
            "Accept": "text/event-stream",
            "User-Agent": self.user_agent,
            "anthropic-version": "2023-06-01",

        }
        # 该头是 OpenCode Go 的客户端要求；其它端点不发送（P2-17，与 chat 适配器一致）。
        if "opencode.ai" in str(getattr(self, "base_url", "")):
            headers["x-opencode-session"] = session_id
        if self.api_key:
            headers["Authorization" if self.bearer_auth else "x-api-key"] = f"Bearer {self.api_key}" if self.bearer_auth else self.api_key
        return headers

    def _body(self, request: ChatRequest) -> dict[str, Any]:
        system_parts: list[str] = []
        messages: list[dict[str, Any]] = []
        for message in request.messages:
            if message.role == "system":
                if message.content:
                    system_parts.append(message.content)
                continue
            if message.role == "tool":
                role = "user"
                content = _content_blocks(message.content) if isinstance(message.content, list) else message.content
                blocks = [{"type": "tool_result", "tool_use_id": message.tool_call_id, "content": content}]
            else:
                role = message.role
                content = message.content
                if isinstance(content, list):
                    blocks = _content_blocks(content)
                else:
                    blocks = [{"type": "text", "text": content}] if content else []
                for call in message.tool_calls or []:
                    function = call.get("function") or {}
                    try:
                        args = json.loads(function.get("arguments", "{}"))
                    except (TypeError, json.JSONDecodeError):
                        args = {}
                    blocks.append({"type": "tool_use", "id": call["id"], "name": function.get("name", ""), "input": args})
            if messages and messages[-1]["role"] == role:
                previous = messages[-1]["content"]
                if isinstance(previous, str):
                    previous = [{"type": "text", "text": previous}]
                messages[-1]["content"] = previous + blocks
            elif blocks:
                # Keep the simple text form for ordinary messages.
                value = blocks[0]["text"] if len(blocks) == 1 and blocks[0].get("type") == "text" else blocks
                messages.append({"role": role, "content": value})

        body: dict[str, Any] = {
            "model": request.model,
            "max_tokens": request.max_tokens or DEFAULT_MAX_TOKENS,
            "messages": messages,
            "stream": True,
        }
        if system_parts:
            body["system"] = "\n\n".join(system_parts)
        if request.effort:
            body["output_config"] = {"effort": request.effort}
        if request.tools:
            if request.tool_ir:
                from ..tool_ir import render_anthropic
                body["tools"] = render_anthropic(request.tool_ir, request.model)
            else:
                body["tools"] = [{"name": tool["function"]["name"], "description": tool["function"].get("description", ""), "input_schema": tool["function"].get("parameters", {"type": "object"})} for tool in request.tools if tool.get("type") == "function"]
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

                usage: dict[str, Any] = {}
                stop_reason: str | None = None
                completed = False
                tool_blocks: dict[int, dict[str, Any]] = {}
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
                            yield Chunk(type="done", finish_reason=stop_reason)
                        continue
                    try:
                        event = json.loads(payload)
                    except json.JSONDecodeError:
                        continue
                    if not isinstance(event, dict):
                        continue

                    event_type = event.get("type")
                    if event_type == "content_block_start":
                        block = event.get("content_block") or {}
                        if block.get("type") == "tool_use":
                            tool_blocks[event.get("index", 0)] = {"id": block.get("id"), "name": block.get("name", ""), "arguments": "", "input": block.get("input") or {}}
                    elif event_type == "content_block_delta":
                        delta = event.get("delta")
                        if not isinstance(delta, dict):
                            continue
                        delta_type = delta.get("type")
                        if delta_type == "text_delta":
                            text = delta.get("text")
                            if isinstance(text, str) and text:
                                yield Chunk(type="text", text=text)
                        elif delta_type == "thinking_delta":
                            # Hidden reasoning is never shown to the user; the
                            # runtime keeps it out of transcripts and the UI.
                            thinking = delta.get("thinking")
                            if isinstance(thinking, str) and thinking:
                                yield Chunk(type="reasoning", text=thinking)
                        elif delta_type == "input_json_delta" and event.get("index") in tool_blocks:
                            tool_blocks[event["index"]]["arguments"] += delta.get("partial_json", "")
                    elif event_type == "content_block_stop":
                        index = event.get("index", 0)
                        block = tool_blocks.pop(index, None)
                        if block is not None:
                            yield Chunk(type="tool_call", tool_call={"index": index, "id": block["id"], "type": "function", "function": {"name": block["name"], "arguments": block["arguments"] or json.dumps(block["input"], ensure_ascii=False)}})
                    elif event_type == "message_start":
                        message = event.get("message")
                        raw_usage = message.get("usage") if isinstance(message, dict) else None
                        if isinstance(raw_usage, dict):
                            usage.update(raw_usage)
                            yield Chunk(type="usage", usage=_normalize_usage(usage))
                    elif event_type == "message_delta":
                        raw_usage = event.get("usage")
                        if isinstance(raw_usage, dict):
                            usage.update(raw_usage)
                            yield Chunk(type="usage", usage=_normalize_usage(usage))
                        delta = event.get("delta")
                        if isinstance(delta, dict) and isinstance(delta.get("stop_reason"), str):
                            stop_reason = delta["stop_reason"]
                    elif event_type == "message_stop":
                        completed = True
                        yield Chunk(type="done", finish_reason=stop_reason)
                    elif event_type == "error":
                        error = event.get("error")
                        if not isinstance(error, dict):
                            error = {}
                        message = error.get("message") or json.dumps(error, ensure_ascii=False)
                        raise ProviderError(
                            f"provider error: {message}",
                            retryable=_error_is_retryable(error.get("type")),
                        )

                if not completed:
                    yield Chunk(type="done", finish_reason=stop_reason)
        finally:
            if owns_client:
                await client.aclose()
