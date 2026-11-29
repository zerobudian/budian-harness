from __future__ import annotations

from typing import Any

from ..ids import new_id
from ..store import utc_now
from .base import ToolContext, ToolResult, ToolSpec


PLAN_STATUSES = ("pending", "in_progress", "completed")
GOAL_DRAFT = "draft"
GOAL_ACTIVE = "active"
GOAL_PAUSED = "paused"
GOAL_BLOCKED = "blocked"
GOAL_COMPLETED = "completed"
GOAL_DELETED = "deleted"


class UpdatePlanTool:
    spec = ToolSpec(
        name="update_plan",
        description=(
            "更新当前任务的计划清单。每次调用会整体替换计划，并推送 plan.updated 事件；"
            "条目未提供 id 时自动生成 p1、p2……"
        ),
        parameters={
            "type": "object",
            "properties": {
                "items": {
                    "type": "array",
                    "description": "按执行顺序排列的计划条目",
                    "items": {
                        "type": "object",
                        "properties": {
                            "id": {"type": "string", "description": "可选条目 ID；未提供时自动生成"},
                            "text": {"type": "string", "description": "计划条目的内容"},
                            "status": {
                                "type": "string",
                                "enum": list(PLAN_STATUSES),
                                "description": "条目状态，默认 pending",
                            },
                        },
                        "required": ["text"],
                    },
                },
            },
            "required": ["items"],
        },
    )

    async def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        raw_items = args.get("items")
        if not isinstance(raw_items, list):
            return ToolResult("items 必须是数组。", is_error=True)

        items: list[dict[str, str]] = []
        seen_ids: set[str] = set()
        for index, raw in enumerate(raw_items, start=1):
            if not isinstance(raw, dict):
                return ToolResult(f"第 {index} 个计划条目必须是对象。", is_error=True)
            text = str(raw.get("text", "")).strip()
            if not text:
                return ToolResult(f"第 {index} 个计划条目的 text 不能为空。", is_error=True)
            status = str(raw.get("status") or "pending")
            if status not in PLAN_STATUSES:
                return ToolResult(
                    f"第 {index} 个计划条目的 status 无效：{status}；"
                    f"可选值为 {', '.join(PLAN_STATUSES)}。",
                    is_error=True,
                )
            item_id = str(raw.get("id") or f"p{index}")
            if item_id in seen_ids:
                return ToolResult(f"计划条目 ID 重复：{item_id}。", is_error=True)
            seen_ids.add(item_id)
            items.append({"id": item_id, "text": text, "status": status})

        updated_at = utc_now()
        payload = {"items": items, "updated_at": updated_at}
        ctx.event("plan.updated", payload)

        completed = sum(1 for item in items if item["status"] == "completed")
        return ToolResult(f"计划已更新：{completed}/{len(items)} 完成", data=payload)


class _GoalTool:
    """Shared helpers for event-sourced goal state."""

    def _current_goal(self, ctx: ToolContext) -> dict[str, Any] | None:
        events = ctx.store.list_events(ctx.session_id, limit=2000)
        for event in reversed(events):
            if event.get("type") != "goal.updated":
                continue
            data = event.get("data")
            if isinstance(data, dict):
                return data
        return None

    @staticmethod
    def _no_goal() -> ToolResult:
        return ToolResult("当前没有目标，请先调用 set_goal 创建目标。", is_error=True)


class SetGoalTool(_GoalTool):
    spec = ToolSpec(
        name="set_goal",
        description="创建一个大目标（draft）。已有 active 目标时不允许创建。",
        parameters={
            "type": "object",
            "properties": {"text": {"type": "string", "description": "目标描述"}},
            "required": ["text"],
        },
    )

    async def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        text = str(args.get("text", "")).strip()
        if not text:
            return ToolResult("目标 text 不能为空。", is_error=True)

        current = self._current_goal(ctx)
        if current is not None and current.get("status") == GOAL_ACTIVE:
            return ToolResult(
                f"已有进行中的目标，不能创建新目标。请先完成或阻塞：{current.get('text', '')}",
                is_error=True,
            )

        now = utc_now()
        goal = {
            "goal_id": new_id("goal"),
            "text": text,
            "status": GOAL_DRAFT,
            "created_at": now,
            "updated_at": now,
        }
        ctx.event("goal.updated", goal)
        return ToolResult(f"已创建目标（draft）：{text}", data=goal)


class EditGoalTool(_GoalTool):
    spec = ToolSpec(
        name="edit_goal",
        description="修改当前 draft 或 active 目标的文本。",
        parameters={
            "type": "object",
            "properties": {"text": {"type": "string", "description": "修改后的目标描述"}},
            "required": ["text"],
        },
    )

    async def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        text = str(args.get("text", "")).strip()
        if not text:
            return ToolResult("目标 text 不能为空。", is_error=True)

        current = self._current_goal(ctx)
        if current is None:
            return self._no_goal()
        if current.get("status") not in (GOAL_DRAFT, GOAL_ACTIVE):
            return ToolResult(
                f"目标已结束（{current.get('status')}），不能再修改。",
                is_error=True,
            )

        goal = dict(current)
        goal["text"] = text
        goal["updated_at"] = utc_now()
        ctx.event("goal.updated", goal)
        return ToolResult(f"目标已更新（{goal['status']}）：{text}", data=goal)


class StartGoalTool(_GoalTool):
    spec = ToolSpec(
        name="start_goal",
        description="开始当前 draft 目标：draft -> active，并记录 started_at。",
        parameters={"type": "object", "properties": {}},
    )

    async def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        current = self._current_goal(ctx)
        if current is None:
            return self._no_goal()
        status = current.get("status")
        if status == GOAL_ACTIVE:
            return ToolResult("目标已经在进行中，无需重复开始。", is_error=True)
        if status != GOAL_DRAFT:
            return ToolResult(f"只有 draft 目标可以开始，当前状态为 {status}。", is_error=True)

        now = utc_now()
        goal = dict(current)
        goal["status"] = GOAL_ACTIVE
        goal["started_at"] = now
        goal["updated_at"] = now
        ctx.event("goal.updated", goal)
        return ToolResult(f"目标已开始：{goal.get('text', '')}", data=goal)


class CompleteGoalTool(_GoalTool):
    spec = ToolSpec(
        name="complete_goal",
        description=(
            "完成当前 active 目标，需要二次确认：第一次调用只提示确认，"
            "同一 run 内第二次调用才会写入 completed 事件。"
        ),
        parameters={"type": "object", "properties": {}},
    )

    def __init__(self) -> None:
        self._pending_confirmations: set[str] = set()

    async def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        current = self._current_goal(ctx)
        if current is None:
            return self._no_goal()
        if current.get("status") != GOAL_ACTIVE:
            return ToolResult(
                f"只有进行中的目标可以完成，当前状态为 {current.get('status')}。",
                is_error=True,
            )

        if ctx.run_id not in self._pending_confirmations:
            self._pending_confirmations.add(ctx.run_id)
            return ToolResult(
                f"需要确认：目标「{current.get('text', '')}」将标记为完成。"
                "请再次调用 complete_goal 确认。",
                data={"needs_confirmation": True, "goal": dict(current)},
            )

        self._pending_confirmations.discard(ctx.run_id)
        now = utc_now()
        goal = dict(current)
        goal["status"] = GOAL_COMPLETED
        goal["ended_at"] = now
        goal["updated_at"] = now
        ctx.event("goal.updated", goal)
        return ToolResult(f"目标已完成：{goal.get('text', '')}", data=goal)


class BlockGoalTool(_GoalTool):
    spec = ToolSpec(
        name="block_goal",
        description="阻塞当前 active 目标，记录原因与 ended_at。",
        parameters={
            "type": "object",
            "properties": {"reason": {"type": "string", "description": "阻塞原因"}},
            "required": ["reason"],
        },
    )

    async def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        reason = str(args.get("reason", "")).strip()
        if not reason:
            return ToolResult("阻塞原因 reason 不能为空。", is_error=True)

        current = self._current_goal(ctx)
        if current is None:
            return self._no_goal()
        if current.get("status") != GOAL_ACTIVE:
            return ToolResult(
                f"只有进行中的目标可以阻塞，当前状态为 {current.get('status')}。",
                is_error=True,
            )

        now = utc_now()
        goal = dict(current)
        goal["status"] = GOAL_BLOCKED
        goal["reason"] = reason
        goal["ended_at"] = now
        goal["updated_at"] = now
        ctx.event("goal.updated", goal)
        return ToolResult(f"目标已受阻：{goal.get('text', '')}（{reason}）", data=goal)


class PauseGoalTool(_GoalTool):
    spec = ToolSpec(
        name="pause_goal",
        description="暂停当前 active 目标：active -> paused，可稍后用 resume_goal 继续。",
        parameters={"type": "object", "properties": {}},
    )

    async def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        current = self._current_goal(ctx)
        if current is None:
            return self._no_goal()
        status = current.get("status")
        if status == GOAL_PAUSED:
            return ToolResult("目标已经暂停，无需重复暂停。", is_error=True)
        if status != GOAL_ACTIVE:
            return ToolResult(
                f"只有进行中的目标可以暂停，当前状态为 {status}。",
                is_error=True,
            )

        goal = dict(current)
        goal["status"] = GOAL_PAUSED
        goal["updated_at"] = utc_now()
        ctx.event("goal.updated", goal)
        return ToolResult(f"目标已暂停：{goal.get('text', '')}", data=goal)


class ResumeGoalTool(_GoalTool):
    spec = ToolSpec(
        name="resume_goal",
        description="恢复已暂停的目标：paused -> active。",
        parameters={"type": "object", "properties": {}},
    )

    async def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        current = self._current_goal(ctx)
        if current is None:
            return self._no_goal()
        status = current.get("status")
        if status == GOAL_ACTIVE:
            return ToolResult("目标已经在进行中，无需恢复。", is_error=True)
        if status != GOAL_PAUSED:
            return ToolResult(
                f"只有已暂停的目标可以恢复，当前状态为 {status}。",
                is_error=True,
            )

        goal = dict(current)
        goal["status"] = GOAL_ACTIVE
        goal["updated_at"] = utc_now()
        ctx.event("goal.updated", goal)
        return ToolResult(f"目标已恢复：{goal.get('text', '')}", data=goal)


class DeleteGoalTool(_GoalTool):
    spec = ToolSpec(
        name="delete_goal",
        description="删除当前目标（任何状态 -> deleted），不会删除历史事件。",
        parameters={"type": "object", "properties": {}},
    )

    async def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        current = self._current_goal(ctx)
        if current is None:
            return self._no_goal()
        if current.get("status") == GOAL_DELETED:
            return ToolResult("目标已经删除，无需重复删除。", is_error=True)

        now = utc_now()
        goal = dict(current)
        goal["status"] = GOAL_DELETED
        goal["ended_at"] = now
        goal["updated_at"] = now
        ctx.event("goal.updated", goal)
        return ToolResult(f"目标已删除：{goal.get('text', '')}", data=goal)
