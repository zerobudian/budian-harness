from __future__ import annotations

from fastapi.testclient import TestClient

from budian_harness.app import create_app
from budian_harness.config import Settings
from budian_harness.settings_store import MemorySecretStore


def _app(tmp_path):
    settings = Settings(
        data_dir=tmp_path / "data",
        provider="mock",
        serve_ui=False,
        retry_attempts=1,
        retry_delay=0,
    )
    app = create_app(
        settings,
        provider=None,
        secrets=MemorySecretStore(),
    )
    return TestClient(app)


def _reported_assignment(runtime, parent_id, child_id, objective):
    assignment = runtime.assignments.create(parent_id, child_id, objective)
    runtime.assignments.start(assignment["id"])
    return runtime.assignments.report(
        assignment["id"],
        summary="done",
        result={"ok": True},
        include_diff=False,
    )


def test_assignment_api_gate_cancel_and_error_codes(tmp_path):
    with _app(tmp_path) as client:
        runtime = client.app.state.runtime
        store = runtime.store
        parent = store.create_session(
            title="parent", workspace=str(tmp_path), mode="full"
        )
        child = store.create_session(
            title="worker",
            workspace=str(tmp_path),
            mode="full",
            parent_session_id=parent["id"],
            agent_name="worker",
            agent_permission="full",
            agent_status="completed",
        )
        first = _reported_assignment(
            runtime, parent["id"], child["id"], "implement part"
        )

        listed = client.get(
            "/api/assignments", params={"parent_session_id": parent["id"]}
        )
        assert listed.status_code == 200
        assert [item["id"] for item in listed.json()["assignments"]] == [first["id"]]

        detail = client.get(f"/api/assignments/{first['id']}")
        assert detail.status_code == 200
        assert detail.json()["state"] == "reported"

        accepted = client.post(
            f"/api/assignments/{first['id']}/accept",
            json={"review": "证据齐全"},
        )
        assert accepted.status_code == 200
        assert accepted.json()["state"] == "accepted"
        assert accepted.json()["review"]["note"] == "证据齐全"

        invalid = client.post(
            f"/api/assignments/{first['id']}/accept", json={"review": "again"}
        )
        assert invalid.status_code == 409
        assert invalid.json()["code"] == "invalid_state"

        diff = client.get(f"/api/assignments/{first['id']}/diff")
        assert diff.status_code == 409
        assert diff.json()["code"] == "no_worktree"
        merged = client.post(f"/api/assignments/{first['id']}/merge")
        assert merged.status_code == 409
        assert merged.json()["code"] == "no_worktree"

        child2 = store.create_session(
            title="worker2",
            workspace=str(tmp_path),
            mode="full",
            parent_session_id=parent["id"],
            agent_name="worker2",
            agent_permission="full",
            agent_status="completed",
        )
        second = _reported_assignment(
            runtime, parent["id"], child2["id"], "implement another part"
        )
        cancelled = client.post(
            f"/api/assignments/{second['id']}/cancel",
            json={"reason": "不再需要"},
        )
        assert cancelled.status_code == 200
        assert cancelled.json()["state"] == "cancelled"
        assert cancelled.json()["review"]["note"] == "不再需要"
