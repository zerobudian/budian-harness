from __future__ import annotations

import json
import os
import shutil
import sqlite3
import subprocess
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

import budian_harness.db as db_module
import budian_harness.worktrees as worktrees_mod
from budian_harness import update_worker, updates
from budian_harness.db import close_pool, connect, init_db
from budian_harness.store import EventStore
from budian_harness.updates import PINNED_REPO_URL, UpdateError, UpdateManager
from budian_harness.workspaces import WorkspaceService
from budian_harness.worktrees import WorktreeError, WorktreeManager

VERSION = "1.0.4-1216"
CURRENT = "1.0.3-1216"
COMMIT = "a" * 40
SHA = "b" * 64


def _git(repo: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess:
    completed = subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="surrogateescape",
    )
    if check and completed.returncode != 0:
        raise AssertionError(
            f"git {' '.join(args)} failed: {completed.stderr}"
        )
    return completed


def _git_out(repo: Path, *args: str) -> str:
    return _git(repo, *args).stdout


def _init_repo(repo: Path) -> None:
    repo.mkdir(parents=True, exist_ok=True)
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "config", "user.email", "test@example.com")
    _git(repo, "config", "user.name", "Test")


def _ui(tmp_path: Path, version: str = CURRENT) -> Path:
    ui = tmp_path / "dist"
    ui.mkdir(parents=True, exist_ok=True)
    (ui / "settings-page.js").write_text(
        f"const APP_VERSION='{version}';\n", encoding="utf-8"
    )
    return ui


def _manifest(version: str = VERSION) -> dict:
    return {
        "schema": 1,
        "product": "budian-harness",
        "version": version,
        "changelog": [],
        "source": {
            "type": "github-archive",
            "repo": PINNED_REPO_URL,
            "url": f"{PINNED_REPO_URL}/archive/{COMMIT}.tar.gz",
            "branch": "main",
            "commit": COMMIT,
            "sha256": SHA,
        },
    }


def _normalized(version: str = VERSION) -> dict:
    return updates.normalize_manifest(_manifest(version))


# -- issue 1: HTTPS restart / health URL -------------------------------------
def test_restart_argv_and_health_url_preserve_https(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    ui = _ui(tmp_path)
    data_dir = tmp_path / "data"
    monkeypatch.delenv("BUDIAN_HTTPS", raising=False)

    monkeypatch.setattr("sys.argv", ["budian-harness", "--https"])
    manager = UpdateManager(data_dir=data_dir, ui_dir=ui, host="0.0.0.0", port=8443)
    assert manager.https is True
    assert "--https" in manager._restart_argv()
    assert manager._health_url() == "https://127.0.0.1:8443/api/health"

    monkeypatch.setattr("sys.argv", ["budian-harness"])
    monkeypatch.setenv("BUDIAN_HTTPS", "1")
    env_manager = UpdateManager(
        data_dir=data_dir, ui_dir=ui, host="127.0.0.1", port=9443
    )
    assert env_manager.https is True
    assert "--https" in env_manager._restart_argv()
    assert env_manager._health_url() == "https://127.0.0.1:9443/api/health"

    monkeypatch.delenv("BUDIAN_HTTPS", raising=False)
    plain = UpdateManager(data_dir=data_dir, ui_dir=ui, host="127.0.0.1", port=8787)
    assert plain.https is False
    assert "--https" not in plain._restart_argv()
    assert plain._health_url() == "http://127.0.0.1:8787/api/health"


def test_worker_health_check_trusts_internal_ca(tmp_path: Path):
    import ssl
    import threading as _threading
    from http.server import BaseHTTPRequestHandler, HTTPServer

    from budian_harness.lan_tls import ensure_lan_tls

    tls = ensure_lan_tls(tmp_path / "data", ())

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            if self.path == "/api/health":
                body = b'{"ok":true}'
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            else:
                self.send_response(404)
                self.end_headers()

        def log_message(self, *_args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(str(tls.server_cert), str(tls.server_key))
    server.socket = context.wrap_socket(server.socket, server_side=True)
    thread = _threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        url = f"https://127.0.0.1:{server.server_port}/api/health"
        assert update_worker.health_ok(url, timeout=2.0, ca_file=tls.ca_cert)
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


# -- issue 2: stale current_version ------------------------------------------
def test_completed_status_uses_live_current_version(tmp_path: Path):
    ui = _ui(tmp_path, CURRENT)
    manager = UpdateManager(data_dir=tmp_path / "data", ui_dir=ui)
    manager._write_status(
        state="completed",
        current_version=CURRENT,
        target_version=VERSION,
        message="更新完成",
        error=None,
        rolled_back=False,
        new_backend_pid=4321,
    )
    (ui / "settings-page.js").write_text(
        f"const APP_VERSION='{VERSION}';\n", encoding="utf-8"
    )
    status = manager.status()
    assert status["state"] == "completed"
    assert status["current_version"] == VERSION
    assert status["target_version"] == VERSION
    assert status["message"] == "更新完成"
    assert status["error"] is None
    assert status["rolled_back"] is False
    assert status["new_backend_pid"] == 4321


def test_worker_completion_writes_new_current_version(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    repo = tmp_path / "repo"
    _init_repo(repo)
    dist = repo / "dist"
    dist.mkdir()
    (dist / "settings-page.js").write_text(
        f"const APP_VERSION='{CURRENT}';\n", encoding="utf-8"
    )
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    status_path = data_dir / "update-status.json"
    status_path.write_text(
        json.dumps(
            {
                "state": "applying",
                "current_version": CURRENT,
                "target_version": VERSION,
            }
        ),
        encoding="utf-8",
    )
    staged = tmp_path / "staged"
    staged.mkdir()
    lock_file = data_dir / "update.lock"
    restart_argv = [os.sys.executable, "-m", "budian_harness.main"]

    monkeypatch.setattr(
        update_worker,
        "fetch_target",
        lambda *_args, **_kwargs: COMMIT,
    )
    monkeypatch.setattr(update_worker, "download_archive", lambda *_a, **_k: None)
    monkeypatch.setattr(
        update_worker, "extract_archive", lambda *_a, **_k: staged
    )
    monkeypatch.setattr(update_worker, "verify_staged", lambda *_a, **_k: None)
    monkeypatch.setattr(
        update_worker, "prepare_staged_files", lambda *_a, **_k: []
    )

    def fake_apply(
        _repo: Path,
        _staged_root: Path,
        _old_commit: str,
        _commit: str,
        _deletions: list[str],
    ) -> None:
        (dist / "settings-page.js").write_text(
            f"const APP_VERSION='{VERSION}';\n", encoding="utf-8"
        )

    monkeypatch.setattr(update_worker, "apply_staged_files", fake_apply)
    monkeypatch.setattr(update_worker, "stop_backend", lambda *_a, **_k: None)
    monkeypatch.setattr(
        update_worker,
        "start_backend",
        lambda *_a, **_k: SimpleNamespace(pid=4321),
    )
    monkeypatch.setattr(update_worker, "wait_health", lambda *_a, **_k: True)
    monkeypatch.setattr(update_worker.time, "sleep", lambda *_a, **_k: None)
    monkeypatch.setattr(
        "sys.argv",
        [
            "update_worker.py",
            "--repo",
            str(repo),
            "--data-dir",
            str(data_dir),
            "--branch",
            "main",
            "--version",
            VERSION,
            "--commit",
            COMMIT,
            "--sha256",
            SHA,
            "--repo-url",
            PINNED_REPO_URL,
            "--archive-url",
            f"{PINNED_REPO_URL}/archive/{COMMIT}.tar.gz",
            "--backend-pid",
            "999999999",
            "--health-url",
            "http://127.0.0.1:1/api/health",
            "--lock-file",
            str(lock_file),
            "--lock-token",
            "worker-token",
            "--restart-argv",
            json.dumps(restart_argv),
        ],
    )

    assert update_worker.main() == 0
    status = json.loads(status_path.read_text(encoding="utf-8"))
    assert status["state"] == "completed"
    assert status["current_version"] == VERSION
    assert status["error"] is None
    assert status["new_backend_pid"] == 4321


# -- worktree / workspace fixture --------------------------------------------
@pytest.fixture()
def repo(tmp_path: Path) -> Path:
    path = tmp_path / "repo"
    _init_repo(path)
    (path / "a.txt").write_text("base a\n", encoding="utf-8")
    (path / "b.txt").write_text("base b\n", encoding="utf-8")
    (path / "sub").mkdir()
    (path / "sub" / "c.txt").write_text("base c\n", encoding="utf-8")
    (path / ".gitignore").write_text("ignored.txt\n", encoding="utf-8")
    _git(path, "add", ".")
    _git(path, "commit", "-qm", "initial")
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


def _make_worktree(
    env: SimpleNamespace, session_id: str, *, activate: bool = False
) -> dict:
    row = env.manager.create(env.root["id"], env.parent["id"], session_id=session_id)
    if activate:
        row = env.manager.activate(row["id"])
    return row


def _make_changed_worktree(
    env: SimpleNamespace, session_id: str, *, activate: bool = False
) -> dict:
    row = _make_worktree(env, session_id, activate=activate)
    worktree = Path(row["path"])
    (worktree / "a.txt").write_text("child changed a\n", encoding="utf-8")
    (worktree / "new.txt").write_text("child added\n", encoding="utf-8")
    return row


def _create_child_session(
    env: SimpleNamespace, session_id: str, worktree_path: str
) -> dict:
    return env.store.create_session(
        session_id=session_id,
        workspace=str(worktree_path),
        parent_session_id=env.parent["id"],
        project_id=env.project["id"],
        project_workspace_id=env.root["id"],
        run_location="worktree",
    )


# -- issue 3: recreate removed deterministic worktree paths ------------------
def test_removed_worktree_path_can_be_recreated_preserving_history(
    env: SimpleNamespace,
):
    first = _make_worktree(env, "ses_reuse")
    env.manager.abort(first["id"])
    assert env.manager.get(first["id"])["status"] == "removed"

    second = env.manager.create(
        env.root["id"], env.parent["id"], session_id="ses_reuse"
    )
    assert second["id"] != first["id"]
    assert second["path"] == first["path"]
    assert second["status"] == "creating"
    assert env.manager.get(first["id"])["status"] == "removed"
    assert len(env.manager.list_for_session("ses_reuse")) == 2

    active = env.manager.activate(second["id"])
    assert active["status"] == "active"
    env.manager.remove(active["id"])
    third = env.manager.create(
        env.root["id"], env.parent["id"], session_id="ses_reuse"
    )
    assert third["id"] not in {first["id"], second["id"]}
    assert third["path"] == first["path"]
    assert env.manager.get(second["id"])["status"] == "removed"

    orphan = _make_worktree(env, "ses_reconcile_reuse")
    report = env.manager.reconcile()
    assert any(item["id"] == orphan["id"] for item in report["removed"])
    fourth = env.manager.create(
        env.root["id"], env.parent["id"], session_id="ses_reconcile_reuse"
    )
    assert fourth["id"] != orphan["id"]
    assert fourth["path"] == orphan["path"]


def test_legacy_unique_path_schema_migrates_with_backup(tmp_path: Path):
    db_path = tmp_path / "legacy.sqlite3"
    store = EventStore(db_path)
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    project_dir = tmp_path / "project"
    project_dir.mkdir()
    service = WorkspaceService(store, data_dir=data_dir)
    project = service.create_project("p", [str(project_dir)])
    root = project["roots"][0]
    worktree_path = str(tmp_path / "worktrees" / "wt-reuse")
    close_pool()

    old_ddl = """
    CREATE TABLE workspace_worktrees (
        id TEXT PRIMARY KEY,
        project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
        project_root_id TEXT NOT NULL REFERENCES project_roots(id) ON DELETE CASCADE,
        session_id TEXT,
        parent_session_id TEXT,
        repo_root TEXT NOT NULL,
        path TEXT NOT NULL UNIQUE,
        branch TEXT NOT NULL,
        base_commit TEXT NOT NULL,
        base_tree TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'creating',
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        removed_at TEXT
    )
    """
    now = "2026-01-01T00:00:00+00:00"
    raw = sqlite3.connect(db_path)
    try:
        raw.execute("DROP TABLE workspace_worktrees")
        raw.execute(old_ddl)
        raw.execute(
            "INSERT INTO workspace_worktrees"
            "(id, project_id, project_root_id, session_id, parent_session_id, "
            "repo_root, path, branch, base_commit, base_tree, status, "
            "created_at, updated_at, removed_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                "wt_old",
                project["id"],
                root["id"],
                "ses_old",
                None,
                str(project_dir),
                worktree_path,
                "budian/wt/ses_old",
                "0" * 40,
                "0" * 40,
                "removed",
                now,
                now,
                now,
            ),
        )
        raw.execute(
            "UPDATE meta SET value='5' WHERE key='schema_version'"
        )
        raw.commit()
    finally:
        raw.close()

    reopened = EventStore(db_path)
    backup = db_path.with_name(f"{db_path.name}.v5.bak")
    assert backup.is_file()
    conn = connect(db_path)
    try:
        assert conn.execute(
            "SELECT value FROM meta WHERE key='schema_version'"
        ).fetchone()["value"] == str(db_module.SCHEMA_VERSION)
        legacy_sql = conn.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' "
            "AND name='workspace_worktrees'"
        ).fetchone()["sql"]
        assert "UNIQUE" not in legacy_sql.upper()
        with conn:
            conn.execute(
                "INSERT INTO workspace_worktrees"
                "(id, project_id, project_root_id, session_id, parent_session_id, "
                "repo_root, path, branch, base_commit, base_tree, status, "
                "created_at, updated_at, removed_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    "wt_new",
                    project["id"],
                    root["id"],
                    "ses_old",
                    None,
                    str(project_dir),
                    worktree_path,
                    "budian/wt/ses_old",
                    "0" * 40,
                    "0" * 40,
                    "creating",
                    now,
                    now,
                    None,
                ),
            )
        rows = conn.execute(
            "SELECT id, status FROM workspace_worktrees ORDER BY id"
        ).fetchall()
        assert [(row["id"], row["status"]) for row in rows] == [
            ("wt_new", "creating"),
            ("wt_old", "removed"),
        ]
        with pytest.raises(sqlite3.IntegrityError):
            with conn:
                conn.execute(
                    "INSERT INTO workspace_worktrees"
                    "(id, project_id, project_root_id, session_id, repo_root, "
                    "path, branch, base_commit, base_tree, status, created_at, "
                    "updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        "wt_dup",
                        project["id"],
                        root["id"],
                        "ses_other",
                        str(project_dir),
                        worktree_path,
                        "budian/wt/ses_other",
                        "0" * 40,
                        "0" * 40,
                        "active",
                        now,
                        now,
                    ),
                )
    finally:
        conn.close()
    assert reopened.get_session("missing") is None


def test_newer_schema_version_not_downgraded_by_older_app(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    db_path = tmp_path / "newer.sqlite3"
    EventStore(db_path)
    close_pool()
    monkeypatch.setattr(db_module, "SCHEMA_VERSION", 5)
    init_db(db_path)
    conn = sqlite3.connect(db_path)
    try:
        value = conn.execute(
            "SELECT value FROM meta WHERE key='schema_version'"
        ).fetchone()[0]
    finally:
        conn.close()
    assert value == str(db_module.SCHEMA_VERSION + 1)
    assert not db_path.with_name(f"{db_path.name}.v6.bak").exists()
    close_pool()


# -- issue 4: NUL-safe update worker path parsing ----------------------------
def test_worker_handles_non_ascii_and_quoted_paths(tmp_path: Path):
    repo = tmp_path / "repo"
    _init_repo(repo)
    deleted = '删除 "文件".txt'
    quoted_deleted = "反斜杠\\quote.txt"
    added = "新增 文件.txt"
    (repo / deleted).write_text("old delete\n", encoding="utf-8")
    (repo / quoted_deleted).write_text("old quote\n", encoding="utf-8")
    (repo / "keep.txt").write_text("old\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "old")
    old_commit = _git_out(repo, "rev-parse", "HEAD").strip()

    (repo / deleted).unlink()
    (repo / quoted_deleted).unlink()
    (repo / "keep.txt").write_text("new\n", encoding="utf-8")
    (repo / added).write_text("new add\n", encoding="utf-8")
    newline_name = "换\n行.txt"
    (repo / newline_name).write_text("newline\n", encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "new")
    new_commit = _git_out(repo, "rev-parse", "HEAD").strip()
    _git(repo, "reset", "--hard", old_commit)

    staged = tmp_path / "staged"
    staged.mkdir()
    (staged / "keep.txt").write_text("new\n", encoding="utf-8")
    (staged / added).write_text("new add\n", encoding="utf-8")
    (staged / newline_name).write_text("newline\n", encoding="utf-8")

    deletions = update_worker.prepare_staged_files(
        repo, staged, old_commit, new_commit
    )
    assert set(deletions) == {deleted, quoted_deleted}
    update_worker.apply_staged_files(
        repo, staged, old_commit, new_commit, deletions
    )
    assert not (repo / deleted).exists()
    assert not (repo / quoted_deleted).exists()
    assert (repo / added).read_text(encoding="utf-8") == "new add\n"
    assert (repo / newline_name).read_text(encoding="utf-8") == "newline\n"
    assert _git_out(repo, "rev-parse", "HEAD").strip() == new_commit
    assert _git_out(repo, "status", "--porcelain", "--untracked-files=no") == ""

    # Rollback cleanup removes applied additions with non-ASCII names.
    _git(repo, "reset", "--hard", old_commit)
    (repo / added).write_text("leftover\n", encoding="utf-8")
    (repo / newline_name).write_text("leftover\n", encoding="utf-8")
    update_worker.cleanup_applied_files(repo, old_commit, new_commit)
    assert not (repo / added).exists()
    assert not (repo / newline_name).exists()

    # Non-ASCII untracked files still collide with target additions.
    _git(repo, "reset", "--hard", old_commit)
    (repo / added).write_text("untracked conflict\n", encoding="utf-8")
    with pytest.raises(update_worker.WorkerError, match="冲突"):
        update_worker.prepare_staged_files(repo, staged, old_commit, new_commit)


# -- issue 5: merge tracks new files for snapshots ---------------------------
def test_merge_tracks_added_files_and_future_snapshots_include_them(
    env: SimpleNamespace,
):
    row = _make_changed_worktree(env, "ses_merge_track", activate=True)
    result = env.manager.merge(row["id"])
    assert result["status"] == "merged"
    assert "A  new.txt" in _git_out(env.repo, "status", "--porcelain")
    assert "M  a.txt" in _git_out(env.repo, "status", "--porcelain")
    cached = set(
        _git_out(env.repo, "diff", "--cached", "--name-only").splitlines()
    )
    assert cached == {"a.txt", "new.txt"}

    _parent_commit, parent_tree = env.manager.snapshot_tree(env.repo)
    tree_files = set(
        _git_out(env.repo, "ls-tree", "-r", "--name-only", parent_tree).splitlines()
    )
    assert {"a.txt", "new.txt"} <= tree_files
    assert (
        _git_out(env.repo, "show", f"{parent_tree}:new.txt") == "child added\n"
    )

    derived = env.manager.create(
        env.root["id"], env.parent["id"], session_id="ses_derived"
    )
    assert (Path(derived["path"]) / "new.txt").read_text(
        encoding="utf-8"
    ) == "child added\n"
    assert (Path(derived["path"]) / "a.txt").read_text(
        encoding="utf-8"
    ) == "child changed a\n"


# -- issue 6: merge parent ownership and concurrency -------------------------
def test_merge_rejects_parent_rebound_to_another_root_and_allows_rebind_back(
    env: SimpleNamespace, tmp_path: Path
):
    second_repo = tmp_path / "repo-b"
    shutil.copytree(env.repo, second_repo)
    root_b = env.service.add_root(env.project["id"], str(second_repo))
    row = _make_changed_worktree(env, "ses_rebind", activate=True)
    before_b = (second_repo / "a.txt").read_text(encoding="utf-8")

    env.service.rebind_session(env.parent["id"], root_b["id"])
    with pytest.raises(WorktreeError) as excinfo:
        env.manager.merge(row["id"])
    assert excinfo.value.code == "parent_mismatch"
    assert excinfo.value.status_code == 400
    assert (env.repo / "a.txt").read_text(encoding="utf-8") == "base a\n"
    assert (second_repo / "a.txt").read_text(encoding="utf-8") == before_b
    assert not (env.repo / "new.txt").exists()
    assert not (second_repo / "new.txt").exists()
    assert env.manager.get(row["id"])["status"] == "active"

    env.service.rebind_session(env.parent["id"], env.root["id"])
    merged = env.manager.merge(row["id"])
    assert merged["status"] == "merged"
    assert (env.repo / "a.txt").read_text(encoding="utf-8") == "child changed a\n"
    assert (second_repo / "a.txt").read_text(encoding="utf-8") == before_b
    assert not (second_repo / "new.txt").exists()


def test_merge_rejects_parent_from_other_project_same_workspace(
    env: SimpleNamespace,
):
    row = _make_changed_worktree(env, "ses_wrong_project", activate=True)
    env.store.update_session(env.parent["id"], project_id="prj_other")
    with pytest.raises(WorktreeError) as excinfo:
        env.manager.merge(row["id"])
    assert excinfo.value.code == "parent_mismatch"
    assert not (env.repo / "new.txt").exists()
    assert env.manager.get(row["id"])["status"] == "active"


def test_merge_into_nested_worktree_parent_still_works(env: SimpleNamespace):
    parent_row = _make_worktree(env, "ses_parent_wt", activate=True)
    _create_child_session(env, "ses_parent_wt", parent_row["path"])
    nested = env.manager.create(
        env.root["id"], "ses_parent_wt", session_id="ses_nested"
    )
    nested_path = Path(nested["path"])
    (nested_path / "a.txt").write_text("nested changed\n", encoding="utf-8")
    (nested_path / "nested.txt").write_text("nested add\n", encoding="utf-8")
    env.manager.activate(nested["id"])

    merged = env.manager.merge(nested["id"])
    assert merged["status"] == "merged"
    assert (Path(parent_row["path"]) / "a.txt").read_text(
        encoding="utf-8"
    ) == "nested changed\n"
    assert (Path(parent_row["path"]) / "nested.txt").read_text(
        encoding="utf-8"
    ) == "nested add\n"
    assert (env.repo / "a.txt").read_text(encoding="utf-8") == "base a\n"
    assert not (env.repo / "nested.txt").exists()


def test_merge_serializes_parent_run_creation(
    env: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
):
    row = _make_changed_worktree(env, "ses_merge_lock", activate=True)
    in_diff = threading.Event()
    release_merge = threading.Event()
    original_diff = env.manager._diff_data

    def slow_diff(row_arg, **kwargs):
        data = original_diff(row_arg, **kwargs)
        in_diff.set()
        assert release_merge.wait(10)
        return data

    monkeypatch.setattr(env.manager, "_diff_data", slow_diff)
    attempting = threading.Event()
    run_done = threading.Event()
    original_create_run = env.store.create_run
    errors: list[BaseException] = []

    def marked_create_run(*args, **kwargs):
        attempting.set()
        try:
            return original_create_run(*args, **kwargs)
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)
            raise
        finally:
            run_done.set()

    monkeypatch.setattr(env.store, "create_run", marked_create_run)
    merge_result: dict = {}

    def run_merge():
        try:
            merge_result.update(env.manager.merge(row["id"]))
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)

    merge_thread = threading.Thread(target=run_merge)
    merge_thread.start()
    assert in_diff.wait(5)
    run_thread = threading.Thread(
        target=lambda: env.store.create_run(env.parent["id"], model="m", effort="e")
    )
    run_thread.start()
    assert attempting.wait(5)
    time.sleep(0.25)
    assert not run_done.is_set()
    release_merge.set()
    merge_thread.join(timeout=10)
    run_thread.join(timeout=10)
    assert not merge_thread.is_alive()
    assert not run_thread.is_alive()
    assert errors == []
    assert merge_result["status"] == "merged"
    assert run_done.is_set()


# -- issue 7: race-safe update lock ------------------------------------------
def _manager(tmp_path: Path) -> UpdateManager:
    ui = _ui(tmp_path)
    return UpdateManager(data_dir=tmp_path / "data", ui_dir=ui)


def test_acquire_lock_races_stale_lock_and_publishes_complete_json(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    manager = _manager(tmp_path)
    manager.data_dir.mkdir(parents=True, exist_ok=True)
    real_pid_alive = updates.pid_alive
    monkeypatch.setattr(
        updates,
        "pid_alive",
        lambda pid: False if pid == 999999999 else real_pid_alive(pid),
    )
    manager.lock_path.write_text(
        json.dumps({"token": "stale", "backend_pid": 999999999}),
        encoding="utf-8",
    )
    barrier = threading.Barrier(8)
    outcomes: list[tuple[str, str]] = []
    guard = threading.Lock()

    def attempt(index: int) -> None:
        barrier.wait()
        try:
            manager._acquire_lock(f"tok{index}", VERSION)
            result = ("ok", f"tok{index}")
        except UpdateError as exc:
            result = ("busy", str(exc))
        with guard:
            outcomes.append(result)

    threads = [threading.Thread(target=attempt, args=(i,)) for i in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10)
    assert all(not thread.is_alive() for thread in threads)
    winners = [token for kind, token in outcomes if kind == "ok"]
    assert len(winners) == 1
    assert sum(1 for kind, _ in outcomes if kind == "busy") == 7
    payload = json.loads(manager.lock_path.read_text(encoding="utf-8"))
    assert payload["token"] == winners[0]
    assert payload["backend_pid"] == os.getpid()
    assert payload["version"] == VERSION
    assert manager.lock_path.stat().st_size > 0

    winner = winners[0]
    manager.release_lock("wrong-token")
    assert manager.lock_path.is_file()
    manager.release_lock(winner)
    assert not manager.lock_path.exists()


def test_live_lock_is_not_stolen_or_overwritten(tmp_path: Path):
    manager = _manager(tmp_path)
    manager.data_dir.mkdir(parents=True, exist_ok=True)
    initial = {
        "token": "live",
        "backend_pid": os.getpid(),
        "version": VERSION,
    }
    manager.lock_path.write_text(json.dumps(initial), encoding="utf-8")
    with pytest.raises(UpdateError, match="已有更新进程"):
        manager._acquire_lock("intruder", VERSION)
    assert json.loads(manager.lock_path.read_text(encoding="utf-8")) == initial
    manager.release_lock("live")
    assert not manager.lock_path.exists()

    # A crashed worker's lock is still recoverable.
    manager.lock_path.write_text(
        json.dumps({"token": "dead", "backend_pid": 999999999}),
        encoding="utf-8",
    )
    manager._acquire_lock("recovered", VERSION)
    payload = json.loads(manager.lock_path.read_text(encoding="utf-8"))
    assert payload["token"] == "recovered"
    manager.release_lock("recovered")


# -- issue 8: bounded diff generation ----------------------------------------
def test_diff_is_bounded_while_reading_and_merge_rejects_oversized_patch(
    env: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
):
    row = _make_changed_worktree(env, "ses_big_patch")
    worktree = Path(row["path"])
    (worktree / "a.txt").write_text("x" * 5000 + "\nTAIL\n", encoding="utf-8")
    (worktree / "new.txt").write_text("y" * 5000 + "\n", encoding="utf-8")
    monkeypatch.setattr(worktrees_mod, "MAX_PATCH_CHARS", 64)

    diff = env.manager.diff(row["id"])
    assert diff["truncated"] is True
    assert len(diff["patch"]) == 64
    assert diff["patch_chars"] == 65
    assert "TAIL" not in diff["patch"]

    env.manager.activate(row["id"])
    with pytest.raises(WorktreeError) as excinfo:
        env.manager.merge(row["id"])
    assert excinfo.value.code == "patch_too_large"
    assert excinfo.value.status_code == 413
    assert (env.repo / "a.txt").read_text(encoding="utf-8") == "base a\n"
    assert not (env.repo / "new.txt").exists()
    assert _git_out(env.repo, "diff", "--cached", "--name-only") == ""
    assert env.manager.get(row["id"])["status"] == "active"
    assert (worktree / "new.txt").exists()
