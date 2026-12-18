from __future__ import annotations

import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from budian_harness.assignments import AssignmentError, AssignmentService
from budian_harness.store import EventStore
from budian_harness.workspaces import WorkspaceService
from budian_harness.worktrees import WorktreeManager

BASE_EVENT_KEYS = {
    "assignment_id",
    "parent_session_id",
    "child_session_id",
    "state",
    "round",
    "depth",
}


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


@pytest.fixture()
def repo(tmp_path: Path) -> Path:
    path = tmp_path / "repo"
    path.mkdir()
    run_git(["init", "-q", "-b", "main", str(path)])
    run_git(["-C", str(path), "config", "user.name", "Test"])
    run_git(["-C", str(path), "config", "user.email", "test@example.com"])
    (path / "a.txt").write_text("base a\n", encoding="utf-8")
    (path / "b.txt").write_text("base b\n", encoding="utf-8")
    run_git(["-C", str(path), "add", "."])
    run_git(["-C", str(path), "commit", "-qm", "initial"])
    return path


@pytest.fixture()
def env(tmp_path: Path, repo: Path) -> SimpleNamespace:
    store = EventStore(tmp_path / "state" / "harness.sqlite3")
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    workspaces = WorkspaceService(store, data_dir=data_dir)
    project = workspaces.create_project("p", [str(repo)])
    root = project["roots"][0]
    parent = store.create_session(
        title="parent",
        workspace=str(repo),
        project_id=project["id"],
        project_workspace_id=root["id"],
        run_location="current",
    )
    manager = WorktreeManager(
        store, workspaces, worktree_base=tmp_path / "worktrees"
    )
    service = AssignmentService(
        store,
        workspaces,
        manager,
        data_dir=data_dir,
        max_rework_rounds=3,
        max_assignment_depth=3,
    )
    return SimpleNamespace(
        tmp_path=tmp_path,
        repo=repo,
        store=store,
        data_dir=data_dir,
        workspaces=workspaces,
        project=project,
        root=root,
        parent=parent,
        manager=manager,
        service=service,
    )


def make_session(
    env: SimpleNamespace,
    session_id: str,
    *,
    workspace: Path | str | None = None,
    parent_id: str | None = None,
    run_location: str = "current",
) -> dict:
    return env.store.create_session(
        session_id=session_id,
        title=session_id,
        workspace=str(workspace if workspace is not None else env.repo),
        parent_session_id=parent_id or env.parent["id"],
        project_id=env.project["id"],
        project_workspace_id=env.root["id"],
        run_location=run_location,
    )


def create_assignment(
    env: SimpleNamespace,
    child_id: str = "ses_child",
    *,
    parent_id: str | None = None,
    session_workspace: Path | str | None = None,
    **kwargs,
) -> dict:
    if env.store.get_session(child_id) is None:
        make_session(env, child_id, workspace=session_workspace, parent_id=parent_id)
    parent = parent_id or env.parent["id"]
    return env.service.create(parent, child_id, "完成子任务", **kwargs)


def run_to_reported(
    env: SimpleNamespace, assignment_id: str, **report_kwargs
) -> dict:
    env.service.start(assignment_id)
    return env.service.report(assignment_id, summary="完成", **report_kwargs)


def assignment_events(env: SimpleNamespace, session_id: str | None = None) -> list[dict]:
    events = env.store.list_events(session_id or env.parent["id"])
    return [event for event in events if event["type"].startswith("assignment.")]


def make_worktree_child(
    env: SimpleNamespace,
    session_id: str,
    *,
    changed: bool = True,
) -> tuple[dict, dict]:
    row = env.manager.create(env.root["id"], env.parent["id"], session_id=session_id)
    row = env.manager.activate(row["id"])
    child = env.store.create_session(
        session_id=session_id,
        title=session_id,
        workspace=row["path"],
        parent_session_id=env.parent["id"],
        project_id=env.project["id"],
        project_workspace_id=env.root["id"],
        run_location="worktree",
    )
    if changed:
        worktree = Path(row["path"])
        (worktree / "a.txt").write_text("child changed a\n", encoding="utf-8")
        (worktree / "new.txt").write_text("child added\n", encoding="utf-8")
    return row, child


# -- state machine / audit -----------------------------------------------------
def test_state_machine_happy_path_and_events(env: SimpleNamespace):
    assignment = create_assignment(env)
    aid = assignment["id"]
    assert assignment["state"] == "queued"
    assert assignment["round"] == 0
    assert assignment["depth"] == 1
    assert assignment["done_when"] == []
    assert assignment["parent_session_id"] == env.parent["id"]
    assert assignment["child_session_id"] == "ses_child"

    with pytest.raises(AssignmentError) as excinfo:
        env.service.accept(aid)
    assert excinfo.value.code == "invalid_state"
    assert excinfo.value.status_code == 409
    with pytest.raises(AssignmentError) as excinfo:
        env.service.report(aid, summary="too early")
    assert excinfo.value.code == "invalid_state"
    assert excinfo.value.status_code == 409

    started = env.service.start(aid)
    assert started["state"] == "running"
    with pytest.raises(AssignmentError) as excinfo:
        env.service.start(aid)
    assert excinfo.value.code == "invalid_state"
    assert excinfo.value.status_code == 409

    reported = env.service.report(
        aid,
        summary="完成了",
        result={"ok": True},
        evidence=["pytest passed", {"cmd": "pytest", "exit": 0}],
    )
    assert reported["state"] == "reported"
    assert reported["result"]["summary"] == "完成了"
    assert reported["result"]["result"] == {"ok": True}
    assert reported["result"]["diff"] is None
    assert reported["evidence"] == ["pytest passed", {"cmd": "pytest", "exit": 0}]
    with pytest.raises(AssignmentError) as excinfo:
        env.service.report(aid, summary="duplicate")
    assert excinfo.value.code == "invalid_state"
    assert excinfo.value.status_code == 409

    accepted = env.service.accept(aid, review={"note": "looks good"})
    assert accepted["state"] == "accepted"
    assert accepted["review"]["decision"] == "accepted"
    assert accepted["review"]["note"] == "looks good"

    for call in (
        lambda: env.service.start(aid),
        lambda: env.service.report(aid, summary="late"),
        lambda: env.service.request_rework(aid),
        lambda: env.service.cancel(aid),
        lambda: env.service.fail(aid, error="late"),
    ):
        with pytest.raises(AssignmentError) as excinfo:
            call()
        assert excinfo.value.code == "invalid_state"
        assert excinfo.value.status_code == 409

    events = assignment_events(env)
    assert [event["type"] for event in events] == [
        "assignment.created",
        "assignment.updated",
        "assignment.reported",
        "assignment.reviewed",
    ]
    for event in events:
        data = event["data"]
        assert BASE_EVENT_KEYS <= set(data)
        assert data["assignment_id"] == aid
        assert data["parent_session_id"] == env.parent["id"]
        assert data["child_session_id"] == "ses_child"
        assert data["depth"] == 1

    created = events[0]["data"]
    assert created["state"] == "queued"
    assert created["action"] == "create"
    assert created["objective"] == "完成子任务"
    assert created["round"] == 0

    started_event = events[1]["data"]
    assert started_event["state"] == "running"
    assert started_event["previous_state"] == "queued"
    assert started_event["action"] == "start"

    reported_event = events[2]["data"]
    assert reported_event["state"] == "reported"
    assert reported_event["summary"] == "完成了"
    assert reported_event["result"] == {"ok": True}
    assert reported_event["evidence"] == ["pytest passed", {"cmd": "pytest", "exit": 0}]

    reviewed = events[3]["data"]
    assert reviewed["state"] == "accepted"
    assert reviewed["decision"] == "accepted"
    assert reviewed["result"] == {"ok": True}
    assert reviewed["review"]["note"] == "looks good"


def test_report_requires_summary_and_valid_evidence(env: SimpleNamespace):
    assignment = create_assignment(env)
    aid = assignment["id"]
    env.service.start(aid)

    for summary in ("", "   ", None):
        with pytest.raises(AssignmentError) as excinfo:
            env.service.report(aid, summary=summary)
        assert excinfo.value.code == "invalid_report"
        assert excinfo.value.status_code == 400
        assert env.service.get(aid)["state"] == "running"

    with pytest.raises(AssignmentError) as excinfo:
        env.service.report(aid, summary="x", evidence="not a list")
    assert excinfo.value.code == "invalid_evidence"
    assert excinfo.value.status_code == 400

    reported = env.service.report(aid, summary="only summary")
    assert reported["state"] == "reported"
    assert reported["result"]["summary"] == "only summary"
    assert reported["result"]["result"] is None
    assert reported["evidence"] == []
    assert reported["deliverables"] == []


def test_result_json_schema_subset_validation(env: SimpleNamespace):
    schema = {
        "type": "object",
        "required": ["ok", "count"],
        "additionalProperties": False,
        "properties": {
            "ok": {"type": "boolean"},
            "count": {"type": "integer"},
            "mode": {"enum": ["a", "b"]},
            "tags": {"type": "array", "items": {"type": "string"}},
            "note": {"type": ["string", "null"]},
            "kind": {"const": "x"},
        },
    }
    assignment = create_assignment(env, done_when=schema)
    aid = assignment["id"]
    env.service.start(aid)

    invalid_results = [
        ({"ok": True}, "缺少必填属性"),  # missing required property
        ({"ok": "yes", "count": 1}, "类型"),  # wrong type
        ({"ok": True, "count": True}, "integer"),  # bool is not integer
        ({"ok": True, "count": 1, "extra": 1}, "额外属性"),
        ({"ok": True, "count": 1, "mode": "c"}, "enum"),
        ({"ok": True, "count": 1, "kind": "y"}, "const"),
        ({"ok": True, "count": 1, "tags": ["a", 3]}, "类型"),
        ({"ok": True, "count": 1, "note": 3}, "类型"),
    ]
    for result, fragment in invalid_results:
        with pytest.raises(AssignmentError) as excinfo:
            env.service.report(aid, summary="bad", result=result)
        error = excinfo.value
        assert error.code == "result_validation_failed"
        assert error.status_code == 400
        assert fragment in error.message
        assert env.service.get(aid)["state"] == "running"

    with pytest.raises(AssignmentError) as excinfo:
        env.service.report(aid, summary="bad", result={"ok": True, "count": 1, "tags": {1, 2}})
    assert excinfo.value.code == "invalid_result"
    assert excinfo.value.status_code == 400
    assert env.service.get(aid)["state"] == "running"

    valid = {
        "ok": True,
        "count": 2,
        "mode": "a",
        "kind": "x",
        "tags": ["t"],
        "note": None,
    }
    reported = env.service.report(aid, summary="good", result=valid)
    assert reported["result"]["result"] == valid


def test_unsupported_schema_keywords_are_rejected(env: SimpleNamespace):
    schemas = [
        {"anyOf": [{"type": "string"}]},
        {"oneOf": [{"type": "string"}]},
        {"type": "string", "pattern": "^a"},
        {"type": "object", "properties": {"x": {"type": "string", "minLength": 1}}},
    ]
    for index, schema in enumerate(schemas):
        child_id = f"ses_bad_schema_{index}"
        with pytest.raises(AssignmentError) as excinfo:
            create_assignment(
                env, child_id, session_workspace=env.repo, done_when=schema
            )
        assert excinfo.value.code == "invalid_schema"
        assert excinfo.value.status_code == 400
        assert env.service.list_for_child(child_id) == []

    with pytest.raises(AssignmentError) as excinfo:
        create_assignment(env, "ses_bad_done_when", done_when=123)
    assert excinfo.value.code == "invalid_done_when"
    assert excinfo.value.status_code == 400


def test_rework_limit_rounds_and_review_events(env: SimpleNamespace):
    service = AssignmentService(
        env.store,
        env.workspaces,
        env.manager,
        data_dir=env.data_dir,
        max_rework_rounds=2,
        max_assignment_depth=3,
    )
    make_session(env, "ses_child")
    aid = service.create(env.parent["id"], "ses_child", "task")["id"]

    with pytest.raises(AssignmentError) as excinfo:
        service.request_rework(aid)
    assert excinfo.value.code == "invalid_state"
    assert excinfo.value.status_code == 409

    for expected_round in (1, 2):
        service.start(aid)
        service.report(aid, summary=f"attempt {expected_round}")
        reworked = service.request_rework(aid, feedback=f"fix {expected_round}")
        assert reworked["state"] == "needs_rework"
        assert reworked["round"] == expected_round
        assert reworked["review"]["decision"] == "needs_rework"
        assert reworked["review"]["note"] == f"fix {expected_round}"

    service.start(aid)
    service.report(aid, summary="final attempt")
    with pytest.raises(AssignmentError) as excinfo:
        service.request_rework(aid, feedback="one more")
    error = excinfo.value
    assert error.code == "max_rework_rounds_exceeded"
    assert error.status_code == 409
    assert error.details["round"] == 2
    assert error.details["max_rework_rounds"] == 2

    current = service.get(aid)
    assert current["state"] == "reported"
    assert current["round"] == 2
    accepted = service.accept(aid)
    assert accepted["state"] == "accepted"

    reviewed = env.store.events_of_type(env.parent["id"], "assignment.reviewed")
    rework_events = [
        event for event in reviewed if event["data"].get("action") == "rework"
    ]
    assert [event["data"]["round"] for event in rework_events] == [2, 1]
    assert all(
        event["data"]["state"] == "needs_rework" for event in rework_events
    )
    assert all(BASE_EVENT_KEYS <= set(event["data"]) for event in rework_events)


def test_cancel_and_fail(env: SimpleNamespace):
    cancelled_assignment = create_assignment(env, "ses_cancel")
    aid = cancelled_assignment["id"]
    cancelled = env.service.cancel(aid, reason="不需要了")
    assert cancelled["state"] == "cancelled"
    assert cancelled["review"]["decision"] == "cancelled"
    assert cancelled["review"]["note"] == "不需要了"

    for call in (
        lambda: env.service.start(aid),
        lambda: env.service.report(aid, summary="x"),
        lambda: env.service.accept(aid),
        lambda: env.service.request_rework(aid),
        lambda: env.service.cancel(aid),
        lambda: env.service.fail(aid, error="late"),
    ):
        with pytest.raises(AssignmentError) as excinfo:
            call()
        assert excinfo.value.code == "invalid_state"
        assert excinfo.value.status_code == 409

    cancel_events = [
        event
        for event in env.store.events_of_type(env.parent["id"], "assignment.updated")
        if event["data"]["assignment_id"] == aid
    ]
    assert len(cancel_events) == 1
    assert cancel_events[0]["data"]["action"] == "cancel"
    assert cancel_events[0]["data"]["state"] == "cancelled"
    assert cancel_events[0]["data"]["reason"] == "不需要了"
    assert BASE_EVENT_KEYS <= set(cancel_events[0]["data"])

    failed_assignment = create_assignment(env, "ses_fail")
    env.service.start(failed_assignment["id"])
    failed = env.service.fail(failed_assignment["id"], error="boom")
    assert failed["state"] == "failed"
    assert failed["review"]["decision"] == "failed"
    assert failed["review"]["note"] == "boom"
    with pytest.raises(AssignmentError) as excinfo:
        env.service.accept(failed_assignment["id"])
    assert excinfo.value.code == "invalid_state"
    assert excinfo.value.status_code == 409

    fail_events = [
        event
        for event in env.store.events_of_type(env.parent["id"], "assignment.updated")
        if event["data"]["assignment_id"] == failed_assignment["id"]
        and event["data"].get("action") == "fail"
    ]
    assert len(fail_events) == 1
    assert fail_events[0]["data"]["error"] == "boom"
    assert fail_events[0]["data"]["state"] == "failed"

    reported_cancel = create_assignment(env, "ses_reported_cancel")
    run_to_reported(env, reported_cancel["id"])
    withdrawn = env.service.cancel(reported_cancel["id"], reason="withdraw")
    assert withdrawn["state"] == "cancelled"


def test_depth_limit_is_injected(env: SimpleNamespace):
    service = AssignmentService(
        env.store,
        env.workspaces,
        env.manager,
        data_dir=env.data_dir,
        max_rework_rounds=0,
        max_assignment_depth=2,
    )
    make_session(env, "ses_child1")
    first = service.create(env.parent["id"], "ses_child1", "level1")
    assert first["depth"] == 1

    make_session(env, "ses_child2", parent_id="ses_child1")
    second = service.create("ses_child1", "ses_child2", "level2")
    assert second["depth"] == 2

    make_session(env, "ses_child3", parent_id="ses_child2")
    with pytest.raises(AssignmentError) as excinfo:
        service.create("ses_child2", "ses_child3", "level3")
    error = excinfo.value
    assert error.code == "max_assignment_depth_exceeded"
    assert error.status_code == 409
    assert error.details["depth"] == 3
    assert error.details["max_assignment_depth"] == 2
    assert service.list_for_child("ses_child3") == []
    assert service.get_by_child("ses_child2")["depth"] == 2

    # max_rework_rounds=0 rejects the first rework deterministically.
    service.start(second["id"])
    service.report(second["id"], summary="first")
    with pytest.raises(AssignmentError) as excinfo:
        service.request_rework(second["id"])
    assert excinfo.value.code == "max_rework_rounds_exceeded"
    assert excinfo.value.status_code == 409
    assert excinfo.value.details["round"] == 0


def test_list_and_lookup_queries(env: SimpleNamespace):
    make_session(env, "ses_a")
    make_session(env, "ses_b")
    make_session(env, "ses_c")
    make_session(env, "ses_d")
    a = env.service.create(env.parent["id"], "ses_a", "a")
    b = env.service.create(env.parent["id"], "ses_b", "b")
    env.service.start(b["id"])

    other_parent = env.store.create_session(
        title="other",
        workspace=str(env.repo),
        project_id=env.project["id"],
        project_workspace_id=env.root["id"],
    )
    c = env.service.create(other_parent["id"], "ses_d", "c")

    assert {item["id"] for item in env.service.list_for_parent(env.parent["id"])} == {
        a["id"],
        b["id"],
    }
    assert {item["id"] for item in env.service.list_for_parent(env.parent["id"], state="running")} == {
        b["id"]
    }
    assert env.service.list_for_child("ses_a") == [env.service.get_by_child("ses_a")]
    assert env.service.get_by_child("ses_a")["id"] == a["id"]
    assert {item["id"] for item in env.service.list_for_project(env.project["id"])} == {
        a["id"],
        b["id"],
        c["id"],
    }
    assert {item["id"] for item in env.service.list_by_state("queued")} == {
        a["id"],
        c["id"],
    }
    assert {item["id"] for item in env.service.list_assignments(parent_session_id=other_parent["id"])} == {
        c["id"]
    }
    assert env.service.list_for_child("ses_missing") == []

    with pytest.raises(AssignmentError) as excinfo:
        env.service.list_by_state("nope")
    assert excinfo.value.code == "invalid_state"
    assert excinfo.value.status_code == 400
    with pytest.raises(AssignmentError) as excinfo:
        env.service.get("asg_missing")
    assert excinfo.value.code == "assignment_not_found"
    assert excinfo.value.status_code == 404
    with pytest.raises(AssignmentError) as excinfo:
        env.service.get_by_child("ses_missing")
    assert excinfo.value.code == "assignment_not_found"
    assert excinfo.value.status_code == 404
    with pytest.raises(AssignmentError) as excinfo:
        env.service.create(env.parent["id"], "ses_a", "duplicate")
    assert excinfo.value.code == "assignment_exists"
    assert excinfo.value.status_code == 409
    with pytest.raises(AssignmentError) as excinfo:
        env.service.create("ses_missing_parent", "ses_new", "x")
    assert excinfo.value.code == "session_not_found"
    assert excinfo.value.status_code == 404
    with pytest.raises(AssignmentError) as excinfo:
        env.service.create(env.parent["id"], "ses_new", "   ")
    assert excinfo.value.code == "invalid_objective"
    assert excinfo.value.status_code == 400


# -- deliverables --------------------------------------------------------------
def test_deliverables_reuse_events_and_file_references(
    env: SimpleNamespace, tmp_path: Path
):
    child_ws = tmp_path / "child_ws"
    child_ws.mkdir()
    (child_ws / "report.md").write_text("# report\n", encoding="utf-8")
    (child_ws / "out.txt").write_text("artifact\n", encoding="utf-8")
    outside = tmp_path / "outside.txt"
    outside.write_text("secret\n", encoding="utf-8")

    make_session(env, "ses_dlv", workspace=child_ws)
    event_item = {
        "id": "dlv_evt1",
        "path": "report.md",
        "name": "report.md",
        "title": "Report",
        "description": "from event",
        "size": (child_ws / "report.md").stat().st_size,
        "mime": "text/markdown",
    }
    env.store.append_event(
        "ses_dlv",
        "deliverables.presented",
        {"tool_call_id": "call_1", "items": [event_item]},
    )

    assignment = create_assignment(env, "ses_dlv")
    aid = assignment["id"]
    env.service.start(aid)

    with pytest.raises(AssignmentError) as excinfo:
        env.service.report(aid, summary="bad", deliverables=[str(outside)])
    assert excinfo.value.code == "invalid_deliverable"
    assert excinfo.value.status_code == 400
    assert env.service.get(aid)["state"] == "running"

    reported = env.service.report(aid, summary="done")
    assert reported["deliverables"] == [event_item]
    assert env.service.deliverables_from_events("ses_dlv") == [event_item]

    env.service.request_rework(aid, feedback="add file")
    env.service.start(aid)
    reported2 = env.service.report(aid, summary="done again", deliverables=["out.txt"])
    assert len(reported2["deliverables"]) == 1
    item = reported2["deliverables"][0]
    assert item["id"].startswith("dlv_")
    assert item["path"] == "out.txt"
    assert item["name"] == "out.txt"
    assert item["title"] == "out.txt"
    assert item["description"] == ""
    assert item["size"] == (child_ws / "out.txt").stat().st_size
    assert item["mime"].startswith("text/plain")

    env.service.request_rework(aid)
    env.service.start(aid)
    reported3 = env.service.report(
        aid,
        summary="third",
        deliverables=[
            event_item,
            {"path": "out.txt", "title": "Out", "description": "desc"},
        ],
    )
    assert len(reported3["deliverables"]) == 2
    assert reported3["deliverables"][0]["id"] == "dlv_evt1"
    assert reported3["deliverables"][1]["title"] == "Out"
    assert reported3["deliverables"][1]["description"] == "desc"

    file_item = env.service.deliverable_from_file(
        "ses_dlv", "report.md", title="T", description="D"
    )
    assert file_item["id"].startswith("dlv_")
    assert file_item["title"] == "T"
    assert file_item["description"] == "D"


# -- worktree merge ------------------------------------------------------------
def test_merge_success_caches_diff_and_audits(env: SimpleNamespace):
    row, child = make_worktree_child(env, "ses_merge_ok")
    assignment = env.service.create(
        env.parent["id"],
        child["id"],
        "merge task",
        worktree_id=row["id"],
        workspace_mode="worktree",
    )
    aid = assignment["id"]
    assert assignment["worktree_id"] == row["id"]
    assert assignment["workspace_mode"] == "worktree"

    env.service.start(aid)
    with pytest.raises(AssignmentError) as excinfo:
        env.service.merge(aid)
    assert excinfo.value.code == "invalid_state"
    assert excinfo.value.status_code == 409

    reported = env.service.report(
        aid, summary="child done", result={"files": ["a.txt"]}
    )
    diff = reported["result"]["diff"]
    assert diff is not None
    assert diff["dirty"] is True
    assert {"a.txt", "new.txt"} <= {item["path"] for item in diff["files"]}
    assert "diff --git a/a.txt b/a.txt" in diff["patch"]
    reported_event = env.store.events_of_type(env.parent["id"], "assignment.reported")[0]
    assert reported_event["data"]["diff"]["dirty"] is True
    assert reported_event["data"]["result"] == {"files": ["a.txt"]}

    with pytest.raises(AssignmentError) as excinfo:
        env.service.merge(aid)
    assert excinfo.value.code == "invalid_state"
    assert excinfo.value.status_code == 409

    env.service.accept(aid)
    merged = env.service.merge(aid)
    assert merged["state"] == "accepted"
    assert merged["merged_at"] is not None
    assert merged["merge_result"]["status"] == "merged"
    assert merged["merge_result"]["worktree_id"] == row["id"]
    assert (env.repo / "a.txt").read_text(encoding="utf-8") == "child changed a\n"
    assert (env.repo / "new.txt").read_text(encoding="utf-8") == "child added\n"

    merged_again = env.service.merge(aid)
    assert merged_again["merged_at"] == merged["merged_at"]
    merged_events = env.store.events_of_type(env.parent["id"], "assignment.merged")
    assert len(merged_events) == 1
    data = merged_events[0]["data"]
    assert BASE_EVENT_KEYS <= set(data)
    assert data["state"] == "accepted"
    assert data["merge_result"]["status"] == "merged"


def test_merge_parent_drift_preserves_state_and_structured_error(env: SimpleNamespace):
    row, child = make_worktree_child(env, "ses_merge_drift")
    assignment = env.service.create(
        env.parent["id"],
        child["id"],
        "drift",
        worktree_id=row["id"],
        workspace_mode="worktree",
    )
    aid = assignment["id"]
    run_to_reported(env, aid)
    env.service.accept(aid)

    (env.repo / "a.txt").write_text("parent moved on\n", encoding="utf-8")
    parent_head_before = git_out(env.repo, "rev-parse", "HEAD")

    with pytest.raises(AssignmentError) as excinfo:
        env.service.merge(aid)
    error = excinfo.value
    assert error.code == "parent_drift"
    assert error.status_code == 409
    assert error.details["operation"] == "merge"
    assert error.details["worktree_id"] == row["id"]

    current = env.service.get(aid)
    assert current["state"] == "accepted"
    assert current["merged_at"] is None
    assert current["merge_result"] is None
    assert (env.repo / "a.txt").read_text(encoding="utf-8") == "parent moved on\n"
    assert not (env.repo / "new.txt").exists()
    assert git_out(env.repo, "rev-parse", "HEAD") == parent_head_before

    failed = env.store.events_of_type(env.parent["id"], "assignment.merge_failed")
    assert len(failed) == 1
    assert BASE_EVENT_KEYS <= set(failed[0]["data"])
    assert failed[0]["data"]["state"] == "accepted"
    assert failed[0]["data"]["error"]["code"] == "parent_drift"


def test_merge_conflict_preserves_state_and_parent(env: SimpleNamespace):
    row, child = make_worktree_child(env, "ses_merge_conflict")
    assignment = env.service.create(
        env.parent["id"],
        child["id"],
        "conflict",
        worktree_id=row["id"],
        workspace_mode="worktree",
    )
    aid = assignment["id"]
    run_to_reported(env, aid)
    env.service.accept(aid)

    # Parent stays at base_tree, but has an untracked file at the path the
    # child wants to add: snapshot comparison passes and patch apply conflicts.
    (env.repo / "new.txt").write_text("parent untracked\n", encoding="utf-8")
    parent_head_before = git_out(env.repo, "rev-parse", "HEAD")

    with pytest.raises(AssignmentError) as excinfo:
        env.service.merge(aid)
    error = excinfo.value
    assert error.code == "merge_conflict"
    assert error.status_code == 409
    assert error.details["operation"] == "merge"

    current = env.service.get(aid)
    assert current["state"] == "accepted"
    assert current["merged_at"] is None
    assert (env.repo / "a.txt").read_text(encoding="utf-8") == "base a\n"
    assert (env.repo / "new.txt").read_text(encoding="utf-8") == "parent untracked\n"
    assert "<<<<<<<" not in (env.repo / "a.txt").read_text(encoding="utf-8")
    assert "<<<<<<<" not in (env.repo / "new.txt").read_text(encoding="utf-8")
    assert git_out(env.repo, "rev-parse", "HEAD") == parent_head_before

    failed = env.store.events_of_type(env.parent["id"], "assignment.merge_failed")
    assert len(failed) == 1
    assert failed[0]["data"]["error"]["code"] == "merge_conflict"
    assert failed[0]["data"]["state"] == "accepted"


def test_merge_rejects_active_parent_run(env: SimpleNamespace):
    row, child = make_worktree_child(env, "ses_merge_busy")
    assignment = env.service.create(
        env.parent["id"],
        child["id"],
        "busy",
        worktree_id=row["id"],
        workspace_mode="worktree",
    )
    aid = assignment["id"]
    run_to_reported(env, aid)
    env.service.accept(aid)

    run = env.store.create_run(env.parent["id"], model="m", effort="e")
    with pytest.raises(AssignmentError) as excinfo:
        env.service.merge(aid)
    error = excinfo.value
    assert error.code == "parent_busy"
    assert error.status_code == 409
    assert error.details["worktree_id"] == row["id"]

    current = env.service.get(aid)
    assert current["state"] == "accepted"
    assert current["merged_at"] is None
    assert not (env.repo / "new.txt").exists()

    failed = env.store.events_of_type(env.parent["id"], "assignment.merge_failed")
    assert len(failed) == 1
    assert failed[0]["data"]["error"]["code"] == "parent_busy"
    assert failed[0]["data"]["state"] == "accepted"

    env.store.finish_run(run["id"], status="completed")
    merged = env.service.merge(aid)
    assert merged["merge_result"]["status"] == "merged"
    assert (env.repo / "a.txt").read_text(encoding="utf-8") == "child changed a\n"
