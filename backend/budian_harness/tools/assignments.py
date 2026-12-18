from __future__ import annotations

from typing import Any

from .base import ToolContext, ToolResult, ToolSpec


def _runtime(ctx: ToolContext):
    return getattr(ctx, "runtime", None)


class ListAssignmentsTool:
    spec = ToolSpec(
        name="list_assignments",
        description=(
            "列出本会话派发的子代理 assignment 及状态（queued/running/reported/accepted/"
            "needs_rework/failed/cancelled）。验收前先用它确认哪些报告等待 gate。"
        ),
        parameters={
            "type": "object",
            "properties": {
                "state": {
                    "type": "string",
                    "enum": [
                        "queued", "running", "reported", "accepted",
                        "needs_rework", "failed", "cancelled",
                    ],
                    "description": "可选：只列某个状态",
                },
            },
        },
        read_only=True,
    )

    async def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        runtime = _runtime(ctx)
        if runtime is None:
            return ToolResult("当前运行时不支持 assignment。", is_error=True)
        try:
            items = runtime.assignments.list_for_parent(
                ctx.session_id, state=args.get("state")
            )
        except Exception as exc:  # noqa: BLE001
            return ToolResult(f"读取 assignment 失败：{exc}", is_error=True)
        if not items:
            return ToolResult("当前没有 assignment。", data={"assignments": []})
        lines = [
            f"{item['id']} · {item['state']} · child={item['child_session_id']}"
            f" · round={item.get('round')} · {item.get('objective') or ''}"[:500]
            for item in items
        ]
        return ToolResult(
            "Assignments：\n" + "\n".join(lines), data={"assignments": items}
        )


class AcceptAssignmentTool:
    spec = ToolSpec(
        name="accept_assignment",
        description=(
            "验收子代理提交的 assignment 报告：只有状态 reported 才能验收。"
            "验收前必须核对报告、diff、交付物和证据；验收不等于合并，工作树合并需父会话空闲后走 merge API。"
        ),
        parameters={
            "type": "object",
            "properties": {
                "assignment_id": {"type": "string", "description": "assignment ID"},
                "review": {"type": "string", "description": "验收意见与核验过的证据"},
            },
            "required": ["assignment_id"],
        },
    )

    async def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        runtime = _runtime(ctx)
        if runtime is None:
            return ToolResult("当前运行时不支持 assignment。", is_error=True)
        try:
            item = await runtime.accept_assignment(
                str(args["assignment_id"]),
                review=args.get("review"),
                actor_session_id=ctx.session_id,
            )
        except Exception as exc:  # noqa: BLE001
            return ToolResult(f"验收失败：{exc}", is_error=True)
        merge_note = (
            " 工作树合并需父会话空闲后调用 POST /api/assignments/{id}/merge。"
            if item.get("worktree_id")
            else ""
        )
        return ToolResult(
            f"已验收：{item['id']}（{item['state']}）。{merge_note}",
            data={"assignment": item},
        )


class ReworkAssignmentTool:
    spec = ToolSpec(
        name="rework_assignment",
        description=(
            "打回子代理报告并带回具体反馈，唤醒原 assignment 子代理修正后重新提交。"
            "只有 reported 状态可打回；超过返工上限会被拒绝。"
        ),
        parameters={
            "type": "object",
            "properties": {
                "assignment_id": {"type": "string", "description": "assignment ID"},
                "feedback": {
                    "type": "string",
                    "description": "逐项返工要求：缺什么、如何验证、重新提交什么证据",
                },
            },
            "required": ["assignment_id", "feedback"],
        },
    )

    async def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        runtime = _runtime(ctx)
        if runtime is None:
            return ToolResult("当前运行时不支持 assignment。", is_error=True)
        try:
            item = await runtime.rework_assignment(
                str(args["assignment_id"]),
                feedback=str(args.get("feedback") or ""),
                actor_session_id=ctx.session_id,
            )
        except Exception as exc:  # noqa: BLE001
            return ToolResult(f"打回失败：{exc}", is_error=True)
        return ToolResult(
            f"已打回并重新启动：{item['id']}（{item['state']}，round={item.get('round')}）",
            data={"assignment": item},
        )


class CancelAssignmentTool:
    spec = ToolSpec(
        name="cancel_assignment",
        description="取消一个 assignment；若子代理仍在运行会同时停止它。",
        parameters={
            "type": "object",
            "properties": {
                "assignment_id": {"type": "string", "description": "assignment ID"},
                "reason": {"type": "string", "description": "取消原因"},
            },
            "required": ["assignment_id"],
        },
    )

    async def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        runtime = _runtime(ctx)
        if runtime is None:
            return ToolResult("当前运行时不支持 assignment。", is_error=True)
        try:
            item = await runtime.cancel_assignment(
                str(args["assignment_id"]),
                reason=(
                    str(args["reason"]) if args.get("reason") is not None else None
                ),
                actor_session_id=ctx.session_id,
            )
        except Exception as exc:  # noqa: BLE001
            return ToolResult(f"取消失败：{exc}", is_error=True)
        return ToolResult(
            f"已取消：{item['id']}（{item['state']}）", data={"assignment": item}
        )
