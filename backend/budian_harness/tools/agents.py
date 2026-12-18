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
            "后台启动子代理并立即返回：子代理有名字、职责、任务与权限；最多同时 8 个，完成会通知。"
            "主动使用时机：代码库探索、独立模块实现、问题诊断、测试、审计、资料检索等可并行的工作。"
            "Ultra Agents Team 派发必须给全五要素：background（背景）、role（角色）、context（所需上下文）、"
            "prompt（干活内容）、delivery_conditions（交付条件）；权限按需 read-only/full；写范围不要重叠。"
            "子代理是所负责范围的监工与门控，可在深度/并发上限内自组队；子代理报告不等于验收，"
            "父代理需用 accept_assignment 或 rework_assignment 验收。"
            "派发后主代理继续推进，不要空等。简单单文件任务直接做，不为派发而派发。"
        ),
        parameters={
            "type": "object",
            "properties": {
                "name": {"type": "string", "description": "子代理名字，由主代理指定"},
                "description": {"type": "string", "description": "子代理职责的简短描述"},
                "prompt": {"type": "string", "description": "直接发给子代理的任务/消息"},
                "background": {"type": "string", "description": "派发背景：为什么需要这名队友、当前处于什么阶段"},
                "role": {"type": "string", "description": "队友角色：负责的范围与在团队中的定位"},
                "context": {"type": "string", "description": "完成工作所需的上下文、文件路径、已知事实与约束"},
                "delivery_conditions": {"type": "string", "description": "交付条件：必须提交的证据、验证标准与报告格式"},
                "permission": {
                    "type": "string",
                    "enum": ["read-only", "full"],
                    "description": "read-only 只能读；full 可以做任何事",
                },
                "workspace_mode": {
                    "type": "string",
                    "enum": ["shared", "worktree", "root"],
                    "description": "shared 共享父工作区（并发 full 自动升级 worktree）；worktree 新建隔离工作树；root 切到同项目指定根目录",
                },
                "root_id": {"type": "string", "description": "workspace_mode=root 时指定的项目根；worktree 默认继承父会话根"},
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
        description="给子代理或父代理发消息/提问；非阻塞，回复后续通知。",
        parameters={
            "type": "object",
            "properties": {
                "target": {"type": "string", "description": "子代理名字或 ID"},
                "message": {"type": "string", "description": "消息/问题内容"},
                "kind": {
                    "type": "string",
                    "enum": ["message", "question", "reply"],
                    "description": "消息类型，默认 message",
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
        description="向所有运行中子代理广播（@all）。",
        parameters={
            "type": "object",
            "properties": {"message": {"type": "string", "description": "广播内容"}},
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
        description="列出运行中子代理及状态；已完成不可唤醒。",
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
        description="停止并结束一个子代理。",
        parameters={
            "type": "object",
            "properties": {"target": {"type": "string", "description": "子代理名字或 ID"}},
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
