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
            "在后台启动一个子代理并立即返回（Ultra-Agents-Team 的核心工具）。子代理有名字、职责描述、"
            "任务提示与权限；最多同时运行 8 个，完成后会通知你。"
            "主动使用时机：可独立并行的工作（代码库探索、方案研究、独立模块实现、问题诊断、测试、代码审计、"
            "资料检索与交叉验证）。每个子代理给全目标、上下文、边界与验收标准；权限按需选 read-only 或 full；"
            "写范围不要重叠；派发后主代理继续推进，不要空等。简单单文件任务直接做，不要为派发而派发。"
        ),
        parameters={
            "type": "object",
            "properties": {
                "name": {"type": "string", "description": "子代理名字，由主代理指定"},
                "description": {"type": "string", "description": "子代理职责的简短描述"},
                "prompt": {"type": "string", "description": "直接发给子代理的任务/消息"},
                "permission": {
                    "type": "string",
                    "enum": ["read-only", "full"],
                    "description": "read-only 只能读；full 可以做任何事",
                },
            },
            "required": ["name", "description", "prompt"],
        },
        # 子代理可带 full 权限执行工具，属于敏感操作：替我审批模式下需要用户确认。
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
        description="给指定子代理/父代理发送消息或提问。非阻塞：发送后继续干活，对方回复后会在后续轮次通知。",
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
        description="向所有运行中的子代理广播公共消息（@all）。",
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
        description="列出当前运行中的子代理及其状态。已完成的子代理不会出现在可唤醒列表中。",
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
