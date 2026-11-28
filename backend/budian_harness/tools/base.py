from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Protocol


@dataclass(slots=True)
class ToolSpec:
    name: str
    description: str
    parameters: dict[str, Any]
    sensitive: bool = False
    read_only: bool = False


@dataclass(slots=True)
class ToolResult:
    content: str
    is_error: bool = False
    data: dict[str, Any] = field(default_factory=dict)

    def clipped(self, limit: int) -> "ToolResult":
        if len(self.content) <= limit:
            return self
        return ToolResult(
            content=self.content[:limit] + f"\n\n[truncated: {len(self.content) - limit} chars omitted]",
            is_error=self.is_error,
            data=self.data,
        )


@dataclass(slots=True)
class ToolContext:
    session_id: str
    run_id: str
    workspace: Path
    store: Any
    mode: str = "approval"
    tool_call_id: str = ""
    agent_id: str | None = None
    questions: Any = None
    runtime: Any = None
    emit: Callable[[str, dict[str, Any]], dict[str, Any]] | None = None

    def event(self, event_type: str, data: dict[str, Any]) -> None:
        if self.emit is not None:
            self.emit(event_type, data)


class Tool(Protocol):
    spec: ToolSpec

    async def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:  # pragma: no cover
        ...


def openai_tool_spec(spec: ToolSpec) -> dict[str, Any]:
    return {
        "type": "function",
        "function": {
            "name": spec.name,
            "description": spec.description,
            "parameters": spec.parameters,
        },
    }
