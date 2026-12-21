from __future__ import annotations

from typing import Any, Callable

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
        description="整体替换计划并推送 plan.updated；id 缺省自动生成 p1、p2……",
        allowed_in_plan=True,
        parameters={
            "type": "object",
            "properties": {
                "items": {
                    "type": "array",
                    "description": "按执行顺序排列的条目",
                    "items": {
                        "type": "object",
                        "properties": {
                            "id": {"type": "string", "description": "条目 ID；省略时自动生成"},
                            "text": {"type": "string", "description": "条目内容"},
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


# -- shared goal state machine -----------------------------------------


class GoalStateError(Exception):
    """A goal action was rejected by validation or the goal state machine.

    ``code`` is one of:

    - ``no_goal``: the session has no goal yet (conflict);
    - ``invalid_text``: a required text/reason is empty (bad request);
    - ``invalid_state``: the action is invalid for the current status
      (conflict).
    """

    def __init__(self, message: str, *, code: str, conflict: bool = False) -> None:
        super().__init__(message)
        self.code = code
        self.conflict = conflict


def latest_goal(store: Any, session_id: str) -> dict[str, Any] | None:
    """Return the newest ``goal.updated`` payload for a session, if any.

    审计 H-1：曾用 list_events(limit=2000)——它只返回会话**最早**的 2000 条
    事件；goal 长循环正是制造 >2000 事件的主力场景，越过后所有 goal 工具
    都读到陈旧状态（REST 409、可重复建目标）。改用与 runtime._execute 一致
    的 latest_event（seq DESC 取最新），消除同会话两套目标视图。
    """
    event = store.latest_event(session_id, "goal.updated")
    if event is None:
        return None
    data = event.get("data")
    return data if isinstance(data, dict) else None


def _require_text(value: Any) -> str:
    text = str(value or "").strip()
    if not text:
        raise GoalStateError("目标 text 不能为空。", code="invalid_text")
    return text


def _no_goal_error() -> GoalStateError:
    return GoalStateError("当前会话没有目标。", code="no_goal", conflict=True)


def _state_error(message: str) -> GoalStateError:
    return GoalStateError(message, code="invalid_state", conflict=True)


def goal_created(current: dict[str, Any] | None, text: Any) -> dict[str, Any]:
    """Payload for creating a new draft goal (``set_goal`` semantics)."""
    cleaned = _require_text(text)
    if current is not None and current.get("status") == GOAL_ACTIVE:
        raise _state_error(
            f"已有进行中的目标，不能创建新目标。请先完成或阻塞：{current.get('text', '')}"
        )
    now = utc_now()
    return {
        "goal_id": new_id("goal"),
        "text": cleaned,
        "status": GOAL_DRAFT,
        "created_at": now,
        "updated_at": now,
    }


def goal_edited(current: dict[str, Any] | None, text: Any) -> dict[str, Any]:
    """Payload for editing the current goal (draft/active only)."""
    cleaned = _require_text(text)
    if current is None:
        raise _no_goal_error()
    if current.get("status") not in (GOAL_DRAFT, GOAL_ACTIVE):
        raise _state_error(f"目标已结束（{current.get('status')}），不能再修改。")
    goal = dict(current)
    goal["text"] = cleaned
    goal["updated_at"] = utc_now()
    return goal


def goal_started(current: dict[str, Any] | None) -> dict[str, Any]:
    """Payload for starting the current goal (draft -> active)."""
    if current is None:
        raise _no_goal_error()
    status = current.get("status")
    if status == GOAL_ACTIVE:
        raise _state_error("目标已经在进行中，无需重复开始。")
    if status != GOAL_DRAFT:
        raise _state_error(f"只有 draft 目标可以开始，当前状态为 {status}。")
    now = utc_now()
    goal = dict(current)
    goal["status"] = GOAL_ACTIVE
    goal["started_at"] = now
    goal["updated_at"] = now
    return goal


def goal_completed(current: dict[str, Any] | None) -> dict[str, Any]:
    """Payload for completing the current goal (active -> completed)."""
    if current is None:
        raise _no_goal_error()
    if current.get("status") != GOAL_ACTIVE:
        raise _state_error(f"只有进行中的目标可以完成，当前状态为 {current.get('status')}。")
    now = utc_now()
    goal = dict(current)
    goal["status"] = GOAL_COMPLETED
    goal["ended_at"] = now
    goal["updated_at"] = now
    return goal


def goal_blocked(current: dict[str, Any] | None, reason: Any) -> dict[str, Any]:
    """Payload for blocking the current goal (active -> blocked)."""
    cleaned = str(reason or "").strip()
    if not cleaned:
        raise GoalStateError("阻塞原因 reason 不能为空。", code="invalid_text")
    if current is None:
        raise _no_goal_error()
    if current.get("status") != GOAL_ACTIVE:
        raise _state_error(f"只有进行中的目标可以阻塞，当前状态为 {current.get('status')}。")
    now = utc_now()
    goal = dict(current)
    goal["status"] = GOAL_BLOCKED
    goal["reason"] = cleaned
    goal["ended_at"] = now
    goal["updated_at"] = now
    return goal


def goal_paused(current: dict[str, Any] | None) -> dict[str, Any]:
    """Payload for pausing the current goal (active -> paused).

    Pausing only stops automatic goal continuation; it never cancels an
    in-flight run.
    """
    if current is None:
        raise _no_goal_error()
    status = current.get("status")
    if status == GOAL_PAUSED:
        raise _state_error("目标已经暂停，无需重复暂停。")
    if status != GOAL_ACTIVE:
        raise _state_error(f"只有进行中的目标可以暂停，当前状态为 {status}。")
    goal = dict(current)
    goal["status"] = GOAL_PAUSED
    goal["updated_at"] = utc_now()
    return goal


def goal_resumed(current: dict[str, Any] | None) -> dict[str, Any]:
    """Payload for resuming the current goal (paused -> active)."""
    if current is None:
        raise _no_goal_error()
    status = current.get("status")
    if status == GOAL_ACTIVE:
        raise _state_error("目标已经在进行中，无需恢复。")
    if status != GOAL_PAUSED:
        raise _state_error(f"只有已暂停的目标可以恢复，当前状态为 {status}。")
    goal = dict(current)
    goal["status"] = GOAL_ACTIVE
    goal["updated_at"] = utc_now()
    return goal


def goal_deleted(current: dict[str, Any] | None) -> dict[str, Any]:
    """Payload for deleting the current goal (any live status -> deleted)."""
    if current is None:
        raise _no_goal_error()
    if current.get("status") == GOAL_DELETED:
        raise _state_error("目标已经删除，无需重复删除。")
    now = utc_now()
    goal = dict(current)
    goal["status"] = GOAL_DELETED
    goal["ended_at"] = now
    goal["updated_at"] = now
    return goal


def goal_user_started(current: dict[str, Any] | None, text: Any) -> dict[str, Any]:
    """User-facing start: create (or re-text a draft) and activate.

    Reuses ``set_goal`` + ``start_goal`` semantics: creating a new goal is
    only blocked while a goal is active. The caller emits a single
    ``goal.updated`` event, so no partial state is ever written.
    """
    if current is not None and current.get("status") == GOAL_DRAFT:
        draft = goal_edited(current, text)
    else:
        draft = goal_created(current, text)
    return goal_started(draft)


# -- goal tools ----------------------------------------------------------


_MAX_PENDING_CONFIRMATIONS = 256


def _goal_confirmation_key(
    goal: dict[str, Any], reason: str | None = None,
) -> tuple[str, str, str, str, str]:
    """Identity/state snapshot that a pending confirmation is bound to."""
    return (
        str(goal.get("goal_id") or ""),
        str(goal.get("text") or ""),
        str(goal.get("status") or ""),
        str(goal.get("reason") or ""),
        "" if reason is None else str(reason),
    )


def _remember_confirmation(
    pending: dict[str, tuple[str, str, str, str, str]],
    run_id: str,
    key: tuple[str, str, str, str, str],
) -> None:
    pending.pop(run_id, None)
    pending[run_id] = key
    while len(pending) > _MAX_PENDING_CONFIRMATIONS:
        pending.pop(next(iter(pending)))


class _GoalTool:
    """Shared helpers for event-sourced goal state."""

    def _current_goal(self, ctx: ToolContext) -> dict[str, Any] | None:
        return latest_goal(ctx.store, ctx.session_id)

    @staticmethod
    def _no_goal() -> ToolResult:
        return ToolResult("当前没有目标，请先调用 set_goal 创建目标。", is_error=True)

    def _apply(
        self,
        ctx: ToolContext,
        current: dict[str, Any] | None,
        build: Callable[[dict[str, Any] | None], dict[str, Any]],
        success: Callable[[dict[str, Any]], str],
    ) -> ToolResult:
        try:
            goal = build(current)
        except GoalStateError as exc:
            if exc.code == "no_goal":
                return self._no_goal()
            return ToolResult(str(exc), is_error=True)
        ctx.event("goal.updated", goal)
        return ToolResult(success(goal), data=goal)


class SetGoalTool(_GoalTool):
    spec = ToolSpec(
        name="set_goal",
        description="创建目标（draft）；已有 active 时不可创建。",
        parameters={
            "type": "object",
            "properties": {"text": {"type": "string", "description": "目标描述"}},
            "required": ["text"],
        },
    )

    async def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        return self._apply(
            ctx,
            self._current_goal(ctx),
            lambda current: goal_created(current, args.get("text", "")),
            lambda goal: f"已创建目标（draft）：{goal['text']}",
        )


class EditGoalTool(_GoalTool):
    spec = ToolSpec(
        name="edit_goal",
        description="修改当前 draft/active 目标的文本。",
        parameters={
            "type": "object",
            "properties": {"text": {"type": "string", "description": "修改后的目标描述"}},
            "required": ["text"],
        },
    )

    async def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        return self._apply(
            ctx,
            self._current_goal(ctx),
            lambda current: goal_edited(current, args.get("text", "")),
            lambda goal: f"目标已更新（{goal['status']}）：{goal['text']}",
        )


class StartGoalTool(_GoalTool):
    spec = ToolSpec(
        name="start_goal",
        description="开始当前 draft 目标：draft -> active。",
        parameters={"type": "object", "properties": {}},
    )

    async def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        return self._apply(
            ctx,
            self._current_goal(ctx),
            goal_started,
            lambda goal: f"目标已开始：{goal.get('text', '')}",
        )


class CompleteGoalTool(_GoalTool):
    spec = ToolSpec(
        name="complete_goal",
        description="完成 active 目标，需二次确认：同一 run 第二次调用才写入 completed。",
        parameters={"type": "object", "properties": {}},
    )

    def __init__(self) -> None:
        self._pending_confirmations: dict[str, tuple[str, str, str, str, str]] = {}

    async def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        current = self._current_goal(ctx)
        if current is None:
            self._pending_confirmations.pop(ctx.run_id, None)
            return self._no_goal()
        try:
            goal_completed(current)  # validate only; nothing is emitted yet
        except GoalStateError as exc:
            self._pending_confirmations.pop(ctx.run_id, None)
            return ToolResult(str(exc), is_error=True)

        key = _goal_confirmation_key(current)
        if self._pending_confirmations.get(ctx.run_id) != key:
            _remember_confirmation(self._pending_confirmations, ctx.run_id, key)
            return ToolResult(
                f"需要确认：目标「{current.get('text', '')}」将标记为完成。\n"
                "再次调用 complete_goal 之前，先做一次严格自查（不要凭印象）：\n"
                "1) 逐条对照原始要求与待办，每条都要有实际交付物；\n"
                "2) 相关测试/构建/运行验证是否真的执行过，并给出结果；\n"
                "3) 是否还有未验证项、占位、mock 通过或被跳过的检查。\n"
                "任何一条不满足：不要再次调用，继续修复或再跑几轮验证。\n"
                "确认确实完成：再次调用即生效，目标结束（之后用户仍可让你继续）。",
                data={"needs_confirmation": True, "goal": dict(current)},
            )

        self._pending_confirmations.pop(ctx.run_id, None)
        return self._apply(
            ctx,
            current,
            goal_completed,
            lambda goal: f"目标已完成：{goal.get('text', '')}",
        )


class BlockGoalTool(_GoalTool):
    spec = ToolSpec(
        name="block_goal",
        description=(
            "标记 active 目标受阻，需二次确认：同一 run 第二次调用才写入 blocked。"
            "仅限无法绕开的具体阻塞；不确定时先推进或换路径。"
        ),
        parameters={
            "type": "object",
            "properties": {"reason": {"type": "string", "description": "具体阻塞（缺什么、卡在哪）"}},
            "required": ["reason"],
        },
    )

    def __init__(self) -> None:
        self._pending_confirmations: dict[str, tuple[str, str, str, str, str]] = {}

    async def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:

        current = self._current_goal(ctx)
        if current is None:
            self._pending_confirmations.pop(ctx.run_id, None)
            return self._no_goal()
        try:
            reason = str(args.get("reason") or "").strip()
            goal_blocked(current, reason)  # validate only; nothing is emitted yet
        except GoalStateError as exc:
            self._pending_confirmations.pop(ctx.run_id, None)
            return ToolResult(str(exc), is_error=True)

        key = _goal_confirmation_key(current, reason)
        if self._pending_confirmations.get(ctx.run_id) != key:
            _remember_confirmation(self._pending_confirmations, ctx.run_id, key)
            return ToolResult(
                f"需要确认：目标「{current.get('text', '')}」将标记为受阻（原因：{reason}）。\n"
                "再次调用 block_goal 之前，先做一次严格自查：\n"
                "1) 是否用工具实际复现了该阻塞，而不是推断；\n"
                "2) 是否至少尝试过一种替代路径，并记录结果；\n"
                "3) 列出已排除的方案与证据。\n"
                "还有可尝试的路径：不要再次调用，直接继续推进。\n"
                "确认无法绕开：再次调用即生效，目标结束（之后用户仍可让你继续）。",
                data={"needs_confirmation": True, "goal": dict(current), "reason": reason},
            )

        self._pending_confirmations.pop(ctx.run_id, None)
        return self._apply(
            ctx,
            current,
            lambda goal: goal_blocked(goal, reason),
            lambda goal: f"目标已标记受阻：{goal.get('text', '')}（{reason}）",
        )


class PauseGoalTool(_GoalTool):
    spec = ToolSpec(
        name="pause_goal",
        description="暂停进行中的目标：active → paused。",
        parameters={"type": "object", "properties": {}},
    )

    async def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        return self._apply(
            ctx,
            self._current_goal(ctx),
            goal_paused,
            lambda goal: f"目标已暂停：{goal.get('text', '')}",
        )


class ResumeGoalTool(_GoalTool):
    spec = ToolSpec(
        name="resume_goal",
        description="恢复暂停目标：paused -> active。",
        parameters={"type": "object", "properties": {}},
    )

    async def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        return self._apply(
            ctx,
            self._current_goal(ctx),
            goal_resumed,
            lambda goal: f"目标已恢复：{goal.get('text', '')}",
        )


class DeleteGoalTool(_GoalTool):
    spec = ToolSpec(
        name="delete_goal",
        description="删除当前目标（任意状态），保留历史事件。",
        parameters={"type": "object", "properties": {}},
    )

    async def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        return self._apply(
            ctx,
            self._current_goal(ctx),
            goal_deleted,
            lambda goal: f"目标已删除：{goal.get('text', '')}",
        )
