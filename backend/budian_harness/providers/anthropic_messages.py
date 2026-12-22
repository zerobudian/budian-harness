from __future__ import annotations

import copy
import json
from typing import TYPE_CHECKING, Any, AsyncIterator
from urllib.parse import urlsplit

if TYPE_CHECKING:  # pragma: no cover - typing only
    import httpx

from .base import ChatRequest, Chunk, ProviderError
from .effort import is_opencode_go_base_url

DEFAULT_MAX_TOKENS = 4096


def _default_prompt_caching(base_url: str) -> bool:
    """Enable explicit cache breakpoints only on known Anthropic-compatible hosts."""
    try:
        host = (urlsplit(base_url).hostname or "").lower()
    except ValueError:
        return False
    return (
        host == "api.anthropic.com"
        or host.endswith(".anthropic.com")
        or host == "opencode.ai"
        or host.endswith(".opencode.ai")
    )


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


def _anthropic_tool_choice(choice: Any) -> dict[str, Any] | None:
    """Translate a provider-neutral tool_choice onto Anthropic's object form."""

    if isinstance(choice, dict):
        return copy.deepcopy(choice) if choice else None
    if not isinstance(choice, str) or not choice:
        return None
    if choice == "auto":
        return {"type": "auto"}
    if choice == "none":
        return {"type": "none"}
    if choice in {"any", "required"}:
        return {"type": "any"}
    return {"type": "tool", "name": choice}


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


def _provider_state_blocks(state: Any) -> list[dict[str, Any]]:
    """Extract opaque Anthropic content blocks from a stored state value."""

    blocks: Any = None
    if isinstance(state, list):
        blocks = state
    elif isinstance(state, dict):
        nested = state.get("anthropic")
        if isinstance(nested, dict):
            blocks = nested.get("blocks")
        if blocks is None:
            blocks = state.get("blocks")
        if blocks is None:
            blocks = state.get("content")
    if not isinstance(blocks, list):
        return []
    return [
        copy.deepcopy(block)
        for block in blocks
        if isinstance(block, dict) and isinstance(block.get("type"), str)
    ]


def _state_chunk(blocks: dict[int, dict[str, Any]]) -> Chunk | None:
    ordered = []
    for index in sorted(blocks):
        block = blocks[index]
        block_type = block.get("type")
        if block_type == "text" and not str(block.get("text") or ""):
            continue
        if block_type == "thinking" and not (
            str(block.get("thinking") or "") or str(block.get("signature") or "")
        ):
            continue
        if block_type == "redacted_thinking" and not str(block.get("data") or ""):
            continue
        if block_type == "tool_use" and not (
            block.get("id") or block.get("name") or block.get("input")
        ):
            continue
        ordered.append(block)
    if not ordered:
        return None
    return Chunk(
        type="provider_state",
        provider_state={"anthropic": {"blocks": ordered}},
    )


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
        prompt_caching: bool | None = None,
    ):
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.user_agent = user_agent
        self.timeout = timeout
        self.messages_path = messages_path if messages_path.startswith("/") else f"/{messages_path}"
        self._client = client
        self.bearer_auth = bearer_auth
        self.prompt_caching = (
            _default_prompt_caching(self.base_url)
            if prompt_caching is None
            else bool(prompt_caching)
        )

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
        if is_opencode_go_base_url(self.base_url):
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
                state_blocks = (
                    _provider_state_blocks(message.provider_state)
                    if message.role == "assistant"
                    else []
                )
                if state_blocks:
                    blocks = state_blocks
                else:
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
            system_text = "\n\n".join(system_parts)
            if self.prompt_caching:
                # Anthropic prefix order is tools -> system -> messages.  A
                # breakpoint on the system block caches the stable tool
                # schemas and system prompt together; message history stays
                # byte-identical and can grow without changing this prefix.
                body["system"] = [{
                    "type": "text",
                    "text": system_text,
                    "cache_control": {"type": "ephemeral"},
                }]
            else:
                body["system"] = system_text
        if request.effort:
            body["output_config"] = {"effort": request.effort}
        tools: list[dict[str, Any]] = []
        if request.tool_ir:
            from ..tool_ir import render_anthropic
            tools = render_anthropic(request.tool_ir, request.model)
        elif request.tools:
            tools = [{"name": tool["function"]["name"], "description": tool["function"].get("description", ""), "input_schema": tool["function"].get("parameters", {"type": "object"})} for tool in request.tools if tool.get("type") == "function"]
        if tools:
            body["tools"] = tools
            tool_choice = _anthropic_tool_choice(request.tool_choice)
            if tool_choice is not None:
                body["tool_choice"] = tool_choice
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
                blocks_by_index: dict[int, dict[str, Any]] = {}
                tool_arguments: dict[int, str] = {}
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
                            state = _state_chunk(blocks_by_index)
                            if state is not None:
                                yield state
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
                        index = event.get("index", 0)
                        if not isinstance(index, int):
                            index = 0
                        raw_block = event.get("content_block") or {}
                        block = copy.deepcopy(raw_block) if isinstance(raw_block, dict) else {}
                        if not isinstance(block.get("type"), str):
                            block["type"] = ""
                        if block.get("type") == "tool_use":
                            initial = block.get("input")
                            block["input"] = initial if isinstance(initial, dict) else {}
                            block.setdefault("id", None)
                            block.setdefault("name", "")
                            tool_arguments[index] = ""
                        blocks_by_index[index] = block
                    elif event_type == "content_block_delta":
                        delta = event.get("delta")
                        if not isinstance(delta, dict):
                            continue
                        index = event.get("index", 0)
                        if not isinstance(index, int):
                            index = 0
                        block = blocks_by_index.get(index)
                        delta_type = delta.get("type")
                        if delta_type == "text_delta":
                            text = delta.get("text")
                            if isinstance(text, str) and text:
                                if block is None:
                                    block = {"type": "text"}
                                    blocks_by_index[index] = block
                                if block.get("type") == "text":
                                    block["text"] = str(block.get("text") or "") + text
                                yield Chunk(type="text", text=text)
                        elif delta_type == "thinking_delta":
                            # Hidden reasoning is never shown to the user; the
                            # runtime keeps it out of transcripts and the UI.
                            thinking = delta.get("thinking")
                            if isinstance(thinking, str) and thinking:
                                if block is None:
                                    block = {"type": "thinking"}
                                    blocks_by_index[index] = block
                                if block.get("type") == "thinking":
                                    block["thinking"] = str(block.get("thinking") or "") + thinking
                                yield Chunk(type="reasoning", text=thinking)
                        elif delta_type == "signature_delta":
                            signature = delta.get("signature")
                            if isinstance(signature, str) and signature:
                                if block is None:
                                    block = {"type": "thinking"}
                                    blocks_by_index[index] = block
                                if block.get("type") == "thinking":
                                    block["signature"] = str(block.get("signature") or "") + signature
                        elif delta_type == "input_json_delta" and block is not None:
                            partial = delta.get("partial_json")
                            if isinstance(partial, str):
                                tool_arguments[index] = tool_arguments.get(index, "") + partial
                    elif event_type == "content_block_stop":
                        index = event.get("index", 0)
                        if not isinstance(index, int):
                            index = 0
                        block = blocks_by_index.get(index)
                        if block is not None and block.get("type") == "tool_use":
                            arguments = tool_arguments.pop(index, "")
                            if arguments:
                                try:
                                    parsed = json.loads(arguments)
                                except (TypeError, json.JSONDecodeError):
                                    parsed = None
                                if isinstance(parsed, dict):
                                    block["input"] = parsed
                            yield Chunk(type="tool_call", tool_call={"index": index, "id": block.get("id"), "type": "function", "function": {"name": block.get("name", ""), "arguments": arguments or json.dumps(block.get("input") if isinstance(block.get("input"), dict) else {}, ensure_ascii=False)}})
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
                        if not completed:
                            completed = True
                            state = _state_chunk(blocks_by_index)
                            if state is not None:
                                yield state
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
                    if stop_reason:
                        # Compatibility for endpoints that end a stream after
                        # the terminal message_delta (stop_reason) without a
                        # separate message_stop event.  The stop_reason is the
                        # completion signal; replay state must still be emitted
                        # so thinking signatures and tool_use blocks survive.
                        state = _state_chunk(blocks_by_index)
                        if state is not None:
                            yield state
                        yield Chunk(type="done", finish_reason=stop_reason)
                    else:
                        # EOF without message_stop, [DONE] or a stop_reason is
                        # a truncated stream even if some text/tool deltas were
                        # already delivered.  Never fake a clean completion:
                        # report it honestly as retryable (callers will not
                        # retry after visible output, but the run must fail).
                        raise ProviderError(
                            "Anthropic stream ended before completion",
                            retryable=True,
                        )
        finally:
            if owns_client:
                await client.aclose()
