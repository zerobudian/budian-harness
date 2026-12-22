from __future__ import annotations

from typing import Any

from .base import ToolContext, ToolResult, ToolSpec


def _runtime(ctx: ToolContext):
    runtime = getattr(ctx, "runtime", None)
    if runtime is None:
        return None
    return runtime


class SpawnAgentTool:
    spec = ToolSpec(
        name="spawn_agent",
        description=(
            "后台启动子代理，最多 8 并发，完成通知；主动使用时机：代码库探索、独立实现、诊断、测试、审计、检索等可并行任务。"
            "写范围不要重叠；报告用 accept_assignment/rework_assignment 验收。"
        ),
        parameters={
            "type": "object",
            "properties": {
                "name": {"type": "string", "description": "名字（父代理指定）"},
                "description": {"type": "string", "description": "职责简述"},
                "prompt": {"type": "string", "description": "任务/消息"},
                "background": {"type": "string", "description": "派发背景：为何需要、当前阶段"},
                "role": {"type": "string", "description": "角色与负责范围"},
                "context": {"type": "string", "description": "所需上下文、路径、事实与约束"},
                "delivery_conditions": {"type": "string", "description": "交付条件：证据、验证标准、报告格式"},
                "permission": {
                    "type": "string",
                    "enum": ["read-only", "full"],
                    "description": "read-only 只读；full 可做任何事",
                },
                "workspace_mode": {
                    "type": "string",
                    "enum": ["shared", "worktree", "root"],
                    "description": "shared 共享父工作区（并发 full 自动 worktree）；worktree 隔离工作树；root 指定项目根",
                },
                "root_id": {"type": "string", "description": "workspace_mode=root 的项目根；worktree 默认继承父根"},
                "done_when": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "可逐项核验的完成条件",
                },
            },
            "required": [
                "name", "description", "prompt",
                "background", "role", "context", "delivery_conditions",
            ],
        },
        # 子代理可带 full 权限执行工具，属于敏感操作：自动审批模式下需要裁决。
        sensitive=True,
    )

    async def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        runtime = _runtime(ctx)
        if runtime is None:
            return ToolResult("当前运行时不支持子代理。", is_error=True)
        try:
            record = await runtime.spawn_agent(
                ctx.session_id,
                name=str(args["name"]),
                description=str(args.get("description", "")),
                prompt=str(args["prompt"]),
                permission=str(args.get("permission") or "read-only"),
                mode=ctx.mode,
                background=str(args.get("background") or ""),
                role=str(args.get("role") or ""),
                context=str(args.get("context") or ""),
                delivery_conditions=str(args.get("delivery_conditions") or ""),
                workspace_mode=str(args.get("workspace_mode") or "shared"),
                root_id=(
                    str(args["root_id"]) if args.get("root_id") else None
                ),
                done_when=args.get("done_when") if isinstance(args.get("done_when"), list) else None,
            )
        except Exception as exc:  # noqa: BLE001 - tool boundary
            return ToolResult(f"启动子代理失败：{exc}", is_error=True)
        return ToolResult(
            f"子代理已启动：{record['name']}（{record['agent_id']}）",
            data={"agent": record},
        )


class SendAgentMessageTool:
    spec = ToolSpec(
        name="send_agent_message",
        description="给子代理/父代理发消息或提问；非阻塞，回复后续通知。",
        parameters={
            "type": "object",
            "properties": {
                "target": {"type": "string", "description": "子代理名或 ID"},
                "message": {"type": "string", "description": "消息/问题"},
                "kind": {
                    "type": "string",
                    "enum": ["message", "question", "reply"],
                    "description": "类型，默认 message",
                },
            },
            "required": ["target", "message"],
        },
    )

    async def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        runtime = _runtime(ctx)
        if runtime is None:
            return ToolResult("当前运行时不支持代理消息。", is_error=True)
        try:
            result = await runtime.send_agent_message(
                ctx.session_id,
                target=str(args["target"]),
                message=str(args["message"]),
                kind=str(args.get("kind") or "message"),
            )
        except Exception as exc:  # noqa: BLE001
            return ToolResult(f"发送失败：{exc}", is_error=True)
        return ToolResult(f"消息状态：{result['status']}", data=result)


class BroadcastAgentMessageTool:
    spec = ToolSpec(
        name="broadcast_agent_message",
        description="向所有运行中子代理广播。",
        parameters={
            "type": "object",
            "properties": {"message": {"type": "string", "description": "内容"}},
            "required": ["message"],
        },
    )

    async def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        runtime = _runtime(ctx)
        if runtime is None:
            return ToolResult("当前运行时不支持代理消息。", is_error=True)
        count = await runtime.broadcast_agent_message(ctx.session_id, str(args["message"]))
        return ToolResult(f"已广播给 {count} 个运行中的子代理。")


class ListAgentsTool:
    spec = ToolSpec(
        name="list_agents",
        description="列出运行中子代理与状态；已完成不可唤醒。",
        parameters={"type": "object", "properties": {}},
        read_only=True,
    )

    async def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        runtime = _runtime(ctx)
        if runtime is None:
            return ToolResult("当前运行时不支持子代理。", is_error=True)
        agents = runtime.list_agents(ctx.session_id)
        if not agents:
            return ToolResult("当前没有子代理。")
        lines = [
            f"{agent['name']} · {agent['agent_id']} · {agent['status']} · {agent['permission']}"
            for agent in agents
        ]
        return ToolResult("子代理：\n" + "\n".join(lines), data={"agents": agents})


class KillAgentTool:
    spec = ToolSpec(
        name="kill_agent",
        description="停止并结束子代理。",
        parameters={
            "type": "object",
            "properties": {"target": {"type": "string", "description": "子代理名或 ID"}},
            "required": ["target"],
        },
    )

    async def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        runtime = _runtime(ctx)
        if runtime is None:
            return ToolResult("当前运行时不支持子代理。", is_error=True)
        try:
            killed = await runtime.kill_agent(ctx.session_id, str(args["target"]))
        except Exception as exc:  # noqa: BLE001
            return ToolResult(f"停止失败：{exc}", is_error=True)
        return ToolResult(f"子代理已停止：{killed['name']}" if killed else "没有找到该子代理。")
