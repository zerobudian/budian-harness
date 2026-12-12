from __future__ import annotations

import asyncio
from typing import Any, Callable, Literal

from .approval_rules import classify as classify_by_rule
from .ids import new_id
from .store import EventStore

Decision = Literal["allow", "allow_always", "deny"]

# Tools that never need an approval prompt: they either ask the user a question,
# block on a wait, or only touch the session's own plan/goal/history state.
NON_SENSITIVE_TOOLS = frozenset({
    "ask_user",
    "wait",
    "update_plan",
    "set_goal",
    "edit_goal",
    "start_goal",
    "complete_goal",
    "block_goal",
    "pause_goal",
    "resume_goal",
    "delete_goal",
    "search_history",
    "read_history",
    "read_skill",
    "list_agents",
})


class PermissionManager:
    """Approval gate for sensitive tools.

    "替我审批" only intercepts tools marked sensitive; "完全权限" bypasses the
    gate. The request/response pair is persisted as events so the UI can render
    and resolve it even after a reconnect.
    """

    def __init__(
        self,
        *,
        store: EventStore,
        emit: Callable[[str, str, dict[str, Any]], dict[str, Any]],
        timeout: float = 600,
    ):
        self.store = store
        self.emit = emit
        self.timeout = timeout
        # 可选：替审批模式下的「AI 审计员」。返回 (是否放行, 理由) 或 None 表示
        # 无法判断（此时回退到询问用户）。
        self.auditor: Callable[..., Any] | None = None
        self._pending: dict[str, asyncio.Future[tuple[str, bool]]] = {}
        self._run_pending: dict[str, set[str]] = {}
        self._meta: dict[str, dict[str, Any]] = {}

    async def authorize(
        self,
        *,
        session_id: str,
        run_id: str,
        tool: str,
        arguments: dict[str, Any],
        mode: str,
        sensitive: bool | None = None,
    ) -> tuple[bool, str]:
        if mode == "full":
            return True, "full"
        # PRD：替我审批只拦截“部分敏感工具”。工具自身的 sensitive 标记是权威来源。
        if sensitive is False:
            return True, "non-sensitive"
        if sensitive is None and tool in NON_SENSITIVE_TOOLS:
            return True, "non-sensitive"
        if self.store.is_tool_remembered(session_id, tool):
            return True, "remembered"
        # 确定性规则：可证明只读的命令不必等一次模型往返（审计 A3）。
        ruled = classify_by_rule(tool, arguments)
        if ruled is not None:
            allowed, reason = ruled
            self.emit(session_id, "approval.ruled", {
                "tool": tool,
                "allowed": bool(allowed),
                "reason": str(reason)[:200],
            })
            return bool(allowed), "rule"
        # 疑难情况交给一个新起的 AI 审计员：只看工具、参数与近期上下文，
        # 不给它工具，避免它自己产生副作用；失败就回退到人工审批。
        if self.auditor is not None:
            try:
                verdict = await asyncio.wait_for(
                    self.auditor(tool=tool, arguments=arguments, session_id=session_id),
                    timeout=25,
                )
            except Exception:
                verdict = None
            if verdict is not None:
                allowed, reason = verdict
                self.emit(session_id, "approval.audited", {
                    "tool": tool,
                    "allowed": bool(allowed),
                    "reason": str(reason)[:500],
                })
                return bool(allowed), "auditor"

        approval_id = new_id("apr")
        future: asyncio.Future[tuple[str, bool]] = asyncio.get_running_loop().create_future()
        self._pending[approval_id] = future
        self._run_pending.setdefault(run_id, set()).add(approval_id)
        payload = {
            "approval_id": approval_id,
            "run_id": run_id,
            "session_id": session_id,
            "tool": tool,
            "arguments": arguments,
            "options": ["allow", "allow_always", "deny"],
        }
        self._meta[approval_id] = payload
        self.emit(session_id, "approval.requested", payload)
        try:
            decision, remember = await asyncio.wait_for(future, timeout=self.timeout)
        except asyncio.TimeoutError:
            self.emit(session_id, "approval.resolved", {
                "approval_id": approval_id,
                "run_id": run_id,
                "decision": "timeout",
                "remembered": False,
            })
            return False, "approval timed out"
        finally:
            self._pending.pop(approval_id, None)
            self._meta.pop(approval_id, None)
            pending = self._run_pending.get(run_id)
            if pending is not None:
                pending.discard(approval_id)
                if not pending:
                    self._run_pending.pop(run_id, None)

        if remember and decision != "deny":
            self.store.remember_tool(session_id, tool)
        self.emit(session_id, "approval.resolved", {
            "approval_id": approval_id,
            "run_id": run_id,
            "decision": decision,
            "remembered": remember and decision != "deny",
        })
        return decision in {"allow", "allow_always"}, decision

    def resolve(self, approval_id: str, decision: Decision, *, remember: bool = False) -> bool:
        future = self._pending.get(approval_id)
        if future is None or future.done():
            return False
        if decision == "allow_always":
            remember = True
        else:
            remember = False
        future.set_result((decision, remember))
        return True

    def pending(self, session_id: str | None = None) -> list[dict[str, Any]]:
        return [
            payload for payload in self._meta.values()
            if session_id is None or payload.get("session_id") == session_id
        ]

    def cancel_run(self, run_id: str) -> None:
        for approval_id in list(self._run_pending.get(run_id, ())):
            future = self._pending.pop(approval_id, None)
            self._meta.pop(approval_id, None)
            if future is not None and not future.done():
                future.cancel()
        self._run_pending.pop(run_id, None)
