from __future__ import annotations

from typing import Any

from ..experience import (
    EVENT_TYPE,
    EXPERIENCE_LIMIT,
    EXPERIENCE_MAX_ITEMS,
    ITEM_LIMIT,
    ExperienceError,
    from_event,
    replace,
)
from ..store import utc_now
from .base import ToolContext, ToolResult, ToolSpec


class UpdateExperienceTool:
    spec = ToolSpec(
        name="update_experience",
        description=(
            "全量维护本会话经验列表（不写文件）：\n"
            f"- 最多 {EXPERIENCE_MAX_ITEMS} 条，单条 ≤{ITEM_LIMIT} 字，总计 ≤{EXPERIENCE_LIMIT} 字；\n"
            "- 只记可复用、已验证的经验/事实/失败模式，保留已记录的用户偏好/小习惯；不记进度、待办、用户原话或一次性日志；\n"
            "- 每次传完整 entries：合并重复、更新过期项、删无效项；只有用户明确撤回或覆盖才删偏好/小习惯；传 [] 清空。"
        ),
        parameters={
            "type": "object",
            "properties": {
                "entries": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "完整经验列表（按重要性排序，不要附加编号或前缀）。",
                },
            },
            "required": ["entries"],
        },
        sensitive=False,
    )

    async def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        current = from_event(ctx.store.latest_event(ctx.session_id, EVENT_TYPE))
        try:
            updated = replace(
                current,
                args.get("entries"),
                updated_at=utc_now(),
            )
        except ExperienceError as exc:
            return ToolResult(content=str(exc), is_error=True)

        if updated.entries == current.entries:
            return ToolResult(content="经验没有变化，未更新。")

        ctx.event(EVENT_TYPE, updated.as_event_data())
        return ToolResult(
            content=(
                f"会话经验已更新（{len(updated.entries)} 条）。"
                "下一次请求起以差量方式通知模型。"
            ),
            data=updated.as_event_data(),
        )
