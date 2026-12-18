from __future__ import annotations

import asyncio
import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from budian_harness.permission_rules import (
    RememberScope,
    add_rule,
    build_scope,
    find_matching_rule,
    is_denied,
    list_rules,
    revoke_rule,
)
from budian_harness.permissions import PermissionManager
from budian_harness.store import EventStore
from budian_harness.tools.base import ToolSpec
from budian_harness.tools.state import UpdatePlanTool


WRITE_SPEC = ToolSpec(
    name="write_file",
    description="",
    parameters={
        "type": "object",
        "properties": {"path": {"type": "string"}, "content": {"type": "string"}},
    },
    sensitive=True,
)
EDIT_SPEC = ToolSpec(
    name="edit_file",
    description="",
    parameters={
        "type": "object",
        "properties": {
            "path": {"type": "string"},
            "old_string": {"type": "string"},
            "new_string": {"type": "string"},
        },
    },
    sensitive=True,
)
READ_SPEC = ToolSpec(
    name="read_file",
    description="",
    parameters={"type": "object", "properties": {"path": {"type": "string"}}},
    read_only=True,
)
LIST_SPEC = ToolSpec(
    name="list_dir",
    description="",
    parameters={"type": "object", "properties": {"path": {"type": "string"}}},
    read_only=True,
)
SHELL_SPEC = ToolSpec(
    name="shell",
    description="",
    parameters={"type": "object", "properties": {"command": {"type": "string"}}},
    sensitive=True,
)
EXACT_SPEC = ToolSpec(
    name="schedule_task",
    description="",
    parameters={"type": "object", "properties": {"title": {"type": "string"}}},
    sensitive=True,
)
WEB_FETCH_SPEC = ToolSpec(
    name="web_fetch",
    description="",
    parameters={"type": "object", "properties": {"url": {"type": "string"}}},
)
MCP_SPEC = ToolSpec(
    name="mcp_call",
    description="",
    parameters={"type": "object", "properties": {"name": {"type": "string"}}},
    sensitive=True,
    allowed_in_plan=True,
)


def _manager(tmp_path: Path, timeout: float = 2.0):
    store = EventStore(tmp_path / "h.sqlite3")
    events: list[dict[str, Any]] = []

    def emit(session_id: str, event_type: str, data: dict[str, Any]) -> dict[str, Any]:
        events.append({"session_id": session_id, "type": event_type, "data": data})
        return {}

    manager = PermissionManager(store=store, emit=emit, timeout=timeout)
    sid = store.create_session(title="rules", workspace=str(tmp_path / "ws"))["id"]
    return manager, store, sid, events


async def _wait_approval(events: list[dict[str, Any]], count: int = 1) -> dict[str, Any]:
    for _ in range(500):
        matches = [e for e in events if e["type"] == "approval.requested"]
        if len(matches) >= count:
            return matches[count - 1]
        await asyncio.sleep(0.005)
    raise AssertionError(
        "timed out waiting for approval.requested; got "
        f"{[e['type'] for e in events]}"
    )


async def _approve_always(
    manager: PermissionManager,
    events: list[dict[str, Any]],
    **kwargs: Any,
) -> tuple[bool, str, dict[str, Any]]:
    task = asyncio.create_task(manager.authorize(**kwargs))
    requested = await _wait_approval(events, sum(1 for e in events if e["type"] == "approval.requested") + 1)
    assert manager.resolve(requested["data"]["approval_id"], "allow_always") is True
    allowed, detail = await asyncio.wait_for(task, timeout=2)
    return allowed, detail, requested


def _write_spec(name: str = "write_file") -> ToolSpec:
    if name == "edit_file":
        return EDIT_SPEC
    return WRITE_SPEC


@pytest.mark.asyncio
async def test_allow_always_for_file_only_matches_same_canonical_path(tmp_path: Path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    (workspace / "a.txt").write_text("old", encoding="utf-8")
    (workspace / "b.txt").write_text("old", encoding="utf-8")
    manager, store, sid, events = _manager(tmp_path)
    args = {"path": "a.txt", "content": "new"}

    task = asyncio.create_task(manager.authorize(
        session_id=sid, run_id="r1", tool="write_file", arguments=args,
        mode="approval", sensitive=True, tool_spec=WRITE_SPEC, workspace=workspace,
    ))
    requested = await _wait_approval(events)
    payload = requested["data"]
    expected_path = str((workspace / "a.txt").resolve())
    assert payload["scope_type"] == "file_path"
    assert payload["scope"] == expected_path
    assert payload["scope_display"] == expected_path
    assert payload["rememberable"] is True
    assert len(payload["argument_hash"]) == 64
    assert payload["argument_hash"] == hashlib.sha256(
        ("write_file\n" + json.dumps(args, sort_keys=True, ensure_ascii=False,
                                    separators=(",", ":"))).encode("utf-8")
    ).hexdigest()

    assert manager.resolve(payload["approval_id"], "allow_always") is True
    allowed, detail = await asyncio.wait_for(task, timeout=2)
    assert allowed is True
    assert detail.startswith("allow_always:")
    assert payload["argument_hash"] in detail

    rules = list_rules(store, sid)
    assert len(rules) == 1
    rule = rules[0]
    assert rule["id"].startswith("pmr_")
    assert rule["tool"] == "write_file"
    assert rule["scope_type"] == "file_path"
    assert rule["scope"] == expected_path
    assert rule["effect"] == "allow"

    resolved = [e for e in events if e["type"] == "approval.resolved"][-1]["data"]
    assert resolved["decision"] == "allow_always"
    assert resolved["remembered"] is True
    assert resolved["rule_id"] == rule["id"]
    assert resolved["scope"] == expected_path
    assert resolved["scope_display"] == expected_path
    assert resolved["argument_hash"] == payload["argument_hash"]
    assert rule["id"] in detail

    # Same file + same arguments: matched by the narrow rule, no prompt.
    before_requests = sum(1 for e in events if e["type"] == "approval.requested")
    allowed, again = await asyncio.wait_for(manager.authorize(
        session_id=sid, run_id="r2", tool="write_file", arguments=args,
        mode="approval", sensitive=True, tool_spec=WRITE_SPEC, workspace=workspace,
    ), timeout=2)
    assert allowed is True and again == f"rule:{rule['id']}"
    assert sum(1 for e in events if e["type"] == "approval.requested") == before_requests
    used = find_matching_rule(store, sid, "write_file", build_scope(
        "write_file", args, workspace=workspace, spec=WRITE_SPEC,
    ))
    assert used is not None and used["last_used_at"] is not None

    # Different file: must ask again.
    task = asyncio.create_task(manager.authorize(
        session_id=sid, run_id="r3", tool="write_file",
        arguments={"path": "b.txt", "content": "new"},
        mode="approval", sensitive=True, tool_spec=WRITE_SPEC, workspace=workspace,
    ))
    second = await _wait_approval(events, before_requests + 1)
    assert second["data"]["scope"] == str((workspace / "b.txt").resolve())
    assert second["data"]["scope"] != expected_path
    assert manager.resolve(second["data"]["approval_id"], "deny") is True
    allowed, detail = await asyncio.wait_for(task, timeout=2)
    assert allowed is False and detail == "deny"


@pytest.mark.asyncio
async def test_exact_args_rule_is_scoped_to_sorted_arguments(tmp_path: Path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    manager, store, sid, events = _manager(tmp_path)
    args = {"title": "daily", "at_minute": 60}

    allowed, _detail, requested = await _approve_always(
        manager, events,
        session_id=sid, run_id="r1", tool="schedule_task", arguments=args,
        mode="approval", sensitive=True, tool_spec=EXACT_SPEC, workspace=workspace,
    )
    assert allowed is True
    payload = requested["data"]
    assert payload["scope_type"] == "exact_args"
    assert payload["scope"].startswith("sha256:")
    assert payload["rememberable"] is True
    assert len(list_rules(store, sid)) == 1

    # Same arguments in a different key order -> same exact scope -> no prompt.
    allowed, detail = await asyncio.wait_for(manager.authorize(
        session_id=sid, run_id="r2", tool="schedule_task",
        arguments={"at_minute": 60, "title": "daily"},
        mode="approval", sensitive=True, tool_spec=EXACT_SPEC, workspace=workspace,
    ), timeout=2)
    assert allowed is True and detail.startswith("rule:pmr_")

    # Different arguments -> new prompt.
    before = sum(1 for e in events if e["type"] == "approval.requested")
    task = asyncio.create_task(manager.authorize(
        session_id=sid, run_id="r3", tool="schedule_task",
        arguments={"title": "daily", "at_minute": 61},
        mode="approval", sensitive=True, tool_spec=EXACT_SPEC, workspace=workspace,
    ))
    second = await _wait_approval(events, before + 1)
    assert second["data"]["scope"] != payload["scope"]
    manager.resolve(second["data"]["approval_id"], "deny")
    assert (await asyncio.wait_for(task, timeout=2))[0] is False


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "command",
    [
        "echo hi > out.txt",
        "ls; rm -rf build",
        "cat $HOME/secret",
        "printf 'x' | sh",
        "echo `whoami`",
        "echo hi\nrm -rf build",
        "echo 'unterminated",
    ],
)
async def test_shell_metacharacters_or_parse_errors_are_not_rememberable(
    tmp_path: Path, command: str,
):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    manager, store, sid, events = _manager(tmp_path)
    scope = build_scope(
        "shell", {"command": command}, workspace=workspace, spec=SHELL_SPEC,
    )
    assert scope.scope_type == "shell_argv"
    assert scope.rememberable is False
    assert scope.reason

    allowed, detail, requested = await _approve_always(
        manager, events,
        session_id=sid, run_id="r1", tool="shell", arguments={"command": command},
        mode="approval", sensitive=True, tool_spec=SHELL_SPEC, workspace=workspace,
    )
    # One-shot allow still succeeds, but no rule was written.
    assert allowed is True
    payload = requested["data"]
    assert payload["rememberable"] is False
    assert list_rules(store, sid) == []
    resolved = [e for e in events if e["type"] == "approval.resolved"][-1]["data"]
    assert resolved["remembered"] is False
    assert resolved["rule_id"] is None
    assert resolved["remember_error"]
    assert resolved["scope"] == payload["scope"]


@pytest.mark.asyncio
async def test_shell_rule_matches_exact_argv_and_cwd(tmp_path: Path):
    ws1 = tmp_path / "ws1"
    ws2 = tmp_path / "ws2"
    ws1.mkdir()
    ws2.mkdir()
    manager, store, sid, events = _manager(tmp_path)
    command = "python3 script.py --flag value"

    scope = build_scope(
        "shell", {"command": command, "timeout_seconds": 30},
        workspace=ws1, spec=SHELL_SPEC,
    )
    assert scope.rememberable is True
    data = json.loads(scope.scope)
    assert data == {"argv": ["python3", "script.py", "--flag", "value"], "cwd": str(ws1.resolve())}
    assert str(ws1.resolve()) in scope.display

    allowed, _detail, _requested = await _approve_always(
        manager, events,
        session_id=sid, run_id="r1", tool="shell",
        arguments={"command": command, "timeout_seconds": 30},
        mode="approval", sensitive=True, tool_spec=SHELL_SPEC, workspace=ws1,
    )
    assert allowed is True
    assert len(list_rules(store, sid)) == 1

    # Same argv + cwd (different timeout is not part of the scope): no prompt.
    allowed, detail = await asyncio.wait_for(manager.authorize(
        session_id=sid, run_id="r2", tool="shell",
        arguments={"command": command, "timeout_seconds": 60},
        mode="approval", sensitive=True, tool_spec=SHELL_SPEC, workspace=ws1,
    ), timeout=2)
    assert allowed is True and detail.startswith("rule:pmr_")

    # Same argv but another cwd -> prompt.
    before = sum(1 for e in events if e["type"] == "approval.requested")
    task = asyncio.create_task(manager.authorize(
        session_id=sid, run_id="r3", tool="shell", arguments={"command": command},
        mode="approval", sensitive=True, tool_spec=SHELL_SPEC, workspace=ws2,
    ))
    second = await _wait_approval(events, before + 1)
    assert second["data"]["scope"] != scope.scope
    manager.resolve(second["data"]["approval_id"], "deny")
    assert (await asyncio.wait_for(task, timeout=2))[0] is False

    # Same cwd but different argv -> prompt.
    before = sum(1 for e in events if e["type"] == "approval.requested")
    task = asyncio.create_task(manager.authorize(
        session_id=sid, run_id="r4", tool="shell",
        arguments={"command": "python3 script.py --other"},
        mode="approval", sensitive=True, tool_spec=SHELL_SPEC, workspace=ws1,
    ))
    third = await _wait_approval(events, before + 1)
    assert third["data"]["scope"] != scope.scope
    manager.resolve(third["data"]["approval_id"], "deny")
    assert (await asyncio.wait_for(task, timeout=2))[0] is False


@pytest.mark.asyncio
async def test_symlink_dotdot_and_directories_are_not_rememberable(tmp_path: Path):
    workspace = tmp_path / "ws"
    directory = workspace / "real_dir"
    directory.mkdir(parents=True)
    real = workspace / "real.txt"
    real.write_text("x", encoding="utf-8")
    (workspace / "link.txt").symlink_to(real)
    (workspace / "link_dir").symlink_to(directory, target_is_directory=True)

    cases = [
        ("write_file", {"path": "link.txt", "content": "x"}, WRITE_SPEC, "符号链接"),
        ("write_file", {"path": "link_dir/new.txt", "content": "x"}, WRITE_SPEC, "符号链接"),
        ("write_file", {"path": "../outside.txt", "content": "x"}, WRITE_SPEC, ".."),
    ]
    for tool, args, spec, marker in cases:
        scope = build_scope(tool, args, workspace=workspace, spec=spec)
        assert scope.rememberable is False
        assert marker in scope.reason
        assert scope.scope_type == "file_path"

    # Directories / the workspace root itself never become broad file rules.
    assert build_scope("write_file", {"path": "."}, workspace=workspace, spec=WRITE_SPEC).rememberable is False
    assert build_scope("write_file", {"path": "real_dir"}, workspace=workspace, spec=WRITE_SPEC).rememberable is False
    assert build_scope("list_dir", {"path": "."}, workspace=workspace, spec=LIST_SPEC).rememberable is False
    assert build_scope("list_dir", {}, workspace=workspace, spec=LIST_SPEC).scope_type == "exact_args"

    manager, store, sid, events = _manager(tmp_path)
    for index, (tool, args, spec, _marker) in enumerate(cases):
        allowed, _detail, requested = await _approve_always(
            manager, events,
            session_id=sid, run_id=f"r{index}", tool=tool, arguments=args,
            mode="approval", sensitive=True, tool_spec=spec, workspace=workspace,
        )
        assert allowed is True
        assert requested["data"]["rememberable"] is False
    assert list_rules(store, sid) == []
    resolved = [e for e in events if e["type"] == "approval.resolved"][-1]["data"]
    assert resolved["remembered"] is False
    assert resolved["rule_id"] is None
    assert resolved["remember_error"]


def test_web_fetch_uses_origin_and_other_tools_use_exact_args(tmp_path: Path):
    ws = tmp_path / "ws"
    ws.mkdir()
    first = build_scope(
        "web_fetch", {"url": "https://Example.COM:443/a?x=1#frag"},
        workspace=ws, spec=WEB_FETCH_SPEC,
    )
    second = build_scope(
        "web_fetch", {"url": "https://example.com/another/path"},
        workspace=ws, spec=WEB_FETCH_SPEC,
    )
    assert first.scope_type == "web_origin"
    assert first.scope == "https://example.com"
    assert first.rememberable is True
    assert first.scope == second.scope
    assert first.argument_hash != second.argument_hash

    port = build_scope(
        "web_fetch", {"url": "http://example.com:8080/a"},
        workspace=ws, spec=WEB_FETCH_SPEC,
    )
    assert port.scope == "http://example.com:8080"
    assert port.scope != first.scope

    search = build_scope(
        "web_search", {"query": "token", "count": 3},
        workspace=ws,
        spec=ToolSpec(name="web_search", description="", parameters={}),
    )
    assert search.scope_type == "exact_args"
    assert search.scope.startswith("sha256:")
    assert search.rememberable is True

    unknown = build_scope("read_file", {"path": "a.txt"}, workspace=ws, spec=None)
    assert unknown.rememberable is False
    assert unknown.scope_type == "exact_args"
    mcp = build_scope(
        "mcp_call", {"name": "t"}, workspace=ws,
        spec=ToolSpec(name="mcp_call", description="", parameters={}),
    )
    assert mcp.rememberable is False


@pytest.mark.asyncio
async def test_plan_mode_blocks_writes_even_in_full_mode_and_with_allow_rules(tmp_path: Path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    manager, store, sid, events = _manager(tmp_path)
    args = {"path": "a.txt", "content": "x"}

    # Create a real allow rule first, then prove plan mode still blocks use of it.
    allowed, _detail, requested = await _approve_always(
        manager, events,
        session_id=sid, run_id="r1", tool="write_file", arguments=args,
        mode="approval", sensitive=True, tool_spec=WRITE_SPEC, workspace=workspace,
    )
    assert allowed is True
    rules_before = list_rules(store, sid)
    assert len(rules_before) == 1

    event_count = len(events)
    allowed, detail = await manager.authorize(
        session_id=sid, run_id="r2", tool="write_file", arguments=args,
        mode="full", sensitive=True, tool_spec=WRITE_SPEC, workspace=workspace,
        plan_mode=True,
    )
    assert allowed is False and detail == "plan_mode"
    allowed, detail = await manager.authorize(
        session_id=sid, run_id="r3", tool="write_file",
        arguments={"path": "other.txt", "content": "x"},
        mode="full", sensitive=True, tool_spec=WRITE_SPEC, workspace=workspace,
        plan_mode=True,
    )
    assert allowed is False and detail == "plan_mode"
    assert len(events) == event_count
    assert list_rules(store, sid) == rules_before


@pytest.mark.asyncio
async def test_plan_mode_allows_read_only_tools_and_read_only_shell(tmp_path: Path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    manager, _store, sid, events = _manager(tmp_path)

    allowed, _detail = await manager.authorize(
        session_id=sid, run_id="r1", tool="read_file",
        arguments={"path": "a.txt"}, mode="approval", sensitive=False,
        tool_spec=READ_SPEC, workspace=workspace, plan_mode=True,
    )
    assert allowed is True

    update_plan_spec = UpdatePlanTool().spec
    allowed, _detail = await manager.authorize(
        session_id=sid, run_id="r2", tool="update_plan",
        arguments={"items": []}, mode="approval", sensitive=False,
        tool_spec=update_plan_spec, workspace=workspace, plan_mode=True,
    )
    assert allowed is True

    allowed, detail = await manager.authorize(
        session_id=sid, run_id="r3", tool="shell", arguments={"command": "ls -la"},
        mode="approval", sensitive=True, tool_spec=SHELL_SPEC,
        workspace=workspace, plan_mode=True,
    )
    assert allowed is True and detail == "rule"
    ruled = [e for e in events if e["type"] == "approval.ruled"]
    assert len(ruled) == 1 and ruled[0]["data"]["allowed"] is True

    # Non-read-only shell in plan mode is rejected, even in full mode.
    allowed, detail = await manager.authorize(
        session_id=sid, run_id="r4", tool="shell", arguments={"command": "rm -rf build"},
        mode="full", sensitive=True, tool_spec=SHELL_SPEC,
        workspace=workspace, plan_mode=True,
    )
    assert allowed is False and detail == "plan_mode"
    assert not [e for e in events if e["type"] == "approval.requested"]


@pytest.mark.asyncio
async def test_plan_mode_only_permits_writing_workspace_plan_md(tmp_path: Path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    manager, store, sid, events = _manager(tmp_path)

    for index, (tool, args, spec) in enumerate([
        ("write_file", {"path": "plan.md", "content": "plan"}, WRITE_SPEC),
        ("write_file", {"path": str(workspace / "plan.md"), "content": "plan"}, WRITE_SPEC),
        ("edit_file", {"path": "plan.md", "old_string": "a", "new_string": "b"}, EDIT_SPEC),
        ("write_file", {"path": "sub/../plan.md", "content": "plan"}, WRITE_SPEC),
    ]):
        allowed, _detail = await manager.authorize(
            session_id=sid, run_id=f"ok{index}", tool=tool, arguments=args,
            mode="full", sensitive=True, tool_spec=spec, workspace=workspace,
            plan_mode=True,
        )
        assert allowed is True, (tool, args)

    for index, (tool, args, spec) in enumerate([
        ("write_file", {"path": "not_plan.md", "content": "x"}, WRITE_SPEC),
        ("write_file", {"path": str(tmp_path / "outside-plan.md"), "content": "x"}, WRITE_SPEC),
        ("write_file", {"path": "sub/plan.md", "content": "x"}, WRITE_SPEC),
        ("edit_file", {"path": "other.md", "old_string": "a", "new_string": "b"}, EDIT_SPEC),
    ]):
        allowed, detail = await manager.authorize(
            session_id=sid, run_id=f"no{index}", tool=tool, arguments=args,
            mode="full", sensitive=True, tool_spec=spec, workspace=workspace,
            plan_mode=True,
        )
        assert allowed is False and detail == "plan_mode", (tool, args)

    # A symlinked plan.md must not redirect the plan-mode exception elsewhere.
    target = tmp_path / "outside.md"
    target.write_text("safe", encoding="utf-8")
    (workspace / "plan.md").symlink_to(target)
    allowed, detail = await manager.authorize(
        session_id=sid, run_id="sym", tool="write_file",
        arguments={"path": "plan.md", "content": "evil"},
        mode="full", sensitive=True, tool_spec=WRITE_SPEC, workspace=workspace,
        plan_mode=True,
    )
    assert allowed is False and detail == "plan_mode"
    assert list_rules(store, sid) == []


@pytest.mark.asyncio
async def test_plan_mode_rejects_unknown_mcp_and_explicitly_disallowed_tools(tmp_path: Path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    manager, store, sid, _events = _manager(tmp_path)
    read_only_forbidden = ToolSpec(
        name="write_file", description="", parameters={},
        sensitive=True, read_only=True, allowed_in_plan=False,
    )

    cases = [
        ("mystery", {}, None),
        ("write_file", {"path": "a.txt"}, None),
        ("mcp_call", {"name": "x"}, MCP_SPEC),
        ("write_file", {"path": "plan.md"}, read_only_forbidden),
    ]
    for index, (tool, args, spec) in enumerate(cases):
        allowed, detail = await manager.authorize(
            session_id=sid, run_id=f"r{index}", tool=tool, arguments=args,
            mode="full", sensitive=True, tool_spec=spec, workspace=workspace,
            plan_mode=True,
        )
        assert allowed is False and detail == "plan_mode", (tool, args)
    assert list_rules(store, sid) == []


@pytest.mark.asyncio
async def test_explicit_deny_rule_wins_over_full_mode_and_plan_allowance(tmp_path: Path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    manager, store, sid, _events = _manager(tmp_path)
    args = {"path": "a.txt", "content": "x"}
    scope = build_scope("write_file", args, workspace=workspace, spec=WRITE_SPEC)
    deny = add_rule(store, sid, "write_file", scope, effect="deny")
    assert deny["effect"] == "deny"
    assert is_denied(store, sid, "write_file", scope) is True
    assert find_matching_rule(store, sid, "write_file", scope, "allow") is None

    allowed, detail = await manager.authorize(
        session_id=sid, run_id="r1", tool="write_file", arguments=args,
        mode="full", sensitive=True, tool_spec=WRITE_SPEC, workspace=workspace,
    )
    assert allowed is False
    assert "denied_by_rule" in detail and deny["id"] in detail

    # Deny also wins after the plan-mode gate allows writing plan.md.
    plan_args = {"path": "plan.md", "content": "x"}
    plan_scope = build_scope("write_file", plan_args, workspace=workspace, spec=WRITE_SPEC)
    plan_deny = add_rule(store, sid, "write_file", plan_scope, effect="deny")
    allowed, detail = await manager.authorize(
        session_id=sid, run_id="r2", tool="write_file", arguments=plan_args,
        mode="full", sensitive=True, tool_spec=WRITE_SPEC, workspace=workspace,
        plan_mode=True,
    )
    assert allowed is False
    assert plan_deny["id"] in detail

    # Revoking lifts both denials.
    assert revoke_rule(store, deny["id"]) is True
    assert revoke_rule(store, deny["id"]) is False
    allowed, detail = await manager.authorize(
        session_id=sid, run_id="r3", tool="write_file", arguments=args,
        mode="full", sensitive=True, tool_spec=WRITE_SPEC, workspace=workspace,
    )
    assert allowed is True and detail == "full"


def test_rule_db_helpers_are_idempotent_scoped_and_revocable(tmp_path: Path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    store = EventStore(tmp_path / "h.sqlite3")
    sid_a = store.create_session(title="a", workspace=str(workspace))["id"]
    sid_b = store.create_session(title="b", workspace=str(workspace))["id"]
    scope = build_scope(
        "write_file", {"path": "a.txt", "content": "1"},
        workspace=workspace, spec=WRITE_SPEC,
    )
    assert isinstance(scope, RememberScope)
    first = add_rule(store, sid_a, "write_file", scope)
    second = add_rule(store, sid_a, "write_file", scope)
    assert first["id"] == second["id"]
    assert list_rules(store) == [first]
    assert list_rules(store, sid_a) == [first]
    assert list_rules(store, sid_b) == []
    assert find_matching_rule(store, sid_b, "write_file", scope) is None

    # A plain scope string uses the tool's default scope_type consistently.
    plain = add_rule(store, sid_b, "write_file", "some-scope")
    assert plain["scope_type"] == "file_path"
    assert find_matching_rule(store, sid_b, "write_file", "some-scope")["id"] == plain["id"]

    with pytest.raises(ValueError):
        add_rule(
            store, sid_a, "write_file",
            RememberScope(
                scope_type="file_path", scope="/etc/passwd", display="/etc/passwd",
                argument_hash="x", rememberable=False, reason="not saveable",
            ),
        )
    assert revoke_rule(store, first["id"]) is True
    assert [r["id"] for r in list_rules(store, sid_a)] == []


@pytest.mark.asyncio
async def test_timeout_and_cancel_stay_fail_closed_without_rules(tmp_path: Path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    manager, store, sid, events = _manager(tmp_path, timeout=0.05)
    args = {"path": "a.txt", "content": "x"}

    allowed, detail = await manager.authorize(
        session_id=sid, run_id="timeout", tool="write_file", arguments=args,
        mode="approval", sensitive=True, tool_spec=WRITE_SPEC, workspace=workspace,
    )
    assert allowed is False and detail == "approval timed out"
    resolved = [e for e in events if e["type"] == "approval.resolved"][-1]["data"]
    assert resolved["decision"] == "timeout"
    assert resolved["remembered"] is False
    assert resolved["rule_id"] is None
    assert resolved["scope"] == str((workspace / "a.txt").resolve())
    assert resolved["argument_hash"]
    assert list_rules(store, sid) == []

    manager.timeout = 5
    task = asyncio.create_task(manager.authorize(
        session_id=sid, run_id="cancel", tool="write_file", arguments=args,
        mode="approval", sensitive=True, tool_spec=WRITE_SPEC, workspace=workspace,
    ))
    await _wait_approval(events, 2)
    manager.cancel_run("cancel")
    with pytest.raises(asyncio.CancelledError):
        await asyncio.wait_for(task, timeout=1)
    assert manager.pending(sid) == []
    assert list_rules(store, sid) == []


@pytest.mark.asyncio
async def test_legacy_auto_approvals_never_skip_the_gate(tmp_path: Path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    manager, store, sid, events = _manager(tmp_path)
    # Simulate a database written by the old tool-name-only implementation.
    store.remember_tool(sid, "write_file")
    assert store.is_tool_remembered(sid, "write_file") is True

    task = asyncio.create_task(manager.authorize(
        session_id=sid, run_id="r1", tool="write_file",
        arguments={"path": "a.txt", "content": "x"},
        mode="approval", sensitive=True, tool_spec=WRITE_SPEC, workspace=workspace,
    ))
    requested = await _wait_approval(events)
    assert requested["data"]["tool"] == "write_file"
    manager.resolve(requested["data"]["approval_id"], "allow")
    allowed, detail = await asyncio.wait_for(task, timeout=2)
    assert allowed is True and detail.startswith("allow:")
    # Neither a one-shot allow nor the legacy row creates a permission rule.
    assert list_rules(store, sid) == []
