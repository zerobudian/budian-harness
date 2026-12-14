from __future__ import annotations

import mimetypes
from pathlib import Path
from typing import Any

from ..ids import new_id
from .base import ToolContext, ToolResult, ToolSpec

MAX_PRESENTED_FILES = 20
MAX_PRESENTED_BYTES = 50_000_000


def _resolve_in_workspace(ctx: ToolContext, raw: str) -> tuple[Path | None, str]:
    """把（可能相对的）路径解析成工作区内的真实文件。

    交付物要能让用户点开下载，所以只接受工作区内的**普通文件**：
    越界、数据目录、目录、伪文件系统一律拒绝，错误信息要能指导模型改正。
    """

    candidate = Path(raw).expanduser()
    if not candidate.is_absolute():
        candidate = ctx.workspace / candidate
    try:
        workspace = ctx.workspace.resolve(strict=True)
        target = candidate.resolve(strict=True)
    except (OSError, RuntimeError):
        return None, f"文件不存在：{raw}"
    if not target.is_relative_to(workspace):
        return None, f"只能展示工作区内的文件：{raw}"
    data_dir = getattr(ctx, "data_dir", None)
    if data_dir:
        try:
            if target.is_relative_to(Path(data_dir).resolve()):
                return None, "应用数据目录（密钥/设置/事件库）不能作为交付物。"
        except (OSError, RuntimeError):
            pass
    if not target.is_file():
        return None, f"不是一个普通文件：{raw}"
    try:
        size = target.stat().st_size
    except OSError:
        return None, f"文件不可读：{raw}"
    if size > MAX_PRESENTED_BYTES:
        return None, f"文件超过 50 MB，无法作为交付物下载：{raw}"
    return target, ""


class PresentFilesTool:
    spec = ToolSpec(
        name="present_files",
        description=(
            "把工作区里的成品文件展示给用户：对话里会出现可下载的卡片（含文件名与大小）。"
            "用户要「给我文件 / 成品 / 导出的东西」时用它，不要只在正文里写路径。"
        ),
        parameters={
            "type": "object",
            "properties": {
                "files": {
                    "type": "array",
                    "description": "要展示的文件（1–20 个），路径必须在工作区内",
                    "items": {
                        "type": "object",
                        "properties": {
                            "path": {"type": "string", "description": "工作区内的文件路径（相对或绝对）"},
                            "title": {"type": "string", "description": "可选的展示名，默认用文件名"},
                            "description": {"type": "string", "description": "可选的一句话说明"},
                        },
                        "required": ["path"],
                        "additionalProperties": False,
                    },
                },
            },
            "required": ["files"],
            "additionalProperties": False,
        },
        read_only=True,
    )

    async def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        raw_files = args.get("files")
        if not isinstance(raw_files, list) or not raw_files:
            return ToolResult("请提供要展示的文件列表（files）。", is_error=True)
        if len(raw_files) > MAX_PRESENTED_FILES:
            return ToolResult(f"一次最多展示 {MAX_PRESENTED_FILES} 个文件。", is_error=True)

        workspace = ctx.workspace.resolve()
        items: list[dict[str, Any]] = []
        problems: list[str] = []
        seen: set[str] = set()
        for entry in raw_files:
            if isinstance(entry, str):
                entry = {"path": entry}
            if not isinstance(entry, dict):
                problems.append("files 里有一项不是对象或字符串。")
                continue
            raw_path = entry.get("path")
            if not isinstance(raw_path, str) or not raw_path.strip():
                problems.append("有一项缺少 path。")
                continue
            target, error = _resolve_in_workspace(ctx, raw_path.strip())
            if target is None:
                problems.append(error)
                continue
            relative = target.relative_to(workspace).as_posix()
            if relative in seen:
                continue
            seen.add(relative)
            name = target.name
            title = entry.get("title")
            description = entry.get("description")
            items.append({
                "id": new_id("dlv"),
                "path": relative,
                "name": name,
                "title": title.strip() if isinstance(title, str) and title.strip() else name,
                "description": description.strip() if isinstance(description, str) else "",
                "size": target.stat().st_size,
                "mime": mimetypes.guess_type(name)[0] or "application/octet-stream",
            })

        if not items:
            return ToolResult("没有可展示的文件：" + "；".join(problems or ["路径无效"]), is_error=True)

        ctx.event("deliverables.presented", {
            "tool_call_id": ctx.tool_call_id,
            "items": items,
        })
        lines = [f"已展示 {len(items)} 个交付文件：" ]
        for item in items:
            lines.append(f"- {item['name']}（{_human_size(item['size'])}）")
        if problems:
            lines.append("未展示：" + "；".join(problems))
        return ToolResult("\n".join(lines), data={"deliverables": items})


def _human_size(size: int) -> str:
    value = float(size)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{size} B"
