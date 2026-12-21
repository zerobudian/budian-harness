from __future__ import annotations

import asyncio
from pathlib import Path
import tempfile

import pytest

from budian_harness.config import Settings
from budian_harness.providers.base import ChatRequest, Chunk
from budian_harness.runtime import Runtime
from budian_harness.store import EventStore


class Scripted:
    name = "scripted"

    def __init__(self):
        self.requests: list[ChatRequest] = []

    async def stream(self, request: ChatRequest):
        self.requests.append(request)
        yield Chunk(type="text", text="ok")


def _runtime(tmp: Path, provider: Scripted, **settings_kwargs) -> Runtime:
    store = EventStore(tmp / "h.sqlite3")
    settings = Settings(data_dir=tmp, provider="mock", serve_ui=False, **settings_kwargs)
    return Runtime(
        store, provider, settings, default_model="m", model_contexts={"m": 100_000},
    )


def test_system_prompt_language_lines():
    from budian_harness.runtime import build_system_prompt

    zh = build_system_prompt(None)
    assert "当前语言：中文（简体）" in zh
    assert "Current language" not in zh

    en = build_system_prompt(None, language="en")
    assert "Current language: English" in en
    assert "当前语言：中文（简体）" not in en
    # 语言行不改变其余基础纪律。
    import re

    zh_norm = re.sub(r"当前语言：中文（简体）", "<LANG>", zh)
    en_norm = re.sub(r"Current language: English[^\n]*", "<LANG>", en)
    assert zh_norm == en_norm


@pytest.mark.asyncio
async def test_message_language_reaches_system_prompt():
    with tempfile.TemporaryDirectory() as raw:
        tmp = Path(raw)
        provider = Scripted()
        runtime = _runtime(tmp, provider)
        sid = runtime.store.create_session(title="lang", workspace=str(tmp), mode="full")["id"]
        result = await runtime.start_run(sid, text="hello", model="m", effort="high", mode="full", language="en")
        await asyncio.wait_for(runtime._tasks[result["run"]["id"]], 5)
        await runtime.shutdown()
        system = provider.requests[0].messages[0].content
        assert "Current language: English" in system
        assert "当前语言：中文（简体）" not in system


@pytest.mark.asyncio
async def test_language_persists_for_synthetic_continuation():
    with tempfile.TemporaryDirectory() as raw:
        tmp = Path(raw)
        provider = Scripted()
        runtime = _runtime(tmp, provider, goal_auto_continue=True)
        sid = runtime.store.create_session(title="goal-lang", workspace=str(tmp), mode="full")["id"]
        runtime.store.append_event(sid, "goal.updated", {
            "goal_id": "g1", "text": "finish delivery", "status": "active",
        })
        # 用户消息带 en → 记入会话语言；随后自动续跑（synthetic）必须沿用。
        result = await runtime.start_run(sid, text="begin", model="m", effort="high", mode="full", language="en")
        await asyncio.wait_for(runtime._tasks[result["run"]["id"]], 5)
        deadline = asyncio.get_running_loop().time() + 5
        while len(provider.requests) < 2 and asyncio.get_running_loop().time() < deadline:
            await asyncio.sleep(0.01)
        for task in list(runtime._tasks.values()):
            if not task.done():
                await asyncio.wait_for(task, 5)
        await runtime.shutdown()
        assert len(provider.requests) >= 2, f"continuation not started: {len(provider.requests)}"
        cont = provider.requests[-1].messages[0].content
        assert "Current language: English" in cont, "续跑轮语言回退了"


@pytest.mark.asyncio
async def test_child_agent_inherits_parent_language():
    with tempfile.TemporaryDirectory() as raw:
        tmp = Path(raw)
        provider = Scripted()
        runtime = _runtime(tmp, provider)
        sid = runtime.store.create_session(title="parent", workspace=str(tmp), mode="full")["id"]
        runtime.set_session_language(sid, "en")
        spawned = await runtime.spawn_agent(
            sid, name="scanner", description="scan", prompt="scan the repo", permission="read-only",
        )
        child_id = spawned["agent_id"]
        deadline = asyncio.get_running_loop().time() + 5
        while asyncio.get_running_loop().time() < deadline:
            child_requests = [r for r in provider.requests if r.session_id == child_id]
            if child_requests and any(
                e["type"] == "run.completed" for e in runtime.store.all_events(child_id)
            ):
                break
            await asyncio.sleep(0.01)
        await runtime.shutdown()
        child_requests = [r for r in provider.requests if r.session_id == child_id]
        assert child_requests, "child run did not start"
        child_system = child_requests[0].messages[0].content
        assert "Current language: English" in child_system
        assert "只读" in child_system or "read-only" in child_system.lower()


@pytest.mark.asyncio
async def test_fifo_midrun_language_and_restart(tmp_path):
    class GatedProvider(Scripted):
        def __init__(self):
            super().__init__()
            self.entered = asyncio.Event()
            self.release = asyncio.Event()
            self.finished = asyncio.Event()

        async def stream(self, request):
            self.requests.append(request)
            index = len(self.requests)
            if index == 1:
                self.entered.set()
                await self.release.wait()
            if index <= 2:
                yield Chunk(type="tool_call", tool_call={
                    "index": 0, "id": f"call_{index}", "type": "function",
                    "function": {"name": "nonexistent_tool", "arguments": "{}"},
                })
            else:
                self.finished.set()
                yield Chunk(type="text", text="done")

    provider = GatedProvider()
    runtime = _runtime(tmp_path, provider)
    sid = runtime.store.create_session(title="fifo", workspace=str(tmp_path), mode="full")["id"]
    result = await runtime.start_run(sid, text="start", language="zh")
    task = runtime._tasks[result["run"]["id"]]
    await asyncio.wait_for(provider.entered.wait(), 2)
    first = runtime.enqueue_message(sid, text="first", language="en")
    cancelled = runtime.enqueue_message(sid, text="cancel", language="zh")
    runtime.enqueue_message(sid, text="second", language="zh")
    assert runtime.cancel_queued(sid, cancelled.id)
    assert first.language == "en"
    assert runtime._session_language(sid) == "zh"
    provider.release.set()
    await asyncio.wait_for(provider.finished.wait(), 2)
    await asyncio.wait_for(task, 2)
    prompts = [request.messages[0].content for request in provider.requests]
    assert "当前语言：中文（简体）" in prompts[0]
    assert "Current language: English" in prompts[1]
    assert "当前语言：中文（简体）" in prompts[2]
    assert runtime._session_language(sid) == "zh"
    await runtime.shutdown()

    restarted_provider = Scripted()
    restarted = _runtime(tmp_path, restarted_provider)
    assert restarted._session_language(sid) == "zh"
    result = await restarted.start_run(sid, text="continue", synthetic=True)
    await asyncio.wait_for(restarted._tasks[result["run"]["id"]], 2)
    assert "当前语言：中文（简体）" in restarted_provider.requests[0].messages[0].content
    await restarted.shutdown()


@pytest.mark.asyncio
async def test_failed_enqueue_and_failed_drain_preserve_language(tmp_path):
    from budian_harness.queue import QueueError

    runtime = _runtime(tmp_path, Scripted())
    sid = runtime.store.create_session(title="failure", workspace=str(tmp_path), mode="full")["id"]
    runtime.set_session_language(sid, "en")
    runtime.queues.get(sid).max_size = 1
    item = runtime.enqueue_message(sid, text="/goal", language="zh")
    with pytest.raises(QueueError):
        runtime.enqueue_message(sid, text="full", language="zh")
    assert runtime._session_language(sid) == "en"
    assert not await runtime._drain_queue(session_id=sid, model="m", effort=None, mode="full")
    assert runtime.queue_snapshot(sid)[0].id == item.id
    assert runtime.queue_snapshot(sid)[0].status == "failed"
    assert runtime._session_language(sid) == "en"
    await runtime.shutdown()
    restarted = _runtime(tmp_path, Scripted())
    assert restarted._session_language(sid) == "en"
    await restarted.shutdown()


def test_api_queues_language_without_applying_it(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from budian_harness.app import create_app
    from budian_harness.runtime import ActiveRunError

    app = create_app(Settings(data_dir=tmp_path, provider="mock", serve_ui=False), provider=Scripted())
    with TestClient(app) as client:
        sid = client.post("/api/sessions", json={"title": "api", "workspace": str(tmp_path)}).json()["id"]
        runtime = app.state.runtime
        runtime.set_session_language(sid, "en")
        runtime.queues.get(sid).max_size = 1

        async def active(*args, **kwargs):
            raise ActiveRunError("active")

        monkeypatch.setattr(runtime, "start_run", active)
        response = client.post(f"/api/sessions/{sid}/messages", json={"text": "queued", "language": "zh"})
        assert response.status_code == 202
        assert response.json()["message"]["language"] == "zh"
        assert runtime._session_language(sid) == "en"
        response = client.post(f"/api/sessions/{sid}/messages", json={"text": "full", "language": "zh"})
        assert response.status_code == 409
        assert runtime._session_language(sid) == "en"
        assert client.delete(f"/api/sessions/{sid}/queue/{runtime.queue_snapshot(sid)[0].id}").status_code == 200
        assert runtime._session_language(sid) == "en"


@pytest.mark.asyncio
async def test_end_of_run_queue_delivery_and_restart(tmp_path):
    provider = Scripted()
    runtime = _runtime(tmp_path, provider)
    sid = runtime.store.create_session(title="drain", workspace=str(tmp_path), mode="full")["id"]
    runtime.enqueue_message(sid, text="hello", language="en")
    assert await runtime._drain_queue(session_id=sid, model="m", effort=None, mode="full")
    tasks = list(runtime._tasks.values())
    await asyncio.wait_for(asyncio.gather(*tasks), 2)
    assert "Current language: English" in provider.requests[0].messages[0].content
    await runtime.shutdown()
    restarted_provider = Scripted()
    restarted = _runtime(tmp_path, restarted_provider)
    result = await restarted.start_run(sid, text="continue", synthetic=True, goal_continuation=True)
    await asyncio.wait_for(restarted._tasks[result["run"]["id"]], 2)
    assert "Current language: English" in restarted_provider.requests[0].messages[0].content
    await restarted.shutdown()


@pytest.mark.asyncio
async def test_child_inherits_language_after_restart(tmp_path):
    runtime = _runtime(tmp_path, Scripted())
    sid = runtime.store.create_session(title="parent", workspace=str(tmp_path), mode="full")["id"]
    runtime.set_session_language(sid, "en")
    await runtime.shutdown()
    provider = Scripted()
    restarted = _runtime(tmp_path, provider)
    child = await restarted.spawn_agent(sid, name="worker", description="x", prompt="work", permission="read-only")
    tasks = list(restarted._tasks.values())
    await asyncio.wait_for(asyncio.gather(*tasks), 2)
    assert "Current language: English" in provider.requests[0].messages[0].content
    await restarted.shutdown()
    again = _runtime(tmp_path, Scripted())
    assert again._session_language(child["agent_id"]) == "en"
    await again.shutdown()


def test_zh_default_unchanged_without_language():
    with tempfile.TemporaryDirectory() as raw:
        tmp = Path(raw)
        provider = Scripted()

        async def main():
            runtime = _runtime(tmp, provider)
            sid = runtime.store.create_session(title="zh", workspace=str(tmp), mode="full")["id"]
            result = await runtime.start_run(sid, text="你好", model="m", effort="high", mode="full")
            await asyncio.wait_for(runtime._tasks[result["run"]["id"]], 5)
            await runtime.shutdown()
            return provider.requests[0].messages[0].content

        system = asyncio.run(main())
        assert "当前语言：中文（简体）" in system
        assert "Current language: English" not in system
