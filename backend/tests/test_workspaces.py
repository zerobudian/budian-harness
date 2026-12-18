from __future__ import annotations

import os
from pathlib import Path

import pytest

from budian_harness.db import connect
from budian_harness.ids import new_id
from budian_harness.store import EventStore, utc_now
from budian_harness.workspaces import (
    WorkspaceError,
    WorkspaceService,
    canonical_workspace_root,
)


@pytest.fixture()
def store(tmp_path: Path) -> EventStore:
    return EventStore(tmp_path / "harness.sqlite3")


@pytest.fixture()
def data_dir(tmp_path: Path) -> Path:
    directory = tmp_path / "data"
    directory.mkdir()
    return directory


@pytest.fixture()
def service(store: EventStore, data_dir: Path) -> WorkspaceService:
    return WorkspaceService(store, data_dir=data_dir)


def make_dir(tmp_path: Path, name: str) -> Path:
    path = tmp_path / "projects" / name
    path.mkdir(parents=True, exist_ok=True)
    return path


def insert_worktree(
    store: EventStore,
    *,
    project_id: str,
    root_id: str,
    session_id: str | None = None,
    parent_session_id: str | None = None,
    repo_root: str,
    path: str,
    status: str = "active",
    branch: str = "budian/wt/test",
) -> str:
    worktree_id = new_id("wt")
    now = utc_now()
    conn = connect(store.db_path)
    try:
        with conn:
            conn.execute(
                "INSERT INTO workspace_worktrees"
                "(id, project_id, project_root_id, session_id, parent_session_id, "
                "repo_root, path, branch, base_commit, base_tree, status, "
                "created_at, updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    worktree_id,
                    project_id,
                    root_id,
                    session_id,
                    parent_session_id,
                    repo_root,
                    path,
                    branch,
                    "0" * 40,
                    "0" * 40,
                    status,
                    now,
                    now,
                ),
            )
    finally:
        conn.close()
    return worktree_id


# -- canonical_workspace_root -------------------------------------------------
@pytest.mark.parametrize(
    "forbidden",
    ["/", "/bin", "/etc", "/etc/passwd", "/usr", "/usr/bin", "/var/log", "/root", "/home", "/sdcard"],
)
def test_canonical_rejects_forbidden_locations(forbidden: str):
    with pytest.raises(WorkspaceError) as excinfo:
        canonical_workspace_root(forbidden)
    assert excinfo.value.code == "root_forbidden"
    assert excinfo.value.status_code == 400
    assert str(excinfo.value) == excinfo.value.message


def test_canonical_rejects_invalid_relative_missing_and_file(tmp_path: Path):
    with pytest.raises(WorkspaceError) as excinfo:
        canonical_workspace_root("relative/dir")
    assert excinfo.value.code == "invalid_root"

    with pytest.raises(WorkspaceError) as excinfo:
        canonical_workspace_root("")
    assert excinfo.value.code == "invalid_root"

    missing = tmp_path / "projects" / "missing"
    with pytest.raises(WorkspaceError) as excinfo:
        canonical_workspace_root(str(missing))
    assert excinfo.value.code == "root_missing"

    file_path = tmp_path / "file.txt"
    file_path.write_text("x", encoding="utf-8")
    with pytest.raises(WorkspaceError) as excinfo:
        canonical_workspace_root(str(file_path))
    assert excinfo.value.code == "invalid_root"


def test_canonical_resolves_symlinks(tmp_path: Path):
    real = make_dir(tmp_path, "real")
    link = tmp_path / "link"
    os.symlink(real, link)
    assert canonical_workspace_root(str(link)) == os.path.realpath(real)


def test_canonical_rejects_data_dir_equal_parent_and_child(tmp_path: Path, data_dir: Path):
    with pytest.raises(WorkspaceError) as excinfo:
        canonical_workspace_root(str(data_dir), data_dir=data_dir)
    assert excinfo.value.code == "root_forbidden"

    # tmp_path contains data_dir, so it would cover secrets/database.
    with pytest.raises(WorkspaceError) as excinfo:
        canonical_workspace_root(str(tmp_path), data_dir=data_dir)
    assert excinfo.value.code == "root_forbidden"

    inside = data_dir / "inside"
    inside.mkdir()
    with pytest.raises(WorkspaceError) as excinfo:
        canonical_workspace_root(str(inside), data_dir=data_dir)
    assert excinfo.value.code == "root_forbidden"


# -- project / root CRUD ------------------------------------------------------
def test_project_crud_and_roots(service: WorkspaceService, tmp_path: Path):
    first = make_dir(tmp_path, "app")
    second = make_dir(tmp_path, "lib")

    project = service.create_project(
        "Demo",
        [str(first), {"path": str(second), "label": "core"}],
        primary_index=1,
    )
    assert project["name"] == "Demo"
    assert project["archived"] == 0
    assert len(project["roots"]) == 2
    # Primary root is listed first; path is canonical.
    primary = project["roots"][0]
    assert primary["path"] == os.path.realpath(second)
    assert primary["label"] == "core"
    assert primary["is_primary"] == 1
    assert project["roots"][1]["path"] == os.path.realpath(first)
    assert project["roots"][1]["label"] == ""
    assert project["roots"][1]["is_primary"] == 0

    listed = service.list_projects()
    assert [item["id"] for item in listed] == [project["id"]]
    assert len(listed[0]["roots"]) == 2

    assert service.get_project(project["id"])["roots"][0]["id"] == primary["id"]
    assert service.get_root(primary["id"])["path"] == primary["path"]
    assert [root["id"] for root in service.list_roots(project["id"])] == [
        primary["id"],
        project["roots"][1]["id"],
    ]

    renamed = service.update_project(project["id"], name="Renamed")
    assert renamed["name"] == "Renamed"

    archived = service.update_project(project["id"], archived=True)
    assert archived["archived"] == 1
    assert service.list_projects() == []
    assert len(service.list_projects(include_archived=True)) == 1

    unarchived = service.update_project(project["id"], archived=False)
    assert unarchived["archived"] == 0

    deleted = service.delete_project(project["id"])
    assert deleted == {"id": project["id"], "deleted": True}
    with pytest.raises(WorkspaceError) as excinfo:
        service.get_project(project["id"])
    assert excinfo.value.code == "project_not_found"
    conn = connect(service.store.db_path)
    try:
        count = conn.execute(
            "SELECT COUNT(*) AS count FROM project_roots WHERE project_id=?",
            (project["id"],),
        ).fetchone()["count"]
    finally:
        conn.close()
    assert count == 0


def test_project_delete_blocked_when_in_use(service: WorkspaceService, store: EventStore, tmp_path: Path):
    root_path = make_dir(tmp_path, "app")
    project = service.create_project("P", [str(root_path)])
    root = project["roots"][0]

    session = store.create_session(
        workspace=root["path"],
        project_id=project["id"],
        project_workspace_id=root["id"],
    )
    with pytest.raises(WorkspaceError) as excinfo:
        service.delete_project(project["id"])
    assert excinfo.value.code == "project_in_use"
    assert excinfo.value.status_code == 409

    store.update_session(
        session["id"], project_id=None, project_workspace_id=None, run_location="current"
    )
    insert_worktree(
        store,
        project_id=project["id"],
        root_id=root["id"],
        repo_root=root["path"],
        path=str(tmp_path / "wt-manual"),
    )
    with pytest.raises(WorkspaceError) as excinfo:
        service.delete_project(project["id"])
    assert excinfo.value.code == "project_in_use"
    assert excinfo.value.status_code == 409


def test_duplicate_and_nested_roots_rejected(service: WorkspaceService, tmp_path: Path):
    root = make_dir(tmp_path, "proj")
    service.create_project("A", [str(root)])

    with pytest.raises(WorkspaceError) as excinfo:
        service.create_project("B", [str(root)])
    assert excinfo.value.code == "root_duplicate"
    assert excinfo.value.status_code == 409

    child = root / "child"
    child.mkdir()
    with pytest.raises(WorkspaceError) as excinfo:
        service.create_project("B", [str(child)])
    assert excinfo.value.code == "root_nested"
    assert excinfo.value.status_code == 409

    with pytest.raises(WorkspaceError) as excinfo:
        service.create_project("B", [str(root.parent)])
    assert excinfo.value.code == "root_nested"

    other = make_dir(tmp_path, "other")
    nested = other / "nested"
    nested.mkdir()
    with pytest.raises(WorkspaceError) as excinfo:
        service.create_project("C", [str(other), str(nested)])
    assert excinfo.value.code == "root_nested"
    with pytest.raises(WorkspaceError) as excinfo:
        service.create_project("C", [str(other), str(other)])
    assert excinfo.value.code == "root_duplicate"

    # Failed creations must not leave rows behind.
    assert [item["name"] for item in service.list_projects()] == ["A"]


def test_archived_roots_can_be_reused_but_unarchive_detects_conflict(
    service: WorkspaceService, tmp_path: Path
):
    root = make_dir(tmp_path, "proj")
    first = service.create_project("A", [str(root)])
    service.update_project(first["id"], archived=True)

    second = service.create_project("B", [str(root)])
    assert second["roots"][0]["path"] == os.path.realpath(root)

    with pytest.raises(WorkspaceError) as excinfo:
        service.update_project(first["id"], archived=False)
    assert excinfo.value.code == "root_duplicate"
    assert excinfo.value.status_code == 409
    assert service.get_project(first["id"])["archived"] == 1


def test_service_rejects_forbidden_roots_at_create(service: WorkspaceService, tmp_path: Path, data_dir: Path):
    for bad in ("/etc", "/usr/bin", "/root", "/home", "/sdcard"):
        with pytest.raises(WorkspaceError) as excinfo:
            service.create_project("Bad", [bad])
        assert excinfo.value.code == "root_forbidden"

    with pytest.raises(WorkspaceError) as excinfo:
        service.create_project("Bad", [str(tmp_path)])  # contains data_dir
    assert excinfo.value.code == "root_forbidden"

    inside = data_dir / "inside"
    inside.mkdir()
    with pytest.raises(WorkspaceError) as excinfo:
        service.create_project("Bad", [str(inside)])
    assert excinfo.value.code == "root_forbidden"
    assert service.list_projects() == []


def test_add_remove_and_resolve_roots(service: WorkspaceService, store: EventStore, tmp_path: Path):
    first = make_dir(tmp_path, "one")
    second = make_dir(tmp_path, "two")
    third = make_dir(tmp_path, "three")
    project = service.create_project("P", [str(first)])
    root1 = project["roots"][0]

    root2 = service.add_root(project["id"], str(second), label="second")
    assert root2["is_primary"] == 0
    assert root2["label"] == "second"
    root3 = service.add_root(project["id"], str(third), label="third", primary=True)
    roots = service.list_roots(project["id"])
    assert [r["id"] for r in roots if r["is_primary"] == 1] == [root3["id"]]
    assert service.resolve_root(project["id"])["id"] == root3["id"]
    assert service.resolve_root(project["id"], root2["id"])["id"] == root2["id"]

    # Removing the primary root promotes another root.
    primary_removed = service.remove_root(project["id"], root3["id"])
    assert primary_removed == {"id": root3["id"], "removed": True}
    remaining = service.list_roots(project["id"])
    assert len(remaining) == 2
    assert sum(r["is_primary"] for r in remaining) == 1

    # Explicit primary flag clears the old primary.
    service.add_root(project["id"], str(make_dir(tmp_path, "four")), primary=True)
    roots = service.list_roots(project["id"])
    assert sum(r["is_primary"] for r in roots) == 1

    # Duplicate and nested roots against the same project's existing roots.
    with pytest.raises(WorkspaceError) as excinfo:
        service.add_root(project["id"], str(first))
    assert excinfo.value.code == "root_duplicate"
    nested = first / "child"
    nested.mkdir()
    with pytest.raises(WorkspaceError) as excinfo:
        service.add_root(project["id"], str(nested))
    assert excinfo.value.code == "root_nested"

    # A root referenced by a session cannot be removed.
    other_session = store.create_session(
        workspace=root1["path"],
        project_id=project["id"],
        project_workspace_id=root1["id"],
    )
    with pytest.raises(WorkspaceError) as excinfo:
        service.remove_root(project["id"], root1["id"])
    assert excinfo.value.code == "root_in_use"
    assert excinfo.value.status_code == 409
    store.update_session(other_session["id"], project_id=None, project_workspace_id=None)

    # ...or by a worktree.
    insert_worktree(
        store,
        project_id=project["id"],
        root_id=root2["id"],
        repo_root=root2["path"],
        path=str(tmp_path / "wt-root-ref"),
    )
    with pytest.raises(WorkspaceError) as excinfo:
        service.remove_root(project["id"], root2["id"])
    assert excinfo.value.code == "root_in_use"

    # A missing root is a structured error.
    with pytest.raises(WorkspaceError) as excinfo:
        service.resolve_root(project["id"], "root_missing")
    assert excinfo.value.code == "root_not_found"
    assert excinfo.value.status_code == 404


def test_resolve_root_falls_back_to_earliest_when_no_primary(
    service: WorkspaceService, tmp_path: Path
):
    first = make_dir(tmp_path, "one")
    second = make_dir(tmp_path, "two")
    project = service.create_project("P", [str(first), str(second)])
    conn = connect(service.store.db_path)
    try:
        with conn:
            conn.execute(
                "UPDATE project_roots SET is_primary=0 WHERE project_id=?",
                (project["id"],),
            )
    finally:
        conn.close()
    roots = service.list_roots(project["id"])
    expected = min(roots, key=lambda item: (item["created_at"], item["id"]))
    assert service.resolve_root(project["id"])["id"] == expected["id"]


def test_project_without_roots_rejected(service: WorkspaceService):
    with pytest.raises(WorkspaceError) as excinfo:
        service.create_project("Empty", [])
    assert excinfo.value.code == "invalid_root"


# -- session binding ----------------------------------------------------------
def test_bind_session_updates_fields_and_writes_event(
    service: WorkspaceService, store: EventStore, tmp_path: Path
):
    root_path = make_dir(tmp_path, "app")
    project = service.create_project("P", [str(root_path)])
    root = project["roots"][0]
    session = store.create_session(title="s", workspace=str(root_path))

    bound = service.bind_session(session["id"], project["id"], root["id"])
    assert bound["workspace"] == root["path"]
    assert bound["project_id"] == project["id"]
    assert bound["project_workspace_id"] == root["id"]
    assert bound["run_location"] == "current"

    events = store.events_of_type(session["id"], "session.workspace_bound")
    assert len(events) == 1
    data = events[0]["data"]
    assert data["old_workspace"] == str(root_path)
    assert data["new_workspace"] == root["path"]
    assert data["project_id"] == project["id"]
    assert data["root_id"] == root["id"]
    assert data["run_location"] == "current"


def test_bind_session_accepts_symlinked_workspace(
    service: WorkspaceService, store: EventStore, tmp_path: Path
):
    root_path = make_dir(tmp_path, "app")
    link = tmp_path / "app-link"
    os.symlink(root_path, link)
    project = service.create_project("P", [str(root_path)])
    root = project["roots"][0]
    session = store.create_session(workspace=str(link))

    bound = service.bind_session(session["id"], project["id"], root["id"])
    assert bound["workspace"] == root["path"]


def test_bind_session_rejects_mismatch_busy_and_missing(
    service: WorkspaceService, store: EventStore, tmp_path: Path
):
    first = make_dir(tmp_path, "one")
    other = make_dir(tmp_path, "other")
    project = service.create_project("P", [str(first)])
    root = project["roots"][0]
    other_project = service.create_project("O", [str(other)])
    other_root = other_project["roots"][0]

    session = store.create_session(workspace=str(other))
    with pytest.raises(WorkspaceError) as excinfo:
        service.bind_session(session["id"], project["id"], root["id"])
    assert excinfo.value.code == "workspace_mismatch"
    assert excinfo.value.status_code == 400

    mismatched = store.create_session(workspace=str(first))
    with pytest.raises(WorkspaceError) as excinfo:
        service.bind_session(mismatched["id"], project["id"], other_root["id"])
    assert excinfo.value.code == "root_mismatch"

    with pytest.raises(WorkspaceError) as excinfo:
        service.bind_session("ses_missing", project["id"], root["id"])
    assert excinfo.value.code == "session_not_found"
    assert excinfo.value.status_code == 404

    ok_session = store.create_session(workspace=str(first))
    run = store.create_run(ok_session["id"], model="m", effort="e")
    with pytest.raises(WorkspaceError) as excinfo:
        service.bind_session(ok_session["id"], project["id"], root["id"])
    assert excinfo.value.code == "session_busy"
    assert excinfo.value.status_code == 409
    store.finish_run(run["id"], status="completed")
    assert service.bind_session(ok_session["id"], project["id"], root["id"])["project_id"] == project["id"]


def test_rebind_session_updates_fields_and_writes_event(
    service: WorkspaceService, store: EventStore, tmp_path: Path
):
    first = make_dir(tmp_path, "one")
    second = make_dir(tmp_path, "two")
    project = service.create_project("P", [str(first), str(second)])
    root1 = service.resolve_root(project["id"])
    root2 = next(r for r in project["roots"] if r["id"] != root1["id"])
    session = store.create_session(workspace=str(first))
    service.bind_session(session["id"], project["id"], root1["id"])

    rebound = service.rebind_session(session["id"], root2["id"])
    assert rebound["workspace"] == root2["path"]
    assert rebound["project_id"] == project["id"]
    assert rebound["project_workspace_id"] == root2["id"]
    assert rebound["run_location"] == "current"

    events = store.events_of_type(session["id"], "session.workspace_rebound")
    assert len(events) == 1
    data = events[0]["data"]
    assert data["old_workspace"] == root1["path"]
    assert data["new_workspace"] == root2["path"]
    assert data["project_id"] == project["id"]
    assert data["root_id"] == root2["id"]
    assert data["at"]


def test_rebind_session_rejections(service: WorkspaceService, store: EventStore, tmp_path: Path):
    first = make_dir(tmp_path, "one")
    second = make_dir(tmp_path, "two")
    other = make_dir(tmp_path, "other")
    project = service.create_project("P", [str(first), str(second)])
    root1 = project["roots"][0]
    root2 = project["roots"][1]
    other_project = service.create_project("O", [str(other)])
    session = store.create_session(workspace=str(first))
    service.bind_session(session["id"], project["id"], root1["id"])

    # Active run blocks rebinding.
    run = store.create_run(session["id"], model="m", effort="e")
    with pytest.raises(WorkspaceError) as excinfo:
        service.rebind_session(session["id"], root2["id"])
    assert excinfo.value.code == "session_busy"
    assert excinfo.value.status_code == 409
    store.finish_run(run["id"], status="completed")

    # running / idle children block rebinding.
    running = store.create_session(
        parent_session_id=session["id"],
        workspace=str(first),
        agent_name="child",
        agent_status="running",
    )
    with pytest.raises(WorkspaceError) as excinfo:
        service.rebind_session(session["id"], root2["id"])
    assert excinfo.value.code == "session_busy"
    store.update_session(running["id"], agent_status="done")

    idle = store.create_session(
        parent_session_id=session["id"],
        workspace=str(first),
        agent_name="idle-child",
        agent_status="idle",
    )
    with pytest.raises(WorkspaceError) as excinfo:
        service.rebind_session(session["id"], root2["id"])
    assert excinfo.value.code == "session_busy"
    store.update_session(idle["id"], agent_status="done")

    with pytest.raises(WorkspaceError) as excinfo:
        service.rebind_session(session["id"], other_project["roots"][0]["id"])
    assert excinfo.value.code == "root_mismatch"

    worktree_session = store.create_session(
        workspace=str(second),
        project_id=project["id"],
        project_workspace_id=root1["id"],
        run_location="worktree",
    )
    with pytest.raises(WorkspaceError) as excinfo:
        service.rebind_session(worktree_session["id"], root2["id"])
    assert excinfo.value.code == "worktree_session"
    assert excinfo.value.status_code == 409

    unbound = store.create_session(workspace=str(first))
    with pytest.raises(WorkspaceError) as excinfo:
        service.rebind_session(unbound["id"], root1["id"])
    assert excinfo.value.code == "session_not_bound"
    assert excinfo.value.status_code == 400

    # Once idle children are finished the rebind succeeds.
    rebound = service.rebind_session(session["id"], root2["id"])
    assert rebound["project_workspace_id"] == root2["id"]


# -- workspace validation -----------------------------------------------------
def test_validate_session_workspace(service: WorkspaceService, store: EventStore, tmp_path: Path):
    first = make_dir(tmp_path, "one")
    other = make_dir(tmp_path, "other")
    project = service.create_project("P", [str(first)])
    root = project["roots"][0]
    session = store.create_session(workspace=str(first))
    service.bind_session(session["id"], project["id"], root["id"])

    assert service.validate_session_workspace(session["id"], str(first)) == root["path"]

    link = tmp_path / "link"
    os.symlink(first, link)
    assert service.validate_session_workspace(session["id"], str(link)) == root["path"]

    with pytest.raises(WorkspaceError) as excinfo:
        service.validate_session_workspace(session["id"], str(other))
    assert excinfo.value.code == "workspace_mismatch"

    missing = tmp_path / "gone"
    with pytest.raises(WorkspaceError) as excinfo:
        service.validate_session_workspace(session["id"], str(missing))
    assert excinfo.value.code == "workspace_mismatch"

    # Unbound session that still has a workspace is validated too.
    unbound = store.create_session(workspace=str(first))
    assert service.validate_session_workspace(unbound["id"], str(first)) == root["path"]
    with pytest.raises(WorkspaceError) as excinfo:
        service.validate_session_workspace(unbound["id"], str(other))
    assert excinfo.value.code == "workspace_mismatch"

    # Session without workspace only needs an existing directory.
    bare = store.create_session()
    assert service.validate_session_workspace(bare["id"], str(first)) == root["path"]
    with pytest.raises(WorkspaceError) as excinfo:
        service.validate_session_workspace(bare["id"], str(missing))
    assert excinfo.value.code == "workspace_mismatch"

    with pytest.raises(WorkspaceError) as excinfo:
        service.validate_session_workspace("ses_missing", str(first))
    assert excinfo.value.code == "session_not_found"


def test_validate_worktree_session(service: WorkspaceService, store: EventStore, tmp_path: Path):
    repo_root = make_dir(tmp_path, "repo")
    project = service.create_project("P", [str(repo_root)])
    root = project["roots"][0]
    worktree_path = make_dir(tmp_path, "wt")
    session = store.create_session(
        session_id="ses_wt",
        workspace=str(worktree_path),
        project_id=project["id"],
        project_workspace_id=root["id"],
        run_location="worktree",
    )
    worktree_id = insert_worktree(
        store,
        project_id=project["id"],
        root_id=root["id"],
        session_id=session["id"],
        repo_root=root["path"],
        path=str(worktree_path),
        status="active",
    )

    assert service.validate_session_workspace(session["id"], str(worktree_path)) == os.path.realpath(
        worktree_path
    )

    other = make_dir(tmp_path, "other")
    with pytest.raises(WorkspaceError) as excinfo:
        service.validate_session_workspace(session["id"], str(other))
    assert excinfo.value.code == "workspace_mismatch"

    # Inactive status counts as missing.
    conn = connect(store.db_path)
    try:
        with conn:
            conn.execute(
                "UPDATE workspace_worktrees SET status='merged' WHERE id=?",
                (worktree_id,),
            )
    finally:
        conn.close()
    with pytest.raises(WorkspaceError) as excinfo:
        service.validate_session_workspace(session["id"], str(worktree_path))
    assert excinfo.value.code == "worktree_missing"

    conn = connect(store.db_path)
    try:
        with conn:
            conn.execute(
                "UPDATE workspace_worktrees SET status='active' WHERE id=?",
                (worktree_id,),
            )
    finally:
        conn.close()
    # Active row but the path is gone.
    worktree_path.rmdir()
    with pytest.raises(WorkspaceError) as excinfo:
        service.validate_session_workspace(session["id"], str(worktree_path))
    assert excinfo.value.code == "worktree_missing"


def test_reconcile_sessions_reports_missing_worktrees(
    service: WorkspaceService, store: EventStore, tmp_path: Path
):
    repo_root = make_dir(tmp_path, "repo")
    project = service.create_project("P", [str(repo_root)])
    root = project["roots"][0]

    healthy_path = make_dir(tmp_path, "healthy")
    healthy = store.create_session(
        session_id="ses_healthy",
        workspace=str(healthy_path),
        project_id=project["id"],
        project_workspace_id=root["id"],
        run_location="worktree",
    )
    insert_worktree(
        store,
        project_id=project["id"],
        root_id=root["id"],
        session_id=healthy["id"],
        repo_root=root["path"],
        path=str(healthy_path),
        status="active",
    )

    gone_path = tmp_path / "gone"
    gone = store.create_session(
        session_id="ses_gone",
        workspace=str(gone_path),
        project_id=project["id"],
        project_workspace_id=root["id"],
        run_location="worktree",
    )
    insert_worktree(
        store,
        project_id=project["id"],
        root_id=root["id"],
        session_id=gone["id"],
        repo_root=root["path"],
        path=str(gone_path),
        status="active",
    )

    no_row = store.create_session(
        session_id="ses_no_row",
        workspace=str(tmp_path / "no-row"),
        project_id=project["id"],
        project_workspace_id=root["id"],
        run_location="worktree",
    )
    current = store.create_session(
        session_id="ses_current",
        workspace=str(repo_root),
        project_id=project["id"],
        project_workspace_id=root["id"],
        run_location="current",
    )

    missing = set(service.reconcile_sessions())
    assert missing == {gone["id"], no_row["id"]}
    assert healthy["id"] not in missing
    assert current["id"] not in missing
