from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from ..skills import SkillError
from .base import ToolContext, ToolResult, ToolSpec


class InstallSkillTool:
    spec = ToolSpec(
        name="install_skill",
        description=(
            "安装用户已放入当前工作区的本地 Skill（.md 或 .zip）。"
            "同名 Skill 会被替换；不从网络下载，不执行包中的脚本。"
        ),
        parameters={
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "工作区内已有的 Skill 文件路径（相对或绝对路径）"},
            },
            "required": ["path"],
            "additionalProperties": False,
        },
        sensitive=True,
    )

    async def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        manager = getattr(ctx.runtime, "skill_manager", None)
        if manager is None:
            return ToolResult("当前运行时不支持 Skill。", is_error=True)
        raw = args.get("path")
        if not isinstance(raw, str) or not raw.strip():
            return ToolResult("请提供工作区内的本地 Skill 文件路径。", is_error=True)
        if raw.startswith(("//", "\\\\")) or (
            not Path(raw).is_absolute() and re.match(r"^[A-Za-z][A-Za-z0-9+.-]*:", raw.lstrip())
        ):
            return ToolResult("仅支持本地 Skill 文件路径，不接受 URL 或网络路径。", is_error=True)
        try:
            workspace = ctx.workspace.resolve(strict=True)
            source = (workspace / raw).resolve(strict=True)
            if not source.is_relative_to(workspace):
                return ToolResult("Skill 文件必须位于当前工作区内。", is_error=True)
            if not source.is_file():
                return ToolResult("Skill 路径必须指向普通文件。", is_error=True)
        except (OSError, RuntimeError, ValueError):
            return ToolResult("无法解析工作区内的 Skill 文件路径。", is_error=True)
        try:
            installed = manager.install(source)
        except (SkillError, OSError) as exc:
            return ToolResult(f"Skill 安装失败：{exc}", is_error=True)
        return ToolResult(f"已安装 Skill：{installed['name']}。", data={"skill": installed})


class ReadSkillTool:
    spec = ToolSpec(
        name="read_skill",
        description="读取已安装 Skill 的完整 SKILL.md 内容。",
        parameters={
            "type": "object",
            "properties": {"name": {"type": "string", "description": "Skill 名称"}},
            "required": ["name"],
        },
        read_only=True,
    )

    async def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        runtime = getattr(ctx, "runtime", None)
        manager = getattr(runtime, "skill_manager", None) if runtime else None
        if manager is None:
            return ToolResult("当前运行时不支持 Skill。", is_error=True)
        skill = manager.get_skill(str(args["name"]))
        if skill is None:
            return ToolResult(f"Skill 不存在：{args['name']}", is_error=True)
        content = skill.get("content", "")
        return ToolResult(
            f"# Skill: {skill.get('name')}\n\n{content}",
            data={"skill": {key: value for key, value in skill.items() if key != "content"}},
        )
