from __future__ import annotations

from typing import Any

from .base import ToolContext, ToolResult, ToolSpec

_PERMISSIONS = frozenset({"read-only", "full"})
_WORKSPACE_MODES = frozenset({"shared", "worktree", "root"})
_MESSAGE_KINDS = frozenset({"message", "question", "reply"})


def _runtime(ctx: ToolContext):
    runtime = getattr(ctx, "runtime", None)
    if runtime is None:
        return None
    return runtime


def _required_text(args: dict[str, Any], key: str) -> str:
    """Required tool arguments must be non-blank strings.

    The model occasionally sends ``null`` for required string fields.  Coercing
    those with ``str()`` silently turns them into the literal ``"None"`` and
    spawns a child or sends a message that makes no sense, so reject instead.
    """
    value = args.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"参数 {key} 必须是非空字符串")
    return value


def _optional_text(args: dict[str, Any], key: str, default: str = "") -> str:
    value = args.get(key)
    if value is None:
        return default
    if not isinstance(value, str):
        raise ValueError(f"参数 {key} 必须是字符串")
    return value


def _enum_text(
    args: dict[str, Any], key: str, allowed: frozenset[str], default: str
) -> str:
    value = args.get(key)
    if value is None or value == "":
        return default
    if not isinstance(value, str) or value not in allowed:
        raise ValueError(
            f"参数 {key} 必须是 {'、'.join(sorted(allowed))} 之一"
        )
    return value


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
            # Only name/prompt are enforced by the handler; the remaining
            # fields carry optional planning context and default to "".
            "required": ["name", "prompt"],
        },
        # 子代理可带 full 权限执行工具，属于敏感操作：自动审批模式下需要裁决。
        sensitive=True,
    )

    async def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        runtime = _runtime(ctx)
        if runtime is None:
            return ToolResult("当前运行时不支持子代理。", is_error=True)
        try:
            name = _required_text(args, "name")
            prompt = _required_text(args, "prompt")
            description = _optional_text(args, "description")
            background = _optional_text(args, "background")
            role = _optional_text(args, "role")
            context = _optional_text(args, "context")
            delivery_conditions = _optional_text(args, "delivery_conditions")
            permission = _enum_text(args, "permission", _PERMISSIONS, "read-only")
            workspace_mode = _enum_text(
                args, "workspace_mode", _WORKSPACE_MODES, "shared"
            )
            raw_root = args.get("root_id")
            if raw_root is None or raw_root == "":
                root_id = None
            elif isinstance(raw_root, str):
                root_id = raw_root
            else:
                raise ValueError("参数 root_id 必须是字符串")
            raw_done_when = args.get("done_when")
            if raw_done_when is None:
                done_when = None
            elif isinstance(raw_done_when, list) and all(
                isinstance(item, str) and item.strip()
                for item in raw_done_when
            ):
                done_when = list(raw_done_when)
            else:
                raise ValueError("参数 done_when 必须是非空字符串列表")
            record = await runtime.spawn_agent(
                ctx.session_id,
                name=name,
                description=description,
                prompt=prompt,
                permission=permission,
                mode=ctx.mode,
                background=background,
                role=role,
                context=context,
                delivery_conditions=delivery_conditions,
                workspace_mode=workspace_mode,
                root_id=root_id,
                done_when=done_when,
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
            target = _required_text(args, "target")
            message = _required_text(args, "message")
            kind = _enum_text(args, "kind", _MESSAGE_KINDS, "message")
            result = await runtime.send_agent_message(
                ctx.session_id,
                target=target,
                message=message,
                kind=kind,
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
        try:
            message = _required_text(args, "message")
            count = await runtime.broadcast_agent_message(ctx.session_id, message)
        except Exception as exc:  # noqa: BLE001 - tool boundary
            return ToolResult(f"广播失败：{exc}", is_error=True)
        return ToolResult(f"已广播给 {count} 个运行中的子代理。")


class ListAgentsTool:
    spec = ToolSpec(
        name="list_agents",
        description="列出子代理；include_finished=true 可查已完成与结果事件；已完成不可唤醒。",
        parameters={
            "type": "object",
            "properties": {
                "include_finished": {
                    "type": "boolean",
                    "description": "包含已完成子代理（默认 false）",
                },
            },
        },
        read_only=True,
    )

    async def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        runtime = _runtime(ctx)
        if runtime is None:
            return ToolResult("当前运行时不支持子代理。", is_error=True)
        include_finished = args.get("include_finished", False)
        if include_finished is None:
            include_finished = False
        if not isinstance(include_finished, bool):
            return ToolResult("参数 include_finished 必须是布尔值", is_error=True)
        if include_finished:
            agents = runtime.list_agents(ctx.session_id, include_finished=True)
        else:
            agents = runtime.list_agents(ctx.session_id)
        if not agents:
            return ToolResult("当前没有子代理。")
        lines = []
        for agent in agents:
            line = (
                f"{agent['name']} · {agent['agent_id']} · "
                f"{agent['status']} · {agent['permission']}"
            )
            if agent.get("result_event_id"):
                line += f" · result_event={agent['result_event_id']}"
            lines.append(line)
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
            target = _required_text(args, "target")
            killed = await runtime.kill_agent(ctx.session_id, target)
        except Exception as exc:  # noqa: BLE001
            return ToolResult(f"停止失败：{exc}", is_error=True)
        if killed is None:
            return ToolResult("没有找到该子代理。", is_error=True)
        return ToolResult(f"子代理已停止：{killed['name']}")
