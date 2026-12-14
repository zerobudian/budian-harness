"""后台任务的会话归属（审计 2026-12-14）。

三条真实缺陷：
1. 任务没有 session_id 时，任何会话都能读到它的输出（空值即全通）；
2. 调用方传空 session_id 时同样全通；
3. 父代理能把自己的子代理的任务列在右栏面板里，却既读不到也停不掉。
"""
from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from budian_harness.config import Settings
from budian_harness.providers.mock import MockProvider
from budian_harness.runtime import Runtime
from budian_harness.store import EventStore
from budian_harness.tools.shell import ShellManager


@pytest.mark.asyncio
async def test_job_without_session_is_not_readable_by_others(tmp_path):
    manager = ShellManager()
    job = await manager.start_background("echo leaked", cwd=tmp_path)
    await asyncio.sleep(0.3)
    assert manager.read(job.id, session_id="sess-a") is None
    assert manager.read(job.id, session_id=None) is not None  # 内部调用仍可读


@pytest.mark.asyncio
async def test_empty_caller_id_is_denied(tmp_path):
    manager = ShellManager()
    job = await manager.start_background("sleep 30", cwd=tmp_path, session_id="sess-a")
    try:
        assert manager.read(job.id, session_id="") is None
        assert await manager.stop(job.id, session_id="") is None
        assert job.status == "running"
    finally:
        await manager.stop(job.id, session_id="sess-a")
        await manager.shutdown()


def _runtime(tmp: Path):
    store = EventStore(tmp / "s.sqlite3")
    runtime = Runtime(
        store, MockProvider(),
        Settings(data_dir=tmp, provider="mock", serve_ui=False),
        default_model="m", model_contexts={"m": 100_000},
    )
    return store, runtime


@pytest.mark.asyncio
async def test_parent_can_read_and_stop_child_agent_job(tmp_path):
    store, runtime = _runtime(tmp_path)
    parent = store.create_session(title="p", workspace=str(tmp_path), mode="full")["id"]
    child = store.create_session(
        title="c", workspace=str(tmp_path), mode="full", parent_session_id=parent,
    )["id"]
    job = await runtime.shells.start_background("sleep 30", cwd=tmp_path, session_id=child)
    try:
        assert runtime.shells.read(job.id, session_id=parent) is not None
        # 面板口径一致：父会话的活跃任务列表里也有它
        assert any(t["shell_id"] == job.id for t in runtime.active_background_tasks(parent))
    finally:
        assert await runtime.shells.stop(job.id, session_id=parent) is not None
        await runtime.shells.shutdown()


@pytest.mark.asyncio
async def test_unrelated_session_still_denied(tmp_path):
    store, runtime = _runtime(tmp_path)
    owner = store.create_session(title="o", workspace=str(tmp_path), mode="full")["id"]
    other = store.create_session(title="x", workspace=str(tmp_path), mode="full")["id"]
    job = await runtime.shells.start_background("sleep 30", cwd=tmp_path, session_id=owner)
    try:
        assert runtime.shells.read(job.id, session_id=other) is None
        assert await runtime.shells.stop(job.id, session_id=other) is None
    finally:
        await runtime.shells.stop(job.id, session_id=owner)
        await runtime.shells.shutdown()
