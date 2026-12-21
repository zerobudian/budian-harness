from __future__ import annotations

from typing import Any

from ..media import MediaError, guess_mime
from .base import ToolContext, ToolResult, ToolSpec
from .files import _denied_path, _resolve


class ReadImageTool:
    spec = ToolSpec(
        name="read_image",
        description="读取本地图片并附加到下一轮模型上下文（PNG/JPEG/GIF/WebP，≤10MB）。",
        parameters={
            "type": "object",
            "properties": {"path": {"type": "string", "description": "图片路径，相对工作区或绝对路径"}},
            "required": ["path"],
        },
        read_only=True,
    )

    async def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        path = _resolve(ctx, str(args["path"]))
        denied = _denied_path(ctx, path, resolved=True)
        if denied:
            return ToolResult(denied, is_error=True)
        if not path.is_file():
            return ToolResult(f"图片不存在：{path}", is_error=True)
        try:
            mime = guess_mime(path)
        except MediaError as exc:
            return ToolResult(f"不是受支持的图片：{exc}", is_error=True)
        size = path.stat().st_size
        if size > 10_000_000:
            return ToolResult("图片超过 10MB 上限。", is_error=True)
        try:
            rel = str(path.relative_to(ctx.workspace.resolve()))
        except ValueError:
            rel = str(path)
        return ToolResult(
            f"图片 {rel}（{mime}，{size} bytes）已附加到下一轮上下文。",
            data={"image_path": str(path), "mime": mime, "bytes": size},
        )
