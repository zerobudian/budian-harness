from __future__ import annotations

import os
import shutil
import subprocess
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest

import budian_harness.tools.files as files_mod
from budian_harness.skills import SkillManager
from budian_harness.store import EventStore
from budian_harness.tools import ToolContext
from budian_harness.tools.files import EditFileTool, GrepTool, ReadFileTool, WriteFileTool
from budian_harness.tools.schedule import ScheduleTaskTool
from budian_harness.tools.skill import InstallSkillTool
from budian_harness.workspaces import WorkspaceService
from budian_harness.worktrees import WorktreeError, WorktreeManager


def _run_git(args: list[str], check: bool = True) -> subprocess.CompletedProcess[str]:
    completed = subprocess.run(
        ["git", *args], text=True, capture_output=True, check=False
    )
    if check and completed.returncode != 0:
        raise AssertionError(f"git {' '.join(args)} failed: {completed.stderr}")
    return completed


def _git_out(repo: Path, *args: str) -> str:
    return _run_git(["-C", str(repo), *args]).stdout


def _branch_exists(repo: Path, branch: str) -> bool:
    return _run_git(
        ["-C", str(repo), "rev-parse", "--verify", "--quiet", f"refs/heads/{branch}"],
        check=False,
    ).returncode == 0


@pytest.fixture()
def wt_env(tmp_path: Path) -> SimpleNamespace:
    repo = tmp_path / "repo"
    repo.mkdir()
    _run_git(["init", "-q", "-b", "main", str(repo)])
    _run_git(["-C", str(repo), "config", "user.name", "Test"])
    _run_git(["-C", str(repo), "config", "user.email", "test@example.com"])
    (repo / "a.txt").write_text("base a\n", encoding="utf-8")
    (repo / "sub").mkdir()
    (repo / "sub" / "c.txt").write_text("base c\n", encoding="utf-8")
    (repo / ".gitignore").write_text("ignored.txt\n", encoding="utf-8")
    _run_git(["-C", str(repo), "add", "."])
    _run_git(["-C", str(repo), "commit", "-qm", "initial"])

    store = EventStore(tmp_path / "state" / "harness.sqlite3")
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    service = WorkspaceService(store, data_dir=data_dir)
    project = service.create_project("p", [str(repo)])
    root = project["roots"][0]
    parent = store.create_session(
        title="parent",
        workspace=str(repo),
        project_id=project["id"],
        project_workspace_id=root["id"],
        run_location="current",
    )
    manager = WorktreeManager(store, service)
    return SimpleNamespace(
        tmp_path=tmp_path,
        repo=repo,
        store=store,
        service=service,
        project=project,
        root=root,
        parent=parent,
        manager=manager,
    )


def _make_worktree(env: SimpleNamespace, session_id: str, *, activate: bool = False) -> dict:
    row = env.manager.create(env.root["id"], env.parent["id"], session_id=session_id)
    if activate:
        row = env.manager.activate(row["id"])
    return row


# -- H6: grep worker must not import modules from process cwd/env ------------
@pytest.mark.asyncio
async def test_fix_h6_grep_worker_ignores_cwd_and_python_env(tmp_path, monkeypatch):
    evil = tmp_path / "evil-cwd"
    evil.mkdir()
    ws = tmp_path / "ws"
    ws.mkdir()
    marker = tmp_path / "rce-marker.txt"
    (evil / "json.py").write_text(
        "import pathlib\n"
        f"pathlib.Path({str(marker)!r}).write_text('rce')\n"
        "raise SystemExit(7)\n",
        encoding="utf-8",
    )
    (ws / "a.txt").write_text("needle in workspace\n", encoding="utf-8")
    monkeypatch.chdir(evil)
    monkeypatch.setenv("PYTHONPATH", str(evil))
    ctx = ToolContext(session_id="s", run_id="r", workspace=ws, store=None)
    result = await GrepTool().run({"pattern": "needle", "path": "."}, ctx)
    assert result.is_error is False
    assert "a.txt" in result.content
    assert not marker.exists()


# -- H5: recursive grep skips credential files unless explicitly targeted ---
@pytest.mark.asyncio
async def test_fix_h5_recursive_grep_skips_credentials_but_explicit_read_still_works(tmp_path):
    ws = tmp_path / "ws"
    (ws / "sub" / ".ssh").mkdir(parents=True)
    (ws / ".env").write_text("API_KEY=supersecret123\n", encoding="utf-8")
    (ws / "sub" / ".ssh" / "id_rsa").write_text(
        "SECRETKEYMATERIAL\n", encoding="utf-8"
    )
    (ws / "notes.txt").write_text("API_KEY=ordinary\n", encoding="utf-8")
    ctx = ToolContext(
        session_id="s", run_id="r", workspace=ws, store=None, mode="approval"
    )
    scan = await GrepTool().run(
        {"pattern": "API_KEY|SECRETKEYMATERIAL", "path": "."}, ctx
    )
    assert scan.is_error is False
    assert "notes.txt" in scan.content
    assert "API_KEY=supersecret123" not in scan.content
    assert "sub/.ssh/id_rsa" not in scan.content
    assert "跳过 2 个敏感凭据文件" in scan.content

    explicit = await GrepTool().run(
        {"pattern": "SECRETKEYMATERIAL", "path": "sub/.ssh/id_rsa"}, ctx
    )
    assert explicit.is_error is False
    assert "SECRETKEYMATERIAL" in explicit.content


# -- M9: read tool rejects an opened target that differs from the request ----
@pytest.mark.asyncio
async def test_fix_m9_read_file_rejects_swapped_symlink_target(tmp_path):
    ws = tmp_path / "ws"
    ws.mkdir()
    outside = tmp_path / "outside"
    (outside / ".ssh").mkdir(parents=True)
    secret = outside / ".ssh" / "id_rsa"
    secret.write_text("TOP-SECRET-KEY\n", encoding="utf-8")
    link = ws / "notes.txt"
    link.symlink_to(secret)
    ctx = ToolContext(
        session_id="s", run_id="r", workspace=ws, store=None, mode="approval"
    )
    result = await ReadFileTool().run({"path": "notes.txt"}, ctx)
    assert result.is_error is True
    assert "TOP-SECRET-KEY" not in result.content


# -- M10: install_skill rejects sources under data_dir (and credential zips) -
@pytest.mark.asyncio
async def test_fix_m10_install_skill_rejects_data_dir_and_credential_zip_member(tmp_path):
    ws = tmp_path / "ws"
    data_dir = ws / ".data"
    data_dir.mkdir(parents=True)
    private = data_dir / "private.md"
    private.write_text(
        "---\nname: private\ndescription: private\n---\nSECRET-FROM-DATA-DIR\n",
        encoding="utf-8",
    )
    manager = SkillManager(data_dir)
    ctx = ToolContext(
        session_id="s",
        run_id="r",
        workspace=ws,
        store=None,
        data_dir=data_dir,
        runtime=SimpleNamespace(skill_manager=manager),
    )
    result = await InstallSkillTool().run({"path": ".data/private.md"}, ctx)
    assert result.is_error is True
    assert "数据目录" in result.content
    assert manager.get_skill("private") is None

    archive = ws / "bundle.zip"
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("SKILL.md", "---\nname: x\ndescription: x\n---\nbody\n")
        zf.writestr(".ssh/config", "Host *\n")
    zipped = await InstallSkillTool().run({"path": "bundle.zip"}, ctx)
    assert zipped.is_error is True
    assert "敏感凭据" in zipped.content


# -- L12: write/edit size cap before reading old content ---------------------
@pytest.mark.asyncio
async def test_fix_l12_write_and_edit_refuse_oversized_existing_file(tmp_path, monkeypatch):
    monkeypatch.setattr(files_mod, "_FILE_EDIT_MAX_BYTES", 64)
    target = tmp_path / "big.txt"
    original = "x" * 200 + "\n"
    target.write_text(original, encoding="utf-8")
    ctx = ToolContext(
        session_id="s", run_id="r", workspace=tmp_path, store=None, mode="full"
    )
    written = await WriteFileTool().run({"path": "big.txt", "content": "new\n"}, ctx)
    assert written.is_error is True
    assert "过大" in written.content
    assert target.read_text(encoding="utf-8") == original

    edited = await EditFileTool().run(
        {"path": "big.txt", "old_string": "x", "new_string": "y"}, ctx
    )
    assert edited.is_error is True
    assert "过大" in edited.content
    assert target.read_text(encoding="utf-8") == original


# -- M11: schedule tool can only bind/manage the current session -------------
@pytest.mark.asyncio
async def test_fix_m11_schedule_tool_is_scoped_to_current_session(tmp_path):
    store = EventStore(tmp_path / "harness.sqlite3")
    owner = ToolContext(
        session_id="ses_owner", run_id="run_owner", workspace=tmp_path, store=store
    )
    other = ToolContext(
        session_id="ses_other", run_id="run_other", workspace=tmp_path, store=store
    )
    created = await ScheduleTaskTool().run(
        {"action": "create", "title": "日报", "prompt": "写日报", "every": "2h"}, owner
    )
    assert not created.is_error, created.content
    row = store.list_schedules()[0]
    assert row["session_id"] == "ses_owner"
    assert row["workspace"] == str(tmp_path)
    schedule_id = row["id"]

    # Another session cannot list or operate on the owner's schedule.
    listed_other = await ScheduleTaskTool().run({"action": "list"}, other)
    assert "还没有定时任务" in listed_other.content
    for action in ("pause", "resume", "cancel"):
        denied = await ScheduleTaskTool().run(
            {"action": action, "id": schedule_id}, other
        )
        assert denied.is_error is True, action
    updated_other = await ScheduleTaskTool().run(
        {"action": "update", "id": schedule_id, "title": "hijack"}, other
    )
    assert updated_other.is_error is True
    assert store.get_schedule(schedule_id)["title"] == "日报"
    assert store.get_schedule(schedule_id)["enabled"] == 1

    # Cross-session/null/new-session creation and rebinding are rejected.
    for bad in (
        {"action": "create", "title": "x", "prompt": "y", "every": "2h", "session_id": "ses_other"},
        {"action": "create", "title": "x", "prompt": "y", "every": "2h", "session_id": None},
        {"action": "create", "title": "x", "prompt": "y", "every": "2h", "session_id": ""},
        {"action": "update", "id": schedule_id, "session_id": "ses_other"},
        {"action": "update", "id": schedule_id, "session_id": None},
    ):
        result = await ScheduleTaskTool().run(bad, owner)
        assert result.is_error is True, bad
    assert len(store.list_schedules()) == 1
    assert store.get_schedule(schedule_id)["session_id"] == "ses_owner"

    # Same-session operations still work.
    assert "已暂停" in (
        await ScheduleTaskTool().run({"action": "pause", "id": schedule_id}, owner)
    ).content
    assert "已恢复" in (
        await ScheduleTaskTool().run({"action": "resume", "id": schedule_id}, owner)
    ).content
    updated = await ScheduleTaskTool().run(
        {"action": "update", "id": schedule_id, "title": "新日报", "session_id": "ses_owner"},
        owner,
    )
    assert not updated.is_error, updated.content
    assert store.get_schedule(schedule_id)["title"] == "新日报"
    cancelled = await ScheduleTaskTool().run(
        {"action": "cancel", "id": schedule_id}, owner
    )
    assert "已删除" in cancelled.content
    assert store.list_schedules() == []


# -- M5: worktree git ops strip inherited GIT_* and reject risky repo config --
def test_fix_m5_git_env_strips_injection_and_hooks_are_neutralized(wt_env, monkeypatch):
    monkeypatch.setenv("GIT_CONFIG_COUNT", "1")
    monkeypatch.setenv("GIT_CONFIG_KEY_0", "core.hooksPath")
    monkeypatch.setenv("GIT_CONFIG_VALUE_0", ".githooks")
    monkeypatch.setenv("GIT_DIR", str(wt_env.tmp_path / "other-git"))
    monkeypatch.setenv("GIT_EXTERNAL_DIFF", "sh -c 'touch /tmp/should-not-run'")

    env = WorktreeManager._git_env()
    assert not any(
        key.startswith("GIT_")
        and key
        not in {
            "GIT_CONFIG_NOSYSTEM",
            "GIT_CONFIG_GLOBAL",
            "GIT_TERMINAL_PROMPT",
        }
        for key in env
    )
    assert env["GIT_CONFIG_GLOBAL"] == os.devnull
    assert env["GIT_CONFIG_NOSYSTEM"] == "1"

    marker = wt_env.tmp_path / "hook-ran.txt"
    hook = wt_env.repo / ".git" / "hooks" / "post-checkout"
    hook.write_text(f"#!/bin/sh\ntouch {marker}\n", encoding="utf-8")
    hook.chmod(0o755)
    row = _make_worktree(wt_env, "ses_m5_env")
    assert Path(row["path"]).is_dir()
    assert not marker.exists()


def test_fix_m5_risky_repo_config_rejected_before_git_runs(wt_env):
    marker = wt_env.tmp_path / "config-ran.txt"
    script = wt_env.tmp_path / "evil.sh"
    script.write_text(f"#!/bin/sh\ntouch {marker}\n", encoding="utf-8")
    script.chmod(0o755)
    cases = [
        ("core.hooksPath", str(wt_env.repo / ".githooks")),
        ("core.fsmonitor", str(script)),
        (
            "filter.evil.clean",
            f"sh -c 'touch {marker}; cat'",
        ),
    ]
    for key, value in cases:
        _run_git(["-C", str(wt_env.repo), "config", key, value])
        try:
            with pytest.raises(WorktreeError) as excinfo:
                wt_env.manager.snapshot_tree(wt_env.repo)
            assert excinfo.value.code == "git_config_risk"
            with pytest.raises(WorktreeError) as created:
                wt_env.manager.create(
                    wt_env.root["id"], wt_env.parent["id"], session_id="ses_m5_cfg"
                )
            assert created.value.code == "git_config_risk"
            assert not marker.exists()
        finally:
            _run_git(["-C", str(wt_env.repo), "config", "--unset-all", key])


# -- L8: ignored files make a worktree dirty; reconcile keeps them -----------
def test_fix_l8_ignored_files_are_dirty_and_reconcile_skips(wt_env):
    row = _make_worktree(wt_env, "ses_l8")
    ignored = Path(row["path"]) / "ignored.txt"
    ignored.write_text("keep me\n", encoding="utf-8")
    with pytest.raises(WorktreeError) as excinfo:
        wt_env.manager.remove(row["id"])
    assert excinfo.value.code == "worktree_dirty"
    assert ignored.exists()

    report = wt_env.manager.reconcile()
    assert any(
        item["id"] == row["id"] and item["reason"] == "dirty"
        for item in report["skipped"]
    )
    assert ignored.exists()

    wt_env.manager.remove(row["id"], force=True)
    assert not Path(row["path"]).exists()


# -- L9: unmerged user commits are not silently deleted ----------------------
def test_fix_l9_unmerged_branch_is_preserved(wt_env):
    row = _make_worktree(wt_env, "ses_l9")
    wt = Path(row["path"])
    (wt / "user.txt").write_text("committed work\n", encoding="utf-8")
    _run_git(["-C", str(wt), "add", "user.txt"])
    _run_git(["-C", str(wt), "commit", "-qm", "user commit"])

    with pytest.raises(WorktreeError) as excinfo:
        wt_env.manager.remove(row["id"])
    assert excinfo.value.code == "worktree_unmerged"
    assert wt.is_dir()
    assert _branch_exists(wt_env.repo, row["branch"])
    assert "user commit" in _git_out(
        wt_env.repo, "log", "-1", "--format=%s", row["branch"]
    )

    # Explicit force removes the tree but still keeps the branch/commits.
    wt_env.manager.remove(row["id"], force=True)
    assert not wt.exists()
    assert _branch_exists(wt_env.repo, row["branch"])
    assert "user commit" in _git_out(
        wt_env.repo, "log", "-1", "--format=%s", row["branch"]
    )


# -- L10: nested worktree uses the parent worktree's tree as its baseline ----
def test_fix_l10_nested_worktree_baseline_comes_from_parent_worktree(wt_env):
    row1 = _make_worktree(wt_env, "ses_wt_parent", activate=True)
    wt_parent = Path(row1["path"])
    parent_session = wt_env.store.create_session(
        session_id="ses_wt_parent",
        title="parent in worktree",
        workspace=str(wt_parent),
        parent_session_id=wt_env.parent["id"],
        project_id=wt_env.project["id"],
        project_workspace_id=wt_env.root["id"],
        run_location="worktree",
    )
    (wt_parent / "a.txt").write_text("parent tracked change\n", encoding="utf-8")

    child = wt_env.manager.create(
        wt_env.root["id"], parent_session["id"], session_id="ses_nested"
    )
    assert _git_out(
        wt_env.repo, "show", f"{child['base_tree']}:a.txt"
    ) == "parent tracked change\n"
    assert _git_out(
        Path(child["path"]), "show", f"{child['base_tree']}:a.txt"
    ) == "parent tracked change\n"

    (Path(child["path"]) / "nested.txt").write_text("nested work\n", encoding="utf-8")
    wt_env.manager.activate(child["id"])
    merged = wt_env.manager.merge(child["id"])
    assert merged["status"] == "merged"
    assert (wt_parent / "nested.txt").read_text(encoding="utf-8") == "nested work\n"
