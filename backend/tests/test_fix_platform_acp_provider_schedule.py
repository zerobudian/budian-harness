from __future__ import annotations

import datetime as dt
import json
import types
import zipfile
from pathlib import Path

import httpx
import pytest

from budian_harness.acp import (
    MAX_TURN_META_EVENTS,
    MAX_TURN_META_STRING_CHARS,
    AcpServer,
    SessionBridge,
    _bounded_turn_events,
    build_runtime,
)
from budian_harness.config import Settings
from budian_harness.providers.base import (
    ChatRequest,
    Message,
    ProviderError,
)
from budian_harness.providers.catalog import (
    ModelCatalog,
    _cache_key_for,
    preset_models,
)
from budian_harness.providers.opencode_go import OpenCodeGoProvider
from budian_harness.providers.retry import RetryingProvider
from budian_harness.schedules import (
    ScheduleError,
    ScheduleRunner,
    disable_schedules_for_session,
    next_occurrence,
    parse_at_time,
    parse_days,
    parse_every_hours,
    parse_interval,
    parse_minute,
)
from budian_harness.settings_store import (
    MemorySecretStore,
    ModelConfig,
    ProviderConfig,
    SettingsStore,
)
from budian_harness.skills import SkillError, SkillManager
from budian_harness.store import EventStore


def _skill_markdown(name: str = "fix-skill") -> str:
    return f"---\nname: {name}\ndescription: Fix test skill.\n---\n\nBody.\n"


class _FakeCatalog:
    def __init__(self, models, source: str) -> None:
        self.models = models
        self.source = source
        self.calls = 0

    async def list_models(self, *, api_key, force=False):
        self.calls += 1
        return self.models, self.source


def _go_provider(catalog) -> OpenCodeGoProvider:
    provider = OpenCodeGoProvider(
        api_key="sk-test",
        base_url="https://opencode.ai/inference/go",
        user_agent="test",
        timeout=1,
    )
    provider.catalog = catalog
    return provider


async def _stream_error(provider, model: str) -> ProviderError:
    request = ChatRequest(
        model=model,
        messages=[Message(role="user", content="hi")],
        session_id="ses_test",
    )
    try:
        async for _chunk in provider.stream(request):
            pass
    except ProviderError as exc:
        return exc
    raise AssertionError("expected ProviderError")


@pytest.mark.asyncio
async def test_m18_preset_fallback_missing_live_model_is_retryable():
    catalog = _FakeCatalog(preset_models(), "preset-fallback")
    retrying = RetryingProvider(
        _go_provider(catalog), attempts=3, delay=0
    )
    error = await _stream_error(retrying, "new-live-only-model")

    assert error.retryable is True
    assert catalog.calls == 3


@pytest.mark.asyncio
async def test_m18_live_catalog_missing_model_is_not_retryable():
    catalog = _FakeCatalog(preset_models(), "live")
    retrying = RetryingProvider(
        _go_provider(catalog), attempts=3, delay=0
    )
    error = await _stream_error(retrying, "no-such-model")

    assert error.retryable is False
    assert catalog.calls == 1


@pytest.mark.asyncio
async def test_m18_catalog_retains_last_successful_metadata_on_failure(
    monkeypatch,
):
    class FailingClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def get(self, *args, **kwargs):
            raise httpx.ConnectError("offline")

    monkeypatch.setattr(httpx, "AsyncClient", FailingClient)
    catalog = ModelCatalog(
        base_url="https://opencode.ai/inference/go", user_agent="test"
    )
    cached = [{"id": "live-only-model", "source": "live"}]
    catalog._cache.store(_cache_key_for("sk-test"), cached, 0.0)

    models, source = await catalog.list_models(api_key="sk-test", force=True)

    assert source == "stale-live"
    assert [item["id"] for item in models] == ["live-only-model"]

    fresh = ModelCatalog(
        base_url="https://opencode.ai/inference/go", user_agent="test"
    )
    fallback_models, fallback_source = await fresh.list_models(
        api_key="sk-test", force=True
    )
    assert fallback_source == "preset-fallback"
    assert {item["id"] for item in preset_models()} <= {
        item["id"] for item in fallback_models
    }


class _FakeRuntime:
    def __init__(self) -> None:
        self.started: list[tuple[str, str]] = []
        self.queued: list[tuple[str, str]] = []

    async def start_run(self, session_id: str, *, text: str, **kwargs):
        self.started.append((session_id, text))
        return {"run": {"id": "run_fake"}}

    def enqueue_message(self, session_id: str, *, text: str, **kwargs):
        self.queued.append((session_id, text))
        return {"queued": True}


def _bound_schedule(store: EventStore, session_id: str, **overrides):
    values = {
        "title": "bound",
        "prompt": "ping",
        "kind": "interval",
        "interval_seconds": 600,
        "next_run_at": "2026-01-01T00:00:00+00:00",
        "session_id": session_id,
    }
    values.update(overrides)
    return store.create_schedule(**values)


@pytest.mark.asyncio
async def test_m19_archived_and_missing_sessions_do_not_fire(tmp_path):
    store = EventStore(tmp_path / "events.sqlite3")
    runtime = _FakeRuntime()
    runner = ScheduleRunner(store, runtime)
    now = dt.datetime(2026, 1, 2, tzinfo=dt.timezone.utc)

    archived = store.create_session(title="archived", workspace=str(tmp_path))
    store.update_session(archived["id"], archived=True)
    archived_schedule = _bound_schedule(
        store, archived["id"], workspace=str(tmp_path)
    )
    result = await runner.fire(
        store.get_schedule(archived_schedule["id"]), now
    )
    assert result["skipped"] == "session_archived"
    assert store.get_schedule(archived_schedule["id"])["enabled"] == 0
    assert runtime.started == []
    assert not any(
        event["type"] == "schedule.fired"
        for event in store.list_events(archived["id"])
    )

    missing_schedule = _bound_schedule(store, "ses_missing")
    before_sessions = [item["id"] for item in store.list_sessions()]
    result = await runner.fire(
        store.get_schedule(missing_schedule["id"]), now
    )
    assert result["skipped"] == "session_not_found"
    assert store.get_schedule(missing_schedule["id"])["enabled"] == 0
    assert [item["id"] for item in store.list_sessions()] == before_sessions
    assert runtime.started == []

    session = store.create_session(title="ws", workspace=str(tmp_path / "a"))
    mismatched = _bound_schedule(
        store, session["id"], workspace=str(tmp_path / "b")
    )
    result = await runner.fire(store.get_schedule(mismatched["id"]), now)
    assert result["skipped"] == "workspace_mismatch"
    assert store.get_schedule(mismatched["id"])["enabled"] == 0
    assert runtime.started == []


@pytest.mark.asyncio
async def test_m19_acp_delete_cascades_schedule_disable_and_forget(tmp_path):
    store = EventStore(tmp_path / "events.sqlite3")
    session = store.create_session(title="delete me", workspace=str(tmp_path))
    first = _bound_schedule(store, session["id"], workspace=str(tmp_path))
    second = _bound_schedule(
        store, session["id"], title="second", workspace=str(tmp_path)
    )
    forgot: list[str] = []
    server = object.__new__(AcpServer)
    server.store = store
    server._bridges = {}
    server.runtime = types.SimpleNamespace(
        forget_session=lambda sid: forgot.append(sid) or True
    )

    await server._delete_session({"sessionId": session["id"]})

    assert store.get_session(session["id"])["archived"] == 1
    assert store.get_schedule(first["id"])["enabled"] == 0
    assert store.get_schedule(second["id"])["enabled"] == 0
    assert forgot == [session["id"]]
    assert disable_schedules_for_session(store, session["id"]) == 0
    assert store.get_schedule(first["id"])["enabled"] == 0


class _FakePermissions:
    timeout = 30.0

    def __init__(self) -> None:
        self.resolved: list[tuple[str, str]] = []

    def resolve(self, approval_id: str, decision: str) -> bool:
        self.resolved.append((approval_id, decision))
        return True


class _PermissionServer:
    def __init__(self, option_id: str) -> None:
        self.option_id = option_id
        self.requests: list[tuple[str, dict]] = []
        self.updates: list[dict] = []

    async def request_client(self, method, params, *, timeout=None):
        self.requests.append((method, params))
        return {
            "outcome": {
                "outcome": "selected",
                "optionId": self.option_id,
            }
        }

    async def send_notification(self, method, params):
        self.updates.append({"method": method, "params": params})


def _permission_bridge(option_id: str):
    permissions = _FakePermissions()
    server = _PermissionServer(option_id)
    bridge = object.__new__(SessionBridge)
    bridge.session_id = "s1"
    bridge.server = server
    bridge.runtime = types.SimpleNamespace(permissions=permissions)
    bridge._tool_meta = {}
    return bridge, permissions, server


@pytest.mark.asyncio
async def test_l13_rememberable_false_filters_allow_always_and_reports():
    bridge, permissions, server = _permission_bridge("allow_always")
    await bridge._ask_permission(
        "apr1",
        "run1",
        "shell",
        "call1",
        ["allow", "allow_always", "deny"],
        rememberable=False,
        rememberable_reason="本次调用不能保存为规则",
    )

    options = server.requests[0][1]["options"]
    assert [item["optionId"] for item in options] == ["allow", "deny"]
    assert permissions.resolved == [("apr1", "allow_always")]
    assert any(
        "本次调用不能保存为规则" in update["params"]["update"]["content"]["text"]
        for update in server.updates
    )


@pytest.mark.asyncio
async def test_l13_rememberable_true_keeps_allow_always():
    bridge, permissions, server = _permission_bridge("allow_always")
    await bridge._ask_permission(
        "apr2",
        "run2",
        "write_file",
        "call2",
        ["allow", "allow_always", "deny"],
        rememberable=True,
    )

    options = server.requests[0][1]["options"]
    assert [item["optionId"] for item in options] == [
        "allow",
        "allow_always",
        "deny",
    ]
    assert permissions.resolved == [("apr2", "allow_always")]
    assert not any(
        "未能记住" in update["params"]["update"]["content"]["text"]
        for update in server.updates
    )


def _directory_zip(path: Path, *, directories: int, body: bytes = b"") -> Path:
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("SKILL.md", _skill_markdown())
        for index in range(directories):
            archive.writestr(f"dir-{index}/", body)
    return path


def test_l14_zip_directory_entries_count_toward_entry_limit(tmp_path):
    manager = SkillManager(tmp_path, max_files=100)
    archive = _directory_zip(
        tmp_path / "dirs.zip", directories=150
    )

    with pytest.raises(SkillError, match="more than 100 files"):
        manager.install_zip(archive)
    assert manager.list_skills() == []
    assert not list((tmp_path / "skills").glob(".install-*"))


def test_l14_zip_directory_entries_count_toward_expanded_size(tmp_path):
    manager = SkillManager(tmp_path, max_zip_bytes=10_000)
    archive = _directory_zip(
        tmp_path / "dir-bomb.zip",
        directories=4,
        body=b"x" * 4_000,
    )

    with pytest.raises(SkillError, match="expands beyond"):
        manager.install_zip(archive)
    assert manager.list_skills() == []


@pytest.mark.parametrize(
    ("parser", "value"),
    [
        (parse_days, "²"),
        (parse_days, "١"),
        (parse_every_hours, "²"),
        (parse_every_hours, "١"),
        (parse_minute, "²"),
        (parse_minute, "١"),
        (parse_at_time, "٠٨:٣٠"),
        (parse_interval, "²"),
        (parse_interval, "١h"),
    ],
)
def test_l15_unicode_digits_raise_schedule_error(parser, value):
    with pytest.raises(ScheduleError):
        parser(value)


def test_l15_next_occurrence_ignores_bad_days_without_raw_value_error():
    after = dt.datetime(2026, 1, 1, 0, 0, tzinfo=dt.timezone.utc)
    result = next_occurrence(
        {"kind": "daily", "at_time": "08:00", "days": "²,1"},
        after,
    )
    assert result > after


def _model(model_id: str, **overrides) -> ModelConfig:
    values = {
        "id": model_id,
        "name": f"{model_id} keyless",
        "context": 100_000,
        "output": 8_192,
        "image": False,
        "native_search": True,
        "efforts": ["low", "high"],
        "default_effort": "high",
    }
    values.update(overrides)
    return ModelConfig(**values)


def _provider(
    provider_id: str,
    *,
    base_url: str,
    models: list[ModelConfig],
    api_key_ref: str | None,
) -> ProviderConfig:
    return ProviderConfig(
        id=provider_id,
        name=provider_id,
        protocol="openai-chat",
        base_url=base_url,
        enabled=True,
        models=models,
        api_key_ref=api_key_ref,
    )


@pytest.mark.asyncio
async def test_l16_acp_router_metadata_uses_preferred_routes(tmp_path):
    data_dir = tmp_path / "data"
    secrets = MemorySecretStore()
    secrets.set("provider-keyed", "sk-keyed")
    keyless = _provider(
        "deepseek",
        base_url="https://api.deepseek.com",
        api_key_ref=None,
        models=[
            _model(
                "deepseek-flash",
                context=100_000,
                native_search=True,
            )
        ],
    )
    keyed = _provider(
        "provider-keyed",
        base_url="https://keyed.example.com/v1",
        api_key_ref="provider-keyed",
        models=[
            _model(
                "deepseek-flash",
                name="keyed name",
                context=200_000,
                native_search=False,
                efforts=["low", "max"],
                default_effort="max",
            )
        ],
    )
    path = data_dir / "settings.json"
    path.parent.mkdir(parents=True)
    SettingsStore(path, secrets).save([keyless, keyed])
    settings = Settings(
        data_dir=data_dir, provider="router", serve_ui=False
    )

    runtime, _store, router, models = build_runtime(settings)
    try:
        assert runtime.model_contexts["deepseek-flash"] == 200_000
        assert runtime.server_tool_models == set()
        entry = next(
            item for item in models if item["id"] == "deepseek-flash"
        )
        assert entry["name"] == "keyed name"
        assert {"low", "max"} <= set(entry["efforts"])
        assert "high" not in entry["efforts"]
        assert entry["default_effort"] == "max"
    finally:
        await router.aclose()


def test_h8_acp_turn_meta_bounds_events_and_long_strings():
    events = [
        {
            "schemaVersion": 1,
            "sequence": index,
            "type": "item.updated",
            "data": {
                "itemId": "msg_1",
                "itemType": "assistant_message",
                "text": "x" * 50_000,
            },
        }
        for index in range(1, 1001)
    ]
    events.append({
        "schemaVersion": 1,
        "sequence": 1001,
        "type": "turn.completed",
        "data": {"status": "completed"},
    })
    projection = types.SimpleNamespace(
        schema_version=1,
        turn_id="turn_fix",
        sequence=1001,
        runs=["run_1"],
        events=events,
    )
    bridge = object.__new__(SessionBridge)
    meta = bridge._turn_meta(
        projection, status="completed", usage={"total_tokens": 3}
    )

    assert len(meta["events"]) <= MAX_TURN_META_EVENTS
    assert meta["events"][-1]["type"] == "turn.completed"
    assert meta["eventsTotal"] == 1001
    assert meta["eventsOmitted"] > 0
    assert meta["omittedEventTypes"]
    assert len(
        json.dumps(meta, ensure_ascii=False, separators=(",", ":"))
    ) < 210_000
    for event in meta["events"]:
        text = event.get("data", {}).get("text")
        if isinstance(text, str):
            assert len(text) <= MAX_TURN_META_STRING_CHARS + 30

    bounded, omitted, total = _bounded_turn_events(events)
    assert total == 1001
    assert omitted
    assert bounded[-1]["type"] == "turn.completed"
