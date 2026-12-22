from __future__ import annotations

import random
from pathlib import Path

import budian_harness.runtime as runtime_module
from budian_harness.config import Settings
from budian_harness.providers import MockProvider
from budian_harness.runtime import Runtime
from budian_harness.store import EventStore


def _runtime(tmp_path: Path, limit: int = 1_000_000):
    settings = Settings(data_dir=tmp_path / "data", provider="mock", serve_ui=False)
    settings.ensure_dirs()
    store = EventStore(settings.db_path)
    session = store.create_session(title="cache invariants", workspace=str(tmp_path), mode="full")
    runtime = Runtime(
        store,
        MockProvider(),
        settings,
        default_model="m",
        model_contexts={"m": limit},
    )
    return store, session["id"], runtime


def test_history_cache_invalidates_when_tool_output_limit_changes(tmp_path: Path, monkeypatch):
    store, sid, runtime = _runtime(tmp_path)
    store.append_event(sid, "tool.result", {"tool_call_id": "c1", "content": "x" * 6000})
    first = runtime._history_messages(sid, "m")
    assert isinstance(first[0].content, str)
    assert len(first[0].content) > 3500
    calls = 0
    original = runtime_module._message_from_history

    def counting(item, content=None):
        nonlocal calls
        calls += 1
        return original(item, content)

    monkeypatch.setattr(runtime_module, "_message_from_history", counting)
    runtime.settings.tool_output_limit = 3500
    second = runtime._history_messages(sid, "m")
    assert calls > 0
    assert len(second[0].content) < len(first[0].content)
    assert "truncated in history" in second[0].content
    assert runtime._history_cache[sid]["clip_limit"] == 3500
    before = calls
    assert runtime._history_messages(sid, "m") == second
    assert calls == before


def test_history_cache_invalidates_when_compact_threshold_changes(tmp_path: Path, monkeypatch):
    store, sid, runtime = _runtime(tmp_path)
    store.append_event(sid, "user.message", {"text": "hello"})
    store.append_event(sid, "assistant.message", {"text": "world"})
    runtime._history_messages(sid, "m")
    calls = 0
    original = runtime._latest_compaction

    def counting(session_id):
        nonlocal calls
        calls += 1
        return original(session_id)

    monkeypatch.setattr(runtime, "_latest_compaction", counting)
    runtime.settings.compact_threshold = 0.5
    second = runtime._history_messages(sid, "m")
    assert calls > 0
    assert runtime._history_cache[sid]["compact_threshold"] == 0.5
    before = calls
    assert runtime._history_messages(sid, "m") == second
    assert calls == before


def test_random_setting_mutations_never_reuse_stale_history_cache(
    tmp_path: Path, monkeypatch
):
    rng = random.Random(20261228)
    store, sid, runtime = _runtime(tmp_path)
    store.append_event(sid, "user.message", {"text": "q" * 100})
    store.append_event(sid, "tool.result", {"tool_call_id": "c1", "content": "t" * 6000})
    runtime._history_messages(sid, "m")
    calls = 0
    original = runtime._latest_compaction

    def counting(session_id):
        nonlocal calls
        calls += 1
        return original(session_id)

    monkeypatch.setattr(runtime, "_latest_compaction", counting)
    clip_choices = [2500, 3500, 4000, 50000]
    threshold_choices = [0.01, 0.25, 0.5, 0.95]
    for _ in range(30):
        if rng.random() < 0.5:
            current = int(runtime.settings.tool_output_limit)
            runtime.settings.tool_output_limit = rng.choice(
                [choice for choice in clip_choices if choice != current]
            )
        else:
            current = float(runtime.settings.compact_threshold)
            runtime.settings.compact_threshold = rng.choice(
                [choice for choice in threshold_choices if choice != current]
            )
        before = calls
        messages = runtime._history_messages(sid, "m")
        assert calls > before, "setting mutation without a new event must invalidate cache"
        calls_after_build = calls
        again = runtime._history_messages(sid, "m")
        assert again == messages
        assert calls == calls_after_build, "unchanged key must hit cache"
        cached = runtime._history_cache[sid]
        assert cached["clip_limit"] == int(runtime.settings.tool_output_limit)
        assert cached["compact_threshold"] == runtime.settings.compact_threshold
