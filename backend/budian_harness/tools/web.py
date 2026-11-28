from __future__ import annotations

from typing import Any

from .base import ToolContext, ToolResult, ToolSpec


def _client(ctx: ToolContext):
    runtime = getattr(ctx, "runtime", None)
    return getattr(runtime, "search_client", None) if runtime else None


class WebSearchTool:
    spec = ToolSpec(
        name="web_search",
        description=(
            "使用 DeepSeek Search API 搜索实时网页，返回标题、URL、摘要与可选正文。"
            "适合需要最新信息或核实事实时使用。"
        ),
        parameters={
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "搜索词，最多 128 字符"},
                "count": {"type": "integer", "minimum": 1, "maximum": 50, "description": "结果数，默认 10"},
                "need_content": {"type": "boolean", "description": "是否返回网页正文，默认 false"},
            },
            "required": ["query"],
        },
        read_only=True,
    )

    async def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        client = _client(ctx)
        if client is None:
            return ToolResult("未配置 DeepSeek Search API Key，无法联网搜索。", is_error=True)
        try:
            payload = await client.search(
                str(args["query"]),
                count=int(args.get("count", 10) or 10),
                need_content=bool(args.get("need_content")),
            )
        except Exception as exc:  # noqa: BLE001 - tool boundary
            return ToolResult(f"搜索失败：{exc}", is_error=True)
        results = payload.get("results") or []
        if not results:
            return ToolResult("没有搜索到结果。")
        lines = [f"搜索到 {len(results)} 条结果："]
        for index, item in enumerate(results, start=1):
            title = item.get("title") or "(no title)"
            url = item.get("url") or ""
            summary = item.get("summary") or item.get("snippet") or ""
            lines.append(f"{index}. {title}\n   {url}\n   {summary[:800]}")
            content = item.get("content")
            if content:
                lines.append(f"   正文：{str(content)[:1500]}")
        text = "\n".join(lines)
        if len(text) > 50_000:
            text = text[:50_000] + "\n\n[truncated]"
        return ToolResult(text, data={"results": results})


class WebFetchTool:
    spec = ToolSpec(
        name="web_fetch",
        description="使用 DeepSeek Fetch API 读取一个网页，返回标题与 Markdown 正文。",
        parameters={
            "type": "object",
            "properties": {"url": {"type": "string", "description": "http(s) URL，最多 8192 字符"}},
            "required": ["url"],
        },
        read_only=True,
    )

    async def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        client = _client(ctx)
        if client is None:
            return ToolResult("未配置 DeepSeek Search API Key，无法读取网页。", is_error=True)
        try:
            payload = await client.fetch(str(args["url"]))
        except Exception as exc:  # noqa: BLE001
            return ToolResult(f"读取失败：{exc}", is_error=True)
        title = payload.get("title") or ""
        content = payload.get("content") or ""
        text = f"# {title}\n\n{content}" if title else str(content)
        if len(text) > 80_000:
            text = text[:80_000] + "\n\n[truncated]"
        return ToolResult(text, data={"title": title, "url": args["url"]})
