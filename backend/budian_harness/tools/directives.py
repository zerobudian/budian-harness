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
            "维护当前会话的两条小记忆（MIX 上下文），不写进冻结的系统提示：\n"
            f"- user_instruction：用户此刻真正想要什么，≤{USER_INSTRUCTION_LIMIT} 字，随任务推进更新；\n"
            f"- session_rules：本会话必须遵守的规定/要求，≤{SESSION_RULES_LIMIT} 字；\n"
            "长期有效的规则设 persist_rules=true，会追加到工作区 AGENTS.md，之后由系统提示承载。\n"
            "只在用户明确表达新要求、或你发现之前理解有偏差时更新；不要用它记录进度或笔记。"
        ),
        parameters={
            "type": "object",
            "properties": {
                "user_instruction": {
                    "type": "string",
                    "description": f"用户当前目标的简短陈述（≤{USER_INSTRUCTION_LIMIT} 字）。省略表示不修改。",
                },
                "session_rules": {
                    "type": "string",
                    "description": f"本会话的规则/约束（≤{SESSION_RULES_LIMIT} 字）。省略表示不修改。",
                },
                "persist_rules": {
                    "type": "boolean",
                    "description": "把 session_rules 同时写入工作区 AGENTS.md，作为长期约定。",
                },
            },
        },
    )

    async def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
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

        ctx.event(EVENT_TYPE, updated.as_event_data())
        notes = []
        if args.get("persist_rules"):
            try:
                target = append_rules_to_agents_md(ctx.workspace, updated.session_rules)
            except OSError as exc:
                notes.append(f"写入 AGENTS.md 失败：{exc}")
            else:
                notes.append(f"已写入 {target}" if target else "AGENTS.md 中已存在相同规则，未重复写入。")
        return ToolResult(
            content="会话指令已更新。"
            + ("\n" + "\n".join(notes) if notes else "")
            + "\n下一次请求起以差量方式通知模型。",
            data=updated.as_event_data(),
        )


def directives_reminder(store: Any, session_id: str) -> str:
    """Convenience wrapper used by the runtime."""
    return reminder_section(from_event(store.latest_event(session_id, EVENT_TYPE)), None)
