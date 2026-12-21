"""Phase 2B runtime regressions: M5/M6/M8/M9/L3/L6/L9 and H3 cooperation."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from budian_harness.config import Settings
from budian_harness.context import char_stats, estimate_tokens_from_stats
from budian_harness.providers.base import ChatRequest, Chunk
from budian_harness.providers.mock import MockProvider
from budian_harness.providers.router import ProviderRouter
from budian_harness.runtime import ActiveRunError, Runtime
from budian_harness.settings_store import (
    MemorySecretStore,
    ModelConfig,
    ProviderConfig,
    SettingsStore,
)
from budian_harness.store import EventStore


def _runtime(
    tmp_path: Path,
    *,
    model_contexts: dict[str, int] | None = None,
    provider=None,
    provider_router: ProviderRouter | None = None,
) -> tuple[Runtime, EventStore, str]:
    store = EventStore(tmp_path / "harness.sqlite3")
    sid = store.create_session(
        title="phase2b", workspace=str(tmp_path), mode="full", model="m1",
    )["id"]
    runtime = Runtime(
        store,
        provider or MockProvider(),
        Settings(data_dir=tmp_path / "data", provider="mock", serve_ui=False),
        default_model="m1",
        model_contexts=model_contexts or {"m1": 100_000, "m2": 100_000},
        provider_router=provider_router,
    )
    return runtime, store, sid


@pytest.mark.asyncio
async def test_m5_manual_compact_measures_truncated_summary(tmp_path):
    store = EventStore(tmp_path / "harness.sqlite3")
    sid = store.create_session(title="m5", workspace=str(tmp_path))["id"]
    for index in range(300):
        store.append_event(sid, "run.started", {
            "run_id": f"r{index}", "note": "x" * 80,
        })
    runtime = Runtime(
        store,
        MockProvider(),
        Settings(data_dir=tmp_path / "data", provider="mock", serve_ui=False),
        default_model="m1",
        model_contexts={"m1": 1_000_000},
    )
    try:
        result = await runtime.compact_session(sid, "m1")
        assert result["triggered"] is True, result
        assert result.get("reason") is None, result
        assert result["event_id"]
        assert result["summary_source"] in {"deterministic", "model"}
        assert result["compacted_events"] > 0
        assert result["after_tokens"] < result["before_tokens"]
        event = store.latest_event(sid, "context.compacted")
        assert event is not None
        assert event["id"] == result["event_id"]
        data = event["data"]
        assert len(data["summary"]) <= 6000
        assert data["after_tokens"] < data["before_tokens"]
        assert data["after_tokens"] == result["after_tokens"]
    finally:
        await runtime.shutdown()


@pytest.mark.asyncio
async def test_m6_no_gain_does_not_overwrite_successful_compaction_boundary(tmp_path):
    runtime, store, sid = _runtime(tmp_path, model_contexts={"m1": 1_000})
    try:
        prior = store.append_event(sid, "context.compacted", {
            "model": "m1",
            "manual": True,
            "summary": "PRIOR-SUMMARY",
            "replay_after_seq": 0,
            "triggered": True,
        })
        store.append_event(sid, "user.message", {"text": "hi"})
        result = await runtime.compact_session(sid, "m1")
        assert result["triggered"] is False
        assert result["reason"] == "no_gain"
        # no_gain 不得写空摘要事件覆盖上一次成功压缩边界。
        markers = store.events_of_type(sid, "context.compacted")
        assert len(markers) == 1
        assert markers[0]["id"] == prior["id"]
        assert markers[0]["data"]["summary"] == "PRIOR-SUMMARY"
        runtime._history_messages(sid, "m1")
        assert runtime._last_compaction_summaries[sid] == "PRIOR-SUMMARY"
    finally:
        await runtime.shutdown()


@pytest.mark.asyncio
async def test_m8_send_agent_message_race_falls_back_to_injection(tmp_path):
    runtime, store, root_id = _runtime(tmp_path)
    child = store.create_session(
        title="child", workspace=str(tmp_path), mode="full",
        parent_session_id=root_id, agent_name="worker",
    )
    original = runtime.start_run

    async def race(*args, **kwargs):
        raise ActiveRunError("run_race")

    runtime.start_run = race  # type: ignore[method-assign]
    try:
        # 父→子：active_run 检查后才起的竞争，必须进注入账本。
        sent = await runtime.send_agent_message(
            root_id, target=child["id"], message="race to child",
        )
        assert sent["status"] == "queued"
        assert runtime._pending_injections[child["id"]] == ["race to child"]
        undelivered = store.undelivered_injections()
        assert any(item["text"] == "race to child" for item in undelivered)

        # 子→父：同样竞争，必须落回父会话队列，不能丢失。
        sent = await runtime.send_agent_message(
            child["id"], target="parent", message="race to parent",
        )
        assert sent["status"] == "queued"
        queued = runtime.queue_snapshot(root_id, "queued")
        assert any("race to parent" in item.text for item in queued)
    finally:
        runtime.start_run = original  # type: ignore[method-assign]
        await runtime.shutdown()


@pytest.mark.asyncio
async def test_m9_cancelled_flush_restores_injections_and_queue(tmp_path):
    runtime, store, sid = _runtime(tmp_path)
    original = runtime.start_run

    async def cancelled(*args, **kwargs):
        raise asyncio.CancelledError()

    runtime.start_run = cancelled  # type: ignore[method-assign]
    try:
        runtime._queue_injection(sid, "pending injection", source="test")
        with pytest.raises(asyncio.CancelledError):
            await runtime._flush_injections(
                session_id=sid, model="m1", effort=None, mode="full",
            )
        assert runtime._pending_injections[sid] == ["pending injection"]
        assert len(runtime._pending_injection_ids[sid]) == 1
        assert any(
            item["text"] == "pending injection" for item in store.undelivered_injections()
        )

        runtime.queues.get(sid).enqueue("queued message", mode="full")
        with pytest.raises(asyncio.CancelledError):
            await runtime._drain_queue(
                session_id=sid, model="m1", effort=None, mode="full",
            )
        queued = runtime.queue_snapshot(sid, "queued")
        assert any(item.text == "queued message" for item in queued)
        assert not any(item.status == "sent" for item in runtime.queue_snapshot(sid))
    finally:
        runtime.start_run = original  # type: ignore[method-assign]
        await runtime.shutdown()


class _L3Provider:
    name = "l3-script"

    def __init__(self) -> None:
        self.requests: list[ChatRequest] = []
        self.first_seen = asyncio.Event()
        self.proceed = asyncio.Event()

    async def stream(self, request: ChatRequest):
        self.requests.append(request)
        if len(self.requests) == 1:
            self.first_seen.set()
            await self.proceed.wait()
            yield Chunk(type="tool_call", tool_call={
                "index": 0,
                "id": "call_read",
                "type": "function",
                "function": {"name": "read_file", "arguments": '{"path": "f.txt"}'},
            })
            yield Chunk(type="done")
        else:
            yield Chunk(type="text", text="done")
            yield Chunk(type="done")


@pytest.mark.asyncio
async def test_l3_queued_midrun_message_applies_model_effort_and_mode(tmp_path):
    (tmp_path / "f.txt").write_text("hello", encoding="utf-8")
    provider = _L3Provider()
    runtime, store, sid = _runtime(tmp_path, provider=provider)
    try:
        run = await runtime.start_run(
            sid, text="start", model="m1", effort="low", mode="full",
        )
        await asyncio.wait_for(provider.first_seen.wait(), timeout=5)
        runtime.enqueue_message(
            sid, text="midrun queued", model="m2", effort="high", mode="approval",
        )
        provider.proceed.set()
        await asyncio.wait_for(runtime._tasks[run["run"]["id"]], timeout=10)
        assert len(provider.requests) >= 2
        assert provider.requests[1].model == "m2"
        assert provider.requests[1].effort == "high"
        events = store.all_events(sid)
        queued_event = next(
            event for event in events
            if event["type"] == "user.message"
            and event["data"].get("text") == "midrun queued"
        )
        assert queued_event["data"]["model"] == "m2"
        assert queued_event["data"]["effort"] == "high"
        assert queued_event["data"]["mode"] == "approval"
        assert store.get_session(sid)["model"] == "m2"
        assert store.get_session(sid)["effort"] == "high"

        # 直接确认 mode 也随排队消息返回给下一步（审批/权限模式）。
        runtime.enqueue_message(sid, text="next mode", model="m2", effort="high", mode="approval")
        effective = runtime._deliver_queued_midrun(
            sid, [], model="m1", effort="low", mode="full",
        )
        assert effective == ("m2", "high", "approval")
    finally:
        await runtime.shutdown()


def _model(model_id: str, *, enabled: bool = True) -> ModelConfig:
    return ModelConfig(
        id=model_id, name=f"{model_id}-name", context=128_000, output=8_192,
        image=False, native_search=False, efforts=["low"], default_effort="low",
        enabled=enabled,
    )


def _provider(provider_id: str, models: list[ModelConfig], *, enabled: bool = True) -> ProviderConfig:
    return ProviderConfig(
        id=provider_id, name=provider_id, protocol="openai-chat",
        base_url="https://api.example.com", enabled=enabled, models=models,
        api_key_ref=provider_id,
    )


@pytest.mark.asyncio
async def test_l6_model_command_excludes_disabled_models_and_providers(tmp_path):
    secrets = MemorySecretStore()
    secrets.set("good", "fake-good")
    secrets.set("offprov", "fake-off")
    settings_store = SettingsStore(tmp_path / "settings.json", secrets)
    settings_store.save([
        _provider("good", [_model("enabled-m1"), _model("enabled-m2"), _model("disabled-m", enabled=False)]),
        _provider("offprov", [_model("dead-provider-m")], enabled=False),
    ])
    router = ProviderRouter(settings_store, secrets)
    runtime, store, sid = _runtime(
        tmp_path,
        model_contexts={
            "enabled-m1": 128_000,
            "enabled-m2": 128_000,
            "disabled-m": 128_000,
            "dead-provider-m": 128_000,
        },
        provider_router=router,
    )
    try:
        assert [item["id"] for item in runtime._command_models()] == [
            "enabled-m1", "enabled-m2",
        ]
        with pytest.raises(ValueError) as raised:
            await runtime.start_run(sid, text="/model disabled-m")
        detail = str(raised.value)
        assert "找不到模型" in detail
        listing = detail.split("可用模型", 1)[1]
        assert "disabled-m" not in listing
        assert "enabled-m1" in listing and "enabled-m2" in listing
        with pytest.raises(ValueError):
            await runtime.start_run(sid, text="/model dead-provider-m")
    finally:
        await runtime.shutdown()


@pytest.mark.asyncio
async def test_h3_runtime_replays_kept_current_user_message_after_compaction(tmp_path):
    store = EventStore(tmp_path / "harness.sqlite3")
    sid = store.create_session(
        title="h3", workspace=str(tmp_path), mode="full", model="tiny",
    )["id"]
    for index in range(8):
        store.append_event(sid, "user.message", {"text": f"旧需求 {index} " + "u" * 500})
        store.append_event(sid, "assistant.message", {"text": f"旧回答 {index} " + "a" * 800})
        store.append_event(sid, "tool.result", {
            "tool_call_id": f"call_{index}", "content": "R" * 20_000,
        })
    instruction = "STARTMARK-" + "指令细节。" * 300 + " TAILMARK"
    user_event = store.append_event(sid, "user.message", {"text": instruction})
    rows = store.event_data_since(sid, 0)
    wide = narrow = 0
    for _, data in rows:
        w, n = char_stats(data)
        wide += w
        narrow += n
    before = estimate_tokens_from_stats(wide, narrow + max(0, len(rows) - 1))
    limit = max(1, int(before / 0.85))
    runtime = Runtime(
        store,
        MockProvider(),
        Settings(data_dir=tmp_path / "data", provider="mock", serve_ui=False),
        default_model="tiny",
        model_contexts={"tiny": limit},
    )
    try:
        first = runtime._history_messages(sid, "tiny")
        joined = "\n".join(str(message.content) for message in first)
        assert "STARTMARK-" in joined and "TAILMARK" in joined
        markers = store.events_of_type(sid, "context.compacted")
        assert markers
        marker = markers[0]["data"]
        assert "TAILMARK" not in marker["summary"]
        user_events = [
            event for event in store.all_events(sid)
            if event.get("type") == "user.message"
        ]
        first_kept = user_events[-4]
        assert marker["replay_after_seq"] == int(first_kept["seq"]) - 1
        assert user_event["seq"] >= first_kept["seq"]

        # 下一次请求不能把被保留的当前用户消息丢掉（replay 边界生效）。
        store.append_event(sid, "assistant.message", {"text": "REPLY1"})
        second = runtime._history_messages(sid, "tiny")
        joined2 = "\n".join(str(message.content) for message in second)
        assert "STARTMARK-" in joined2 and "TAILMARK" in joined2
        assert "REPLY1" in joined2
    finally:
        await runtime.shutdown()


@pytest.mark.asyncio
async def test_l9_shell_start_writes_background_started_once(tmp_path):
    settings = Settings(data_dir=tmp_path / "data", provider="mock", serve_ui=False)
    store = EventStore(tmp_path / "harness.sqlite3")
    runtime = Runtime(
        store, MockProvider(), settings,
        default_model="m1", model_contexts={"m1": 100_000},
    )
    sid = store.create_session(
        title="l9", workspace=str(tmp_path), mode="full",
    )["id"]
    try:
        await runtime._execute_tool_call(
            {
                "id": "call_l9",
                "function": {
                    "name": "shell_start",
                    "arguments": json.dumps({"command": "sleep 5"}),
                },
            },
            session_id=sid,
            run_id="run_l9",
            workspace=tmp_path,
            mode="full",
            step=1,
            call_id="call_l9",
        )
        started = [
            event for event in store.all_events(sid)
            if event["type"] == "shell.background.started"
        ]
        assert len(started) == 1
        assert started[0]["data"]["run_id"] == "run_l9"
        assert started[0]["data"]["tool_call_id"] == "call_l9"
    finally:
        await runtime.shutdown()
