from __future__ import annotations

import random
from pathlib import Path

import budian_harness.runtime as runtime_module
from budian_harness.config import Settings
from budian_harness.providers import MockProvider
from budian_harness.runtime import Runtime, _message_from_history
from budian_harness.store import EventStore


def test_message_from_history_content_override_matches_copy():
    rng = random.Random(20261223)
    for _ in range(300):
        content = rng.choice(
            [
                "text-" + "x" * rng.randint(0, 80),
                [{"type": "text", "text": "block"}],
            ]
        )
        item = {
            "role": rng.choice(["user", "assistant", "tool", "system"]),
            "content": "original-" + "o" * rng.randint(0, 40),
            "tool_call_id": rng.choice([None, "call_1"]),
            "tool_calls": rng.choice(
                [None, [{"id": "call_1", "type": "function", "function": {"name": "f"}}]]
            ),
            "reasoning_content": rng.choice([None, "why", ""]),
            "provider_state": rng.choice([None, {"sig": "s"}, ["state"]]),
        }
        original = dict(item)
        expected = _message_from_history({**item, "content": content})
        actual = _message_from_history(item, content)
        assert actual == expected
        assert item == original


def test_history_messages_repairs_interrupted_pairs_once(tmp_path: Path, monkeypatch):
    settings = Settings(data_dir=tmp_path / "data", provider="mock", serve_ui=False)
    settings.ensure_dirs()
    store = EventStore(settings.db_path)
    session = store.create_session(title="repair once", workspace=str(tmp_path), mode="full")
    store.append_event(session["id"], "user.message", {"text": "run a tool"})
    store.append_event(
        session["id"],
        "assistant.message",
        {
            "text": "",
            "tool_calls": [
                {
                    "id": "call_missing",
                    "type": "function",
                    "function": {"name": "read_file", "arguments": "{}"},
                }
            ],
        },
    )
    runtime = Runtime(
        store,
        MockProvider(),
        settings,
        default_model="m",
        model_contexts={"m": 100_000},
    )
    calls = 0
    original = runtime_module.repair_tool_call_pairs

    def counting(messages):
        nonlocal calls
        calls += 1
        return original(messages)

    monkeypatch.setattr(runtime_module, "repair_tool_call_pairs", counting)
    messages = runtime._history_messages(session["id"], "m")
    assert calls == 1
    assert any(
        message.role == "tool"
        and message.tool_call_id == "call_missing"
        and "interrupted" in str(message.content)
        for message in messages
    )
    # Cached read does not rebuild or repair again.
    cached = runtime._history_messages(session["id"], "m")
    assert calls == 1
    assert cached == messages
