from __future__ import annotations

import random
from pathlib import Path

from budian_harness.config import Settings
from budian_harness.providers import MockProvider
from budian_harness.runtime import Runtime
from budian_harness.store import EventStore


def _runtime(tmp_path: Path, limit: int = 10_000):
    settings = Settings(data_dir=tmp_path / "data", provider="mock", serve_ui=False)
    settings.ensure_dirs()
    store = EventStore(settings.db_path)
    session = store.create_session(title="compaction projection", workspace=str(tmp_path), mode="full")
    runtime = Runtime(
        store,
        MockProvider(),
        settings,
        default_model="m",
        model_contexts={"m": limit},
    )
    return store, session["id"], runtime


def _compacted(store, sid):
    return [event for event in store.all_events(sid) if event["type"] == "context.compacted"]


def test_large_projected_tool_result_does_not_retrigger_compaction_each_turn(tmp_path: Path):
    store, sid, runtime = _runtime(tmp_path)
    store.append_event(sid, "user.message", {"text": "hi"})
    store.append_event(
        sid,
        "assistant.message",
        {
            "text": "",
            "tool_calls": [
                {"id": "c1", "type": "function", "function": {"name": "f", "arguments": "{}"}}
            ],
        },
    )
    store.append_event(
        sid, "tool.result", {"tool_call_id": "c1", "content": "R" * 100_000, "trace_id": "trc1"}
    )
    first = runtime._history_messages(sid, "m")
    assert len(_compacted(store, sid)) == 1
    assert any(m.role == "tool" and len(str(m.content)) <= 4000 for m in first)
    for index in range(6):
        store.append_event(sid, "assistant.message", {"text": f"small step {index}"})
        runtime._history_messages(sid, "m")
        assert len(_compacted(store, sid)) == 1


def test_random_large_results_do_not_repeat_compaction_after_small_turns(tmp_path: Path):
    rng = random.Random(20261230)
    for case in range(12):
        base = tmp_path / f"case-{case}"
        store, sid, runtime = _runtime(base, limit=20_000)
        size = rng.randint(10_000, 200_000)
        content = "".join(rng.choice("ab中文XY\n") for _ in range(size))
        store.append_event(sid, "user.message", {"text": "question"})
        store.append_event(
            sid,
            "assistant.message",
            {
                "text": "",
                "tool_calls": [
                    {"id": "c1", "type": "function", "function": {"name": "f", "arguments": "{}"}}
                ],
            },
        )
        data = {"tool_call_id": "c1", "content": content, "trace_id": f"trc-{case}"}
        if rng.random() < 0.5:
            data["shell_meta"] = {
                "command": "echo",
                "status": "completed",
                "exit_code": 0,
                "duration_ms": 1,
            }
        if rng.random() < 0.25:
            data["storage_truncated"] = True
        store.append_event(sid, "tool.result", data)
        messages = runtime._history_messages(sid, "m")
        initial = len(_compacted(store, sid))
        for step in range(8):
            store.append_event(sid, "assistant.message", {"text": f"ok {step}"})
            messages = runtime._history_messages(sid, "m")
            assert len(_compacted(store, sid)) == initial, case
        assert all(
            isinstance(m.content, str) and len(m.content) <= 4500
            for m in messages
            if m.role == "tool"
        )
