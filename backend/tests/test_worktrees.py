from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

import budian_harness.worktrees as worktrees_mod
from budian_harness.db import connect
from budian_harness.store import EventStore
from budian_harness.workspaces import WorkspaceService
from budian_harness.worktrees import WorktreeError, WorktreeManager


def run_git(args: list[str], *, cwd: Path | None = None, check: bool = True):
    completed = subprocess.run(
        ["git", *args],
        cwd=str(cwd) if cwd is not None else None,
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if check and completed.returncode != 0:
        raise AssertionError(
            f"git {' '.join(args)} failed ({completed.returncode}): {completed.stderr}"
        )
    return completed


def git_out(repo: Path, *args: str) -> str:
    return run_git(["-C", str(repo), *args]).stdout


def branch_exists(repo: Path, branch: str) -> bool:
    return (
        run_git(
            ["-C", str(repo), "rev-parse", "--verify", "--quiet", f"refs/heads/{branch}"],
            check=False,
        ).returncode
        == 0
    )


def count_rows(store: EventStore, table: str) -> int:
    conn = connect(store.db_path)
    try:
        return int(conn.execute(f"SELECT COUNT(*) AS count FROM {table}").fetchone()["count"])
    finally:
        conn.close()


@pytest.fixture()
def repo(tmp_path: Path) -> Path:
    path = tmp_path / "repo"
    path.mkdir()
    run_git(["init", "-q", "-b", "main", str(path)])
    run_git(["-C", str(path), "config", "user.name", "Test"])
    run_git(["-C", str(path), "config", "user.email", "test@example.com"])
    (path / "a.txt").write_text("base a\n", encoding="utf-8")
    (path / "b.txt").write_text("base b\n", encoding="utf-8")
    (path / "sub").mkdir()
    (path / "sub" / "c.txt").write_text("base c\n", encoding="utf-8")
    (path / ".gitignore").write_text("ignored.txt\n", encoding="utf-8")
    run_git(["-C", str(path), "add", "."])
    run_git(["-C", str(path), "commit", "-qm", "initial"])
    return path


@pytest.fixture()
def env(tmp_path: Path, repo: Path) -> SimpleNamespace:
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


def make_worktree(
    env: SimpleNamespace, session_id: str, *, activate: bool = False
) -> dict:
    row = env.manager.create(env.root["id"], env.parent["id"], session_id=session_id)
    if activate:
        row = env.manager.activate(row["id"])
    return row


def create_child_session(env: SimpleNamespace, session_id: str, worktree_path: str) -> dict:
    return env.store.create_session(
        session_id=session_id,
        workspace=str(worktree_path),
        parent_session_id=env.parent["id"],
        project_id=env.project["id"],
        project_workspace_id=env.root["id"],
        run_location="worktree",
    )


# -- is_git_root / snapshot ---------------------------------------------------
def test_is_git_root(env: SimpleNamespace):
    assert env.manager.is_git_root(env.repo) is True
    assert env.manager.is_git_root(env.repo / "sub") is False
    assert env.manager.is_git_root(env.tmp_path) is False
    assert env.manager.is_git_root(env.tmp_path / "missing") is False


def test_snapshot_tree_uses_temp_index_and_excludes_untracked(env: SimpleNamespace):
    repo = env.repo
    (repo / "a.txt").write_text("modified a\n", encoding="utf-8")
    (repo / "b.txt").unlink()
    (repo / "untracked.txt").write_text("untracked\n", encoding="utf-8")

    head_before = git_out(repo, "rev-parse", "HEAD")
    status_before = git_out(repo, "status", "--porcelain")
    index_file = repo / ".git" / "index"
    index_hash_before = hashlib.sha256(index_file.read_bytes()).hexdigest()
    branches_before = git_out(repo, "for-each-ref", "--format=%(refname)", "refs/heads")

    commit, tree = env.manager.snapshot_tree(repo)

    assert hashlib.sha256(index_file.read_bytes()).hexdigest() == index_hash_before
    assert git_out(repo, "rev-parse", "HEAD") == head_before
    assert git_out(repo, "status", "--porcelain") == status_before
    assert git_out(repo, "for-each-ref", "--format=%(refname)", "refs/heads") == branches_before

    listing = git_out(repo, "ls-tree", "-r", "--name-only", tree).splitlines()
    assert "a.txt" in listing
    assert "b.txt" not in listing
    assert "untracked.txt" not in listing
    assert git_out(repo, "show", f"{tree}:a.txt") == "modified a\n"
    assert git_out(repo, "rev-parse", f"{commit}^") == head_before
    assert git_out(repo, "log", "-1", "--format=%s", commit).strip() == "budian snapshot"
    assert (
        git_out(repo, "log", "-1", "--format=%an <%ae>", commit).strip()
        == "Budian <budian@localhost>"
    )


def test_snapshot_requires_git_repo_and_head(env: SimpleNamespace, tmp_path: Path):
    plain = tmp_path / "plain"
    plain.mkdir()
    with pytest.raises(WorktreeError) as excinfo:
        env.manager.snapshot_tree(plain)
    assert excinfo.value.code == "not_git_repo"
    assert excinfo.value.status_code == 400

    empty = tmp_path / "empty"
    empty.mkdir()
    run_git(["init", "-q", str(empty)])
    with pytest.raises(WorktreeError) as excinfo:
        env.manager.snapshot_tree(empty)
    assert excinfo.value.code == "no_head"
    assert excinfo.value.status_code == 400


# -- creation -----------------------------------------------------------------
def test_create_isolated_worktrees_without_polluting_parent(env: SimpleNamespace):
    repo = env.repo
    (repo / "a.txt").write_text("parent modified a\n", encoding="utf-8")
    (repo / "untracked.secret").write_text("not for child\n", encoding="utf-8")
    status_before = git_out(repo, "status", "--porcelain")
    head_before = git_out(repo, "rev-parse", "HEAD")
    index_file = repo / ".git" / "index"
    index_hash_before = hashlib.sha256(index_file.read_bytes()).hexdigest()

    first = env.manager.create(env.root["id"], env.parent["id"], session_id="ses_one")
    second = env.manager.create(
        env.root["id"], env.parent["id"], session_id="ses_two"
    )

    assert first["status"] == "creating"
    assert first["session_id"] == "ses_one"
    assert first["branch"] == "budian/wt/ses_one"
    assert second["branch"] == "budian/wt/ses_two"
    assert first["repo_root"] == os.path.realpath(repo)
    assert first["base_commit"]
    assert first["base_tree"]
    assert Path(first["path"]).parent == Path(second["path"]).parent
    assert Path(first["path"]).name == "repo-ses_one"
    assert Path(second["path"]).name == "repo-ses_two"
    # The child session / assignment are created by the caller, not here.
    assert env.store.get_session("ses_one") is None
    assert env.store.get_session("ses_two") is None
    assert count_rows(env.store, "assignments") == 0

    # Parent HEAD, real index and status are untouched.
    assert hashlib.sha256(index_file.read_bytes()).hexdigest() == index_hash_before
    assert git_out(repo, "rev-parse", "HEAD") == head_before
    assert git_out(repo, "status", "--porcelain") == status_before

    for row in (first, second):
        worktree = Path(row["path"])
        assert worktree.is_dir()
        # Snapshot includes parent's tracked modification...
        assert (worktree / "a.txt").read_text(encoding="utf-8") == "parent modified a\n"
        # ...and excludes untracked files.
        assert not (worktree / "untracked.secret").exists()
        assert git_out(worktree, "status", "--porcelain") == ""
        assert git_out(worktree, "rev-parse", "HEAD").strip() == row["base_commit"]

    # Two worktrees are isolated from each other and from the parent.
    (Path(first["path"]) / "child-only.txt").write_text("only first\n", encoding="utf-8")
    (Path(second["path"]) / "other.txt").write_text("only second\n", encoding="utf-8")
    assert (Path(first["path"]) / "child-only.txt").exists()
    assert not (Path(second["path"]) / "child-only.txt").exists()
    assert not (repo / "child-only.txt").exists()
    assert not (Path(first["path"]) / "other.txt").exists()
    assert git_out(repo, "rev-parse", "HEAD") == head_before


def test_create_rejects_branch_and_path_conflicts(env: SimpleNamespace):
    run_git(["-C", str(env.repo), "branch", "budian/wt/ses_branch", "HEAD"])
    with pytest.raises(WorktreeError) as excinfo:
        env.manager.create(env.root["id"], env.parent["id"], session_id="ses_branch")
    assert excinfo.value.code == "branch_exists"
    assert excinfo.value.status_code == 409
    assert env.manager.list_for_session("ses_branch") == []

    base = env.repo.parent / ".budian-worktrees"
    base.mkdir(parents=True, exist_ok=True)
    (base / "repo-ses_path").mkdir()
    with pytest.raises(WorktreeError) as excinfo:
        env.manager.create(env.root["id"], env.parent["id"], session_id="ses_path")
    assert excinfo.value.code == "path_exists"
    assert excinfo.value.status_code == 409
    assert env.manager.list_for_session("ses_path") == []


def test_create_rejects_non_git_and_no_head(env: SimpleNamespace, tmp_path: Path):
    plain = tmp_path / "plain"
    plain.mkdir()
    plain_project = env.service.create_project("plain", [str(plain)])
    plain_root = plain_project["roots"][0]
    plain_session = env.store.create_session(
        workspace=str(plain),
        project_id=plain_project["id"],
        project_workspace_id=plain_root["id"],
    )
    with pytest.raises(WorktreeError) as excinfo:
        env.manager.create(plain_root["id"], plain_session["id"], session_id="ses_plain")
    assert excinfo.value.code == "not_git_repo"
    assert excinfo.value.status_code == 400

    empty = tmp_path / "empty"
    empty.mkdir()
    run_git(["init", "-q", str(empty)])
    empty_project = env.service.create_project("empty", [str(empty)])
    empty_root = empty_project["roots"][0]
    empty_session = env.store.create_session(
        workspace=str(empty),
        project_id=empty_project["id"],
        project_workspace_id=empty_root["id"],
    )
    with pytest.raises(WorktreeError) as excinfo:
        env.manager.create(empty_root["id"], empty_session["id"], session_id="ses_empty")
    assert excinfo.value.code == "no_head"
    assert excinfo.value.status_code == 400
    assert env.manager.list_for_session("ses_empty") == []


def test_create_rejects_parent_mismatch_and_missing_parent(
    env: SimpleNamespace, tmp_path: Path
):
    other = tmp_path / "other"
    other.mkdir()
    session = env.store.create_session(workspace=str(other))
    with pytest.raises(WorktreeError) as excinfo:
        env.manager.create(env.root["id"], session["id"], session_id="ses_wrong_parent")
    assert excinfo.value.code == "parent_mismatch"
    assert excinfo.value.status_code == 400

    with pytest.raises(WorktreeError) as excinfo:
        env.manager.create(env.root["id"], "ses_missing", session_id="ses_x")
    assert excinfo.value.code == "session_not_found"
    assert excinfo.value.status_code == 404


def test_list_and_get_worktree(env: SimpleNamespace):
    row = make_worktree(env, "ses_list")
    assert [item["id"] for item in env.manager.list_for_parent(env.parent["id"])] == [
        row["id"]
    ]
    assert [item["id"] for item in env.manager.list_for_session("ses_list")] == [
        row["id"]
    ]
    assert env.manager.list_for_session("ses_none") == []
    assert env.manager.get(row["id"])["status"] == "creating"
    with pytest.raises(WorktreeError) as excinfo:
        env.manager.get("wt_missing")
    assert excinfo.value.code == "worktree_not_found"
    assert excinfo.value.status_code == 404


# -- activate / abort / remove ------------------------------------------------
def test_activate_is_idempotent_and_rejects_removed(env: SimpleNamespace):
    row = make_worktree(env, "ses_activate")
    active = env.manager.activate(row["id"])
    assert active["status"] == "active"
    assert env.manager.activate(row["id"])["status"] == "active"
    env.manager.remove(row["id"])
    with pytest.raises(WorktreeError) as excinfo:
        env.manager.activate(row["id"])
    assert excinfo.value.code == "invalid_state"
    assert excinfo.value.status_code == 409


def test_abort_clean_and_dirty_worktree(env: SimpleNamespace):
    clean = make_worktree(env, "ses_abort_clean")
    aborted = env.manager.abort(clean["id"])
    assert aborted["status"] == "removed"
    assert aborted["removed_at"]
    assert not Path(clean["path"]).exists()
    assert not branch_exists(env.repo, clean["branch"])
    assert clean["path"] not in git_out(env.repo, "worktree", "list", "--porcelain")

    dirty = make_worktree(env, "ses_abort_dirty")
    (Path(dirty["path"]) / "a.txt").write_text("dirty\n", encoding="utf-8")
    with pytest.raises(WorktreeError) as excinfo:
        env.manager.abort(dirty["id"])
    assert excinfo.value.code == "worktree_dirty"
    assert excinfo.value.status_code == 409
    assert Path(dirty["path"]).is_dir()
    assert env.manager.get(dirty["id"])["status"] == "creating"
    assert branch_exists(env.repo, dirty["branch"])


def test_remove_rejects_dirty_by_default_and_allows_clean(env: SimpleNamespace):
    clean = make_worktree(env, "ses_remove_clean", activate=True)
    removed = env.manager.remove(clean["id"])
    assert removed["status"] == "removed"
    assert removed["removed_at"]
    assert not Path(clean["path"]).exists()
    assert not branch_exists(env.repo, clean["branch"])
    assert clean["path"] not in git_out(env.repo, "worktree", "list", "--porcelain")
    # Idempotent repeat.
    assert env.manager.remove(clean["id"])["status"] == "removed"

    dirty = make_worktree(env, "ses_remove_dirty", activate=True)
    (Path(dirty["path"]) / "a.txt").write_text("changed\n", encoding="utf-8")
    with pytest.raises(WorktreeError) as excinfo:
        env.manager.remove(dirty["id"])
    assert excinfo.value.code == "worktree_dirty"
    assert excinfo.value.status_code == 409
    assert Path(dirty["path"]).is_dir()
    assert env.manager.get(dirty["id"])["status"] == "active"
    assert branch_exists(env.repo, dirty["branch"])

    forced = env.manager.remove(dirty["id"], force=True)
    assert forced["status"] == "removed"
    assert not Path(dirty["path"]).exists()
    assert not branch_exists(env.repo, dirty["branch"])


# -- diff ---------------------------------------------------------------------
def test_diff_includes_untracked_and_tracked_changes(env: SimpleNamespace):
    row = make_worktree(env, "ses_diff")
    worktree = Path(row["path"])
    (worktree / "a.txt").write_text("changed a\n", encoding="utf-8")
    (worktree / "new.txt").write_text("brand new\n", encoding="utf-8")
    (worktree / "sub" / "c.txt").unlink()
    (worktree / "ignored.txt").write_text("ignored\n", encoding="utf-8")

    result = env.manager.diff(row["id"])

    assert result["base_tree"] == row["base_tree"]
    assert result["base_commit"] == row["base_commit"]
    assert result["child_tree"] != row["base_tree"]
    assert result["dirty"] is True
    assert result["truncated"] is False
    assert result["patch_chars"] == len(result["patch"])
    statuses = {item["path"]: item["status"] for item in result["files"]}
    assert statuses == {"a.txt": "M", "new.txt": "A", "sub/c.txt": "D"}
    assert "diff --git a/a.txt b/a.txt" in result["patch"]
    assert "new.txt" in result["patch"]
    assert "ignored.txt" not in result["patch"]
    # Diff only reads the worktree.
    assert (worktree / "new.txt").read_text(encoding="utf-8") == "brand new\n"
    assert not (worktree / "sub" / "c.txt").exists()


def test_diff_clean_worktree_is_empty(env: SimpleNamespace):
    row = make_worktree(env, "ses_diff_clean")
    result = env.manager.diff(row["id"])
    assert result["files"] == []
    assert result["patch"] == ""
    assert result["patch_chars"] == 0
    assert result["dirty"] is False
    assert result["truncated"] is False


def test_diff_truncates_large_patch(env: SimpleNamespace, monkeypatch: pytest.MonkeyPatch):
    row = make_worktree(env, "ses_diff_trunc")
    worktree = Path(row["path"])
    (worktree / "a.txt").write_text("x" * 200 + "\n", encoding="utf-8")
    monkeypatch.setattr(worktrees_mod, "MAX_PATCH_CHARS", 20)

    result = env.manager.diff(row["id"])
    assert result["truncated"] is True
    assert len(result["patch"]) == 20
    assert result["patch_chars"] > 20


def test_diff_missing_worktree(env: SimpleNamespace):
    row = make_worktree(env, "ses_diff_gone")
    shutil.rmtree(row["path"])
    with pytest.raises(WorktreeError) as excinfo:
        env.manager.diff(row["id"])
    assert excinfo.value.code == "worktree_missing"
    assert excinfo.value.status_code == 409


# -- merge --------------------------------------------------------------------
def make_changed_worktree(env: SimpleNamespace, session_id: str) -> dict:
    row = make_worktree(env, session_id)
    worktree = Path(row["path"])
    (worktree / "a.txt").write_text("child changed a\n", encoding="utf-8")
    (worktree / "new.txt").write_text("child added\n", encoding="utf-8")
    return row


def test_merge_applies_without_commit_and_retains_worktree(env: SimpleNamespace):
    row = make_changed_worktree(env, "ses_merge")
    env.manager.activate(row["id"])
    parent_head_before = git_out(env.repo, "rev-parse", "HEAD")
    child_head_before = git_out(row["path"], "rev-parse", "HEAD")
    child_status_before = git_out(row["path"], "status", "--porcelain")

    result = env.manager.merge(row["id"])

    assert result["status"] == "merged"
    assert result["base_tree"] == row["base_tree"]
    assert result["parent_tree"] == row["base_tree"]
    assert result["child_tree"] != row["base_tree"]
    paths = {item["path"] for item in result["files"]}
    assert {"a.txt", "new.txt"} <= paths

    # Applied to the parent without committing, with the index updated so the
    # changes (including added files) are tracked in future snapshots.
    assert (env.repo / "a.txt").read_text(encoding="utf-8") == "child changed a\n"
    assert (env.repo / "new.txt").read_text(encoding="utf-8") == "child added\n"
    assert git_out(env.repo, "rev-parse", "HEAD") == parent_head_before
    parent_status = git_out(env.repo, "status", "--porcelain")
    assert "M  a.txt" in parent_status
    assert "A  new.txt" in parent_status
    assert set(git_out(env.repo, "diff", "--cached", "--name-only").splitlines()) == {
        "a.txt",
        "new.txt",
    }

    # The child worktree is left exactly as it was.
    assert git_out(row["path"], "rev-parse", "HEAD") == child_head_before
    assert git_out(row["path"], "status", "--porcelain") == child_status_before
    # Merged worktrees are retained for audit.
    assert Path(row["path"]).is_dir()
    assert env.manager.get(row["id"])["status"] == "merged"


def test_merge_requires_changes(env: SimpleNamespace):
    row = make_worktree(env, "ses_nothing", activate=True)
    with pytest.raises(WorktreeError) as excinfo:
        env.manager.merge(row["id"])
    assert excinfo.value.code == "nothing_to_merge"
    assert excinfo.value.status_code == 409
    assert env.manager.get(row["id"])["status"] == "active"


def test_merge_requires_active_or_merged_status(env: SimpleNamespace):
    row = make_changed_worktree(env, "ses_creating")
    with pytest.raises(WorktreeError) as excinfo:
        env.manager.merge(row["id"])
    assert excinfo.value.code == "invalid_state"
    assert excinfo.value.status_code == 409


def test_merge_rejects_parent_drift_and_leaves_parent_alone(env: SimpleNamespace):
    row = make_changed_worktree(env, "ses_drift")
    env.manager.activate(row["id"])
    (env.repo / "a.txt").write_text("parent moved on\n", encoding="utf-8")
    parent_head = git_out(env.repo, "rev-parse", "HEAD")

    with pytest.raises(WorktreeError) as excinfo:
        env.manager.merge(row["id"])
    assert excinfo.value.code == "parent_drift"
    assert excinfo.value.status_code == 409
    assert (env.repo / "a.txt").read_text(encoding="utf-8") == "parent moved on\n"
    assert not (env.repo / "new.txt").exists()
    assert git_out(env.repo, "rev-parse", "HEAD") == parent_head
    assert env.manager.get(row["id"])["status"] == "active"


def test_merge_conflict_rejects_without_touching_parent(env: SimpleNamespace):
    row = make_worktree(env, "ses_conflict")
    env.manager.activate(row["id"])
    worktree = Path(row["path"])
    (worktree / "a.txt").write_text("child a\n", encoding="utf-8")
    (worktree / "new.txt").write_text("child new\n", encoding="utf-8")
    # Parent stays at base_tree (untracked files are not part of the snapshot)
    # but has an untracked file at the path the child wants to add.
    (env.repo / "new.txt").write_text("parent untracked\n", encoding="utf-8")
    parent_head = git_out(env.repo, "rev-parse", "HEAD")

    with pytest.raises(WorktreeError) as excinfo:
        env.manager.merge(row["id"])
    assert excinfo.value.code == "merge_conflict"
    assert excinfo.value.status_code == 409
    # Parent is completely unchanged and has no conflict markers.
    assert (env.repo / "a.txt").read_text(encoding="utf-8") == "base a\n"
    assert (env.repo / "new.txt").read_text(encoding="utf-8") == "parent untracked\n"
    assert "<<<<<<<" not in (env.repo / "a.txt").read_text(encoding="utf-8")
    assert "<<<<<<<" not in (env.repo / "new.txt").read_text(encoding="utf-8")
    assert git_out(env.repo, "rev-parse", "HEAD") == parent_head
    assert env.manager.get(row["id"])["status"] == "active"


def test_merge_rejects_busy_parent(env: SimpleNamespace):
    row = make_changed_worktree(env, "ses_busy")
    env.manager.activate(row["id"])
    run = env.store.create_run(env.parent["id"], model="m", effort="e")

    with pytest.raises(WorktreeError) as excinfo:
        env.manager.merge(row["id"])
    assert excinfo.value.code == "parent_busy"
    assert excinfo.value.status_code == 409
    assert not (env.repo / "new.txt").exists()
    assert env.manager.get(row["id"])["status"] == "active"

    env.store.finish_run(run["id"], status="completed")
    merged = env.manager.merge(row["id"])
    assert merged["status"] == "merged"
    assert (env.repo / "a.txt").read_text(encoding="utf-8") == "child changed a\n"


# -- reconcile ----------------------------------------------------------------
def test_reconcile_removes_creating_without_session(env: SimpleNamespace):
    row = make_worktree(env, "ses_orphan_creating")
    report = env.manager.reconcile()

    assert any(
        item["id"] == row["id"] and item["reason"] == "creating_without_session"
        for item in report["removed"]
    )
    assert report["errors"] == []
    assert not Path(row["path"]).exists()
    assert not branch_exists(env.repo, row["branch"])
    assert env.manager.get(row["id"])["status"] == "removed"
    assert row["path"] not in git_out(env.repo, "worktree", "list", "--porcelain")


def test_reconcile_activates_half_bound_worktree(env: SimpleNamespace):
    row = make_worktree(env, "ses_half")
    create_child_session(env, "ses_half", row["path"])

    report = env.manager.reconcile()

    assert env.manager.get(row["id"])["status"] == "active"
    assert Path(row["path"]).is_dir()
    assert row["id"] not in {item["id"] for item in report["removed"]}
    assert report["errors"] == []


def test_reconcile_removes_active_worktree_when_session_gone(env: SimpleNamespace):
    row = make_worktree(env, "ses_active_gone", activate=True)
    report = env.manager.reconcile()

    assert any(
        item["id"] == row["id"] and item["reason"] == "session_missing"
        for item in report["removed"]
    )
    assert report["errors"] == []
    assert env.manager.get(row["id"])["status"] == "removed"
    assert not Path(row["path"]).exists()
    assert not branch_exists(env.repo, row["branch"])


def test_reconcile_keeps_dirty_worktree_and_reports_skip(env: SimpleNamespace):
    row = make_worktree(env, "ses_dirty_gone")
    (Path(row["path"]) / "a.txt").write_text("unsaved\n", encoding="utf-8")

    report = env.manager.reconcile()

    assert any(
        item["id"] == row["id"] and item["reason"] == "dirty"
        for item in report["skipped"]
    )
    assert Path(row["path"]).is_dir()
    assert env.manager.get(row["id"])["status"] == "creating"
    assert branch_exists(env.repo, row["branch"])


def test_reconcile_removes_orphan_worktree_under_managed_base(env: SimpleNamespace):
    base = env.repo.parent / ".budian-worktrees"
    base.mkdir(parents=True, exist_ok=True)
    orphan_path = base / "repo-ses_orphan"
    run_git(
        [
            "-C",
            str(env.repo),
            "worktree",
            "add",
            "-q",
            "-b",
            "budian/wt/ses_orphan",
            str(orphan_path),
            "HEAD",
        ]
    )

    report = env.manager.reconcile()

    assert any(
        item["id"] is None
        and item["path"] == str(orphan_path)
        and item["reason"] == "orphan"
        for item in report["removed"]
    )
    assert report["errors"] == []
    assert not orphan_path.exists()
    assert not branch_exists(env.repo, "budian/wt/ses_orphan")
    assert str(orphan_path) not in git_out(env.repo, "worktree", "list", "--porcelain")


def test_reconcile_leaves_unmanaged_worktree_alone(env: SimpleNamespace, tmp_path: Path):
    # A worktree outside the managed base must not be touched.
    outside = tmp_path / "outside-wt"
    run_git(
        [
            "-C",
            str(env.repo),
            "worktree",
            "add",
            "-q",
            "-b",
            "outside-branch",
            str(outside),
            "HEAD",
        ]
    )
    report = env.manager.reconcile()
    assert outside.is_dir()
    assert not any(item["path"] == str(outside) for item in report["removed"])
    assert not any(item["path"] == str(outside) for item in report["skipped"])
