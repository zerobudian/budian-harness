from __future__ import annotations

import json
import random
from pathlib import Path

import pytest

from budian_harness.config import Settings
from budian_harness.context import SHELL_MODEL_VIEW_CHARS
from budian_harness.providers import MockProvider
from budian_harness.runtime import Runtime
from budian_harness.store import EventStore


def _runtime(
    tmp_path: Path,
    *,
    limit: int = 1_000_000,
    tool_output_limit: int = 50_000,
):
    settings = Settings(
        data_dir=tmp_path / "data",
        provider="mock",
        serve_ui=False,
        tool_output_limit=tool_output_limit,
    )
    settings.ensure_dirs()
    store = EventStore(settings.db_path)
    sid = store.create_session(
        title="round22 runtime", workspace=str(tmp_path), mode="full",
    )["id"]
    runtime = Runtime(
        store,
        MockProvider(),
        settings,
        default_model="m",
        model_contexts={"m": limit},
    )
    return store, sid, runtime


def _markers(store: EventStore, sid: str) -> list[dict]:
    return store.events_of_type(sid, "context.compacted")


@pytest.mark.asyncio
async def test_manual_compaction_uses_projected_kept_history(tmp_path: Path):
    store, sid, runtime = _runtime(tmp_path)
    try:
        for index in range(4):
            store.append_event(sid, "user.message", {"text": f"old user {index}"})
            store.append_event(
                sid, "assistant.message", {"text": f"old assistant {index}"},
            )
        store.append_event(sid, "user.message", {"text": "current ask"})
        store.append_event(
            sid,
            "assistant.message",
            {
                "text": "",
                "tool_calls": [
                    {
                        "id": "call_big",
                        "type": "function",
                        "function": {"name": "shell", "arguments": "{}"},
                    }
                ],
            },
        )
        store.append_event(
            sid,
            "tool.result",
            {
                "tool_call_id": "call_big",
                "content": "R" * 200_000,
                "trace_id": "trc_big",
            },
        )

        result = await runtime.compact_session(sid, "m")

        # Raw kept history is estimated at ~50k tokens, but the bounded model
        # view is < 2k.  Manual compaction must not report a false no_gain.
        assert result.get("reason") is None
        assert result["event_id"]
        assert result["after_tokens"] < result["before_tokens"]
        assert result["after_tokens"] < 10_000
        markers = _markers(store, sid)
        assert len(markers) == 1
        payload = markers[0]["data"]
        assert payload["after_tokens"] == result["after_tokens"]
        assert runtime._last_compaction_summaries[sid] == payload["summary"]

        history = runtime._history_messages(sid, "m")
        tool_messages = [message for message in history if message.role == "tool"]
        assert tool_messages
        assert len(str(tool_messages[-1].content)) <= SHELL_MODEL_VIEW_CHARS
        joined = "\n".join(str(message.content) for message in history)
        assert "old user 0" not in joined
        assert "current ask" in joined
    finally:
        await runtime.shutdown()


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("none", None),
        ("reasoning", "R" * 16_000),
        (
            "tool_calls",
            [
                {
                    "id": "call_huge",
                    "type": "function",
                    "function": {
                        "name": "write_file",
                        "arguments": json.dumps({"blob": "A" * 16_000}),
                    },
                }
            ],
        ),
        (
            "provider_state",
            {"anthropic": {"blocks": [{"type": "thinking", "thinking": "P" * 16_000}]}},
        ),
    ],
)
@pytest.mark.asyncio
async def test_compaction_threshold_counts_all_model_visible_fields(
    tmp_path: Path, field: str, value,
):
    store, sid, runtime = _runtime(tmp_path, limit=500, tool_output_limit=50_000)
    try:
        store.append_event(sid, "user.message", {"text": "old " + "o" * 20_000})
        store.append_event(
            sid, "assistant.message", {"text": "old " + "a" * 20_000},
        )
        replay_after = store.last_event_seq(sid)
        store.append_event(sid, "context.compacted", {
            "model": "m",
            "summary": "SUMMARY",
            "replay_after_seq": replay_after,
            "after_tokens": 1,
        })
        store.append_event(sid, "user.message", {"text": "current"})
        assistant: dict = {"text": "ok"}
        if field == "reasoning":
            assistant["reasoning"] = value
        elif field == "tool_calls":
            assistant["tool_calls"] = value
        elif field == "provider_state":
            assistant["provider_state"] = value
        store.append_event(sid, "assistant.message", assistant)

        runtime._history_messages(sid, "m")

        markers = _markers(store, sid)
        # Content-only projection stays far below the 375-token threshold;
        # fields that are actually replayed must still trigger compaction.
        assert len(markers) == (1 if field == "none" else 2)
        if field != "none":
            latest = markers[0]["data"]
            assert latest["summary"]
            assert latest["after_tokens"] < latest["before_tokens"]
    finally:
        await runtime.shutdown()


@pytest.mark.asyncio
async def test_random_sessions_manual_compaction_reports_bounded_projection(
    tmp_path: Path,
):
    rng = random.Random(20261222)
    for case in range(8):
        tool_limit = rng.choice([1200, 3000, 5000, 50_000])
        store, sid, runtime = _runtime(
            tmp_path / f"case-{case}",
            limit=2_000_000,
            tool_output_limit=tool_limit,
        )
        try:
            for turn in range(5):
                store.append_event(
                    sid, "user.message", {"text": f"turn-{turn} question"},
                )
                assistant: dict = {"text": f"turn-{turn} answer"}
                if turn >= 1 and rng.random() < 0.5:
                    assistant["reasoning"] = "Q" * rng.randint(0, 3_000)
                store.append_event(sid, "assistant.message", assistant)
                if turn in (3, 4):
                    call_id = f"call-{case}-{turn}"
                    store.append_event(
                        sid,
                        "assistant.message",
                        {
                            "text": "",
                            "tool_calls": [{
                                "id": call_id,
                                "type": "function",
                                "function": {
                                    "name": "shell", "arguments": "{}",
                                },
                            }],
                        },
                    )
                    data = {
                        "tool_call_id": call_id,
                        "content": rng.choice(["R", "中", "x"]) * rng.randint(
                            30_000, 120_000
                        ),
                        "trace_id": f"trc-{case}-{turn}",
                    }
                    if rng.random() < 0.5:
                        data["shell_meta"] = {
                            "command": "echo big",
                            "status": "completed",
                            "exit_code": 0,
                            "duration_ms": 1,
                        }
                    store.append_event(sid, "tool.result", data)

            result = await runtime.compact_session(sid, "m")

            assert result.get("reason") is None
            assert result["event_id"]
            assert result["after_tokens"] < result["before_tokens"]
            assert result["after_tokens"] < 20_000
            marker = store.latest_event(sid, "context.compacted")
            assert marker is not None
            assert marker["data"]["after_tokens"] == result["after_tokens"]
            assert len(marker["data"]["summary"]) <= 6_000
            assert len(_markers(store, sid)) == 1

            bound = (
                SHELL_MODEL_VIEW_CHARS
                if tool_limit <= 0
                else min(SHELL_MODEL_VIEW_CHARS, tool_limit)
            )
            history = runtime._history_messages(sid, "m")
            tools = [message for message in history if message.role == "tool"]
            assert tools
            assert all(
                isinstance(message.content, str)
                and len(message.content) <= bound + 256
                for message in tools
            )
            assert len(_markers(store, sid)) == 1
        finally:
            await runtime.shutdown()


def test_projected_token_estimate_bounds_tool_payload_and_counts_fields(
    tmp_path: Path,
):
    store, sid, runtime = _runtime(tmp_path, tool_output_limit=50_000)
    rng = random.Random(20261223)
    estimates = []
    for size in (10_000, 30_000, 100_000, 300_000):
        messages = [
            {"role": "user", "content": "ask"},
            {
                "role": "tool",
                "tool_call_id": "call_big",
                "content": rng.choice(["R", "中", "x"]) * size,
                "_trace_id": "trc_big",
            },
        ]
        estimates.append(runtime._compaction_after_tokens(messages, ""))
    assert max(estimates) - min(estimates) <= 20
    assert max(estimates) < 2_000

    plain = runtime._compaction_after_tokens(
        [{"role": "assistant", "content": "ok"}], "",
    )
    for field, value in (
        ("reasoning_content", "R" * rng.randint(1_000, 16_000)),
        (
            "tool_calls",
            [{
                "id": "call_huge",
                "type": "function",
                "function": {
                    "name": "write_file",
                    "arguments": json.dumps({"blob": "A" * rng.randint(1_000, 16_000)}),
                },
            }],
        ),
        (
            "provider_state",
            {"anthropic": {"blocks": [{
                "type": "thinking", "thinking": "P" * rng.randint(1_000, 16_000),
            }]}},
        ),
    ):
        estimate = runtime._compaction_after_tokens(
            [{"role": "assistant", "content": "ok", field: value}], "",
        )
        assert estimate > plain
