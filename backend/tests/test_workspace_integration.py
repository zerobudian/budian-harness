from __future__ import annotations

import asyncio
import subprocess
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from budian_harness.app import create_app
from budian_harness.config import Settings
from budian_harness.providers.base import ChatRequest, Chunk
from budian_harness.runtime import Runtime
from budian_harness.store import EventStore


def _git_repo(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-q"], cwd=path, check=True)
    subprocess.run(["git", "config", "user.email", "t@example.com"], cwd=path, check=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=path, check=True)
    (path / "README.md").write_text("base\n", encoding="utf-8")
    subprocess.run(["git", "add", "README.md"], cwd=path, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "base"], cwd=path, check=True)


def test_project_api_binds_and_rebinds_session_roots(tmp_path):
    repo_a = tmp_path / "repo-a"
    repo_b = tmp_path / "repo-b"
    repo_a.mkdir()
    repo_b.mkdir()
    settings = Settings(data_dir=tmp_path / "data", provider="mock", serve_ui=False)
    app = create_app(settings)
    with TestClient(app) as client:
        created = client.post("/api/projects", json={
            "name": "Project", "roots": [
                {"path": str(repo_a), "label": "A"},
                {"path": str(repo_b), "label": "B", "primary": True},
            ],
        })
        assert created.status_code == 200, created.text
        project = created.json()
        roots = project["roots"]
        assert len(roots) == 2
        primary = next(root for root in roots if root["is_primary"])
        assert primary["path"] == str(repo_b.resolve())
        root_a = next(root for root in roots if root["path"] == str(repo_a.resolve()))

        bad = client.post("/api/sessions", json={
            "title": "bad", "project_id": project["id"], "root_id": root_a["id"],
            "workspace": str(repo_b),
        })
        assert bad.status_code == 400
        assert bad.json()["code"] == "workspace_mismatch"

        session = client.post("/api/sessions", json={
            "title": "bound", "project_id": project["id"], "root_id": root_a["id"],
        }).json()
        assert session["workspace"] == str(repo_a.resolve())
        assert session["project_id"] == project["id"]
        assert session["project_workspace_id"] == root_a["id"]

        rebound = client.post(
            f"/api/sessions/{session['id']}/rebind", json={"root_id": primary["id"]}
        )
        assert rebound.status_code == 200, rebound.text
        assert rebound.json()["workspace"] == str(repo_b.resolve())

        store = client.app.state.store
        run = store.create_run(session["id"], model=None, effort=None)
        busy_patch = client.patch(
            f"/api/sessions/{session['id']}", json={"workspace": str(repo_a)}
        )
        assert busy_patch.status_code == 409
        busy_bind = client.post(
            f"/api/sessions/{session['id']}/bind",
            json={"project_id": project["id"], "root_id": primary["id"]},
        )
        assert busy_bind.status_code == 409
        store.finish_run(run["id"], status="cancelled")


class _GatedProvider:
    name = "gated"

    def __init__(self):
        self.release = asyncio.Event()
        self.requests: list[ChatRequest] = []
        self.started: set[str] = set()

    async def stream(self, request: ChatRequest):
        self.requests.append(request)
        self.started.add(request.session_id)
        await asyncio.wait_for(self.release.wait(), timeout=10)
        yield Chunk(type="text", text="team done")
        yield Chunk(type="done", finish_reason="stop")


@pytest.mark.asyncio
async def test_spawn_agent_team_contract_worktree_upgrade_and_root_switch(tmp_path):
    repo_a = tmp_path / "repo-a"
    repo_b = tmp_path / "repo-b"
    _git_repo(repo_a)
    _git_repo(repo_b)
    settings = Settings(
        data_dir=tmp_path / "data",
        provider="mock",
        serve_ui=False,
        goal_auto_continue=False,
        max_subagents=4,
        max_assignment_depth=3,
    )
    settings.ensure_dirs()
    store = EventStore(settings.data_dir / "harness.sqlite3")
    provider = _GatedProvider()
    runtime = Runtime(
        store, provider, settings, default_model="mock-model",
        model_contexts={"mock-model": 100_000},
    )
    project = runtime.workspaces.create_project(
        "Team Project", [str(repo_a), str(repo_b)]
    )
    root_a, root_b = project["roots"]
    parent = store.create_session(
        title="parent", workspace=str(repo_a), mode="full", model="mock-model"
    )
    runtime.workspaces.bind_session(parent["id"], project["id"], root_a["id"])
    try:
        first = await runtime.spawn_agent(
            parent["id"], name="builder-1", description="first full builder",
            prompt="implement part one", permission="full",
            background="Parent is building a feature",
            role="implementation supervisor and gate",
            context="Repo A conventions and files",
            delivery_conditions="Report changed files and tests",
            done_when=["tests pass"],
        )
        assert first["workspace_mode"] == "shared"
        assert first["supervisor"] is True
        assert first["depth"] == 1
        await _wait_started(provider, first["agent_id"])
        child_request = next(
            request for request in provider.requests
            if request.session_id == first["agent_id"]
        )
        user_contents = [str(message.content) for message in child_request.messages]
        assert any("[Ultra Agents Team assignment]" in text for text in user_contents)
        assert any("Background: Parent is building a feature" in text for text in user_contents)
        assert any("Role: implementation supervisor and gate" in text for text in user_contents)
        assert any("Required context: Repo A conventions and files" in text for text in user_contents)
        assert any("Delivery conditions: Report changed files and tests" in text for text in user_contents)

        second = await runtime.spawn_agent(
            parent["id"], name="builder-2", description="second full builder",
            prompt="implement part two", permission="full",
            background="Parallel implementation", role="builder",
            context="Same repo", delivery_conditions="Return evidence",
            workspace_mode="shared",
        )
        assert second["workspace_mode"] == "worktree"
        second_session = store.get_session(second["agent_id"])
        assert second_session["run_location"] == "worktree"
        assert second_session["workspace"] != str(repo_a.resolve())
        worktree = runtime.worktrees.get(second["worktree_id"])
        assert worktree["status"] == "active"
        await _wait_started(provider, second["agent_id"])

        third = await runtime.spawn_agent(
            parent["id"], name="other-root", description="work on root B",
            prompt="analyze repo B", permission="read-only",
            background="Need analysis of secondary root",
            role="analyst", context="Repo B", delivery_conditions="Report findings",
            workspace_mode="root", root_id=root_b["id"],
        )
        assert third["workspace_mode"] == "root"
        assert store.get_session(third["agent_id"])["workspace"] == str(repo_b.resolve())
        assert store.get_session(third["agent_id"])["project_workspace_id"] == root_b["id"]
        await _wait_started(provider, third["agent_id"])

        # Depth limit: parent at depth 3 would produce a depth-4 teammate.
        chain_parent = parent["id"]
        for index in range(3):
            chain_parent = store.create_session(
                title=f"d{index}", workspace=str(repo_a), mode="full",
                parent_session_id=chain_parent,
            )["id"]
        with pytest.raises(RuntimeError, match="深度"):
            await runtime.spawn_agent(
                chain_parent, name="too-deep", description="x", prompt="x",
                permission="read-only",
            )
    finally:
        provider.release.set()
        try:
            if runtime._tasks:
                await asyncio.wait_for(
                    asyncio.gather(*list(runtime._tasks.values()), return_exceptions=True),
                    timeout=10,
                )
        finally:
            await runtime.shutdown()


async def _wait_started(provider: _GatedProvider, session_id: str) -> None:
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        if session_id in provider.started:
            return
        await asyncio.sleep(0.01)
    raise AssertionError(f"child did not start: {session_id}")
