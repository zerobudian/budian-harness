from __future__ import annotations

import random
from pathlib import Path

import budian_harness.runtime as runtime_module
from budian_harness.config import Settings
from budian_harness.providers import MockProvider
from budian_harness.runtime import Runtime
from budian_harness.store import EventStore


def _runtime(tmp_path: Path):
    settings = Settings(data_dir=tmp_path / "data", provider="mock", serve_ui=False)
    settings.ensure_dirs()
    store = EventStore(settings.db_path)
    session = store.create_session(title="prefix cache", workspace=str(tmp_path), mode="full")
    runtime = Runtime(
        store,
        MockProvider(),
        settings,
        default_model="m",
        model_contexts={"m": 1_000_000},
    )
    return store, session["id"], runtime


def test_prefix_cache_maps_only_new_event(tmp_path: Path, monkeypatch):
    store, sid, runtime = _runtime(tmp_path)
    for index in range(100):
        store.append_event(sid, "user.message", {"text": f"q{index}"})
        store.append_event(sid, "assistant.message", {"text": f"a{index}"})
    calls = 0
    original = runtime_module._message_from_history

    def counting(item, content=None):
        nonlocal calls
        calls += 1
        return original(item, content)

    monkeypatch.setattr(runtime_module, "_message_from_history", counting)
    first = runtime._history_messages(sid, "m")
    assert calls == 200
    calls = 0
    store.append_event(sid, "assistant.message", {"text": "tail"})
    second = runtime._history_messages(sid, "m")
    assert calls == 1
    assert len(second) == 201
    assert second[0] is first[0]
    assert second[-1].content == "tail"
    # A cache hit must not remap or rebuild.
    assert runtime._history_messages(sid, "m") == second
    assert calls == 1


def test_prefix_cache_rebuilds_when_output_limit_changes(tmp_path: Path, monkeypatch):
    store, sid, runtime = _runtime(tmp_path)
    store.append_event(sid, "user.message", {"text": "u"})
    store.append_event(sid, "assistant.message", {"text": "a"})
    runtime._history_messages(sid, "m")
    calls = 0
    original = runtime_module._message_from_history

    def counting(item, content=None):
        nonlocal calls
        calls += 1
        return original(item, content)

    monkeypatch.setattr(runtime_module, "_message_from_history", counting)
    runtime.settings.tool_output_limit = 4000
    store.append_event(sid, "assistant.message", {"text": "b"})
    messages = runtime._history_messages(sid, "m")
    assert calls == 3
    assert [m.content for m in messages] == ["u", "a", "b"]


def test_prefix_cache_rebuilds_image_and_replaces_interrupted_placeholder(
    tmp_path: Path, monkeypatch
):
    store, sid, runtime = _runtime(tmp_path)
    store.append_event(
        sid,
        "assistant.message",
        {
            "text": "",
            "tool_calls": [
                {
                    "id": "call_late",
                    "type": "function",
                    "function": {"name": "read_file", "arguments": "{}"},
                }
            ],
        },
    )
    first = runtime._history_messages(sid, "m")
    assert any("interrupted" in str(m.content) for m in first if m.role == "tool")
    calls = 0
    original = runtime_module._message_from_history

    def counting(item, content=None):
        nonlocal calls
        calls += 1
        return original(item, content)

    monkeypatch.setattr(runtime_module, "_message_from_history", counting)
    store.append_event(sid, "tool.result", {"tool_call_id": "call_late", "content": "real"})
    second = runtime._history_messages(sid, "m")
    tools = [m for m in second if m.role == "tool"]
    assert len(tools) == 1 and tools[0].content == "real"
    assert calls == 1

    store.append_event(
        sid, "user.message", {"text": "image", "images": ["/nonexistent-image.png"]}
    )
    before = runtime._history_messages(sid, "m")
    assert any(
        isinstance(m.content, list) and "Historical image unavailable" in str(m.content)
        for m in before
        if m.role == "user"
    )
    calls = 0
    store.append_event(sid, "assistant.message", {"text": "after image"})
    after = runtime._history_messages(sid, "m")
    assert calls >= 2
    assert after[-1].content == "after image"


def test_prefix_cache_matches_cleared_full_rebuild_on_random_events(tmp_path: Path):
    rng = random.Random(20261225)
    store, sid, runtime = _runtime(tmp_path)
    call_index = 0
    for step in range(30):
        kind = rng.choice(["user", "assistant", "tool", "reminder"])
        if kind == "user":
            store.append_event(sid, "user.message", {"text": f"user-{step}"})
        elif kind == "assistant":
            store.append_event(sid, "assistant.message", {"text": f"assistant-{step}"})
        elif kind == "reminder":
            store.append_event(sid, "context.reminder", {"text": f"reminder-{step}"})
        else:
            call_index += 1
            call_id = f"call_{call_index}"
            store.append_event(
                sid,
                "assistant.message",
                {
                    "text": "",
                    "tool_calls": [
                        {
                            "id": call_id,
                            "type": "function",
                            "function": {"name": "f", "arguments": "{}"},
                        }
                    ],
                },
            )
            if rng.random() < 0.8:
                store.append_event(
                    sid,
                    "tool.result",
                    {
                        "tool_call_id": call_id,
                        "content": f"result-{step}",
                        "trace_id": f"trc-{step}",
                    },
                )
        cached = runtime._history_messages(sid, "m")
        runtime._history_cache.pop(sid, None)
        full = runtime._history_messages(sid, "m")
        assert cached == full, step
