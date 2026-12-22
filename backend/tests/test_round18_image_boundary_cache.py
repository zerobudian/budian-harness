from __future__ import annotations

import random
from pathlib import Path

from budian_harness.config import Settings
from budian_harness.providers import MockProvider
from budian_harness.runtime import Runtime
from budian_harness.store import EventStore


def _runtime(tmp_path: Path):
    settings = Settings(data_dir=tmp_path / "data", provider="mock", serve_ui=False)
    settings.ensure_dirs()
    store = EventStore(settings.db_path)
    session = store.create_session(title="image boundary", workspace=str(tmp_path), mode="full")
    runtime = Runtime(
        store,
        MockProvider(),
        settings,
        default_model="m",
        model_contexts={"m": 1_000_000},
    )
    return store, session["id"], runtime


def _first_image_index(items):
    for index, item in enumerate(items):
        if (
            item.get("role") == "user"
            and isinstance(item.get("images"), list)
            and item.get("images")
        ):
            return index
    return len(items)


def test_image_boundary_is_cached_and_refreshes_on_new_tail(tmp_path: Path):
    store, sid, runtime = _runtime(tmp_path)
    for index in range(20):
        store.append_event(sid, "user.message", {"text": f"q{index}"})
        store.append_event(sid, "assistant.message", {"text": f"a{index}"})
    runtime._history_messages(sid, "m")
    assert runtime._history_cache[sid]["image_boundary"] == 40
    store.append_event(sid, "assistant.message", {"text": "plain tail"})
    runtime._history_messages(sid, "m")
    assert runtime._history_cache[sid]["image_boundary"] == 41
    store.append_event(
        sid, "user.message", {"text": "with-image", "images": ["/missing-a.png"]}
    )
    messages = runtime._history_messages(sid, "m")
    assert runtime._history_cache[sid]["image_boundary"] == 41
    assert isinstance(messages[41].content, list)
    assert "Historical image unavailable" in str(messages[41].content)
    store.append_event(sid, "assistant.message", {"text": "after image"})
    runtime._history_messages(sid, "m")
    assert runtime._history_cache[sid]["image_boundary"] == 41


def test_random_image_events_match_cleared_cache_rebuild(tmp_path: Path):
    rng = random.Random(20261229)
    store, sid, runtime = _runtime(tmp_path)
    call_index = 0
    for step in range(40):
        kind = rng.choice(["user", "assistant", "reminder", "image", "tool"])
        if kind == "user":
            store.append_event(sid, "user.message", {"text": f"u-{step}"})
        elif kind == "assistant":
            store.append_event(sid, "assistant.message", {"text": f"a-{step}"})
        elif kind == "reminder":
            store.append_event(sid, "context.reminder", {"text": f"r-{step}"})
        elif kind == "image":
            store.append_event(
                sid,
                "user.message",
                {"text": f"img-{step}", "images": [f"/missing-{step}.png"]},
            )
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
            if rng.random() < 0.75:
                store.append_event(sid, "tool.result", {"tool_call_id": call_id, "content": f"res-{step}"})
        cached_messages = runtime._history_messages(sid, "m")
        cached = runtime._history_cache[sid]
        assert cached["image_boundary"] == _first_image_index(cached["items"])
        runtime._history_cache.pop(sid, None)
        full_messages = runtime._history_messages(sid, "m")
        full = runtime._history_cache[sid]
        assert cached_messages == full_messages
        assert cached["image_boundary"] == full["image_boundary"]
        assert full["image_boundary"] == _first_image_index(full["items"])
