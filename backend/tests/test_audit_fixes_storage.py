"""Audit regressions for storage/settings/skills/schema/questions/queue/retention."""

from __future__ import annotations

import asyncio
import json
import os
import threading
import time
import uuid
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from budian_harness.config import Settings
from budian_harness.db import connect
from budian_harness.questions import QuestionError, QuestionManager
from budian_harness.queue import SessionQueue
from budian_harness.retention import gc_uploads
from budian_harness.session_stats import collect_session_stats
from budian_harness.settings_store import (
    FileSecretStore,
    load_basic_settings,
    MemorySecretStore,
    ModelConfig,
    ProviderConfig,
    save_basic_settings,
    SettingsError,
    SettingsStore,
)
from budian_harness.skills import SkillManager
from budian_harness.store import EventStore
from budian_harness.tool_ir import ToolIR
from budian_harness.tool_schema import for_model, moonshot


# ---------------------------------------------------------------------------
# 1. settings_store decode/corruption recovery
# ---------------------------------------------------------------------------


def test_settings_load_invalid_utf8_backs_up_and_recovers(tmp_path):
    path = tmp_path / "settings.json"
    raw = b'\xff\xfe{"providers": []}'
    path.write_bytes(raw)
    store = SettingsStore(path, MemorySecretStore())

    assert store.list_providers() == []
    assert store.recovery_warning
    backups = list(tmp_path.glob("settings.json.corrupt-*"))
    assert len(backups) == 1
    assert backups[0].read_bytes() == raw
    assert store.recovery_backup == backups[0]
    assert not path.exists()


def test_migrate_presets_handles_invalid_utf8_without_raising(tmp_path):
    path = tmp_path / "settings.json"
    path.write_bytes(b"\xff\xfe")
    store = SettingsStore(path, MemorySecretStore())

    assert store.migrate_presets() is False


@pytest.mark.parametrize("version", ["abc", True, None, 1.5])
def test_migrate_presets_invalid_version_returns_false(tmp_path, version):
    path = tmp_path / "settings.json"
    path.write_text(
        json.dumps({"version": version, "providers": []}), encoding="utf-8"
    )
    store = SettingsStore(path, MemorySecretStore())

    assert store.migrate_presets() is False


def test_file_secret_store_invalid_utf8_raises_settings_error(tmp_path):
    path = tmp_path / "secrets.json"
    path.write_bytes(b'{"pk": "\xff"}')
    store = FileSecretStore(path)

    with pytest.raises(SettingsError):
        store.get("pk")


# ---------------------------------------------------------------------------
# 2. upsert_provider validation order vs malformed shapes
# ---------------------------------------------------------------------------


def _provider_body(**overrides):
    body = {
        "id": "prov",
        "name": "Prov",
        "protocol": "openai-chat",
        "base_url": "https://api.example.com/v1",
        "enabled": True,
        "models": [{
            "id": "m1",
            "name": "M1",
            "context": 100_000,
            "efforts": ["low", "high"],
            "default_effort": "high",
        }],
    }
    body.update(overrides)
    return body


def test_upsert_provider_malformed_mapping_returns_settings_error(tmp_path):
    store = SettingsStore(tmp_path / "settings.json", MemorySecretStore())

    bad_efforts = _provider_body(models=[{
        "id": "m1", "name": "M1", "context": 100_000,
        "efforts": None, "default_effort": "high",
    }])
    with pytest.raises(SettingsError):
        store.upsert_provider(bad_efforts)

    bad_model = _provider_body(id="bad-model", models=["not-a-model"])
    with pytest.raises(SettingsError):
        store.upsert_provider(bad_model)

    assert store.list_providers() == []


def test_upsert_provider_providerconfig_with_non_list_models_returns_settings_error(tmp_path):
    store = SettingsStore(tmp_path / "settings.json", MemorySecretStore())
    config = ProviderConfig(
        id="prov", name="Prov", protocol="openai-chat",
        base_url="https://api.example.com/v1", models=None,  # type: ignore[arg-type]
    )
    with pytest.raises(SettingsError):
        store.upsert_provider(config)


def test_upsert_provider_valid_behavior_effort_is_stripped(tmp_path):
    store = SettingsStore(tmp_path / "settings.json", MemorySecretStore())
    config = ProviderConfig(
        id="prov", name="Prov", protocol="openai-chat",
        base_url="https://api.example.com/v1",
        models=[ModelConfig(
            id="m1", name="M1", context=100_000,
            efforts=["low", "ultra"], default_effort="ultra",
        )],
    )
    saved = store.upsert_provider(config)
    assert saved.models[0].efforts == ["low"]
    assert saved.models[0].default_effort == "low"


# ---------------------------------------------------------------------------
# 3b. basic settings lone-surrogate persistence error cleanup
# ---------------------------------------------------------------------------


def test_save_basic_settings_lone_surrogate_cleans_temp_and_raises_settings_error(tmp_path):
    data_dir = tmp_path / "data"

    with pytest.raises(SettingsError):
        save_basic_settings(data_dir, {"custom_instructions": "hello \ud800 world"})

    assert list(data_dir.glob(".basic.json.*.tmp")) == []
    assert not (data_dir / "basic.json").exists()
    assert load_basic_settings(data_dir)["custom_instructions"] == ""


# ---------------------------------------------------------------------------
# 3. session_stats mixed naive/aware timestamps
# ---------------------------------------------------------------------------


def test_session_stats_mixes_naive_and_aware_timestamps(tmp_path):
    events = [
        {"id": "e1", "type": "tool.call", "data": {}, "created_at": "2026-12-13T10:00:00"},
        {"id": "e2", "type": "tool.call", "data": {}, "created_at": "2026-12-13T10:00:03Z"},
    ]
    stats = collect_session_stats(events)
    assert stats["duration_ms"] == 3000


# ---------------------------------------------------------------------------
# 4. store reconcile fallback scope + usage total semantics
# ---------------------------------------------------------------------------


def _seed_sent_row(db_path, session_id, text, row_id):
    conn = connect(db_path)
    try:
        with conn:
            conn.execute(
                "INSERT INTO queue_messages (id, session_id, text, images, status, created_at) "
                "VALUES (?,?,?,?,?,?)",
                (row_id, session_id, text, json.dumps([]), "sent", "2026-01-01T00:00:00Z"),
            )
    finally:
        conn.close()
    return row_id


def _queue_statuses(db_path, session_id):
    conn = connect(db_path)
    try:
        rows = conn.execute(
            "SELECT id, status FROM queue_messages WHERE session_id=?", (session_id,)
        ).fetchall()
    finally:
        conn.close()
    return {row["id"]: row["status"] for row in rows}


def test_reconcile_legacy_sent_row_uses_legacy_message_despite_queue_id_rows(tmp_path):
    store = EventStore(tmp_path / "h.sqlite3")
    sid = store.create_session(title="legacy-mixed")["id"]
    legacy_id = _seed_sent_row(store.db_path, sid, "老消息", "msg_legacy")
    new_id = _seed_sent_row(store.db_path, sid, "新消息", "msg_new")
    store.append_event(sid, "user.message", {"text": "老消息"})
    store.append_event(sid, "user.message", {"text": "新消息", "queue_id": new_id})

    assert store.reconcile_sent_queue() == []
    assert _queue_statuses(store.db_path, sid) == {
        legacy_id: "sent",
        new_id: "sent",
    }


def test_reconcile_does_not_use_queue_id_message_for_text_fallback(tmp_path):
    store = EventStore(tmp_path / "h.sqlite3")
    sid = store.create_session(title="legacy-mixed")["id"]
    lost_id = _seed_sent_row(store.db_path, sid, "同一句话", "msg_lost")
    store.append_event(sid, "user.message", {"text": "同一句话", "queue_id": "q_other"})

    lost = store.reconcile_sent_queue()
    assert [row["id"] for row in lost] == [lost_id]
    assert _queue_statuses(store.db_path, sid)[lost_id] == "failed"


def test_session_stats_and_store_agree_on_usage_total(tmp_path):
    store = EventStore(tmp_path / "h.sqlite3")
    sid = store.create_session(title="usage")["id"]
    usage_rows = [
        ("r1", 1, {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 99}),
        ("r2", 1, {"total_tokens": 42}),
        ("r3", 1, {"total_tokens": 4.0, "prompt_tokens": 1, "completion_tokens": 1}),
    ]
    for run_id, step, usage in usage_rows:
        store.append_event(sid, "assistant.message", {
            "run_id": run_id, "step": step, "usage": usage,
        })

    stats = collect_session_stats(store.all_events(sid))
    local = store.local_token_usage()

    assert local["total_tokens"] == 99 + 42 + 2
    assert stats["total_tokens"] == local["total_tokens"]
    assert stats["input_tokens"] == 10 + 0 + 1
    assert stats["output_tokens"] == 5 + 0 + 1


def test_session_stats_total_only_run_usage_keeps_step_breakdown(tmp_path):
    stats = collect_session_stats([
        {"id": "a", "type": "assistant.message", "created_at": "2026-12-13T10:00:00Z",
         "data": {"run_id": "r", "step": 1,
                  "usage": {"prompt_tokens": 10, "completion_tokens": 2}}},
        {"id": "b", "type": "run.completed", "created_at": "2026-12-13T10:00:01Z",
         "data": {"run_id": "r", "duration_ms": 1000, "usage": {"total_tokens": 12}}},
    ])
    assert stats["total_tokens"] == 12
    assert stats["input_tokens"] == 10
    assert stats["output_tokens"] == 2


def test_session_stats_step_usage_matches_store_local_usage(tmp_path):
    store = EventStore(tmp_path / "h.sqlite3")
    sid = store.create_session(title="aligned")["id"]

    def append(run_id, step, usage):
        data = {"usage": usage}
        if run_id is not None:
            data["run_id"] = run_id
        if step is not None:
            data["step"] = step
        store.append_event(sid, "assistant.message", data)

    append("r1", 1, {"prompt_tokens": 10, "completion_tokens": 2})
    append("r2", 1, {"total_tokens": 99, "prompt_tokens": 20, "completion_tokens": 3})
    append("r_mock", 1, {
        "prompt_tokens": 50,
        "completion_tokens": 5,
        "billing_source": "mock",
    })
    append("r_nostep", None, {"prompt_tokens": 5, "completion_tokens": 5})
    append(None, 1, {"prompt_tokens": 5, "completion_tokens": 5})
    append("r_spell", 1, {"input_tokens": 7, "output_tokens": 8})
    append("r_float", 1, {
        "total_tokens": 4.0,
        "prompt_tokens": 4,
        "completion_tokens": 5,
    })
    # 显式 total 先到，后面的 fallback 不能覆盖它。
    append("r_dup", 1, {
        "total_tokens": 11,
        "prompt_tokens": 7,
        "completion_tokens": 1,
    })
    append("r_dup", 1, {"prompt_tokens": 999, "completion_tokens": 999})
    # fallback 先到，后面的显式 total 必须替换它。
    append("r_swap", 1, {"prompt_tokens": 3, "completion_tokens": 2})
    append("r_swap", 1, {
        "total_tokens": 8,
        "prompt_tokens": 4,
        "completion_tokens": 4,
    })

    stats = collect_session_stats(store.all_events(sid))
    local = store.local_token_usage()

    assert local == {"total_tokens": 139, "counted_steps": 5}
    assert stats["total_tokens"] == local["total_tokens"] == 139
    assert stats["input_tokens"] == 45
    assert stats["output_tokens"] == 15


def test_session_stats_ignores_mock_and_unspelled_run_usage():
    mock_run = collect_session_stats([
        {"id": "e1", "type": "run.started", "data": {"run_id": "r1"},
         "created_at": "2026-12-13T10:00:00Z"},
        {"id": "e2", "type": "assistant.message",
         "data": {"run_id": "r1", "step": 1,
                  "usage": {"prompt_tokens": 10, "completion_tokens": 2}},
         "created_at": "2026-12-13T10:00:01Z"},
        {"id": "e3", "type": "run.completed",
         "data": {"run_id": "r1", "duration_ms": 1000,
                  "usage": {"prompt_tokens": 999, "completion_tokens": 999,
                            "billing_source": "mock"}},
         "created_at": "2026-12-13T10:00:02Z"},
    ])
    assert mock_run["total_tokens"] == 12
    assert mock_run["input_tokens"] == 10
    assert mock_run["output_tokens"] == 2

    unspelled = collect_session_stats([
        {"id": "e1", "type": "run.completed",
         "data": {"run_id": "r2", "duration_ms": 1000,
                  "usage": {"input_tokens": 10, "output_tokens": 5}},
         "created_at": "2026-12-13T10:00:00Z"},
    ])
    assert unspelled["total_tokens"] == 0
    assert unspelled["input_tokens"] == 0
    assert unspelled["output_tokens"] == 0


# ---------------------------------------------------------------------------
# 5. skills locking / atomic swap / fsync / rollback / recovery
# ---------------------------------------------------------------------------


def _skill_text(name: str, description: str, body: str) -> str:
    return f"---\nname: {name}\ndescription: {description}\n---\n\n{body}\n"


def test_skills_concurrent_install_uninstall_stays_consistent(tmp_path):
    data_dir = tmp_path / "data"
    source_a = tmp_path / "a.md"
    source_b = tmp_path / "b.md"
    source_a.write_text(_skill_text("demo-skill", "First.", "Body A"), encoding="utf-8")
    source_b.write_text(_skill_text("demo-skill", "Second.", "Body B"), encoding="utf-8")
    manager_a = SkillManager(data_dir)
    manager_b = SkillManager(data_dir)
    manager_a.install_markdown(source_a)

    errors: list[BaseException] = []
    barrier = threading.Barrier(5)

    def worker(index: int) -> None:
        try:
            barrier.wait()
            for step in range(8):
                if (index + step) % 3 == 0:
                    manager_b.uninstall("demo-skill")
                else:
                    manager_a.install_markdown(source_a if (index + step) % 2 else source_b)
                skill = manager_b.get_skill("demo-skill")
                if skill is not None:
                    assert skill["name"] == "demo-skill"
                    assert skill["description"] in {"First.", "Second."}
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(5)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert errors == []
    skills_dir = data_dir / "skills"
    assert [p.name for p in skills_dir.iterdir() if p.name.startswith((".install-", ".trash-", ".backup-"))] == []
    skill = manager_a.get_skill("demo-skill")
    if skill is not None:
        assert skill["name"] == "demo-skill"


def test_skills_swap_failure_rolls_back_and_cleans_staging(tmp_path, monkeypatch):
    manager = SkillManager(tmp_path)
    source = tmp_path / "SKILL.md"
    source.write_text(_skill_text("demo-skill", "Old.", "Old body"), encoding="utf-8")
    manager.install_markdown(source)
    replacement = tmp_path / "replacement.md"
    replacement.write_text(_skill_text("demo-skill", "New.", "New body"), encoding="utf-8")

    real_rename = Path.rename

    def failing_rename(self, target):
        if self.name.startswith(".install-") and Path(target).name == "demo-skill":
            raise OSError("simulated swap failure")
        return real_rename(self, target)

    monkeypatch.setattr(Path, "rename", failing_rename)
    with pytest.raises(OSError):
        manager.install_markdown(replacement)

    skill = manager.get_skill("demo-skill")
    assert skill is not None
    assert skill["description"] == "Old."
    hidden = [p.name for p in (tmp_path / "skills").iterdir() if p.name.startswith(".")]
    assert hidden == []


def test_skills_install_fsync_failure_keeps_old_version(tmp_path, monkeypatch):
    manager = SkillManager(tmp_path)
    source = tmp_path / "SKILL.md"
    source.write_text(_skill_text("demo-skill", "Old.", "Old body"), encoding="utf-8")
    manager.install_markdown(source)
    replacement = tmp_path / "replacement.md"
    replacement.write_text(_skill_text("demo-skill", "New.", "New body"), encoding="utf-8")

    def failing_fsync(fd):
        raise OSError("simulated disk error")

    monkeypatch.setattr(os, "fsync", failing_fsync)
    with pytest.raises(OSError):
        manager.install_markdown(replacement)

    skill = manager.get_skill("demo-skill")
    assert skill is not None and skill["description"] == "Old."
    assert [p.name for p in (tmp_path / "skills").iterdir() if p.name.startswith(".")] == []


def test_skills_init_recovers_orphaned_backup_and_cleans_leftovers(tmp_path):
    source = tmp_path / "SKILL.md"
    source.write_text(_skill_text("demo-skill", "Kept.", "Kept body"), encoding="utf-8")
    manager = SkillManager(tmp_path)
    manager.install_markdown(source)
    skills_dir = tmp_path / "skills"
    backup = skills_dir / f".backup-demo-skill-{uuid.uuid4().hex}"
    (skills_dir / "demo-skill").rename(backup)
    (skills_dir / f".install-{uuid.uuid4().hex}").mkdir()
    (skills_dir / f".trash-old-{uuid.uuid4().hex}").mkdir()

    recovered = SkillManager(tmp_path)

    skill = recovered.get_skill("demo-skill")
    assert skill is not None and skill["description"] == "Kept."
    assert not backup.exists()
    assert [p.name for p in skills_dir.iterdir() if p.name.startswith(".")] == []


# ---------------------------------------------------------------------------
# 6. moonshot explicit type:null
# ---------------------------------------------------------------------------


def test_moonshot_explicit_null_type_does_not_override_inferred_type():
    schema = {
        "type": "object",
        "properties": {
            "kind": {"type": None, "enum": ["a", "b"]},
            "nullable": {"type": None, "enum": [None, "a"]},
            "mixed": {"type": None, "enum": ["a", 1]},
            "plain": {"type": "string", "enum": ["x"]},
        },
    }
    out = moonshot(schema)
    props = out["properties"]
    assert props["kind"] == {"type": "string", "enum": ["a", "b"]}
    assert props["nullable"] == {"type": ["string", "null"], "enum": [None, "a"]}
    assert "type" not in props["mixed"]
    assert props["plain"] == {"type": "string", "enum": ["x"]}
    assert "type" not in moonshot({"type": None})


def test_moonshot_explicit_null_type_via_model_selector_and_other_provider():
    schema = {"type": "object", "properties": {"k": {"type": None, "enum": ["a"]}}}
    assert for_model(schema, "moonshotai/kimi-k3")["properties"]["k"]["type"] == "string"
    passthrough = for_model(
        {"type": "object", "properties": {"k": {"type": "string", "enum": ["a"]}}},
        "gpt-6",
    )
    assert passthrough["properties"]["k"] == {"type": "string", "enum": ["a"]}


# ---------------------------------------------------------------------------
# 7. tool_ir XML attribute escaping and CDATA splitting
# ---------------------------------------------------------------------------


def test_tool_ir_xml_escapes_attributes_and_splits_cdata():
    ir = ToolIR(
        name='tool"<&\'',
        description="desc & <x>",
        parameters={
            "type": "object",
            "properties": {"x": {"type": "string", "default": "a]]>b"}},
        },
        read_only=True,
        sensitive=True,
    )
    xml = ir.as_xml()
    assert "]]]]><![CDATA[>" in xml

    root = ET.fromstring(xml)
    assert root.attrib["name"] == ir.name
    assert root.attrib["read_only"] == "true"
    assert root.attrib["sensitive"] == "true"
    assert root.findtext("description") == "desc & <x>"
    parameters = json.loads(root.findtext("parameters") or "{}")
    assert parameters["properties"]["x"]["default"] == "a]]>b"


def test_tool_ir_xml_safe_input_bytes_unchanged():
    ir = ToolIR(name="read_file", description="读取文件",
                parameters={"type": "object", "properties": {}}, read_only=True)
    expected = (
        '<tool name="read_file" read_only="true" sensitive="false">\n'
        "  <description>读取文件</description>\n"
        '  <parameters><![CDATA[{"type": "object", "properties": {}}]]></parameters>\n'
        "</tool>"
    )
    assert ir.as_xml() == expected


# ---------------------------------------------------------------------------
# 8. questions validation / ordering / failure cleanup / cancel terminal events
# ---------------------------------------------------------------------------


def _question_manager(timeout: float = 5):
    events: list[dict] = []

    def emit(session_id, event_type, data):
        events.append({"session_id": session_id, "type": event_type, "data": data})

    return QuestionManager(emit=emit, timeout=timeout), events


@pytest.mark.parametrize("questions", [
    [{"question": "q", "options": []}],
    [{"question": "q"}],
    [{"question": "q", "options": [], "allow_custom": False}],
])
def test_questions_reject_unanswerable_spec_without_pending(questions):
    manager, events = _question_manager()
    with pytest.raises(QuestionError):
        manager.create("s", "r", questions)
    assert manager.pending() == []
    assert events == []


async def test_questions_ask_rejects_unanswerable_spec():
    manager, events = _question_manager(timeout=0.01)
    with pytest.raises(QuestionError):
        await manager.ask("s", "r", [{"question": "q", "options": []}])
    assert manager.pending() == []
    assert events == []


def test_questions_cancel_run_emits_terminal_event_for_nonblocking():
    manager, events = _question_manager()
    payload = manager.create("s", "r", [{
        "question": "q", "options": [], "allow_custom": True,
    }])
    assert len(manager.pending()) == 1
    manager.cancel_run("r")
    assert manager.pending() == []
    assert [e["type"] for e in events] == ["question.asked", "question.timeout"]
    timeout = events[-1]["data"]
    assert timeout["reason"] == "cancelled"
    assert timeout["question_id"] == payload["question_id"]
    assert timeout["session_id"] == "s" and timeout["run_id"] == "r"
    # 已取消的问题不能再被回答。
    assert manager.answer(payload["question_id"], [
        {"question_id": "q1", "choice": "", "custom_text": "x"},
    ]) is False


async def test_questions_ask_handles_synchronous_answer_during_emit():
    events: list[dict] = []
    holder: dict = {}

    def emit(session_id, event_type, data):
        events.append({"type": event_type, "data": data})
        if event_type == "question.asked":
            holder["answered"] = holder["manager"].answer(
                data["question_id"], [{"question_id": "q1", "choice": "A"}]
            )

    manager = QuestionManager(emit=emit, timeout=5)
    holder["manager"] = manager
    result = await asyncio.wait_for(manager.ask("s", "r", [{
        "question": "Q", "options": [{"label": "A"}, {"label": "B"}],
    }]), timeout=1)
    assert holder["answered"] is True
    assert result["status"] == "answered"
    assert result["answers"] == [{"question_id": "q1", "choice": "A"}]
    assert [e["type"] for e in events] == ["question.asked", "question.answered"]
    assert manager.pending() == []


async def test_questions_ask_handles_synchronous_cancel_during_emit():
    events: list[dict] = []
    holder: dict = {}

    def emit(session_id, event_type, data):
        events.append({"type": event_type, "data": data})
        if event_type == "question.asked":
            holder["manager"].cancel_run(data["run_id"])

    manager = QuestionManager(emit=emit, timeout=5)
    holder["manager"] = manager
    result = await asyncio.wait_for(manager.ask("s", "r", [{
        "question": "Q", "options": [{"label": "A"}],
    }]), timeout=1)
    assert result["status"] == "timeout"
    assert [e["type"] for e in events] == ["question.asked", "question.timeout"]
    assert events[-1]["data"]["reason"] == "cancelled"
    assert manager.pending() == []


async def test_questions_timeout_race_with_cancel_run_emits_single_timeout(monkeypatch):
    events: list[dict] = []

    def emit(session_id, event_type, data):
        events.append({"type": event_type, "data": data})

    manager = QuestionManager(emit=emit, timeout=5)

    async def racing_timeout(future, timeout):
        # 模拟 wait_for 超时已取消 future 后，cancel_run 在 ask 恢复前先运行。
        future.cancel()
        manager.cancel_run("r")
        raise asyncio.TimeoutError

    monkeypatch.setattr(
        "budian_harness.questions.asyncio.wait_for", racing_timeout
    )
    result = await manager.ask("s", "r", [{
        "question": "Q", "options": [{"label": "A"}],
    }])

    assert result["status"] == "timeout"
    assert [event["type"] for event in events] == [
        "question.asked",
        "question.timeout",
    ]
    assert events[-1]["data"]["reason"] == "cancelled"
    assert manager.pending() == []


async def test_questions_emit_failures_clean_state():
    def broken_emit(session_id, event_type, data):
        raise RuntimeError(f"emit failed: {event_type}")

    manager = QuestionManager(emit=broken_emit, timeout=5)
    with pytest.raises(RuntimeError):
        manager.create("s", "r1", [{"question": "q", "options": [{"label": "A"}]}])
    assert manager.pending() == []

    with pytest.raises(RuntimeError):
        await manager.ask("s", "r2", [{"question": "q", "options": [{"label": "A"}]}])
    assert manager.pending() == []
    # 清理彻底后 cancel_run 不应再触发任何 emit 异常。
    manager.cancel_run("r1")
    manager.cancel_run("r2")


async def test_questions_answer_emit_failure_cleans_state_and_resolves_future():
    events: list[str] = []

    def emit(session_id, event_type, data):
        events.append(event_type)
        if event_type == "question.answered":
            raise RuntimeError("emit failed")

    manager = QuestionManager(emit=emit, timeout=5)
    task = asyncio.create_task(manager.ask("s", "r", [{
        "question": "q", "options": [{"label": "A"}],
    }]))
    for _ in range(100):
        pending = manager.pending()
        if pending:
            break
        await asyncio.sleep(0)
    question_id = pending[0]["question_id"]

    with pytest.raises(RuntimeError):
        manager.answer(question_id, [{"question_id": "q1", "choice": "A"}])

    assert manager.pending() == []
    result = await asyncio.wait_for(task, timeout=1)
    assert result["status"] == "answered"
    assert manager.answer(question_id, [{"question_id": "q1", "choice": "A"}]) is False


async def test_questions_timeout_emits_single_terminal_event():
    manager, events = _question_manager(timeout=0.01)
    result = await asyncio.wait_for(manager.ask("s", "r", [{
        "question": "q", "options": [{"label": "A"}],
    }]), timeout=1)
    assert result["status"] == "timeout"
    assert [e["type"] for e in events] == ["question.asked", "question.timeout"]
    assert events[-1]["data"]["reason"] == "timeout"
    assert manager.pending() == []


# ---------------------------------------------------------------------------
# 9. in-memory SessionQueue snapshot image isolation
# ---------------------------------------------------------------------------


def test_session_queue_snapshots_do_not_share_mutable_images():
    queue = SessionQueue()
    source_images = ["a.png"]
    created = queue.enqueue("hello", images=source_images)
    source_images.append("caller.png")
    assert created.images == ["a.png"]

    created.images.append("mutated.png")
    assert queue.peek().images == ["a.png"]

    popped = queue.pop_next()
    assert popped is not None and popped.images == ["a.png"]
    popped.images.append("popped-mutation.png")
    listed = queue.list()
    assert [item.images for item in listed] == [["a.png"]]
    assert [item.id for item in listed] == [popped.id]
    assert queue.peek() is None
    listed[0].images.append("list-mutation.png")
    assert queue.list()[0].images == ["a.png"]


def test_session_queue_second_message_snapshot_isolated_from_first():
    queue = SessionQueue()
    first = queue.enqueue("one", images=["1.png"])
    second = queue.enqueue("two", images=["2.png"])
    assert first.images == ["1.png"] and second.images == ["2.png"]
    first.images.append("x.png")
    assert [m.images for m in queue.list()] == [["1.png"], ["2.png"]]
    assert queue.peek().id == first.id


# ---------------------------------------------------------------------------
# 10. retention includes tool.result images and user.message mentions
# ---------------------------------------------------------------------------


def test_retention_keeps_tool_result_images_and_mention_paths(tmp_path):
    settings = Settings(
        data_dir=tmp_path / "data",
        provider="mock",
        serve_ui=False,
        upload_retention_days=7,
    )
    uploads = settings.data_dir / "uploads"
    uploads.mkdir(parents=True, exist_ok=True)
    store = EventStore(settings.db_path)
    session_id = store.create_session(title="retention-shapes")["id"]

    tool_image = uploads / "tool.png"
    mentioned = uploads / "mention.txt"
    user_image = uploads / "user.png"
    for path in (tool_image, mentioned, user_image):
        path.write_bytes(b"x")
        old = time.time() - 30 * 86400
        os.utime(path, (old, old))

    store.append_event(session_id, "user.message", {
        "text": "look at these",
        "images": [str(user_image)],
        "mentions": [
            {"kind": "file", "name": "mention.txt", "path": str(mentioned)},
        ],
    })
    store.append_event(session_id, "tool.result", {
        "tool_call_id": "call_1",
        "content": "image",
        "images": [str(tool_image)],
    })

    result = gc_uploads(store, settings)
    assert result == {"deleted": 0, "freed_bytes": 0}
    assert tool_image.exists() and mentioned.exists() and user_image.exists()
