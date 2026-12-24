from __future__ import annotations

import asyncio
import os
from pathlib import Path
from typing import Any, Callable, Literal

from .approval_rules import (
    classify as classify_by_rule,
    shell_explicit_approval_reason,
)
from .ids import new_id
from .path_policy import read_access_reason_resolved
from .permission_rules import (
    RememberScope,
    add_rule,
    build_scope,
    find_matching_rule,
    has_any_rule,
    is_denied,
    mark_rule_used,
)
from .store import EventStore

Decision = Literal["allow", "allow_always", "deny"]


class AuthorizationResult(tuple):
    """Backward-compatible ``(allowed, detail)`` tuple with final scope attached.

    Runtime callers can reuse ``scope.scope`` when ``scope.rememberable`` is
    true instead of resolving the same safe file path a second time.  Plain
    tuple unpacking, equality and truthiness remain identical to a 2-tuple.
    """

    scope: RememberScope | None

    def __new__(
        cls,
        allowed: bool,
        detail: str,
        scope: RememberScope | None = None,
    ) -> "AuthorizationResult":
        result = super().__new__(cls, (allowed, detail))
        result.scope = scope
        return result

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

# 只读文件/搜索工具：正常工区路径免审批，但工区外/凭据路径必须显式审批。
_FILE_READ_TOOLS = frozenset({
    "read_file",
    "list_dir",
    "glob",
    "grep",
    "read_image",
    "repo_map",
})

# 联网外发工具：URL/查询串可能夹带刚从本地读到或用户贴入的敏感内容
# （凭据、令牌、私有文本）。审批模式下一次一审批，不继承 origin 级记住规则。
_OUTBOUND_TOOLS = frozenset({"web_fetch", "web_search"})


def dynamic_sensitive_reason(
    tool: str,
    arguments: Any,
    *,
    workspace: Path | str | None = None,
    workspace_resolved: bool = False,
    resolved_target: Path | None = None,
) -> str | None:
    """Return a reason when ``tool`` must get explicit human approval.

    Public helper for both :meth:`PermissionManager.authorize` and the runtime's
    read-only parallel scheduler.  Signature is stable:

    ``dynamic_sensitive_reason(tool, arguments, *, workspace=None) -> str | None``

    Policy (approval mode only; ``mode == "full"`` still bypasses approvals):

    * ``read_file`` / ``list_dir`` / ``glob`` / ``grep`` / ``read_image``:
      ordinary paths inside ``workspace`` return ``None`` and stay
      auto-approved as before.  Credential locations/files (``~/.ssh``,
      ``~/.aws``, ``~/.config/gcloud``, browser profiles, key/token/secret
      files, etc.) and anything resolving outside ``workspace`` (including
      ``..`` and symlink escapes) return a reason and require explicit
      approval.
    * ``web_fetch`` / ``web_search``: always return a reason because outbound
      requests can exfiltrate local contents; each call needs explicit approval.
    * ``shell`` / ``shell_start``: returns a reason only for credential-path
      accesses or risky repository/config/environment cases detected by
      :func:`approval_rules.shell_explicit_approval_reason`; ordinary shell
      commands keep their existing rule/auditor/human flow.

    The runtime should treat a non-``None`` result as "not safe to run in the
    buffered parallel read-only group" (return ``False`` from
    ``_tool_is_parallel_safe``), passing the same ``workspace`` used for tool
    execution.
    """

    name = str(tool or "")
    args = arguments if isinstance(arguments, dict) else {}

    if name in _OUTBOUND_TOOLS:
        target = args.get("url") if name == "web_fetch" else args.get("query")
        preview = str(target or "").strip().replace("\n", " ")[:120]
        return f"联网外发需每次显式审批：{name} {preview}".rstrip()

    if name in _FILE_READ_TOOLS:
        raw = args.get("path")
        if raw is None or (isinstance(raw, str) and not raw.strip()):
            raw = "."
        if not isinstance(raw, (str, os.PathLike)):
            return "路径参数无效，需显式审批"
        try:
            if workspace is None:
                base = Path.cwd().resolve()
            elif workspace_resolved:
                base = Path(workspace).expanduser()
            else:
                base = Path(workspace).expanduser().resolve()
            if resolved_target is not None:
                target = resolved_target
            else:
                candidate = Path(os.path.expanduser(str(raw)))
                if not candidate.is_absolute():
                    candidate = base / candidate
                target = candidate.resolve(strict=False)
        except (OSError, RuntimeError, ValueError):
            return "路径无法解析，需显式审批"
        return read_access_reason_resolved(target, workspace=base)

    if name in {"shell", "shell_start"}:
        return shell_explicit_approval_reason(args.get("command"), workspace=workspace)

    return None


def _spec_get(spec: Any, key: str, default: Any = None) -> Any:
    if spec is None:
        return default
    if isinstance(spec, dict):
        return spec.get(key, default)
    return getattr(spec, key, default)


def _is_plan_file(arguments: dict[str, Any], workspace: Path | str | None) -> bool:
    """True only when the resolved target is exactly ``<workspace>/plan.md``."""
    if workspace is None:
        return False
    raw = arguments.get("path")
    if not isinstance(raw, str) or not raw.strip():
        return False
    try:
        base = Path(workspace).expanduser().resolve()
        candidate = Path(raw).expanduser()
        if not candidate.is_absolute():
            candidate = base / candidate
        # base is already canonical; compare the resolved target against the
        # literal plan.md entry so a symlinked plan.md cannot redirect writes.
        return candidate.resolve(strict=False) == base / "plan.md"
    except (OSError, RuntimeError, ValueError):
        return False


def _plan_mode_allows(
    tool: str,
    arguments: dict[str, Any],
    tool_spec: Any,
    workspace: Path | str | None,
) -> bool:
    """Hard gate for plan mode: only the explicitly permitted categories pass."""
    if tool_spec is None or tool.startswith("mcp_"):
        return False
    allowed_in_plan = _spec_get(tool_spec, "allowed_in_plan", None)
    if allowed_in_plan is False:
        return False
    if allowed_in_plan is True:
        return True
    if allowed_in_plan is None and bool(_spec_get(tool_spec, "read_only", False)):
        return True
    # Deterministic read-only shell commands (classify_by_rule is conservative).
    if tool == "shell":
        ruled = classify_by_rule(tool, arguments, workspace=workspace)
        if ruled is not None and bool(ruled[0]):
            return True
    if tool in {"write_file", "edit_file"} and _is_plan_file(arguments, workspace):
        return True
    return False


class PermissionManager:
    """Approval gate for sensitive tools.

    Order of decisions is fixed:

    1. plan-mode hard gate (independent of mode / remembered rules);
    2. explicit deny rules;
    3. full-permission mode;
    4. tools declared non-sensitive, and deterministic read-only rules;
    5. narrow allow rules (resource-scoped);
    6. auditing model;
    7. human approval.

    The request/response pair is persisted as events so the UI can render
    and resolve it even after a reconnect.  ``allow_always`` stores a narrow
    ``permission_rules`` row via :mod:`permission_rules`; the legacy
    ``auto_approvals`` table is never read or written here.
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
        # 可选：自动审批模式的裁决员。返回 (是否放行, 理由) 或 None 表示
        # 无法判断（此时回退到询问用户）。
        self.auditor: Callable[..., Any] | None = None
        self._pending: dict[str, asyncio.Future[tuple[str, bool]]] = {}
        self._run_pending: dict[str, set[str]] = {}
        self._meta: dict[str, dict[str, Any]] = {}
        # resolve(allow_always) 写入规则的结果，等待 authorize 落 approval.resolved。
        self._results: dict[str, dict[str, Any]] = {}

    async def authorize(
        self,
        *,
        session_id: str,
        run_id: str,
        tool: str,
        arguments: dict[str, Any],
        mode: str,
        sensitive: bool | None = None,
        tool_spec: Any | None = None,
        workspace: Path | str | None = None,
        plan_mode: bool = False,
        workspace_resolved: bool = False,
    ) -> tuple[bool, str]:
        if not isinstance(arguments, dict):
            arguments = {}
        # 1) 计划模式硬闸：在 deny / full / 规则 / 审计之前，绝不依赖 session mode。
        if plan_mode and not _plan_mode_allows(tool, arguments, tool_spec, workspace):
            return AuthorizationResult(False, "plan_mode", None)

        # 完全权限且没有任何同会话/工具 deny 规则时，不必解析路径或 argv。
        # 存在 deny 规则才回退构建 scope 做精确匹配，保持 deny 对 full 的优先权。
        # read_file 仍构建 scope，供 runtime 复用预解析路径，避免二次 resolve。
        if (
            mode == "full"
            and tool != "read_file"
            and not has_any_rule(self.store, session_id, tool, "deny")
        ):
            return AuthorizationResult(True, "full", None)

        scope = build_scope(
            tool, arguments, workspace=workspace, spec=tool_spec,
            workspace_resolved=workspace_resolved,
        )

        # 2) 显式 deny 规则优先于完全权限。
        denied = find_matching_rule(self.store, session_id, tool, scope, "deny")
        if denied is not None:
            return AuthorizationResult(False, f"denied_by_rule:{denied['id']}", scope)

        # 3) 完全权限。
        if mode == "full":
            return AuthorizationResult(True, "full", scope)

        reusable_target: Path | None = None
        if (
            tool in _FILE_READ_TOOLS
            and scope.scope_type == "file_path"
            and scope.rememberable
            and not scope.reason
        ):
            # _file_scope verified every component is non-symlink, no ``..``
            # and not a directory; its lexical absolute path is canonical.
            reusable_target = Path(scope.scope)
        dynamic_reason = dynamic_sensitive_reason(
            tool, arguments, workspace=workspace,
            workspace_resolved=workspace_resolved,
            resolved_target=reusable_target,
        )
        outbound_explicit = dynamic_reason is not None and tool in _OUTBOUND_TOOLS
        if outbound_explicit:
            # 联网外发不能靠记住 origin 豁免：否则先获批一个无害路径，之后
            # 同一 origin 上带密钥的 URL 就会静默放行。
            scope = RememberScope(
                scope_type=scope.scope_type,
                scope=scope.scope,
                display=scope.display,
                argument_hash=scope.argument_hash,
                rememberable=False,
                reason="联网外发每次都需要明确人工审批，不能保存为规则",
            )

        # 4) 非敏感工具 / 确定性只读规则。动态敏感判定优先于“只读免审批”，
        # 否则 read_file(~/.ssh/id_rsa) 与 web_fetch 会被直接放行。
        if dynamic_reason is None:
            if sensitive is False:
                return AuthorizationResult(True, "non-sensitive", scope)
            if sensitive is None and tool in NON_SENSITIVE_TOOLS:
                return AuthorizationResult(True, "non-sensitive", scope)
            ruled = classify_by_rule(tool, arguments, workspace=workspace)
            if ruled is not None:
                allowed, reason = ruled
                self.emit(session_id, "approval.ruled", {
                    "tool": tool,
                    "allowed": bool(allowed),
                    "reason": str(reason)[:200],
                    "argument_hash": scope.argument_hash,
                })
                return AuthorizationResult(bool(allowed), "rule", scope)

        # 5) 窄范围 allow 规则。文件/凭据路径的精确 allow_always 仍是用户
        # 明确批准过的流程；联网外发则每次都要重新确认。
        # M6：shell 的记住规则只记录 argv+cwd，不记录目标文件的真实路径；
        # 一旦本次调用出现动态敏感原因（目标变成凭据/工作区外/风险仓库），
        # 不允许被旧 allow 规则直接放行，必须重新走审批。
        shell_dynamic = tool in {"shell", "shell_start"} and dynamic_reason is not None
        if not outbound_explicit and not shell_dynamic:
            rule = find_matching_rule(self.store, session_id, tool, scope, "allow")
            if rule is not None:
                mark_rule_used(self.store, rule["id"])
                return AuthorizationResult(True, f"rule:{rule['id']}", scope)

        # 6) 疑难情况交给一个新起的裁决模型：只看工具、参数与近期上下文，
        # 不给它工具，避免它自己产生副作用；失败就回退到人工审批。
        # 动态敏感（凭据/工区外读取、联网外发）不交给自动裁决，必须由人确认。
        if dynamic_reason is None and self.auditor is not None:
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
                    "argument_hash": scope.argument_hash,
                })
                return AuthorizationResult(bool(allowed), "auditor", scope)

        # 7) 人工审批。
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
            "argument_hash": scope.argument_hash,
            "scope_type": scope.scope_type,
            "scope": scope.scope,
            "scope_display": scope.display,
            "rememberable": bool(scope.rememberable),
            "rememberable_reason": scope.reason,
        }
        if dynamic_reason is not None:
            payload["sensitivity_reason"] = dynamic_reason[:300]
        self._meta[approval_id] = payload
        self.emit(session_id, "approval.requested", payload)
        result_info: dict[str, Any] = {}
        try:
            decision, _remember = await asyncio.wait_for(future, timeout=self.timeout)
            result_info = dict(self._results.get(approval_id) or {})
        except asyncio.TimeoutError:
            self.emit(session_id, "approval.resolved", {
                "approval_id": approval_id,
                "run_id": run_id,
                "decision": "timeout",
                "remembered": False,
                "rule_id": None,
                "scope_type": scope.scope_type,
                "scope": scope.scope,
                "scope_display": scope.display,
                "argument_hash": scope.argument_hash,
                "remember_error": None,
            })
            return AuthorizationResult(False, "approval timed out", scope)
        finally:
            self._pending.pop(approval_id, None)
            self._meta.pop(approval_id, None)
            self._results.pop(approval_id, None)
            pending = self._run_pending.get(run_id)
            if pending is not None:
                pending.discard(approval_id)
                if not pending:
                    self._run_pending.pop(run_id, None)

        remembered = bool(result_info.get("remembered"))
        rule_id = result_info.get("rule_id")
        self.emit(session_id, "approval.resolved", {
            "approval_id": approval_id,
            "run_id": run_id,
            "decision": decision,
            "remembered": remembered,
            "rule_id": rule_id,
            "scope_type": scope.scope_type,
            "scope": scope.scope,
            "scope_display": scope.display,
            "argument_hash": scope.argument_hash,
            "remember_error": result_info.get("remember_error"),
        })
        if decision in {"allow", "allow_always"}:
            detail = f"{decision}:{scope.argument_hash}"
            if rule_id:
                detail = f"{detail}:rule:{rule_id}"
            return AuthorizationResult(True, detail, scope)
        return AuthorizationResult(False, decision, scope)

    def resolve(self, approval_id: str, decision: Decision, *, remember: bool = False) -> bool:
        future = self._pending.get(approval_id)
        if future is None or future.done():
            return False
        # Only allow_always persists; allow + remember=true stays one-shot.
        remember = decision == "allow_always"
        result: dict[str, Any] = {
            "remembered": False,
            "rule_id": None,
            "remember_error": None,
        }
        meta = self._meta.get(approval_id)
        if remember:
            if meta is None:
                result["remember_error"] = "审批上下文缺失，未保存规则"
            elif not meta.get("rememberable"):
                result["remember_error"] = (
                    meta.get("rememberable_reason") or "本次调用不能保存为规则"
                )
            else:
                try:
                    scoped = RememberScope(
                        scope_type=str(meta.get("scope_type") or ""),
                        scope=str(meta.get("scope") or ""),
                        display=str(meta.get("scope_display") or meta.get("scope") or ""),
                        argument_hash=str(meta.get("argument_hash") or ""),
                        rememberable=True,
                    )
                    rule = add_rule(
                        self.store,
                        str(meta["session_id"]),
                        str(meta["tool"]),
                        scoped,
                        effect="allow",
                    )
                except Exception as exc:  # noqa: BLE001 - persistence must not break deny/allow
                    result["remember_error"] = f"保存规则失败：{exc}"[:300]
                else:
                    result["remembered"] = True
                    result["rule_id"] = rule["id"]
        self._results[approval_id] = result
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
            self._results.pop(approval_id, None)
            if future is not None and not future.done():
                future.cancel()
        self._run_pending.pop(run_id, None)
