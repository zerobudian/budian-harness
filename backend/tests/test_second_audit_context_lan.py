"""Regression tests for the second audit: context, runtime and LAN trust."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from budian_harness.config import Settings
from budian_harness.context import compact_events
from budian_harness.lan_share import (
    DEVICE_TRUST_MAX_AGE,
    LanShareManager,
    _Device,
)
from budian_harness.providers.mock import MockProvider
from budian_harness.runtime import Runtime, _read_agents_md
from budian_harness.store import EventStore

LAN_IP = "192.168.1.23"
TERMINAL_EVENT_TYPES = {
    "run.completed",
    "run.failed",
    "run.cancelled",
    "run.interrupted",
}


def _event(event_id: str, event_type: str, data: dict, seq: int) -> dict:
    return {
        "id": event_id,
        "session_id": "ses_audit",
        "seq": seq,
        "type": event_type,
        "data": data,
        "created_at": "2026-12-21T00:00:00.000+00:00",
    }


# ---------------------------------------------------------------------------
# 1) Permanent user/assistant events stay verbatim in the compacted context
# ---------------------------------------------------------------------------


def test_compaction_pins_long_constraint_and_all_old_assistant_messages():
    long_constraint = (
        "LONG-CONSTRAINT-START "
        + "必须保留的旧约束。" * 400
        + " LONG-CONSTRAINT-END"
    )
    assert len(long_constraint) > 2600

    events: list[dict] = []
    old_ids: list[str] = []
    old_assistant_texts: list[str] = []

    def add(event_type: str, data: dict, event_id: str) -> None:
        events.append(_event(event_id, event_type, data, len(events) + 1))
        old_ids.append(event_id)

    add("user.message", {"text": long_constraint}, "old_user_long")
    for index in range(16):
        assistant_text = (
            f"OLD-ANSWER-{index:02d}-START "
            + f"第 {index} 条旧回答正文" * 40
            + f" OLD-ANSWER-{index:02d}-END"
        )
        old_assistant_texts.append(assistant_text)
        add("assistant.message", {"text": assistant_text}, f"old_assistant_{index}")
        add(
            "user.message",
            {"text": f"OLD-QUESTION-{index:02d}-START " + "问" * 80 + " OLD-QUESTION-END"},
            f"old_user_{index}",
        )
    # Recent turns after the compaction boundary are replayed as messages.
    for index in range(4):
        add("user.message", {"text": f"recent user {index}"}, f"recent_user_{index}")
        add("assistant.message", {"text": f"recent assistant {index}"}, f"recent_a_{index}")

    result = compact_events(events, context_limit=1_000, threshold=0.0)

    assert result.triggered is True
    assert set(old_ids) <= set(result.permanent_event_ids)
    summary = result.summary
    # Original text is archived in the append-only event store; the summary
    # carries trace pointers so read_history can recover it without bloating
    # every subsequent model request.
    assert long_constraint not in summary
    assert "[trace:old_user_long]" in summary
    for index, text in enumerate(old_assistant_texts):
        assert text not in summary, f"old assistant message {index} leaked raw text"
        assert f"[trace:old_assistant_{index}]" in summary
    # Recent turns remain verbatim model messages and are not duplicated in the
    # handoff summary.
    contents = [message.get("content") for message in result.messages]
    for index in range(4):
        assert f"recent user {index}" in contents
        assert f"recent assistant {index}" in contents
        assert f"recent user {index}" not in summary
        assert f"recent assistant {index}" not in summary


# ---------------------------------------------------------------------------
# 2) AGENTS.md loading refuses symlinks/escapes/credential paths
# ---------------------------------------------------------------------------


def test_read_agents_md_reads_regular_file_and_rejects_symlinks(tmp_path: Path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "AGENTS.md").write_text("REGULAR-RULES", encoding="utf-8")
    assert _read_agents_md(workspace) == "REGULAR-RULES"

    outside = tmp_path / "outside-secret"
    outside.write_text("TOP-SECRET", encoding="utf-8")
    (workspace / "AGENTS.md").unlink()
    (workspace / "AGENTS.md").symlink_to(outside)
    assert _read_agents_md(workspace) == ""

    # A workspace reached through a nested directory symlink is rejected even
    # if the target itself contains a valid AGENTS.md.
    real = tmp_path / "real-workspace"
    real.mkdir()
    (real / "AGENTS.md").write_text("REAL-RULES", encoding="utf-8")
    nested = tmp_path / "nested"
    nested.mkdir()
    alias = nested / "alias"
    alias.symlink_to(real, target_is_directory=True)
    assert _read_agents_md(alias) == ""

    # Credential locations are refused by the existing path policy.
    credential_dir = tmp_path / ".ssh"
    credential_dir.mkdir()
    (credential_dir / "AGENTS.md").write_text("SSH-RULES", encoding="utf-8")
    assert _read_agents_md(credential_dir) == ""


# ---------------------------------------------------------------------------
# 3) finish_run failure produces exactly one terminal event and status
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_finish_run_failure_keeps_one_consistent_terminal_event(tmp_path, monkeypatch):
    store = EventStore(tmp_path / "harness.sqlite3")
    settings = Settings(
        data_dir=tmp_path / "data",
        provider="mock",
        serve_ui=False,
        goal_auto_continue=False,
    )
    runtime = Runtime(
        store,
        MockProvider(),
        settings,
        default_model="tiny",
        model_contexts={"tiny": 100_000},
    )
    session_id = store.create_session(
        title="terminal-consistency", workspace=str(tmp_path), mode="full",
    )["id"]
    original_finish = store.finish_run
    calls: list[str] = []
    failed_once = {"value": False}

    def flaky_finish(run_id, *, status, usage=None, error=None):
        calls.append(status)
        if status == "completed" and not failed_once["value"]:
            failed_once["value"] = True
            raise RuntimeError("simulated finish_run failure")
        return original_finish(run_id, status=status, usage=usage, error=error)

    monkeypatch.setattr(store, "finish_run", flaky_finish)
    started = await runtime.start_run(
        session_id, text="hello", model="tiny", effort="high", mode="full",
    )
    run_id = started["run"]["id"]
    loop = asyncio.get_running_loop()
    deadline = loop.time() + 10
    while loop.time() < deadline:
        row = store.get_run(run_id)
        if row and row.get("status") in {
            "completed", "failed", "cancelled", "interrupted",
        }:
            break
        await asyncio.sleep(0.02)
    await runtime.shutdown()

    events = store.all_events(session_id)
    terminals = [
        event for event in events
        if event.get("type") in TERMINAL_EVENT_TYPES
        and (event.get("data") or {}).get("run_id") == run_id
    ]
    assert [event["type"] for event in terminals] == ["run.failed"]
    row = store.get_run(run_id)
    assert row is not None and row["status"] == "failed"
    assert calls == ["completed", "failed"]


# ---------------------------------------------------------------------------
# 4) Server-side device trust expires after DEVICE_TRUST_MAX_AGE
# ---------------------------------------------------------------------------


def _lan_manager(clock: list[float]) -> LanShareManager:
    manager = LanShareManager(
        now=lambda: clock[0],
        addresses_provider=lambda: [LAN_IP],
    )
    manager.enable()
    return manager


def _paired_device(manager: LanShareManager):
    session, device = manager.pair_with_code(
        manager.pairing_code,
        device_id=None,
        device_name="Trusted device",
        user_agent="",
        peer_ip="192.168.1.50",
    )
    return session, device


def test_trusted_device_within_window_auto_logs_in_and_state_serializes_timestamp():
    clock = [10_000.0]
    manager = _lan_manager(clock)
    session, device = _paired_device(manager)

    manager.trust_device(device.id, True)
    serialized = manager.state(port=8787, bind_host="0.0.0.0")
    row = next(item for item in serialized["devices"] if item["id"] == device.id)
    assert row["trusted"] is True
    assert row["trusted_at"] == clock[0]

    clock[0] += DEVICE_TRUST_MAX_AGE - 1
    auto = manager.auto_login_trusted(device.id, peer_ip="192.168.1.50")
    assert auto is not None
    restored_session, restored_device = auto
    assert restored_device.id == device.id
    assert restored_device.trusted is True
    assert restored_session.token


def test_trusted_device_beyond_30_days_requires_re_pairing():
    clock = [20_000.0]
    manager = _lan_manager(clock)
    _session, device = _paired_device(manager)
    manager.trust_device(device.id, True)

    clock[0] += DEVICE_TRUST_MAX_AGE + 1
    assert manager.auto_login_trusted(device.id, peer_ip="192.168.1.50") is None
    state = manager.state(port=8787, bind_host="0.0.0.0")
    row = next(item for item in state["devices"] if item["id"] == device.id)
    assert row["trusted"] is False
    assert row["trusted_at"] is None

    # Re-pairing with a fresh code reuses the untrusted record.
    repaired_session, repaired_device = manager.pair_with_code(
        manager.pairing_code,
        device_id=device.id,
        device_name="Re-paired",
        user_agent="",
        peer_ip="192.168.1.50",
    )
    assert repaired_device.id == device.id
    assert repaired_session.token


def test_untrust_clears_timestamp_and_migration_rejects_legacy_trust():
    clock = [30_000.0]
    manager = _lan_manager(clock)
    _session, device = _paired_device(manager)
    manager.trust_device(device.id, True)
    manager.trust_device(device.id, False)
    state = manager.state(port=8787, bind_host="0.0.0.0")
    row = next(item for item in state["devices"] if item["id"] == device.id)
    assert row["trusted"] is False
    assert row["trusted_at"] is None
    assert manager.auto_login_trusted(device.id, peer_ip="192.168.1.50") is None

    # Old serialized records have no trusted_at field at all; treat them as
    # expired instead of granting indefinite trust.
    clock[0] = 40_000.0
    legacy = _Device(
        id=device.id,
        name="Legacy trusted",
        trusted=True,
        created_at=clock[0],
        last_seen=clock[0],
    )
    assert legacy.trusted_at is None
    manager._devices[device.id] = legacy
    assert manager.auto_login_trusted(device.id, peer_ip="192.168.1.50") is None
    migrated = manager._devices[device.id]
    assert migrated.trusted is False
    assert migrated.trusted_at is None
    state = manager.state(port=8787, bind_host="0.0.0.0")
    row = next(item for item in state["devices"] if item["id"] == device.id)
    assert row["trusted"] is False
