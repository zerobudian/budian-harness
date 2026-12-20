"""Duplicate providers serving the same model: prefer the keyed provider.

Live user config lists the built-in keyless defaults (``deepseek`` /
``opencode-go``) before user-added keyed providers that serve the same model
ids.  Picking the first enabled provider routed runs to the keyless default and
failed with "has no API key reference configured".  Resolution priority is:

1. non-empty ``api_key_ref`` whose secret is retrievable (truthy);
2. non-empty ``api_key_ref`` (a missing/blank secret still raises the regular
   "API key ... is not configured" error instead of silently going keyless);
3. first match in configuration order.
"""
from __future__ import annotations

import asyncio
import copy
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from budian_harness.app import create_app
from budian_harness.config import Settings
from budian_harness.providers.base import Chunk
from budian_harness.providers.mock import MockProvider
from budian_harness.providers.openai_chat import OpenAIChatProvider
from budian_harness.providers.openai_responses import OpenAIResponsesProvider
from budian_harness.providers.opencode_go import OpenCodeGoProvider
from budian_harness.providers.router import (
    ProviderRouter,
    Route,
    RouterError,
    preferred_model_provider,
    preferred_model_routes,
)
from budian_harness.runtime import Runtime
from budian_harness.settings_store import (
    MemorySecretStore,
    ModelConfig,
    ProviderConfig,
    SettingsStore,
    default_settings,
)
from budian_harness.store import EventStore


def _model(model_id: str = "shared-model", **overrides) -> ModelConfig:
    values = {
        "id": model_id,
        "name": f"{model_id} name",
        "context": 128_000,
        "output": 8_192,
        "image": False,
        "native_search": False,
        "efforts": ["low", "high"],
        "default_effort": "high",
    }
    values.update(overrides)
    return ModelConfig(**values)


def _provider(provider_id: str, models=None, **overrides) -> ProviderConfig:
    values = {
        "id": provider_id,
        "name": provider_id,
        "protocol": "openai-chat",
        "base_url": "https://api.example.com",
        "enabled": True,
        "models": [_model()] if models is None else models,
        "api_key_ref": provider_id,
    }
    values.update(overrides)
    return ProviderConfig(**values)


def _build_router(
    tmp_path: Path,
    providers: list[ProviderConfig],
    *,
    keys: dict[str, str | None] | None = None,
) -> tuple[ProviderRouter, SettingsStore, MemorySecretStore]:
    secrets = MemorySecretStore()
    for item in providers:
        ref = item.api_key_ref
        if not ref:
            continue
        value = (keys or {}).get(item.id, f"key-{item.id}")
        if value is not None:
            secrets.set(ref, value)
    path = tmp_path / "settings.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    store = SettingsStore(path, secrets)
    store.save(providers)
    return ProviderRouter(store, secrets), store, secrets


# -- routing priority -------------------------------------------------------


def test_keyless_first_keyed_second_resolves_to_keyed_provider(tmp_path):
    keyless = _provider(
        "deepseek",
        base_url="https://api.deepseek.com",
        api_key_ref=None,
        models=[_model("deepseek-flash")],
    )
    keyed = _provider(
        "provider-d56b",
        protocol="openai-responses",
        base_url="https://keyed.example.com/v1",
        models=[_model("deepseek-flash", protocol="openai-responses")],
    )
    router, _, _ = _build_router(tmp_path, [keyless, keyed])

    route = router.resolve("deepseek-flash")

    assert route.provider_id == "provider-d56b"
    assert route.protocol == "openai-responses"
    assert route.base_url == "https://keyed.example.com/v1"
    assert isinstance(route.adapter, OpenAIResponsesProvider)
    assert route.adapter.api_key == "key-provider-d56b"
    assert route.adapter.base_url == "https://keyed.example.com/v1"


def test_live_like_defaults_do_not_shadow_keyed_duplicates(tmp_path):
    defaults = default_settings()
    assert [item.id for item in defaults] == ["deepseek", "opencode-go"]
    assert all(item.api_key_ref is None for item in defaults)

    default_opencode = next(item for item in defaults if item.id == "opencode-go")
    keyed_opencode_models = []
    for item in default_opencode.models:
        copied = copy.deepcopy(item)
        if copied.id == "deepseek-v4.1-flash":
            # Mirrors the live keyed provider: no explicit output ceiling even
            # though the keyless default declares 384000.
            copied.output = None
        keyed_opencode_models.append(copied)

    keyed_deepseek = _provider(
        "provider-d56bf051",
        base_url="https://api.deepseek.com",
        models=[_model("deepseek-flash", efforts=["low", "high", "max"], native_search=True)],
    )
    keyed_opencode = _provider(
        "provider-8fbe6f3b",
        base_url="https://opencode.ai/inference/go",
        models=keyed_opencode_models,
    )
    router, _, _ = _build_router(
        tmp_path, [*defaults, keyed_deepseek, keyed_opencode]
    )

    deepseek_route = router.resolve("deepseek-flash")
    assert deepseek_route.provider_id == "provider-d56bf051"
    assert isinstance(deepseek_route.adapter, OpenAIChatProvider)
    assert deepseek_route.adapter.api_key == "key-provider-d56bf051"

    for model_id in (
        "deepseek-v4.1-flash",
        "glm-5.3",
        "kimi-k3.1-pro",
        "minimax-m4",
    ):
        route = router.resolve(model_id)
        assert route.provider_id == "provider-8fbe6f3b", model_id
        assert isinstance(route.adapter, OpenCodeGoProvider), model_id
        assert route.adapter.api_key == "key-provider-8fbe6f3b", model_id

    # Preferred keyed metadata wins for output ceilings too.
    assert router.output_limit("deepseek-v4.1-flash") is None
    assert router.output_limit("minimax-m4") == 524_288
    # Models disabled in the preset remain unroutable.
    with pytest.raises(RouterError, match="No enabled provider"):
        router.resolve("glm-5.4")


def test_all_keyless_duplicates_still_error(tmp_path):
    first = _provider(
        "deepseek",
        base_url="https://api.deepseek.com",
        api_key_ref=None,
        models=[_model("deepseek-flash")],
    )
    second = _provider(
        "provider-copy",
        base_url="https://api.deepseek.com",
        api_key_ref=None,
        models=[_model("deepseek-flash")],
    )
    router, _, _ = _build_router(tmp_path, [first, second])

    with pytest.raises(RouterError, match="has no API key reference configured") as info:
        router.resolve("deepseek-flash")
    assert "deepseek" in str(info.value)


def test_keyed_first_provider_stays_selected(tmp_path):
    keyed = _provider(
        "provider-first",
        base_url="https://keyed.example.com/v1",
        models=[_model("shared-model")],
    )
    keyless = _provider(
        "deepseek",
        base_url="https://api.deepseek.com",
        api_key_ref=None,
        models=[_model("shared-model")],
    )
    router, _, _ = _build_router(tmp_path, [keyed, keyless])

    route = router.resolve("shared-model")

    assert route.provider_id == "provider-first"
    assert route.base_url == "https://keyed.example.com/v1"
    assert isinstance(route.adapter, OpenAIChatProvider)
    assert route.adapter.api_key == "key-provider-first"


def test_two_keyed_duplicates_keep_first_provider(tmp_path):
    first = _provider(
        "keyed-one",
        base_url="https://one.example.com/v1",
        models=[_model("shared-model")],
    )
    second = _provider(
        "keyed-two",
        base_url="https://two.example.com/v1",
        models=[_model("shared-model")],
    )
    router, _, _ = _build_router(tmp_path, [first, second])

    assert router.resolve("shared-model").provider_id == "keyed-one"


def test_missing_secret_does_not_fall_back_to_keyless(tmp_path):
    keyless = _provider(
        "deepseek",
        base_url="https://api.deepseek.com",
        api_key_ref=None,
        models=[_model("deepseek-flash")],
    )
    keyed_missing = _provider(
        "provider-missing",
        base_url="https://keyed.example.com/v1",
        models=[_model("deepseek-flash")],
    )

    router, _, _ = _build_router(
        tmp_path / "keyless-first",
        [keyless, keyed_missing],
        keys={"provider-missing": None},
    )
    with pytest.raises(RouterError, match="is not configured") as info:
        router.resolve("deepseek-flash")
    assert "provider-missing" in str(info.value)

    # Same outcome when the keyed provider is listed first.
    router2, _, _ = _build_router(
        tmp_path / "keyed-first",
        [keyed_missing, keyless],
        keys={"provider-missing": None},
    )
    with pytest.raises(RouterError, match="is not configured") as info2:
        router2.resolve("deepseek-flash")
    assert "provider-missing" in str(info2.value)


def test_disabled_keyed_provider_is_skipped(tmp_path):
    keyless = _provider(
        "deepseek",
        base_url="https://api.deepseek.com",
        api_key_ref=None,
        models=[_model("deepseek-flash")],
    )
    disabled_keyed = _provider(
        "provider-disabled",
        enabled=False,
        base_url="https://keyed.example.com/v1",
        models=[_model("deepseek-flash")],
    )
    router, _, _ = _build_router(tmp_path, [disabled_keyed, keyless])

    with pytest.raises(RouterError, match="has no API key reference configured"):
        router.resolve("deepseek-flash")


# -- shared metadata helpers ------------------------------------------------


def test_preferred_model_provider_and_routes_prefer_keyed_metadata():
    keyless = _provider(
        "deepseek",
        api_key_ref=None,
        models=[_model("m1", context=100_000), _model("m2", context=100_000)],
    )
    keyed = _provider(
        "provider-keyed",
        base_url="https://keyed.example.com/v1",
        models=[_model("m2", context=200_000), _model("m3", context=300_000)],
    )
    secrets = MemorySecretStore()
    secrets.set("provider-keyed", "key-provider-keyed")
    providers = [keyless, keyed]

    picked = preferred_model_provider(providers, "m2", secrets)
    assert picked is not None
    assert picked[0].id == "provider-keyed"
    assert picked[1].context == 200_000
    assert preferred_model_provider(providers, "missing", secrets) is None
    assert preferred_model_provider(providers, "m2", secrets=None)[0].id == "provider-keyed"

    routes = preferred_model_routes(providers, secrets)
    assert [
        (provider.id, item.id, item.context) for provider, item in routes
    ] == [
        ("deepseek", "m1", 100_000),
        ("provider-keyed", "m2", 200_000),
        ("provider-keyed", "m3", 300_000),
    ]


def test_output_limit_prefers_keyed_provider(tmp_path):
    keyless = _provider(
        "deepseek",
        base_url="https://api.deepseek.com",
        api_key_ref=None,
        models=[_model("deepseek-flash", output=384_000)],
    )
    keyed = _provider(
        "provider-keyed",
        base_url="https://keyed.example.com/v1",
        models=[_model("deepseek-flash", output=64_000)],
    )
    router, _, _ = _build_router(tmp_path / "keyed-value", [keyless, keyed])
    assert router.output_limit("deepseek-flash") == 64_000

    keyed_none = _provider(
        "provider-keyed",
        base_url="https://keyed.example.com/v1",
        models=[_model("deepseek-flash", output=None)],
    )
    router2, _, _ = _build_router(tmp_path / "keyed-none", [keyless, keyed_none])
    assert router2.output_limit("deepseek-flash") is None

    other_keyless = _provider(
        "deepseek-copy",
        base_url="https://api.deepseek.com",
        api_key_ref=None,
        models=[_model("deepseek-flash", output=8_000)],
    )
    router3, _, _ = _build_router(tmp_path / "all-keyless", [keyless, other_keyless])
    assert router3.output_limit("deepseek-flash") == 384_000


# -- app runtime metadata ---------------------------------------------------


def _seed_settings(data_dir: Path, providers: list[ProviderConfig], secrets) -> None:
    data_dir.mkdir(parents=True, exist_ok=True)
    SettingsStore(data_dir / "settings.json", secrets).save(providers)


def test_app_router_mode_metadata_prefers_keyed_provider(tmp_path):
    data_dir = tmp_path / "data"
    secrets = MemorySecretStore()
    secrets.set("provider-keyed", "sk-keyed")
    secrets.set("provider-keyed-other", "sk-keyed-other")
    keyless = _provider(
        "deepseek",
        base_url="https://api.deepseek.com",
        api_key_ref=None,
        models=[
            _model("deepseek-flash", context=100_000, native_search=True, output=384_000),
            _model("shadow-model", context=100_000, native_search=True, output=384_000),
        ],
    )
    keyed_same_host = _provider(
        "provider-keyed",
        base_url="https://api.deepseek.com",
        models=[
            _model("deepseek-flash", context=200_000, native_search=True, output=64_000),
        ],
    )
    keyed_other_host = _provider(
        "provider-keyed-other",
        base_url="https://keyed.example.com/v1",
        models=[
            _model("shadow-model", context=300_000, native_search=False, output=32_000),
        ],
    )
    _seed_settings(
        data_dir,
        [keyless, keyed_same_host, keyed_other_host],
        secrets,
    )
    settings = Settings(data_dir=data_dir, provider="router", serve_ui=False)
    app = create_app(settings, secrets=secrets)
    with TestClient(app) as client:
        runtime = app.state.runtime
        # Preset/model_contexts metadata comes from the keyed provider, not the
        # keyless default that used to win by being first.
        assert runtime.model_contexts["deepseek-flash"] == 200_000
        assert runtime.model_contexts["shadow-model"] == 300_000
        # Native search is gated by the model/provider actually routed to:
        # DeepSeek-hosted keyed provider keeps it; the other host does not.
        assert runtime.server_tool_models == {"deepseek-flash"}

        # Settings/provider listing APIs stay untouched: all providers listed.
        providers = client.get("/api/providers").json()["providers"]
        assert [item["id"] for item in providers] == [
            "deepseek",
            "provider-keyed",
            "provider-keyed-other",
        ]
        models = client.get("/api/models").json()
        assert models["source"] == "settings"
        assert "deepseek-flash" in [item["id"] for item in models["models"]]

        # Saving a provider refreshes runtime.model_contexts with the same
        # preferred-provider metadata (the keyed update wins over keyless).
        response = client.put(
            "/api/providers/provider-keyed",
            json={
                "name": "Keyed",
                "protocol": "openai-chat",
                "base_url": "https://api.deepseek.com",
                "enabled": True,
                "models": [
                    {
                        "id": "deepseek-flash",
                        "name": "DeepSeek Flash",
                        "context": 250_000,
                        "output": 64_000,
                        "image": False,
                        "native_search": True,
                        "efforts": ["low", "high", "max"],
                        "default_effort": "high",
                    }
                ],
            },
        )
        assert response.status_code == 200, response.text
        assert runtime.model_contexts["deepseek-flash"] == 250_000


def test_app_router_mode_keyless_only_keeps_native_search_defaults(tmp_path):
    data_dir = tmp_path / "data"
    secrets = MemorySecretStore()
    keyless = _provider(
        "deepseek",
        base_url="https://api.deepseek.com",
        api_key_ref=None,
        models=[_model("deepseek-flash", context=100_000, native_search=True)],
    )
    _seed_settings(data_dir, [keyless], secrets)
    settings = Settings(data_dir=data_dir, provider="router", serve_ui=False)
    app = create_app(settings, secrets=secrets)
    with TestClient(app) as client:
        assert client.get("/api/health").json()["api_key_configured"] is False
        runtime = app.state.runtime
        assert runtime.model_contexts["deepseek-flash"] == 100_000
        assert runtime.server_tool_models == {"deepseek-flash"}


# -- runtime effort + audit metadata ---------------------------------------


@pytest.mark.asyncio
async def test_runtime_persistent_effort_uses_keyed_provider_metadata(
    tmp_path, monkeypatch
):
    keyless = _provider(
        "deepseek",
        base_url="https://api.deepseek.com",
        api_key_ref=None,
        models=[_model("m-dup", efforts=["low", "high"])],
    )
    keyed = _provider(
        "provider-keyed",
        base_url="https://keyed.example.com/v1",
        models=[_model("m-dup", efforts=["low", "high", "max"])],
    )
    router, _, _ = _build_router(tmp_path, [keyless, keyed])

    captured: dict[str, str | None] = {}

    class _CaptureAdapter:
        async def stream(self, request):
            captured["model"] = request.model
            captured["effort"] = request.effort
            yield Chunk(type="text", text="ok")
            yield Chunk(type="done")

    original_resolve = router.resolve

    def resolve_and_capture(model_id: str) -> Route:
        route = original_resolve(model_id)
        assert route.provider_id == "provider-keyed"
        return Route(
            model_id=route.model_id,
            provider_id=route.provider_id,
            protocol=route.protocol,
            base_url=route.base_url,
            adapter=_CaptureAdapter(),
        )

    monkeypatch.setattr(router, "resolve", resolve_and_capture)

    store = EventStore(tmp_path / "harness.sqlite3")
    session = store.create_session(
        title="effort-preference", workspace=str(tmp_path), mode="full"
    )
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
        default_model="m-dup",
        model_contexts={"m-dup": 1_000_000},
        provider_router=router,
    )
    queue = runtime.bus.subscribe(session["id"])
    try:
        await runtime.start_run(
            session["id"],
            text="persistent effort",
            model="m-dup",
            effort="persistent",
            mode="full",
        )
        while True:
            event = await asyncio.wait_for(queue.get(), timeout=10)
            if event["type"] == "run.completed":
                break
            if event["type"] == "run.failed":
                raise AssertionError(event["data"])
    finally:
        runtime.bus.unsubscribe(session["id"], queue)
        await runtime.shutdown()

    # Keyed metadata supports max -> persistent maps to max; the keyless
    # default (low/high only) would have mapped it to high.
    assert captured["model"] == "m-dup"
    assert captured["effort"] == "max"


def test_approval_audit_model_uses_keyed_provider_group(tmp_path):
    keyless = _provider(
        "deepseek",
        base_url="https://api.deepseek.com",
        api_key_ref=None,
        models=[
            _model("u1", name="X 未经审查"),
            _model("plain", name="Other"),
            _model("old-flash", name="Old Flash"),
        ],
    )
    keyed = _provider(
        "provider-keyed",
        base_url="https://keyed.example.com/v1",
        models=[
            _model("u1", name="X 未经审查"),
            _model("plain", name="Other"),
            _model("new-flash", name="New Flash"),
        ],
    )
    router, store, _ = _build_router(tmp_path, [keyless, keyed])
    # Sanity: the keyed provider is the one routing serves for the duplicates.
    assert router.resolve("u1").provider_id == "provider-keyed"

    event_store = EventStore(tmp_path / "audit.sqlite3")
    session = event_store.create_session(title="audit", workspace=str(tmp_path))
    settings = Settings(data_dir=tmp_path / "audit-data", provider="mock", serve_ui=False)
    runtime = Runtime(
        event_store,
        MockProvider(),
        settings,
        default_model="u1",
    )
    runtime.provider_router = router
    runtime._session_models[session["id"]] = "u1"

    # With keyed routing, the "same provider group" is provider-keyed, whose
    # flash model is new-flash (old keyless group would have picked old-flash).
    assert runtime._approval_audit_model(session["id"]) == "new-flash"
