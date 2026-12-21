"""前缀缓存友好结构回归（参照 Claude Code / Codex CLI / OpenCode 的公开做法）。

供应商缓存按严格前缀字节匹配：
1. system 头部冻结为纯静态段（身份/诚实原则/系统信息/语言行/自定义指令/
   guidance/AGENTS.md/Skills），不含当前日期；
2. roster、goal、压缩摘要、plan 标记、日期组成 <context-reminder> 块，
   作为末尾合成 user 消息随每次 provider 请求追加：不落事件库、不回写历史，
   排在所有 tool 结果之后；主会话与子代理会话同样适用。
"""
from __future__ import annotations

import asyncio
import json
from pathlib import Path

from budian_harness.config import Settings
from budian_harness.providers.base import ChatRequest, Chunk
from budian_harness.runtime import Runtime, build_system_prompt
from budian_harness.store import EventStore


class Capture:
    name = "prefix-cache-capture"

    def __init__(self):
        self.requests: list[ChatRequest] = []

    async def stream(self, request: ChatRequest):
        self.requests.append(request)
        yield Chunk(type="text", text="ok")
        yield Chunk(type="done")


def _system(request: ChatRequest) -> str:
    assert request.messages[0].role == "system"
    return request.messages[0].content


def _reminder(request: ChatRequest) -> str:
    matches = [
        message for message in request.messages
        if message.role == "user"
        and isinstance(message.content, str)
        and "<context-reminder>" in message.content
    ]
    assert matches, "请求缺少 <context-reminder> 合成消息"
    return matches[-1].content


async def _drive(runtime: Runtime, sid: str, text: str, model: str = "m") -> None:
    run = await runtime.start_run(sid, text=text, model=model, effort="high", mode="full")
    await asyncio.wait_for(runtime._tasks[run["run"]["id"]], timeout=10)


def _make_runtime(tmp_path: Path, provider) -> tuple[EventStore, Runtime]:
    store = EventStore(tmp_path / "h.sqlite3")
    settings = Settings(
        data_dir=tmp_path, provider="mock", serve_ui=False, goal_auto_continue=False,
    )
    runtime = Runtime(
        store, provider, settings, default_model="m", model_contexts={"m": 100_000},
    )
    return store, runtime


async def test_system_bytes_stable_and_reminder_changes_only_on_goal_update(tmp_path: Path):
    store, runtime = _make_runtime(tmp_path, Capture())
    try:
        provider = runtime.provider
        sid = store.create_session(
            title="goal-cache", workspace=str(tmp_path), mode="full",
        )["id"]
        await _drive(runtime, sid, "第一轮")
        await _drive(runtime, sid, "第二轮")
        # a) 同状态两次构建：system 字节一致（reminder 也一致）。
        assert _system(provider.requests[0]) == _system(provider.requests[1])
        assert _reminder(provider.requests[0]) == _reminder(provider.requests[1])
        # 状态未变时不追加新的 reminder；第一轮的完整请求（含 reminder）
        # 是第二轮请求的严格前缀，供应商前缀缓存可整段复用。
        assert provider.requests[1].messages[
            :len(provider.requests[0].messages)
        ] == provider.requests[0].messages
        assert len([
            event for event in store.all_events(sid)
            if event["type"] == "context.reminder"
        ]) == 1
        # c) system 无日期；日期在末尾 reminder。
        assert "Current date" not in _system(provider.requests[0])
        assert "Current date:" in _reminder(provider.requests[0])
        assert "Current goal" not in _reminder(provider.requests[0])

        # b) goal.updated 后：system 字节不变，变化只在末尾 reminder。
        store.append_event(sid, "goal.updated", {
            "goal_id": "g1", "text": "交付前缀缓存改造", "status": "active",
        })
        await _drive(runtime, sid, "第三轮")
        third = provider.requests[2]
        assert _system(third) == _system(provider.requests[0])
        reminder = _reminder(third)
        assert "Current goal (pinned)" in reminder
        assert "交付前缀缓存改造" in reminder
        assert "Current goal" not in _system(third)
        third_reminders = [
            message for message in third.messages
            if message.role == "user"
            and "<context-reminder>" in str(message.content)
        ]
        # append-only：goal 更新只追加新 reminder，不删除旧提醒；
        # 最后一条含最新状态，旧 reminder 留在已缓存前缀中。
        assert len(third_reminders) == 2
        assert "Current goal (pinned)" not in third_reminders[0].content
        assert "Current goal (pinned)" in third_reminders[-1].content
        assert third.messages[:len(provider.requests[1].messages)] == provider.requests[1].messages
        assert len([
            event for event in store.all_events(sid)
            if event["type"] == "context.reminder"
        ]) == 2

        # reminder 变化时以 context.reminder 事件 append-only 落库；
        # 公开对话投影仍不暴露合成 reminder。
        reminder_events = [
            event for event in store.all_events(sid)
            if event["type"] == "context.reminder"
        ]
        assert reminder_events and all(
            "<context-reminder>" in event["data"]["text"]
            for event in reminder_events
        )
        for message in store.provider_messages(sid):
            assert "<context-reminder>" not in str(message.get("content", ""))
    finally:
        await runtime.shutdown()


async def test_spawn_agent_changes_reminder_only(tmp_path: Path):
    sid_holder: dict[str, str] = {}

    class SpawnScript:
        name = "spawn-script"

        def __init__(self):
            self.requests: list[ChatRequest] = []

        async def stream(self, request: ChatRequest):
            self.requests.append(request)
            if request.session_id == sid_holder["sid"]:
                parent_seen = len(
                    [r for r in self.requests if r.session_id == sid_holder["sid"]]
                )
                if parent_seen == 1:
                    yield Chunk(type="tool_call", tool_call={
                        "index": 0, "id": "call_spawn", "type": "function",
                        "function": {
                            "name": "spawn_agent",
                            "arguments": json.dumps({
                                "name": "worker",
                                "description": "前缀缓存测试",
                                "prompt": "子任务：完成",
                                "permission": "read-only",
                            }),
                        },
                    })
                else:
                    yield Chunk(type="text", text="父代理完成")
            else:
                yield Chunk(type="text", text="子代理完成")
            yield Chunk(type="done")

    provider = SpawnScript()
    sid_holder["sid"] = "pending"
    store, runtime = _make_runtime(tmp_path, provider)
    try:
        sid = store.create_session(
            title="spawn-cache", workspace=str(tmp_path), mode="full",
        )["id"]
        sid_holder["sid"] = sid
        await _drive(runtime, sid, "派出子代理")

        parent_requests = [r for r in provider.requests if r.session_id == sid]
        assert len(parent_requests) == 2
        first, second = parent_requests
        # b) spawn_agent 后：system 字节不变，roster 变化只在末尾 reminder。
        assert _system(first) == _system(second)
        worker = next(
            child for child in store.list_children(sid)
            if child["agent_name"] == "worker"
        )
        assert worker["id"] not in _reminder(first)
        assert "worker (running, read-only)" in _reminder(second)
        assert worker["id"] in _reminder(second)

        # reminder 排在所有 tool 结果之后（tool_calls→tool 配对约束不受影响）。
        tool_indexes = [
            index for index, message in enumerate(second.messages)
            if message.role == "tool"
        ]
        assert tool_indexes, "spawn 工具轮应有 tool 结果"
        assert max(tool_indexes) < len(second.messages) - 1

        # 子代理会话同样适用：末尾 reminder 携带 parent 指向。
        child_requests = [r for r in provider.requests if r.session_id == worker["id"]]
        deadline = asyncio.get_event_loop().time() + 5
        while not child_requests and asyncio.get_event_loop().time() < deadline:
            await asyncio.sleep(0.02)
            child_requests = [r for r in provider.requests if r.session_id == worker["id"]]
        assert child_requests, "子代理会话应发出 provider 请求"
        child_reminder = _reminder(child_requests[0])
        assert "main agent [target=parent]" in child_reminder
    finally:
        await runtime.shutdown()


async def test_persistent_deadline_stays_stable_across_runs(tmp_path: Path):
    store, runtime = _make_runtime(tmp_path, Capture())
    try:
        provider = runtime.provider
        sid = store.create_session(
            title="persistent-cache", workspace=str(tmp_path), mode="full",
        )["id"]

        async def drive(text: str) -> None:
            run = await runtime.start_run(
                sid, text=text, model="m", effort="persistent", mode="full",
            )
            await asyncio.wait_for(runtime._tasks[run["run"]["id"]], timeout=10)

        await drive("第一轮")
        await drive("第二轮")
        first, second = provider.requests[0], provider.requests[1]
        assert "Current task deadline:" in _reminder(first)
        assert _reminder(first) == _reminder(second)
        assert _system(first) == _system(second)
        assert second.messages[:len(first.messages)] == first.messages
        assert len([
            event for event in store.all_events(sid)
            if event["type"] == "context.reminder"
        ]) == 1
    finally:
        await runtime.shutdown()


def test_system_prompt_has_no_date_across_languages(tmp_path: Path):
    """c) 两种语言的 system 都不含日期；同状态重复构建字节一致。"""
    zh_first = build_system_prompt(tmp_path)
    zh_second = build_system_prompt(tmp_path)
    assert zh_first == zh_second
    assert "Current date" not in zh_first
    en = build_system_prompt(tmp_path, language="en")
    assert "Current date" not in en
