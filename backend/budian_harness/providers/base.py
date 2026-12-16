from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, AsyncIterator, Literal, Protocol


@dataclass(slots=True)
class Message:
    role: Literal["system", "user", "assistant", "tool"]
    content: str | list[dict[str, Any]]
    name: str | None = None
    tool_call_id: str | None = None
    tool_calls: list[dict[str, Any]] | None = None
    reasoning_content: str | None = None
    # Opaque provider-native state (for example Anthropic thinking signatures)
    # that must be replayed verbatim on the next request.  Never render it.
    provider_state: dict[str, Any] | None = None


@dataclass(slots=True)
class ChatRequest:
    model: str
    messages: list[Message]
    session_id: str
    effort: str | None = None
    max_tokens: int | None = None
    tools: list[dict[str, Any]] | None = None
    # 供应商无关的工具定义（tool_ir.ToolIR）；存在时适配器优先渲染它。
    tool_ir: list[Any] | None = None
    server_tools: list[dict[str, Any]] | None = None
    tool_choice: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class Chunk:
    type: Literal[
        "text", "reasoning", "tool_call", "usage", "provider_state", "done"
    ]
    text: str | None = None
    usage: dict[str, Any] | None = None
    tool_call: dict[str, Any] | None = None
    provider_state: dict[str, Any] | None = None
    finish_reason: str | None = None
    raw: dict[str, Any] | None = None


class ProviderError(Exception):
    def __init__(self, message: str, *, status_code: int | None = None, retryable: bool = False):
        super().__init__(message)
        self.status_code = status_code
        self.retryable = retryable


class Provider(Protocol):
    name: str

    async def stream(self, request: ChatRequest) -> AsyncIterator[Chunk]:  # pragma: no cover - protocol
        ...
