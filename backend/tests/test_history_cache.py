from __future__ import annotations

import tempfile
from pathlib import Path

from budian_harness.config import Settings
from budian_harness.providers.mock import MockProvider
from budian_harness.runtime import Runtime
from budian_harness.store import EventStore


def _runtime(tmp: Path):
    store = EventStore(tmp / "h.sqlite3")
    runtime = Runtime(store, MockProvider(), Settings(data_dir=tmp, provider="mock", serve_ui=False),
                      default_model="m", model_contexts={"m": 100_000})
    sid = store.create_session(title="t", workspace=str(tmp), mode="full")["id"]
    return store, runtime, sid


def test_history_is_reused_until_a_new_event_arrives(tmp_path: Path):
    store, runtime, sid = _runtime(tmp_path)
    store.append_event(sid, "assistant.message", {"message_id": "m1", "text": "a", "run_id": "r"})
    first = runtime._history_messages(sid, "m")
    second = runtime._history_messages(sid, "m")
    assert [m.content for m in first] == [m.content for m in second]
    assert runtime._history_cache[sid]["seq"] == store.last_event_seq(sid)

    store.append_event(sid, "assistant.message", {"message_id": "m2", "text": "b", "run_id": "r"})
    third = runtime._history_messages(sid, "m")
    assert len(third) == len(second) + 1


def test_cache_is_per_model(tmp_path: Path):
    store, runtime, sid = _runtime(tmp_path)
    store.append_event(sid, "assistant.message", {"message_id": "m1", "text": "a", "run_id": "r"})
    runtime._history_messages(sid, "m")
    runtime._history_messages(sid, "other")
    assert runtime._history_cache[sid]["model"] == "other"


def test_returned_list_is_a_copy(tmp_path: Path):
    store, runtime, sid = _runtime(tmp_path)
    store.append_event(sid, "assistant.message", {"message_id": "m1", "text": "a", "run_id": "r"})
    first = runtime._history_messages(sid, "m")
    first.append("sentinel")
    assert "sentinel" not in runtime._history_messages(sid, "m")


def test_incremental_provider_history_equals_full_rebuild(tmp_path: Path):
    store, runtime, sid = _runtime(tmp_path)
    store.append_event(sid, "user.message", {"text": "hi"})
    store.append_event(sid, "assistant.message", {
        "message_id": "a1", "text": "", "run_id": "r",
        "tool_calls": [{"id": "c1", "type": "function", "function": {"name": "x", "arguments": "{}"}}],
    })
    store.append_event(sid, "tool.result", {"tool_call_id": "c1", "content": "ok"})
    assert runtime._provider_history(sid) == store.provider_messages(sid)

    store.append_event(sid, "assistant.message", {"message_id": "a2", "text": "done", "run_id": "r"})
    assert runtime._provider_history(sid) == store.provider_messages(sid)

    # 内容相同但事件继续追加：缓存必须仍与全量重建一致
    store.append_event(sid, "user.message", {"text": "again", "images": ["/nonexistent.png"]})
    assert runtime._provider_history(sid) == store.provider_messages(sid)
