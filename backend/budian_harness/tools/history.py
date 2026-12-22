from __future__ import annotations

import json
from typing import Any

from .base import ToolContext, ToolResult, ToolSpec


SEARCH_DEFAULT_LIMIT = 20
SEARCH_MAX_LIMIT = 200
READ_DEFAULT_LIMIT = 200_000
READ_MAX_LIMIT = 500_000


def _clamped_int(
    args: dict[str, Any], name: str, default: int, low: int, high: int
) -> int:
    """Parse an optional integer argument without crashing on model noise."""
    raw = args.get(name, default)
    if raw is None or isinstance(raw, bool):
        value = default
    else:
        try:
            value = int(raw)
        except (TypeError, ValueError, OverflowError):
            value = default
    return max(low, min(high, value))


def _single_line(value: Any, limit: int) -> str:
    """Flatten control characters so event text cannot forge output lines."""
    text = str(value)
    safe = "".join(
        " "
        if (
            ord(ch) < 32
            or 0x7F <= ord(ch) <= 0x9F
            or ch in "\u2028\u2029"
        )
        else ch
        for ch in text
    )
    return safe[:limit]


def _event_by_trace_id(
    store: Any, session_id: str, trace_id: str
) -> dict[str, Any] | None:
    """Resolve a trace pointer only to the event that owns ``data.trace_id``.

    ``search_events`` matches substrings anywhere in the stored JSON, so an
    earlier message that merely quotes the pointer can show up first.  Exact
    ``trace_id`` equality identifies the target; when the bounded candidate
    window is saturated, scan the full session log so older targets still work.
    """
    matches = store.search_events(session_id, trace_id, limit=200)
    for event in matches:
        data = event.get("data")
        if isinstance(data, dict) and data.get("trace_id") == trace_id:
            return event
    if len(matches) >= 200 and hasattr(store, "all_events"):
        for event in store.all_events(session_id):
            data = event.get("data")
            if isinstance(data, dict) and data.get("trace_id") == trace_id:
                return event
    return None


class SearchHistoryTool:
    spec = ToolSpec(
        name="search_history",
        description="在当前会话历史搜关键词，返回事件 ID、类型与摘要；可用 read_history 回读。",
        parameters={
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "关键词"},
                "limit": {"type": "integer", "minimum": 1, "maximum": 200, "description": "最多条数，默认 20"},
            },
            "required": ["query"],
        },
        read_only=True,
    )

    async def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        raw_query = args.get("query")
        query = ("" if raw_query is None else str(raw_query)).strip()
        if not query:
            return ToolResult("query 不能为空", is_error=True)
        limit = _clamped_int(
            args, "limit", SEARCH_DEFAULT_LIMIT, 1, SEARCH_MAX_LIMIT
        )
        events = ctx.store.search_events(ctx.session_id, query, limit=limit)
        if not events:
            return ToolResult(
                f"没有找到包含「{_single_line(query, 160)}」的历史事件。"
            )
        lines = []
        for event in events:
            raw_data = event.get("data")
            data = raw_data if isinstance(raw_data, dict) else {}
            preview = (
                data.get("text")
                or data.get("content")
                or data.get("command")
                or json.dumps(data, ensure_ascii=False)
            )
            preview = _single_line(preview, 160)
            lines.append(f"seq {event['seq']} · {event['type']} · {event['id']}\n  {preview}")
        return ToolResult(f"找到 {len(events)} 条：\n" + "\n".join(lines))


class ReadHistoryTool:
    spec = ToolSpec(
        name="read_history",
        description=(
            "按事件 ID 读原始消息、工具调用或轨迹全文；"
            "长文用 offset/limit 分页（limit 默认 200000），返回 next_offset。"
        ),
        parameters={
            "type": "object",
            "properties": {
                "event_id": {"type": "string", "description": "事件 ID（search_history 返回，可带 trace: 前缀）"},
                "offset": {"type": "integer", "minimum": 0, "description": "起始字符偏移，默认 0"},
                "limit": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 500_000,
                    "description": "最多字符数，默认 200000",
                },
            },
            "required": ["event_id"],
        },
        read_only=True,
    )

    async def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        raw_event_id = args.get("event_id")
        if not isinstance(raw_event_id, str) or not raw_event_id.strip():
            return ToolResult("event_id 必须是非空字符串", is_error=True)
        identifier = raw_event_id.strip()
        # 截断提示里写的是 trace:trc_xxx；这里兼容该字面量。
        if identifier.startswith("trace:"):
            identifier = identifier[len("trace:"):].strip()
            if not identifier:
                return ToolResult("event_id 必须是非空字符串", is_error=True)
        event = ctx.store.event_by_id(identifier)
        if event is None and identifier.startswith("trc_"):
            event = _event_by_trace_id(ctx.store, ctx.session_id, identifier)
        if event is None:
            return ToolResult(
                f"事件不存在：{_single_line(identifier, 200)}", is_error=True
            )
        if event["session_id"] != ctx.session_id:
            return ToolResult("该事件不属于当前会话。", is_error=True)
        payload = json.dumps(event, ensure_ascii=False, indent=2)
        total = len(payload)
        offset = _clamped_int(args, "offset", 0, 0, 2**63 - 1)
        limit = _clamped_int(
            args, "limit", READ_DEFAULT_LIMIT, 1, READ_MAX_LIMIT
        )
        if offset > total:
            offset = total
        chunk = payload[offset:offset + limit]
        next_offset = offset + len(chunk)
        if next_offset >= total:
            next_offset = None
        header = (
            f"[event {identifier} · total {total} chars · offset {offset} · "
            f"returned {len(chunk)} chars · next_offset {next_offset}]"
        )
        return ToolResult(
            header + "\n" + chunk,
            data={
                "event": event,
                "total_chars": total,
                "offset": offset,
                "returned_chars": len(chunk),
                "next_offset": next_offset,
            },
        )
