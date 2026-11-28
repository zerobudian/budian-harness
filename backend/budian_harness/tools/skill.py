from __future__ import annotations

from typing import Any

from .base import ToolContext, ToolResult, ToolSpec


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
