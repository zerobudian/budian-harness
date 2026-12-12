from __future__ import annotations

from pathlib import Path

from budian_harness.config import Settings
from budian_harness.context import _data, _json_text, estimate_tokens, estimate_tokens_from_stats
from budian_harness.providers.mock import MockProvider
from budian_harness.runtime import Runtime
from budian_harness.store import EventStore


def _full_tokens(store: EventStore, sid: str) -> int:
    events = store.all_events(sid)
    return estimate_tokens("\n".join(_json_text(_data(event)) for event in events))


def test_incremental_token_stats_match_full_estimate(tmp_path: Path):
    store = EventStore(tmp_path / "h.sqlite3")
    runtime = Runtime(store, MockProvider(), Settings(data_dir=tmp_path, provider="mock", serve_ui=False),
                      default_model="m", model_contexts={"m": 100_000})
    sid = store.create_session(title="t", workspace=str(tmp_path), mode="full")["id"]
    for i in range(30):
        store.append_event(sid, "assistant.message", {"message_id": f"m{i}", "text": "中文" * 20, "run_id": "r"})
    runtime._history_messages(sid, "m")
    _, wide, narrow, count = runtime._token_stats[sid]
    assert estimate_tokens_from_stats(wide, narrow + max(0, count - 1)) == _full_tokens(store, sid)

    store.append_event(sid, "assistant.message", {"message_id": "x", "text": "新增内容", "run_id": "r"})
    runtime._history_messages(sid, "m")
    _, wide2, narrow2, count2 = runtime._token_stats[sid]
    assert estimate_tokens_from_stats(wide2, narrow2 + max(0, count2 - 1)) == _full_tokens(store, sid)
