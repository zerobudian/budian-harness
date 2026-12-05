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
    assert zh.replace("当前语言：中文（简体）", "X") .split("X")[0] == en.replace(
        "Current language: English (the user's interface language is English; reply in English by default unless the user writes Chinese).", "X"
    ).split("X")[0]


@pytest.mark.asyncio
async def test_message_language_reaches_system_prompt():
    with tempfile.TemporaryDirectory() as raw:
        tmp = Path(raw)
        provider = Scripted()
        runtime = _runtime(tmp, provider)
        sid = runtime.store.create_session(title="lang", workspace=str(tmp), mode="full")["id"]
        await runtime.start_run(sid, text="hello", model="m", effort="high", mode="full", language="en")
        await asyncio.sleep(0.3)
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
        await runtime.start_run(sid, text="begin", model="m", effort="high", mode="full", language="en")
        await asyncio.sleep(1.0)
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
        await asyncio.sleep(0.5)
        await runtime.shutdown()
        child_systems = [r.messages[0].content for r in provider.requests[1:]]
        assert child_systems, "child run did not start"
        assert "Current language: English" in child_systems[0]
        assert "只读" in child_systems[0] or "read-only" in child_systems[0].lower()


def test_zh_default_unchanged_without_language():
    with tempfile.TemporaryDirectory() as raw:
        tmp = Path(raw)
        provider = Scripted()

        async def main():
            runtime = _runtime(tmp, provider)
            sid = runtime.store.create_session(title="zh", workspace=str(tmp), mode="full")["id"]
            await runtime.start_run(sid, text="你好", model="m", effort="high", mode="full")
            await asyncio.sleep(0.3)
            await runtime.shutdown()
            return provider.requests[0].messages[0].content

        system = asyncio.run(main())
        assert "当前语言：中文（简体）" in system
        assert "Current language: English" not in system
