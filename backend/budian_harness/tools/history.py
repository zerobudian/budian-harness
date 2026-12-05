from __future__ import annotations

import json
from typing import Any

from .base import ToolContext, ToolResult, ToolSpec


class SearchHistoryTool:
    spec = ToolSpec(
        name="search_history",
        description="在当前会话的完整原始历史中搜索关键词，返回事件 ID、类型与摘要；可用 read_history 回读。",
        parameters={
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "搜索关键词"},
                "limit": {"type": "integer", "minimum": 1, "maximum": 200, "description": "最多返回条数，默认 20"},
            },
            "required": ["query"],
        },
        read_only=True,
    )

    async def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        query = str(args["query"]).strip()
        if not query:
            return ToolResult("query 不能为空", is_error=True)
        events = ctx.store.search_events(ctx.session_id, query, limit=int(args.get("limit", 20) or 20))
        if not events:
            return ToolResult(f"没有找到包含「{query}」的历史事件。")
        lines = []
        for event in events:
            data = event.get("data") or {}
            preview = data.get("text") or data.get("content") or data.get("command") or json.dumps(data, ensure_ascii=False)
            preview = str(preview).replace("\n", " ")[:160]
            lines.append(f"seq {event['seq']} · {event['type']} · {event['id']}\n  {preview}")
        return ToolResult(f"找到 {len(events)} 条：\n" + "\n".join(lines))


class ReadHistoryTool:
    spec = ToolSpec(
        name="read_history",
        description="按事件 ID 读取原始消息、工具调用或执行轨迹的完整内容。",
        parameters={
            "type": "object",
            "properties": {"event_id": {"type": "string", "description": "search_history 返回的事件 ID"}},
            "required": ["event_id"],
        },
        read_only=True,
    )

    async def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        identifier = str(args["event_id"]).strip()
        # 截断提示里写的是 trace:trc_xxx；这里兼容该字面量。
        if identifier.startswith("trace:"):
            identifier = identifier[len("trace:"):].strip()
        event = ctx.store.event_by_id(identifier)
        if event is None and identifier.startswith("trc_"):
            matches = ctx.store.search_events(ctx.session_id, identifier, limit=1)
            event = matches[0] if matches else None
        if event is None:
            return ToolResult(f"事件不存在：{identifier}", is_error=True)
        if event["session_id"] != ctx.session_id:
            return ToolResult("该事件不属于当前会话。", is_error=True)
        payload = json.dumps(event, ensure_ascii=False, indent=2)
        if len(payload) > 120_000:
            payload = payload[:120_000] + "\n\n[truncated]"
        return ToolResult(payload, data={"event": event})
