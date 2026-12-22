from __future__ import annotations

import json
from pathlib import Path

from budian_harness.context import estimate_tokens
from budian_harness.store import EventStore
from budian_harness.tools.registry import default_registry
from budian_harness.tools.shell import ShellManager


def test_tool_schema_budget_and_descriptions():
    specs = default_registry(ShellManager()).specs()
    assert len(specs) == 44
    for spec in specs:
        function = spec["function"]
        assert function["name"]
        assert str(function.get("description") or "").strip()
    encoded = json.dumps(specs, ensure_ascii=False)
    # Round 9 adds the optional atomic batch-edit schema (+493 B / +113 tokens)
    # as a deliberate capability investment; keep the budget tight to the new size.
    assert len(encoded.encode("utf-8")) <= 22_300
    assert estimate_tokens(encoded) <= 5_220


def test_latest_events_matches_individual_queries(tmp_path: Path):
    store = EventStore(tmp_path / "h.sqlite3")
    sid = store.create_session(title="batch latest")["id"]
    store.append_event(sid, "goal.updated", {"text": "old"})
    store.append_event(sid, "directives.updated", {"user_instruction": "old"})
    store.append_event(sid, "unrelated.event", {"x": 1})
    store.append_event(sid, "goal.updated", {"text": "new"})
    store.append_event(sid, "directives.updated", {"user_instruction": "new"})
    store.append_event(sid, "other.session", {"x": 2})

    types = ("goal.updated", "directives.updated", "experience.updated", "goal.updated")
    latest = store.latest_events(sid, types)
    assert set(latest) == {"goal.updated", "directives.updated", "experience.updated"}
    for event_type in latest:
        assert latest[event_type] == store.latest_event(sid, event_type)
    assert latest["goal.updated"]["data"]["text"] == "new"
    assert latest["directives.updated"]["data"]["user_instruction"] == "new"
    assert latest["experience.updated"] is None
    assert store.latest_events(sid, ()) == {}
