from __future__ import annotations

import copy
import random
from pathlib import Path

import budian_harness.runtime as runtime_module
from budian_harness.config import Settings
from budian_harness.providers import MockProvider
from budian_harness.runtime import Runtime
from budian_harness.store import repair_tool_call_pairs
from budian_harness.store import EventStore


def _reference(messages):
    out = []
    index = 0
    while index < len(messages):
        message = messages[index]
        calls = message.get("tool_calls") if message.get("role") == "assistant" else None
        if not calls:
            out.append(message)
            index += 1
            continue
        out.append(message)
        cursor = index + 1
        answered = set()
        while cursor < len(messages) and messages[cursor].get("role") == "tool":
            out.append(messages[cursor])
            tool_call_id = messages[cursor].get("tool_call_id")
            if isinstance(tool_call_id, str):
                answered.add(tool_call_id)
            cursor += 1
        for call in calls:
            call_id = call.get("id") if isinstance(call, dict) else None
            if isinstance(call_id, str) and call_id and call_id not in answered:
                out.append({
                    "role": "tool",
                    "tool_call_id": call_id,
                    "content": "[interrupted: no tool result was recorded]",
                })
        index = cursor
    return out


def test_plain_history_returns_new_list_without_tool_calls():
    messages = [
        {"role": "user", "content": "q"},
        {"role": "assistant", "content": "a"},
    ]
    repaired = repair_tool_call_pairs(messages)
    assert repaired == messages
    assert repaired is not messages
    repaired.append("sentinel")
    assert messages == [{"role": "user", "content": "q"}, {"role": "assistant", "content": "a"}]


def test_repair_preserves_placeholders_and_edge_cases():
    messages = [
        {"role": "tool", "tool_call_id": "orphan-before", "content": "x"},
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [
                {"id": "a"},
                {"id": "b"},
                {"id": "a"},
                {"id": ""},
                {"id": 123},
                "not-a-dict",
            ],
        },
        {"role": "tool", "tool_call_id": "a", "content": "done-a"},
        {"role": "tool", "content": "no-id"},
        {"role": "assistant", "content": "between"},
        {"role": "assistant", "content": "no-calls", "tool_calls": []},
        {"role": "assistant", "content": "string-calls", "tool_calls": "ab"},
        {"role": "tool", "tool_call_id": "late", "content": "late"},
    ]
    before = copy.deepcopy(messages)
    assert repair_tool_call_pairs(messages) == _reference(messages)
    assert messages == before


def test_repair_equivalence_on_500_random_histories():
    rng = random.Random(20261226)
    for _ in range(500):
        messages = []
        for _ in range(rng.randint(0, 30)):
            role = rng.choice(["user", "assistant", "tool"])
            if role == "tool":
                item = {
                    "role": "tool",
                    "content": rng.choice(["ok", "", "text"]),
                }
                if rng.random() < 0.8:
                    item["tool_call_id"] = rng.choice(["a", "b", "c", "", 5])
                messages.append(item)
            elif role == "assistant" and rng.random() < 0.55:
                calls = []
                for _ in range(rng.randint(0, 4)):
                    if rng.random() < 0.15:
                        calls.append(rng.choice([None, "x", {"id": 7}, {"id": ""}]))
                    else:
                        calls.append({"id": rng.choice(["a", "b", "c", "d"])})
                messages.append({
                    "role": "assistant",
                    "content": rng.choice(["", "text"]),
                    "tool_calls": calls,
                })
            else:
                messages.append({"role": role, "content": rng.choice(["", "text"])})
        before = copy.deepcopy(messages)
        repaired = repair_tool_call_pairs(messages)
        assert repaired == _reference(messages)
        assert messages == before
        assert all(any(item is original for original in messages) or
                   (item.get("role") == "tool" and item.get("content") ==
                    "[interrupted: no tool result was recorded]")
                   for item in repaired)


def _runtime(tmp_path: Path):
    settings = Settings(data_dir=tmp_path / "data", provider="mock", serve_ui=False)
    settings.ensure_dirs()
    store = EventStore(settings.db_path)
    session = store.create_session(title="repair fast path", workspace=str(tmp_path), mode="full")
    runtime = Runtime(
        store,
        MockProvider(),
        settings,
        default_model="m",
        model_contexts={"m": 1_000_000},
    )
    return store, session["id"], runtime


def test_provider_history_skips_repair_without_tool_calls(tmp_path: Path, monkeypatch):
    store, sid, runtime = _runtime(tmp_path)
    for index in range(100):
        store.append_event(sid, "user.message", {"text": f"q{index}"})
        store.append_event(sid, "assistant.message", {"text": f"a{index}"})
    calls = 0
    original = runtime_module.repair_tool_call_pairs

    def counting(messages):
        nonlocal calls
        calls += 1
        return original(messages)

    monkeypatch.setattr(runtime_module, "repair_tool_call_pairs", counting)
    first = runtime._provider_history(sid)
    assert calls == 0
    assert first == store.provider_messages(sid)
    store.append_event(sid, "assistant.message", {"text": "plain"})
    second = runtime._provider_history(sid)
    assert calls == 0
    assert second == store.provider_messages(sid)
    store.append_event(
        sid,
        "assistant.message",
        {
            "text": "",
            "tool_calls": [{"id": "c1", "type": "function", "function": {"name": "f", "arguments": "{}"}}],
        },
    )
    third = runtime._provider_history(sid)
    assert calls == 1
    assert third == store.provider_messages(sid)
    assert any(m.get("role") == "tool" and m.get("tool_call_id") == "c1" for m in third)
    store.append_event(sid, "tool.result", {"tool_call_id": "c1", "content": "real"})
    fourth = runtime._provider_history(sid)
    assert calls == 2
    assert fourth == store.provider_messages(sid)
    assert [m for m in fourth if m.get("role") == "tool"][-1]["content"] == "real"


def test_provider_history_incremental_repair_matches_store_on_random_events(tmp_path: Path):
    rng = random.Random(20261227)
    store, sid, runtime = _runtime(tmp_path)
    call_index = 0
    for step in range(40):
        kind = rng.choice(["user", "assistant", "tool", "reminder"])
        if kind == "user":
            store.append_event(sid, "user.message", {"text": f"u-{step}"})
        elif kind == "reminder":
            store.append_event(sid, "tool.result", {"tool_call_id": f"orphan-{step}", "content": "x"})
        elif kind == "assistant":
            store.append_event(sid, "assistant.message", {"text": f"a-{step}"})
        else:
            call_index += 1
            store.append_event(
                sid,
                "assistant.message",
                {
                    "text": "",
                    "tool_calls": [{"id": f"c{call_index}", "type": "function", "function": {"name": "f", "arguments": "{}"}}],
                },
            )
            if rng.random() < 0.7:
                store.append_event(sid, "tool.result", {"tool_call_id": f"c{call_index}", "content": f"r{step}"})
        assert runtime._provider_history(sid) == store.provider_messages(sid)
