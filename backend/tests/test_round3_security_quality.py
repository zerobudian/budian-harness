"""Round-3 safety and correctness regressions from the read-only audits."""

from __future__ import annotations

import asyncio
import os
from pathlib import Path
from typing import Any

import pytest

from budian_harness.approval_rules import (
    classify_shell,
    shell_explicit_approval_reason,
)
from budian_harness.path_policy import is_credential_path_resolved
from budian_harness.permission_rules import build_scope
from budian_harness.permissions import PermissionManager
from budian_harness.questions import QuestionManager
from budian_harness.store import EventStore
from budian_harness.tools.base import ToolContext
from budian_harness.tools.directives import UpdateDirectivesTool
from budian_harness.tools.files import (
    EditFileTool,
    GrepTool,
    ReadFileTool,
    _denied_path,
)
from budian_harness.tools.shell import ShellTool


def test_double_slash_scope_is_not_reused_and_paths_stay_denied(tmp_path: Path):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    secret = data_dir / "secrets.json"
    secret.write_text('{"key": "hidden"}', encoding="utf-8")
    workspace = tmp_path / "ws"
    workspace.mkdir()
    ctx = ToolContext(
        session_id="s", run_id="r", workspace=workspace, store=None,
        data_dir=data_dir,
    )

    raw = "//" + str(secret).lstrip("/")
    scope = build_scope(
        "read_file", {"path": raw}, workspace=workspace,
        spec=ReadFileTool.spec, workspace_resolved=True,
    )
    assert not scope.rememberable
    assert "非规范" in scope.reason
    denied = _denied_path(ctx, Path(raw), resolved=True)
    assert denied is not None and "数据目录" in denied
    pseudo = _denied_path(ctx, Path("//proc/self/environ"), resolved=True)
    assert pseudo is not None and "伪文件系统" in pseudo
    result = asyncio.run(ReadFileTool().run({"path": raw}, ctx))
    assert result.is_error and "数据目录" in result.content
    assert is_credential_path_resolved(Path("//etc/shadow"))


def test_read_file_directory_does_not_leak_descriptor(tmp_path: Path):
    ctx = ToolContext(
        session_id="s", run_id="r", workspace=tmp_path, store=None,
    )
    before = len(os.listdir("/proc/self/fd"))
    for _ in range(25):
        result = asyncio.run(ReadFileTool().run({"path": str(tmp_path)}, ctx))
        assert result.is_error
    after = len(os.listdir("/proc/self/fd"))
    assert after <= before + 2


def test_store_rollback_failure_does_not_mask_original_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
):
    import budian_harness.store as store_module

    store = EventStore(tmp_path / "events.sqlite3")
    sid = store.create_session(title="rollback", workspace=str(tmp_path))["id"]
    real_connect = store_module.connect

    class FailingTransaction:
        def __init__(self, path: Path) -> None:
            self._conn = real_connect(path)

        def execute(self, sql: str, *args: Any):
            if sql.strip() == "BEGIN IMMEDIATE":
                raise RuntimeError("begin refused")
            return self._conn.execute(sql, *args)

        def rollback(self) -> None:
            raise RuntimeError("rollback refused")

        def close(self) -> None:
            self._conn.close()

    monkeypatch.setattr(store_module, "connect", lambda path: FailingTransaction(path))
    with pytest.raises(RuntimeError, match="begin refused"):
        store.append_event(sid, "user.message", {"text": "x"})
    with pytest.raises(RuntimeError, match="begin refused"):
        store.append_events_with_checkpoint(
            sid, [("user.message", {"text": "x"})],
            checkpoint={"session_id": sid, "phase": "model_request"},
        )


@pytest.mark.asyncio
async def test_system_credential_paths_require_explicit_shell_approval(tmp_path: Path):
    for path in (
        "/etc/shadow", "/etc/gshadow", "/etc/sudoers", "/etc/sudoers.d/agent",
        "//etc/shadow",
    ):
        command = f"cat {path}"
        assert classify_shell(command) is None, path
        reason = shell_explicit_approval_reason(command)
        assert reason and "敏感" in reason, path
    assert classify_shell("cat README.md") is not None

    store = EventStore(tmp_path / "h.sqlite3")
    events: list[dict[str, Any]] = []
    manager = PermissionManager(
        store=store,
        emit=lambda session_id, event_type, data: events.append({
            "session_id": session_id, "type": event_type, "data": data,
        }),
        timeout=2.0,
    )
    sid = store.create_session(title="shadow", workspace=str(tmp_path))["id"]
    task = asyncio.create_task(manager.authorize(
        session_id=sid, run_id="r", tool="shell",
        arguments={"command": "cat /etc/shadow"}, mode="approval",
        sensitive=True, tool_spec=ShellTool.spec, workspace=tmp_path,
    ))
    for _ in range(200):
        requests = [event for event in events if event["type"] == "approval.requested"]
        if requests:
            break
        await asyncio.sleep(0.005)
    assert requests, "sensitive shell path must request approval"
    assert manager.resolve(requests[0]["data"]["approval_id"], "deny") is True
    allowed, _detail = await asyncio.wait_for(task, timeout=2)
    assert allowed is False


def test_update_directives_persist_failure_does_not_emit_event(tmp_path: Path):
    outside = tmp_path / "outside.md"
    outside.write_text("original", encoding="utf-8")
    workspace = tmp_path / "ws"
    workspace.mkdir()
    (workspace / "AGENTS.md").symlink_to(outside)
    store = EventStore(tmp_path / "h.sqlite3")
    sid = store.create_session(title="directives", workspace=str(workspace))["id"]
    ctx = ToolContext(
        session_id=sid, run_id="r", workspace=workspace, store=store,
        emit=lambda etype, data: store.append_event(sid, etype, data),
    )
    result = asyncio.run(UpdateDirectivesTool().run(
        {"session_rules": "必须跑测试", "persist_rules": True}, ctx,
    ))
    assert result.is_error is True
    assert "符号链接" in result.content and "AGENTS.md" in result.content
    assert store.latest_event(sid, "session.directives") is None
    assert outside.read_text(encoding="utf-8") == "original"


@pytest.mark.asyncio
async def test_question_answer_normalized_canonicalizes_choice():
    events: list[dict[str, Any]] = []
    manager = QuestionManager(
        emit=lambda session_id, event_type, data: events.append({
            "session_id": session_id, "type": event_type, "data": data,
        }),
        timeout=5,
    )
    task = asyncio.create_task(manager.ask("ses", "run", [{
        "question": "选择数据库？",
        "options": [{"label": "SQLite"}, {"label": "Postgres"}],
    }]))
    for _ in range(200):
        pending = manager.pending("ses")
        if pending:
            break
        await asyncio.sleep(0)
    question_id = pending[0]["question_id"]
    normalized = manager.answer_normalized(
        question_id, [{"question_id": "q1", "choice": "A"}],
    )
    assert normalized == [{"question_id": "q1", "choice": "SQLite"}]
    result = await asyncio.wait_for(task, timeout=1)
    assert result["answers"] == normalized
    answered = [event for event in events if event["type"] == "question.answered"]
    assert answered[0]["data"]["answers"] == normalized


def test_edit_file_preserves_crlf_and_rejects_empty_or_bad_boolean(tmp_path: Path):
    target = tmp_path / "windows.txt"
    target.write_bytes(b"alpha\r\nbeta\r\ngamma\r\n")
    ctx = ToolContext(
        session_id="s", run_id="r", workspace=tmp_path, store=None,
    )
    tool = EditFileTool()
    result = asyncio.run(tool.run({
        "path": "windows.txt",
        "old_string": "beta\ngamma",
        "new_string": "beta\ndelta",
    }, ctx))
    assert not result.is_error
    assert target.read_bytes() == b"alpha\r\nbeta\r\ndelta\r\n"

    before = target.read_bytes()
    empty = asyncio.run(tool.run({
        "path": "windows.txt", "old_string": "", "new_string": "x",
    }, ctx))
    assert empty.is_error and "不能为空" in empty.content
    assert target.read_bytes() == before

    bad_bool = asyncio.run(tool.run({
        "path": "windows.txt", "old_string": "delta", "new_string": "x",
        "replace_all": "false",
    }, ctx))
    assert bad_bool.is_error and "布尔" in bad_bool.content
    assert target.read_bytes() == before


def test_edit_file_matches_cr_only_and_mixed_eol_preserving_untouched_bytes(tmp_path: Path):
    ctx = ToolContext(
        session_id="s", run_id="r", workspace=tmp_path, store=None,
    )
    tool = EditFileTool()
    cr = tmp_path / "classic-mac.txt"
    cr.write_bytes(b"alpha\rbeta\rgamma\r")
    result = asyncio.run(tool.run({
        "path": "classic-mac.txt",
        "old_string": "beta\ngamma",
        "new_string": "beta\ndelta",
    }, ctx))
    assert not result.is_error, result.content
    assert cr.read_bytes() == b"alpha\rbeta\rdelta\r"

    mixed = tmp_path / "mixed.txt"
    mixed.write_bytes(b"one\r\ntwo\nthree\r\nfour\r\n")
    result = asyncio.run(tool.run({
        "path": "mixed.txt",
        "old_string": "three\nfour",
        "new_string": "THREE\nFOUR",
    }, ctx))
    assert not result.is_error, result.content
    # 目标行原本是 CRLF，就局部还原 CRLF；前面的 CRLF 与 LF 不被重写。
    assert mixed.read_bytes() == b"one\r\ntwo\nTHREE\r\nFOUR\r\n"


def test_boolean_arguments_reject_non_boolean_strings(tmp_path: Path):
    (tmp_path / "a.txt").write_text("Alpha\n", encoding="utf-8")
    ctx = ToolContext(
        session_id="s", run_id="r", workspace=tmp_path, store=None,
    )
    grep_result = asyncio.run(GrepTool().run({
        "pattern": "alpha", "ignore_case": "false",
    }, ctx))
    assert grep_result.is_error and "ignore_case" in grep_result.content

    store = EventStore(tmp_path / "h.sqlite3")
    sid = store.create_session(title="bool", workspace=str(tmp_path))["id"]
    events: list[dict[str, Any]] = []
    directives_ctx = ToolContext(
        session_id=sid, run_id="r", workspace=tmp_path, store=store,
        emit=lambda event_type, data: events.append({
            "type": event_type, "data": data,
        }),
    )
    directive_result = asyncio.run(UpdateDirectivesTool().run({
        "session_rules": "必须跑测试", "persist_rules": "false",
    }, directives_ctx))
    assert directive_result.is_error and "persist_rules" in directive_result.content
    assert events == []
    assert not (tmp_path / "AGENTS.md").exists()
