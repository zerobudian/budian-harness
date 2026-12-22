from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from budian_harness.config import Settings
from budian_harness.permission_rules import _workspace_path
from budian_harness.queue import QueueRegistry
from budian_harness.runtime import Runtime
from budian_harness.store import EventStore


def test_resolved_workspace_path_is_reused_without_rebuilding(tmp_path: Path):
    workspace = (tmp_path / "ws").resolve()
    workspace.mkdir()
    assert _workspace_path(workspace, resolved=True) is workspace
    assert _workspace_path(str(workspace), resolved=True) == workspace


def test_sqlite_queue_concurrent_pop_returns_message_once(tmp_path: Path):
    path = tmp_path / "queue.sqlite3"
    store = EventStore(path)
    sid = store.create_session(title="queue")["id"]
    QueueRegistry(db_path=path).get(sid).enqueue("only")
    barrier = threading.Barrier(8)

    def attempt(_: int):
        queue = QueueRegistry(db_path=path).get(sid)
        barrier.wait(timeout=5)
        return queue.pop_next()

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(attempt, range(8)))
    popped = [item for item in results if item is not None]
    assert len(popped) == 1
    assert popped[0].text == "only"
    assert popped[0].status == "sent"
    assert QueueRegistry(db_path=path).get(sid).list("queued") == []


@pytest.mark.asyncio
async def test_deliver_queued_midrun_skips_session_lookup_when_empty(
    tmp_path: Path, monkeypatch,
):
    store = EventStore(tmp_path / "h.sqlite3")
    runtime = Runtime(
        store, None,
        Settings(data_dir=tmp_path, provider="mock", serve_ui=False),
    )
    sid = store.create_session(
        title="q", workspace=str(tmp_path), mode="full",
    )["id"]
    calls: list[str] = []
    original = store.get_session

    def spy(session_id, *args, **kwargs):
        calls.append(session_id)
        return original(session_id, *args, **kwargs)

    monkeypatch.setattr(store, "get_session", spy)
    try:
        assert runtime._deliver_queued_midrun(
            sid, [], model="m", effort="high", mode="full",
        ) == ("m", "high", "full")
        assert calls == []
    finally:
        await runtime.shutdown()


@pytest.mark.asyncio
async def test_agents_root_reuses_first_session_lookup(
    tmp_path: Path, monkeypatch,
):
    store = EventStore(tmp_path / "h.sqlite3")
    runtime = Runtime(
        store, None,
        Settings(data_dir=tmp_path, provider="mock", serve_ui=False),
    )
    root = store.create_session(title="root")["id"]
    child = store.create_session(title="child", parent_session_id=root)["id"]
    calls: list[str] = []
    original = store.get_session

    def spy(session_id, *args, **kwargs):
        calls.append(session_id)
        return original(session_id, *args, **kwargs)

    monkeypatch.setattr(store, "get_session", spy)
    try:
        root_id, first = runtime._agents_root(root)
        assert root_id == root
        assert first is not None and first["id"] == root
        assert calls == [root]

        calls.clear()
        root_id, first = runtime._agents_root(child)
        assert root_id == root
        assert first is not None and first["id"] == child
        assert calls == [child, root]

        calls.clear()
        assert runtime.list_agents(root) == []
        assert calls == [root]
        calls.clear()
        assert runtime.list_agents(root) == []
        assert calls == []

        calls.clear()
        assert runtime.list_agents(child) == []
        assert calls == [child, root]
        calls.clear()
        assert runtime.list_agents(child) == []
        assert calls == []
    finally:
        await runtime.shutdown()
