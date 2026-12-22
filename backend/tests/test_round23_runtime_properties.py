"""Round 23 runtime property tests: compaction replay points and hard clip bounds."""

from __future__ import annotations

import random
from pathlib import Path

import pytest

from budian_harness.config import Settings
from budian_harness.context import SHELL_MODEL_VIEW_CHARS
from budian_harness.providers import MockProvider
from budian_harness.providers.base import ChatRequest, Chunk
from budian_harness.runtime import (
    Runtime,
    _clip_bounded_envelope,
    _marker_replay_after_seq,
)
from budian_harness.store import EventStore
from budian_harness.tools.base import (
    UNTRUSTED_PREFIX,
    UNTRUSTED_SUFFIX,
    wrap_untrusted,
)


def _runtime(
    tmp_path: Path,
    *,
    provider=None,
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
        title="round23 runtime", workspace=str(tmp_path), mode="full",
    )["id"]
    runtime = Runtime(
        store,
        provider if provider is not None else MockProvider(),
        settings,
        default_model="m",
        model_contexts={"m": limit},
    )
    return store, sid, runtime


def _summary_text(marker: str) -> str:
    return (
        f"## Decisions\n- {marker}\n"
        "## Files changed\n- (none)\n"
        "## Current task and remaining work\n- (none)\n"
        "## Constraints and pitfalls\n- (none)\n"
        "## Key commands\n- (none)"
    )


class _RecordingProvider:
    name = "recording"

    def __init__(self) -> None:
        self.requests: list[ChatRequest] = []

    async def stream(self, request: ChatRequest):
        self.requests.append(request)
        yield Chunk(type="text", text=_summary_text("REWRITTEN"))
        yield Chunk(type="done")


def test_marker_replay_point_preserves_explicit_zero_and_falls_back_to_seq():
    legacy = {"seq": 7, "data": {"summary": "s"}}
    assert _marker_replay_after_seq(legacy) == 7

    explicit_zero = {"seq": 7, "data": {"summary": "s", "replay_after_seq": 0}}
    assert _marker_replay_after_seq(explicit_zero) == 0

    explicit = {"seq": 7, "data": {"summary": "s", "replay_after_seq": 4}}
    assert _marker_replay_after_seq(explicit) == 4

    assert _marker_replay_after_seq(None) == 0
    assert _marker_replay_after_seq({"data": {}}) == 0
    assert _marker_replay_after_seq(
        {"seq": 5, "data": {"replay_after_seq": None}}
    ) == 5
    assert _marker_replay_after_seq(
        {"seq": 5, "data": {"replay_after_seq": True}}
    ) == 5


def test_marker_replay_point_randomized_properties():
    rng = random.Random(20261223)
    for _ in range(200):
        seq = rng.randint(1, 10_000)
        choice = rng.randrange(5)
        data: dict = {"summary": "s"}
        if choice == 0:
            data["replay_after_seq"] = rng.randint(0, 20_000)
        elif choice == 1:
            data["replay_after_seq"] = None
        elif choice == 2:
            data["replay_after_seq"] = str(rng.randint(0, 20_000))
        elif choice == 3:
            data["replay_after_seq"] = -rng.randint(1, 100)
        marker = {"seq": seq, "data": data}
        resolved = _marker_replay_after_seq(marker)
        assert resolved >= 0
        raw = data.get("replay_after_seq")
        if choice == 0:
            assert resolved == raw
        elif choice in {1, 2}:
            # Legacy/missing replay points start at the marker itself; a
            # legacy marker must never fall back to 0 and replay everything.
            expected = seq if choice == 1 else int(raw)
            assert resolved == expected
        elif choice == 3:
            assert resolved == 0


@pytest.mark.asyncio
async def test_legacy_marker_digest_excludes_already_compacted_history(tmp_path: Path):
    store, sid, runtime = _runtime(tmp_path)
    try:
        store.append_event(sid, "user.message", {"text": "ANCIENT-USER"})
        store.append_event(sid, "assistant.message", {"text": "ANCIENT-ASSISTANT"})
        marker = store.append_event(
            sid, "context.compacted", {"summary": "OLD-SUMMARY", "manual": True},
        )
        store.append_event(sid, "user.message", {"text": "RECENT-USER"})
        store.append_event(sid, "assistant.message", {"text": "RECENT-ASSISTANT"})
        events = [
            event for event in store.all_events(sid)
            if event["type"] != "context.compacted"
        ]
        assert "replay_after_seq" not in marker["data"]

        digest = runtime._rewrite_digest(
            events,
            previous_replay_after_seq=_marker_replay_after_seq(marker),
            boundary_seq=None,
        )

        assert "ANCIENT-USER" not in digest
        assert "ANCIENT-ASSISTANT" not in digest
        assert "RECENT-USER" in digest
        assert "RECENT-ASSISTANT" in digest
    finally:
        await runtime.shutdown()


@pytest.mark.asyncio
async def test_manual_compaction_legacy_marker_does_not_replay_old_digest(tmp_path: Path):
    provider = _RecordingProvider()
    store, sid, runtime = _runtime(tmp_path, provider=provider)
    try:
        store.append_event(
            sid, "user.message", {"text": "ANCIENT-USER " + "a" * 3000},
        )
        store.append_event(
            sid, "assistant.message", {"text": "ANCIENT-ASSISTANT " + "b" * 3000},
        )
        store.append_event(
            sid, "context.compacted", {"summary": "OLD-SUMMARY", "manual": True},
        )
        store.append_event(
            sid, "assistant.message", {"text": "MID-ASSISTANT " + "m" * 3000},
        )
        store.append_event(
            sid, "tool.result", {
                "tool_call_id": "mid-call",
                "content": "MID-TOOL " + "t" * 3000,
            },
        )
        store.append_event(
            sid, "user.message", {"text": "RECENT-USER " + "c" * 2000},
        )
        store.append_event(
            sid, "assistant.message", {"text": "RECENT-ASSISTANT " + "d" * 2000},
        )

        result = await runtime.compact_session(sid, "m")

        assert result.get("reason") is None
        assert provider.requests
        prompt = "\n".join(str(m.content) for m in provider.requests[-1].messages)
        digest_part = prompt.split("## New trajectory digest", 1)[1]
        assert "ANCIENT-USER" not in digest_part
        assert "ANCIENT-ASSISTANT" not in digest_part
        assert "MID-ASSISTANT" in digest_part
        assert "MID-TOOL" in digest_part
        latest = store.latest_event(sid, "context.compacted")
        assert latest is not None
        assert isinstance(latest["data"].get("replay_after_seq"), int)
    finally:
        await runtime.shutdown()


@pytest.mark.asyncio
async def test_explicit_zero_replay_after_seq_replays_first_events(tmp_path: Path):
    store, sid, runtime = _runtime(tmp_path)
    try:
        store.append_event(sid, "user.message", {"text": "FIRST-USER"})
        marker = store.append_event(sid, "context.compacted", {
            "summary": "SUMMARY",
            "replay_after_seq": 0,
        })
        store.append_event(sid, "assistant.message", {"text": "AFTER-MARKER"})

        assert _marker_replay_after_seq(marker) == 0
        history = runtime._history_messages(sid, "m")
        joined = "\n".join(str(message.content) for message in history)
        # An explicit replay_after_seq=0 must not be replaced by compaction_seq;
        # otherwise the first kept user message silently disappears.
        assert "FIRST-USER" in joined
        assert "AFTER-MARKER" in joined
    finally:
        await runtime.shutdown()


@pytest.mark.asyncio
async def test_legacy_marker_history_replays_only_events_after_marker(tmp_path: Path):
    store, sid, runtime = _runtime(tmp_path)
    try:
        store.append_event(sid, "user.message", {"text": "ANCIENT-USER"})
        marker = store.append_event(
            sid, "context.compacted", {"summary": "OLD-SUMMARY"},
        )
        store.append_event(sid, "user.message", {"text": "NEW-USER"})
        store.append_event(sid, "assistant.message", {"text": "NEW-ASSISTANT"})

        assert _marker_replay_after_seq(marker) == marker["seq"]
        history = runtime._history_messages(sid, "m")
        joined = "\n".join(str(message.content) for message in history)
        assert "ANCIENT-USER" not in joined
        assert "NEW-USER" in joined
        assert "NEW-ASSISTANT" in joined
    finally:
        await runtime.shutdown()


def test_bounded_clip_never_exceeds_limit_and_keeps_envelope_paired():
    note = "[truncated in history; the full record is in the event log]"
    plain = _clip_bounded_envelope("y" * 5000, 300, note)
    assert len(plain) <= 300
    assert plain.startswith("y" * 200)
    assert plain.endswith(note)

    wrapped = wrap_untrusted("x" * 5000)
    clipped = _clip_bounded_envelope(wrapped, 300, note)
    assert len(clipped) <= 300
    assert clipped.startswith(UNTRUSTED_PREFIX)
    assert clipped.endswith(UNTRUSTED_SUFFIX)
    assert note in clipped

    tiny = _clip_bounded_envelope("z" * 5000, 20, "N" * 100)
    assert len(tiny) == 20
    too_small_for_envelope = _clip_bounded_envelope(wrapped, 10, "note")
    assert len(too_small_for_envelope) == 10


@pytest.mark.asyncio
async def test_projected_history_content_respects_tool_output_limit(tmp_path: Path):
    store, sid, runtime = _runtime(tmp_path, tool_output_limit=1200)
    try:
        for text in ("X" * 5000, wrap_untrusted("X" * 5000)):
            item = {"role": "tool", "content": text}
            projected = runtime._project_history_content(item, text, 1200)
            assert isinstance(projected, str)
            assert len(projected) <= 1200
            assert "truncated in history" in projected
            if text.startswith(UNTRUSTED_PREFIX):
                assert projected.startswith(UNTRUSTED_PREFIX)
                assert projected.endswith(UNTRUSTED_SUFFIX)
        # The non-tool path and small content stay untouched.
        unchanged = "short"
        assert runtime._project_history_content(
            {"role": "tool", "content": unchanged}, unchanged, 200,
        ) == unchanged
        user_text = "u" * 5000
        assert runtime._project_history_content(
            {"role": "user", "content": user_text}, user_text, 200,
        ) == user_text
    finally:
        await runtime.shutdown()


@pytest.mark.asyncio
async def test_projected_content_hard_bound_property_randomized(tmp_path: Path):
    store, sid, runtime = _runtime(tmp_path)
    rng = random.Random(20261224)
    env_min = len(UNTRUSTED_PREFIX) + len(UNTRUSTED_SUFFIX) + 2
    try:
        for _ in range(120):
            length = rng.choice([0, 1, 10, 500, 3999, 4000, 4001, 12_000])
            alphabet = rng.choice(["x", "中", "a\nb"])
            text = "".join(rng.choice(alphabet) for _ in range(length))
            wrapped = rng.random() < 0.5
            if wrapped and text:
                text = wrap_untrusted(text)
            clip_limit = rng.choice([-1, 0, 50, 300, 1200, 3500, 4000, 50_000])
            item = {"role": "tool", "content": text}

            projected = runtime._project_history_content(item, text, clip_limit)
            assert isinstance(projected, str)
            cap = (
                min(SHELL_MODEL_VIEW_CHARS, clip_limit)
                if clip_limit > 0
                else SHELL_MODEL_VIEW_CHARS
            )
            bound = min(len(text), cap)
            assert len(projected) <= bound, (
                len(text), clip_limit, len(projected), bound,
            )
            # Clipping is stable on its own output.
            assert runtime._project_history_content(
                item, projected, clip_limit,
            ) == projected
            if wrapped and clip_limit >= env_min and len(text) > clip_limit:
                assert projected.startswith(UNTRUSTED_PREFIX)
                assert projected.endswith(UNTRUSTED_SUFFIX)
    finally:
        await runtime.shutdown()
