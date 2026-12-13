"""全局缓存预热（prewarm.py）回归。

覆盖：前缀逐字节重放、不写事件库/不推 WS、运行中跳过、开关生效、
失败不中断、后台循环可停、统计字段聚合。
"""
from __future__ import annotations

import asyncio

import pytest

from budian_harness.config import Settings
from budian_harness.prewarm import CachePrewarmer
from budian_harness.providers.base import ChatRequest, Chunk, Message
from budian_harness.runtime import Runtime
from budian_harness.store import EventStore


class RecordingProvider:
    """记录每次请求；可模拟失败。"""

    name = "recording"

    def __init__(self, *, usage: dict | None = None, fail: bool = False) -> None:
        self.requests: list[ChatRequest] = []
        self.usage = usage if usage is not None else {
            "prompt_tokens": 100,
            "completion_tokens": 1,
            "prompt_cache_hit_tokens": 80,
        }
        self.fail = fail

    async def stream(self, request: ChatRequest):
        self.requests.append(request)
        if self.fail:
            raise RuntimeError("upstream boom")
        yield Chunk(type="text", text="ok")
        yield Chunk(type="usage", usage=dict(self.usage))
        yield Chunk(type="done")


def _setup(tmp_path, *, provider=None, settings=None, max_sessions: int = 3):
    store = EventStore(tmp_path / "harness.sqlite3")
    session = store.create_session(title="prewarm")
    settings = settings or Settings(data_dir=tmp_path / "data", provider="mock", serve_ui=False)
    provider = provider or RecordingProvider()
    runtime = Runtime(
        store,
        provider,
        settings,
        default_model="tiny",
        model_contexts={"tiny": 100_000},
    )
    prewarmer = CachePrewarmer(runtime, interval=300, max_sessions=max_sessions, max_tokens=1)
    runtime.prewarmer = prewarmer
    return store, session["id"], provider, runtime, prewarmer


async def _run_once(runtime: Runtime, session_id: str) -> dict:
    queue = runtime.bus.subscribe(session_id)
    try:
        await runtime.start_run(session_id, text="hello", model="tiny", mode="full")
        while True:
            event = await asyncio.wait_for(queue.get(), timeout=10)
            if event["type"] in {"run.completed", "run.failed"}:
                return event
    finally:
        runtime.bus.unsubscribe(session_id, queue)


@pytest.mark.asyncio
async def test_prewarm_replays_identical_prefix_without_side_effects(tmp_path):
    store, session_id, provider, runtime, prewarmer = _setup(tmp_path)
    try:
        await _run_once(runtime, session_id)
        assert len(provider.requests) == 1
        real = provider.requests[0]
        events_before = len(store.all_events(session_id))
        queue = runtime.bus.subscribe(session_id)

        stats = await prewarmer.run_once()

        assert stats["attempts"] == 1 and stats["ok"] == 1
        assert len(provider.requests) == 2
        warm = provider.requests[1]
        # 关键：前缀逐字节一致（缓存按前缀字节匹配）。
        assert warm.messages[:-1] == real.messages
        assert warm.messages[-1].role == "user" and warm.messages[-1].content == "OK"
        assert warm.model == real.model
        assert warm.session_id == session_id
        assert warm.effort == real.effort
        assert warm.max_tokens == 1
        assert warm.tools == real.tools
        assert warm.tool_ir == real.tool_ir
        assert warm.server_tools == real.server_tools
        # 不写事件库、不推 WS。
        assert len(store.all_events(session_id)) == events_before
        with pytest.raises(asyncio.QueueEmpty):
            queue.get_nowait()
        runtime.bus.unsubscribe(session_id, queue)
        # 用量聚合：DeepSeek 字段名。
        assert stats["cache_hit_tokens"] == 80
    finally:
        await runtime.shutdown()


@pytest.mark.asyncio
async def test_prewarm_skips_session_with_active_run(tmp_path):
    _store, session_id, provider, runtime, prewarmer = _setup(tmp_path)
    try:
        await _run_once(runtime, session_id)
        before = len(provider.requests)
        async with runtime._lock_for(session_id):
            stats = await prewarmer.run_once()
        assert stats["attempts"] == 0 and stats["skipped"] == 1
        assert len(provider.requests) == before
    finally:
        await runtime.shutdown()


@pytest.mark.asyncio
async def test_prewarm_disabled_sends_nothing(tmp_path):
    _store, session_id, provider, runtime, prewarmer = _setup(tmp_path)
    try:
        await _run_once(runtime, session_id)
        before = len(provider.requests)
        prewarmer.enabled = False
        stats = await prewarmer.run_once()
        assert stats.get("disabled") is True
        assert len(provider.requests) == before
    finally:
        await runtime.shutdown()


@pytest.mark.asyncio
async def test_prewarm_keeps_only_recent_sessions(tmp_path):
    store, _session_id, provider, runtime, prewarmer = _setup(tmp_path, max_sessions=3)
    try:
        ids = [store.create_session(title=f"s{i}")["id"] for i in range(5)]
        for index, sid in enumerate(ids):
            prewarmer.record(
                session_id=sid,
                model="tiny",
                effort=None,
                messages=[Message(role="user", content=f"hi {index}")],
            )
            await asyncio.sleep(0.003)  # 让 recorded_at 有先后
        assert prewarmer.stats()["tracked_sessions"] == 3
        stats = await prewarmer.run_once()
        assert stats["attempts"] == 3
        warmed = {request.session_id for request in provider.requests}
        assert warmed == set(ids[-3:])
    finally:
        await runtime.shutdown()


@pytest.mark.asyncio
async def test_prewarm_skips_archived_session(tmp_path):
    store, session_id, _provider, runtime, prewarmer = _setup(tmp_path)
    try:
        await _run_once(runtime, session_id)
        store.update_session(session_id, archived=1)
        stats = await prewarmer.run_once()
        assert stats["attempts"] == 0 and stats["skipped"] == 1
    finally:
        await runtime.shutdown()


@pytest.mark.asyncio
async def test_prewarm_counts_failure_without_raising(tmp_path):
    store, session_id, provider, runtime, prewarmer = _setup(tmp_path)
    try:
        await _run_once(runtime, session_id)
        provider.fail = True
        stats = await prewarmer.run_once()
        assert stats["failed"] == 1 and stats["ok"] == 0
        assert "boom" in (prewarmer.stats()["last_error"] or "")
    finally:
        await runtime.shutdown()


@pytest.mark.asyncio
async def test_prewarm_loop_runs_periodically_and_stops(tmp_path):
    _store, session_id, provider, runtime, prewarmer = _setup(tmp_path)
    try:
        await _run_once(runtime, session_id)
        prewarmer.interval = 0.05
        task = asyncio.create_task(prewarmer.loop())
        for _ in range(40):
            await asyncio.sleep(0.05)
            if prewarmer.stats()["runs"] >= 1:
                break
        prewarmer.stop()
        await asyncio.wait_for(task, timeout=2)
        assert prewarmer.stats()["runs"] >= 1
        assert len(provider.requests) >= 2
    finally:
        await runtime.shutdown()


def test_cache_prewarm_endpoint_reports_aggregates(tmp_path):
    from fastapi.testclient import TestClient

    from budian_harness.app import create_app

    settings = Settings(data_dir=tmp_path / "data", provider="mock", serve_ui=False)
    with TestClient(create_app(settings, provider=RecordingProvider())) as client:
        payload = client.get("/api/cache-prewarm").json()
        assert payload["enabled"] is True
        assert payload["interval_seconds"] >= 1
        assert payload["tracked_sessions"] == 0
        assert payload["attempts"] == 0
