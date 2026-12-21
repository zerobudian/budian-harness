from __future__ import annotations

import mimetypes
import sqlite3
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from budian_harness.app import create_app
from budian_harness.assignments import AssignmentError, AssignmentService
from budian_harness.config import Settings
from budian_harness.directives import append_rules_to_agents_md
from budian_harness.providers.mock import MockProvider
from budian_harness.schedules import ScheduleRunner
from budian_harness.settings_store import MemorySecretStore
from budian_harness.store import EventStore


def _service_env(tmp_path: Path, workspace: Path | None = None):
    store = EventStore(tmp_path / "state" / "harness.sqlite3")
    ws = workspace or (tmp_path / "ws")
    ws.mkdir(parents=True, exist_ok=True)
    parent = store.create_session(title="parent", workspace=str(ws))
    child = store.create_session(title="child", workspace=str(ws))
    service = AssignmentService(store, data_dir=tmp_path / "data")
    return SimpleNamespace(store=store, parent=parent, child=child, service=service, ws=ws)


def _create_running(env: SimpleNamespace, **kwargs) -> str:
    assignment = env.service.create(env.parent["id"], env.child["id"], "task", **kwargs)
    env.service.start(assignment["id"])
    return assignment["id"]


def _client(tmp_path: Path):
    settings = Settings(
        data_dir=tmp_path / "data",
        provider="mock",
        serve_ui=False,
        retry_attempts=1,
        retry_delay=0,
    )
    app = create_app(settings, provider=MockProvider(), secrets=MemorySecretStore())
    return TestClient(app)


# Issue 1: huge ints must fail validation cleanly rather than raise OverflowError.
@pytest.mark.parametrize(
    "schema",
    [
        {"type": "object", "properties": {"n": {"type": "number"}}, "required": ["n"]},
        {"type": "object", "properties": {"n": {"type": "integer"}}, "required": ["n"]},
    ],
)
def test_huge_int_result_validation_is_clean_400(tmp_path, schema):
    env = _service_env(tmp_path)
    aid = _create_running(env, done_when=schema)
    with pytest.raises(AssignmentError) as excinfo:
        env.service.report(aid, summary="done", result={"n": 10**400})
    assert excinfo.value.code == "result_validation_failed"
    assert excinfo.value.status_code == 400
    assert env.service.get(aid)["state"] == "running"


def test_valid_numeric_result_still_reportable(tmp_path):
    env = _service_env(tmp_path)
    schema = {"type": "object", "properties": {"n": {"type": "number"}}, "required": ["n"]}
    aid = _create_running(env, done_when=schema)
    reported = env.service.report(aid, summary="done", result={"n": 2.5})
    assert reported["state"] == "reported"
    assert reported["result"]["result"] == {"n": 2.5}


# Issue 2: concurrent merges apply and emit only once.
def test_concurrent_merge_applies_once_and_emits_one_event(tmp_path):
    env = _service_env(tmp_path)

    class SlowManager:
        def __init__(self):
            self.merge_calls = 0
            self._lock = threading.Lock()

        def get(self, worktree_id):
            return {"id": worktree_id, "status": "active"}

        def merge(self, worktree_id, *, parent_session_id=None):
            with self._lock:
                self.merge_calls += 1
            time.sleep(0.05)
            return {"worktree_id": worktree_id, "status": "merged"}

    manager = SlowManager()
    service = AssignmentService(env.store, worktree_manager=manager, data_dir=tmp_path / "data")
    assignment = service.create(
        env.parent["id"],
        env.child["id"],
        "merge task",
        worktree_id="wt_merge",
        workspace_mode="worktree",
    )
    aid = assignment["id"]
    service.start(aid)
    service.report(aid, summary="done", include_diff=False)
    service.accept(aid)

    barrier = threading.Barrier(2)
    results: list[dict] = []
    errors: list[BaseException] = []

    def worker():
        barrier.wait()
        try:
            results.append(service.merge(aid))
        except BaseException as exc:  # noqa: BLE001 - collected for assertion
            errors.append(exc)

    threads = [threading.Thread(target=worker) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=5)

    assert not errors
    assert len(results) == 2
    assert manager.merge_calls == 1
    assert results[0]["merged_at"] == results[1]["merged_at"]
    assert len(env.store.events_of_type(env.parent["id"], "assignment.merged")) == 1
    assert env.store.events_of_type(env.parent["id"], "assignment.merge_failed") == []


# Issue 3: full-form deliverables go through the same file/field validation.
def test_full_form_deliverable_validation(tmp_path):
    env = _service_env(tmp_path)
    target = env.ws / "report.md"
    target.write_text("# report\n", encoding="utf-8")
    outside = tmp_path / "outside.txt"
    outside.write_text("secret\n", encoding="utf-8")
    size = target.stat().st_size
    mime = mimetypes.guess_type("report.md")[0] or "application/octet-stream"
    valid = {
        "id": "dlv_test",
        "path": "report.md",
        "name": "report.md",
        "title": "Report",
        "description": "desc",
        "size": size,
        "mime": mime,
    }
    aid = _create_running(env)

    bad_variants = [
        {**valid, "path": "../outside.txt", "name": "outside.txt", "size": outside.stat().st_size, "mime": "text/plain"},
        {**valid, "name": "evil.md"},
        {**valid, "size": size + 1},
        {**valid, "size": -1},
        {**valid, "mime": "application/x-evil"},
        {**valid, "title": ""},
        {**valid, "title": 123},
        {**valid, "description": 123},
        {**valid, "id": ""},
    ]
    for bad in bad_variants:
        with pytest.raises(AssignmentError) as excinfo:
            env.service.report(aid, summary="done", deliverables=[bad])
        assert excinfo.value.code == "invalid_deliverable", bad
        assert excinfo.value.status_code == 400
    assert env.service.get(aid)["state"] == "running"

    reported = env.service.report(aid, summary="done", deliverables=[valid])
    assert reported["deliverables"] == [valid]

    partial_bad = {"path": "report.md", "title": 123}
    env.service.request_rework(aid)
    env.service.start(aid)
    with pytest.raises(AssignmentError) as excinfo:
        env.service.report(aid, summary="again", deliverables=[partial_bad])
    assert excinfo.value.code == "invalid_deliverable"


# Issue 4: caller review.decision cannot override authoritative transition.
def test_review_decision_is_authoritative(tmp_path):
    env = _service_env(tmp_path)
    aid = _create_running(env)
    env.service.report(aid, summary="done")

    reworked = env.service.request_rework(
        aid,
        feedback="please fix",
        review={"decision": "accepted", "note": "caller note", "extra": 1},
    )
    assert reworked["review"]["decision"] == "needs_rework"
    assert reworked["review"]["note"] == "caller note"
    assert reworked["review"]["extra"] == 1
    reviewed_events = env.store.events_of_type(env.parent["id"], "assignment.reviewed")
    assert reviewed_events[0]["data"]["decision"] == "needs_rework"
    assert reviewed_events[0]["data"]["review"]["decision"] == "needs_rework"

    env.service.start(aid)
    env.service.report(aid, summary="done again")
    accepted = env.service.accept(
        aid, review={"decision": "needs_rework", "note": "looks good"}
    )
    assert accepted["review"]["decision"] == "accepted"
    assert accepted["review"]["note"] == "looks good"
    latest = env.store.events_of_type(env.parent["id"], "assignment.reviewed")[0]
    assert latest["data"]["decision"] == "accepted"
    assert latest["data"]["review"]["decision"] == "accepted"


# Issue 5: deliverables_from_events must not truncate older sessions' events.
def test_deliverables_from_events_does_not_truncate_history(tmp_path):
    env = _service_env(tmp_path)
    sid = env.child["id"]
    total = 510
    for index in range(total):
        env.store.append_event(
            sid,
            "deliverables.presented",
            {
                "items": [
                    {
                        "id": f"dlv_{index}",
                        "path": f"f{index}.txt",
                        "name": f"f{index}.txt",
                        "title": f"T{index}",
                        "description": "",
                        "size": 1,
                        "mime": "text/plain",
                    }
                ]
            },
        )
    env.store.append_event(
        sid,
        "deliverables.presented",
        {
            "items": [
                {
                    "id": "dlv_dup",
                    "path": "f10.txt",
                    "name": "f10.txt",
                    "title": "Updated",
                    "description": "",
                    "size": 1,
                    "mime": "text/plain",
                }
            ]
        },
    )

    items = env.service.deliverables_from_events(sid)
    assert len(items) == total
    assert [item["path"] for item in items] == [f"f{i}.txt" for i in range(total)]
    assert items[10]["id"] == "dlv_dup"
    assert items[10]["title"] == "Updated"


# Issue 6: directive file write is ordered with the event and failures stay consistent.
def test_put_directives_write_failure_does_not_persist_event(tmp_path):
    outside = tmp_path / "outside.md"
    outside.write_text("original", encoding="utf-8")
    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "AGENTS.md").symlink_to(outside)
    with _client(tmp_path) as client:
        store = client.app.state.store
        sid = store.create_session(title="d", workspace=str(ws))["id"]
        response = client.put(
            f"/api/sessions/{sid}/directives",
            json={"session_rules": "必须跑测试", "persist_rules": True},
        )
        assert response.status_code == 400
        assert "AGENTS.md" in response.json()["detail"]
        assert outside.read_text(encoding="utf-8") == "original"
        assert store.latest_event(sid, "session.directives") is None
        directives = client.get(f"/api/sessions/{sid}/directives").json()
        assert directives["session_rules"] == ""

        (ws / "AGENTS.md").unlink()
        ok = client.put(
            f"/api/sessions/{sid}/directives",
            json={"session_rules": "必须跑测试", "persist_rules": True},
        )
        assert ok.status_code == 200
        assert store.latest_event(sid, "session.directives") is not None
        body = (ws / "AGENTS.md").read_text(encoding="utf-8")
        assert "## Session rules (persisted)" in body
        assert "- 必须跑测试" in body


def test_put_directives_event_failure_restores_agents_md(tmp_path):
    ws_existing = tmp_path / "ws_existing"
    ws_existing.mkdir()
    target = ws_existing / "AGENTS.md"
    target.write_text("Original\n", encoding="utf-8")

    ws_new = tmp_path / "ws_new"
    ws_new.mkdir()

    with _client(tmp_path) as client:
        store = client.app.state.store
        sid_existing = store.create_session(title="a", workspace=str(ws_existing))["id"]
        sid_new = store.create_session(title="b", workspace=str(ws_new))["id"]
        original_append = store.append_event

        def boom(*args, **kwargs):
            raise RuntimeError("event store unavailable")

        store.append_event = boom  # type: ignore[method-assign]
        with pytest.raises(RuntimeError):
            client.put(
                f"/api/sessions/{sid_existing}/directives",
                json={"session_rules": "规则一", "persist_rules": True},
            )
        assert target.read_text(encoding="utf-8") == "Original\n"
        assert store.latest_event(sid_existing, "session.directives") is None

        with pytest.raises(RuntimeError):
            client.put(
                f"/api/sessions/{sid_new}/directives",
                json={"session_rules": "规则二", "persist_rules": True},
            )
        assert not (ws_new / "AGENTS.md").exists()
        assert store.latest_event(sid_new, "session.directives") is None
        store.append_event = original_append  # type: ignore[method-assign]


# Issue 7: AGENTS.md append uses atomic replace, cleanup and locking.
def test_agents_md_atomic_replace_failure_preserves_file_and_cleans_temp(
    tmp_path, monkeypatch
):
    target = tmp_path / "AGENTS.md"
    target.write_text("Original\n", encoding="utf-8")

    def fail_replace(src, dst):
        raise OSError("disk full")

    monkeypatch.setattr("budian_harness.directives.os.replace", fail_replace)
    with pytest.raises(OSError, match="disk full"):
        append_rules_to_agents_md(tmp_path, "新规则")
    assert target.read_text(encoding="utf-8") == "Original\n"
    assert [p.name for p in tmp_path.iterdir()] == ["AGENTS.md"]


def test_agents_md_concurrent_appends_do_not_lose_updates(tmp_path):
    rules = [f"并发规则{i}" for i in range(12)]
    barrier = threading.Barrier(len(rules))
    results: list[Path | None] = []
    errors: list[BaseException] = []
    lock = threading.Lock()

    def worker(rule: str):
        barrier.wait()
        try:
            result = append_rules_to_agents_md(tmp_path, rule)
            with lock:
                results.append(result)
        except BaseException as exc:  # noqa: BLE001 - collected for assertion
            with lock:
                errors.append(exc)

    threads = [threading.Thread(target=worker, args=(rule,)) for rule in rules]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10)

    assert not errors
    assert len(results) == len(rules)
    assert all(result == tmp_path / "AGENTS.md" for result in results)
    body = (tmp_path / "AGENTS.md").read_text(encoding="utf-8")
    assert body.count("## Session rules (persisted)") == 1
    for rule in rules:
        assert body.count(f"- {rule}\n") == 1
    assert [p.name for p in tmp_path.iterdir()] == ["AGENTS.md"]


# Issue 8: retargeting a schedule syncs copied workspace/model/effort.
def test_schedule_patch_retarget_syncs_session_defaults(tmp_path):
    ws_a = tmp_path / "ws_a"
    ws_b = tmp_path / "ws_b"
    ws_a.mkdir()
    ws_b.mkdir()
    with _client(tmp_path) as client:
        store = client.app.state.store
        a = store.create_session(
            title="A", workspace=str(ws_a), model="model-a", effort="low"
        )
        b = store.create_session(
            title="B", workspace=str(ws_b), model="model-b", effort="high"
        )
        created = client.post(
            "/api/schedules",
            json={
                "title": "任务",
                "prompt": "做点事",
                "every": "1h",
                "session_id": a["id"],
            },
        )
        assert created.status_code == 200, created.text
        row = created.json()
        assert row["workspace"] == str(ws_a)
        assert row["model"] == "model-a"
        assert row["effort"] == "low"

        patched = client.patch(
            f"/api/schedules/{row['id']}", json={"session_id": b["id"]}
        )
        assert patched.status_code == 200, patched.text
        updated = patched.json()
        assert updated["session_id"] == b["id"]
        assert updated["workspace"] == str(ws_b)
        assert updated["model"] == "model-b"
        assert updated["effort"] == "high"

        # If the target session disappears, the schedule recreates it from the
        # retargeted session's values rather than the stale original defaults.
        conn = sqlite3.connect(store.db_path)
        try:
            with conn:
                conn.execute("DELETE FROM sessions WHERE id=?", (b["id"],))
        finally:
            conn.close()
        assert store.get_session(b["id"]) is None
        schedule_row = store.get_schedule(row["id"])
        assert schedule_row is not None

        class FakeRuntime:
            async def start_run(self, session_id, *, text, **kwargs):
                return {"run": {"id": "run_fake"}}

        runner = ScheduleRunner(store, FakeRuntime())
        import asyncio

        fired = asyncio.run(runner.fire(schedule_row))
        recreated = store.get_session(fired["session_id"])
        assert recreated is not None
        assert recreated["workspace"] == str(ws_b)
        assert recreated["model"] == "model-b"
        assert recreated["effort"] == "high"

        cleared = client.patch(
            f"/api/schedules/{row['id']}", json={"session_id": ""}
        )
        assert cleared.status_code == 200
        cleared_row = cleared.json()
        assert cleared_row["session_id"] is None
        assert cleared_row["workspace"] is None
        assert cleared_row["model"] is None
        assert cleared_row["effort"] is None
