from __future__ import annotations

from typing import Any

from ..directives import (
    EVENT_TYPE,
    SESSION_RULES_LIMIT,
    USER_INSTRUCTION_LIMIT,
    DirectivesError,
    append_rules_to_agents_md,
    from_event,
    merge_update,
    reminder_section,
)
from ..store import utc_now
from .base import ToolContext, ToolResult, ToolSpec


class UpdateDirectivesTool:
    spec = ToolSpec(
        name="update_directives",
        description=(
            "维护会话两条小记忆（不写入系统提示）：\n"
            f"- user_instruction：当前目标，≤{USER_INSTRUCTION_LIMIT} 字；\n"
            f"- session_rules：规定与用户小习惯/偏好（语气、格式、命名、流程、边界，哪怕只提过一次），≤{SESSION_RULES_LIMIT} 字；\n"
            "长期规则设 persist_rules=true 追加到工作区 AGENTS.md，由系统提示承载。"
            "只在明确新要求、提到偏好/习惯或理解偏差时更新；只记提炼规则，不复述原话，不要记进度或笔记；仅当用户明确撤回或覆盖才删旧偏好。"
        ),
        parameters={
            "type": "object",
            "properties": {
                "user_instruction": {
                    "type": "string",
                    "description": f"当前目标（≤{USER_INSTRUCTION_LIMIT} 字）；省略不修改。",
                },
                "session_rules": {
                    "type": "string",
                    "description": f"会话规则、约束与用户偏好/小习惯（≤{SESSION_RULES_LIMIT} 字）；省略不修改。",
                },
                "persist_rules": {
                    "type": "boolean",
                    "description": "同时写入工作区 AGENTS.md 作长期约定。",
                },
            },
        },
        sensitive=True,
    )

    async def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        persist_rules = args.get("persist_rules", False)
        if persist_rules is None:
            persist_rules = False
        if not isinstance(persist_rules, bool):
            return ToolResult("persist_rules 必须是布尔值。", is_error=True)
        current = from_event(ctx.store.latest_event(ctx.session_id, EVENT_TYPE))
        try:
            updated = merge_update(
                current,
                user_instruction=args.get("user_instruction"),
                session_rules=args.get("session_rules"),
                updated_at=utc_now(),
            )
        except DirectivesError as exc:
            return ToolResult(content=str(exc), is_error=True)

        if updated == current:
            return ToolResult(content="指令没有变化，未更新。")

        notes: list[str] = []
        if persist_rules:
            try:
                target = append_rules_to_agents_md(ctx.workspace, updated.session_rules)
            except OSError as exc:
                return ToolResult(
                    content=f"会话指令未更新：写入 AGENTS.md 失败：{exc}",
                    is_error=True,
                )
            else:
                notes.append(f"已写入 {target}" if target else "AGENTS.md 中已存在相同规则，未重复写入。")
        ctx.event(EVENT_TYPE, updated.as_event_data())
        return ToolResult(
            content="会话指令已更新。"
            + ("\n" + "\n".join(notes) if notes else "")
            + "\n下一次请求起以差量方式通知模型。",
            data=updated.as_event_data(),
        )


def directives_reminder(store: Any, session_id: str) -> str:
    """Convenience wrapper used by the runtime."""
    return reminder_section(from_event(store.latest_event(session_id, EVENT_TYPE)), None)
