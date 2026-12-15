from __future__ import annotations

import pytest

from budian_harness.providers.anthropic_messages import (
    AnthropicMessagesProvider,
)
from budian_harness.providers.openai_chat import OpenAIChatProvider
from budian_harness.providers.opencode_go import OpenCodeGoProvider
from budian_harness.providers.openai_responses import OpenAIResponsesProvider
from budian_harness.providers.router import ProviderRouter, Route, RouterError
from budian_harness.settings_store import (
    MemorySecretStore,
    ModelConfig,
    ProviderConfig,
    SettingsStore,
    default_settings,
)


def make_model(model_id: str = "model-1", **overrides) -> ModelConfig:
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


def make_provider(
    provider_id: str = "custom",
    models: list[ModelConfig] | None = None,
    **overrides,
) -> ProviderConfig:
    values = {
        "id": provider_id,
        "name": f"{provider_id} provider",
        "protocol": "openai-chat",
        "base_url": "https://api.example.com",
        "enabled": True,
        "models": [make_model()] if models is None else models,
        "api_key_ref": provider_id,
    }
    values.update(overrides)
    return ProviderConfig(**values)


def make_router(
    tmp_path,
    providers: list[ProviderConfig],
    keys: dict[str, str | None] | None = None,
    **router_kwargs,
) -> tuple[ProviderRouter, MemorySecretStore]:
    """Persist providers and secrets, then build a router.

    By default each ``api_key_ref`` gets ``key-<provider id>``; pass
    ``keys={provider_id: None}`` to leave one secret missing.
    """

    keys = keys or {}
    secrets = MemorySecretStore()
    for provider in providers:
        if not provider.api_key_ref:
            continue
        key = keys.get(provider.id, f"key-{provider.id}")
        if key is not None:
            secrets.set(provider.api_key_ref, key)

    store = SettingsStore(tmp_path / "settings.json", secrets)
    store.save(providers)
    return ProviderRouter(store, secrets, **router_kwargs), secrets


def preset_providers() -> list[ProviderConfig]:
    providers = default_settings()
    for provider in providers:
        provider.api_key_ref = provider.id
    return providers


def test_deepseek_route_uses_deepseek_chat_fields(tmp_path):
    router, _ = make_router(tmp_path, preset_providers())

    route = router.resolve("deepseek-flash")

    assert isinstance(route, Route)
    assert route.model_id == "deepseek-flash"
    assert route.provider_id == "deepseek"
    assert route.protocol == "openai-chat"
    assert route.base_url == "https://api.deepseek.com"

    adapter = route.adapter
    assert isinstance(adapter, OpenAIChatProvider)
    assert adapter.api_key == "key-deepseek"
    assert adapter.base_url == "https://api.deepseek.com"
    assert adapter.chat_path == "/chat/completions"
    assert adapter.effort_field == "reasoning_effort"
    assert adapter.extra_body == {"thinking": {"type": "enabled"}}
    assert adapter.reasoning_passthrough is True
    assert adapter.user_agent == "budian-harness/1.0"
    assert adapter.timeout == 600
    assert adapter.endpoint == "https://api.deepseek.com/chat/completions"


def test_custom_provider_with_deepseek_host_gets_deepseek_fields(tmp_path):
    provider = make_provider(
        "custom-deepseek",
        base_url="https://api.deepseek.com/v1/",
        models=[make_model("custom-ds-model")],
    )
    router, _ = make_router(tmp_path, [provider])

    route = router.resolve("custom-ds-model")

    adapter = route.adapter
    assert isinstance(adapter, OpenAIChatProvider)
    assert adapter.chat_path == "/chat/completions"
    assert adapter.effort_field == "reasoning_effort"
    assert adapter.extra_body == {"thinking": {"type": "enabled"}}
    assert adapter.reasoning_passthrough is True
    assert adapter.endpoint == "https://api.deepseek.com/v1/chat/completions"


def test_opencode_go_route_uses_dynamic_catalog(tmp_path):
    router, _ = make_router(tmp_path, preset_providers())
    for model_id in ("glm-5.3", "deepseek-v4.1-flash"):
        route = router.resolve(model_id)
        assert route.provider_id == "opencode-go"
        assert isinstance(route.adapter, OpenCodeGoProvider)
        assert route.adapter.api_key == "key-opencode-go"
        assert route.adapter.effort_field == "reasoning_effort"


def test_anthropic_and_responses_routes_use_their_adapters(tmp_path):
    providers = [
        make_provider(
            "anthropic-direct",
            protocol="anthropic-messages",
            base_url="https://anthropic.example.com",
            models=[make_model("claude-model")],
        ),
        make_provider(
            "responses-direct",
            protocol="openai-responses",
            base_url="https://responses.example.com",
            models=[make_model("gpt-model")],
        ),
    ]
    router, _ = make_router(
        tmp_path, providers, user_agent="router-test-agent", timeout=42
    )

    anthropic = router.resolve("claude-model")
    assert anthropic.provider_id == "anthropic-direct"
    assert anthropic.protocol == "anthropic-messages"
    assert isinstance(anthropic.adapter, AnthropicMessagesProvider)
    assert anthropic.adapter.api_key == "key-anthropic-direct"
    assert anthropic.adapter.messages_path == "/v1/messages"
    assert anthropic.adapter.user_agent == "router-test-agent"
    assert anthropic.adapter.timeout == 42
    assert (
        anthropic.adapter.endpoint
        == "https://anthropic.example.com/v1/messages"
    )

    responses = router.resolve("gpt-model")
    assert responses.provider_id == "responses-direct"
    assert responses.protocol == "openai-responses"
    assert isinstance(responses.adapter, OpenAIResponsesProvider)
    assert responses.adapter.api_key == "key-responses-direct"
    assert responses.adapter.responses_path == "/v1/responses"
    assert responses.adapter.user_agent == "router-test-agent"
    assert responses.adapter.timeout == 42
    assert (
        responses.adapter.endpoint
        == "https://responses.example.com/v1/responses"
    )


def test_minimax_mplan_anthropic_endpoint(tmp_path):
    """MiniMax M Plan 用 Anthropic 兼容端点：Base URL 是 /anthropic，补 /v1/messages。"""
    for base_url in (
        "https://api.minimax.cn/anthropic",
        "https://api.minimax.io/anthropic",
    ):
        provider = make_provider(
            "minimax-mplan",
            protocol="anthropic-messages",
            base_url=base_url,
            models=[make_model("MiniMax-M4", protocol="anthropic-messages")],
        )
        router, _ = make_router(tmp_path, [provider])
        route = router.resolve("MiniMax-M4")

        assert isinstance(route.adapter, AnthropicMessagesProvider)
        assert route.adapter.messages_path == "/v1/messages"
        assert route.adapter.endpoint == f"{base_url}/v1/messages"


def test_generic_openai_chat_presets_keep_base_url_version(tmp_path):
    """GLM / MiniMax 按量预设的 Base URL 已带版本段，只追加 /chat/completions。"""
    cases = [
        ("glm", "https://open.bigmodel.cn/api/paas/v4", "glm-cn-model", "https://open.bigmodel.cn/api/paas/v4/chat/completions"),
        ("glm-global", "https://api.z.ai/api/paas/v4", "glm-global-model", "https://api.z.ai/api/paas/v4/chat/completions"),
        ("minimax", "https://api.minimax.cn/v1", "minimax-cn-model", "https://api.minimax.cn/v1/chat/completions"),
        ("minimax-global", "https://api.minimax.io/v1", "minimax-global-model", "https://api.minimax.io/v1/chat/completions"),
    ]
    providers = [
        make_provider(
            provider_id,
            protocol="openai-chat",
            base_url=base_url,
            models=[make_model(model_id, protocol="openai-chat")],
        )
        for provider_id, base_url, model_id, _ in cases
    ]
    router, _ = make_router(tmp_path, providers)
    for provider_id, _base_url, model_id, expected in cases:
        route = router.resolve(model_id)
        assert isinstance(route.adapter, OpenAIChatProvider)
        assert route.adapter.chat_path == "/chat/completions"
        assert route.adapter.endpoint == expected


def test_disabled_provider_is_skipped_or_rejected(tmp_path):
    only_disabled = make_provider(
        "off",
        enabled=False,
        models=[make_model("hidden-model")],
    )
    router, _ = make_router(tmp_path, [only_disabled])

    with pytest.raises(RouterError, match="No enabled provider"):
        router.resolve("hidden-model")

    disabled_first = make_provider(
        "off-first",
        enabled=False,
        base_url="https://off.example.com",
        models=[make_model("shared-model")],
    )
    enabled_second = make_provider(
        "on-second",
        base_url="https://on.example.com",
        models=[make_model("shared-model")],
    )
    router, _ = make_router(tmp_path, [disabled_first, enabled_second])

    route = router.resolve("shared-model")
    assert route.provider_id == "on-second"
    assert route.adapter.base_url == "https://on.example.com"


def test_unknown_model_raises(tmp_path):
    router, _ = make_router(tmp_path, preset_providers())

    with pytest.raises(RouterError, match="No enabled provider"):
        router.resolve("not-a-real-model")


def test_missing_secret_raises_without_leaking_key(tmp_path):
    providers = [
        make_provider(
            "with-key",
            models=[make_model("usable-model")],
            api_key_ref="with-key-ref",
        ),
        make_provider(
            "missing-key",
            models=[make_model("unusable-model")],
            api_key_ref="missing-key-ref",
        ),
    ]
    router, secrets = make_router(
        tmp_path,
        providers,
        keys={"with-key": "sk-do-not-leak-me", "missing-key": None},
    )

    assert secrets.get("with-key-ref") == "sk-do-not-leak-me"

    with pytest.raises(RouterError) as info:
        router.resolve("unusable-model")

    message = str(info.value)
    assert "not configured" in message
    assert "sk-do-not-leak-me" not in message


def test_missing_api_key_ref_raises(tmp_path):
    provider = make_provider(
        "no-ref",
        models=[make_model("ref-less-model")],
        api_key_ref=None,
    )
    router, _ = make_router(tmp_path, [provider])

    with pytest.raises(RouterError, match="no API key reference"):
        router.resolve("ref-less-model")


def test_empty_api_key_ref_raises():
    class StaticStore:
        def __init__(self, providers: list[ProviderConfig]) -> None:
            self._providers = providers

        def list_providers(self) -> list[ProviderConfig]:
            return list(self._providers)

    provider = make_provider(
        "empty-ref",
        models=[make_model("empty-ref-model")],
        api_key_ref="",
    )
    router = ProviderRouter(StaticStore([provider]), MemorySecretStore())

    with pytest.raises(RouterError, match="no API key reference"):
        router.resolve("empty-ref-model")


def test_first_provider_wins_for_duplicate_model_ids(tmp_path):
    first = make_provider(
        "first",
        base_url="https://first.example.com",
        models=[make_model("shared-model")],
    )
    second = make_provider(
        "second",
        base_url="https://second.example.com",
        models=[make_model("shared-model")],
    )
    router, _ = make_router(tmp_path, [first, second])

    route = router.resolve("shared-model")

    assert route.provider_id == "first"
    assert isinstance(route.adapter, OpenAIChatProvider)
    assert route.adapter.base_url == "https://first.example.com"


def test_resolve_returns_a_new_adapter_each_time(tmp_path):
    router, _ = make_router(tmp_path, preset_providers())

    first = router.resolve("deepseek-flash")
    second = router.resolve("deepseek-flash")

    assert first.adapter is not second.adapter
    assert type(first.adapter) is type(second.adapter)
    assert first.adapter is not second.adapter
    assert first.adapter.extra_body is not second.adapter.extra_body


def test_default_opencode_models_use_per_model_protocols(tmp_path):
    secrets = MemorySecretStore()
    store = SettingsStore(tmp_path / "settings.json", secrets)
    opencode = next(
        provider for provider in default_settings() if provider.id == "opencode-go"
    )
    # Claude / GPT are kept in the preset but off by default; explicitly enable
    # them here so this test still covers their per-model protocols.
    for model in opencode.models:
        if model.id in {"claude-haiku-5-5", "gpt-6-luna"}:
            model.enabled = True
    store.upsert_provider(opencode, api_key="test-key")
    router = ProviderRouter(store, secrets)

    for model_id in ("deepseek-v4.1-flash", "claude-haiku-5-5", "gpt-6-luna"):
        assert isinstance(router.resolve(model_id).adapter, OpenCodeGoProvider)
    # Models kept but disabled in the preset must not be routable until enabled.
    with pytest.raises(RouterError):
        router.resolve("glm-5.4")


@pytest.mark.asyncio
async def test_router_pools_one_client_per_loop(tmp_path):
    chat = make_provider("chat", models=[make_model("m-chat")])
    claude = make_provider(
        "claude",
        models=[make_model("m-claude", protocol="anthropic-messages")],
    )
    responses = make_provider(
        "responses",
        models=[make_model("m-gpt", protocol="openai-responses")],
    )
    router, _ = make_router(tmp_path, [chat, claude, responses])

    adapters = [
        router.resolve(model_id).adapter
        for model_id in ("m-chat", "m-claude", "m-gpt")
    ]

    clients = {id(adapter._client) for adapter in adapters}
    assert len(clients) == 1, "all adapters must share one pooled client"
    assert adapters[0]._client is not None
    assert adapters[0]._client is adapters[1]._client
    client = adapters[0]._client
    assert not client.is_closed

    await router.aclose()
    assert client.is_closed
    assert router._clients == {}


@pytest.mark.asyncio
async def test_router_aclose_is_idempotent(tmp_path):
    router, _ = make_router(tmp_path, preset_providers())
    router.resolve("deepseek-flash")
    await router.aclose()
    await router.aclose()  # must not raise


def test_router_does_not_create_a_client_outside_a_loop(tmp_path):
    router, _ = make_router(tmp_path, [make_provider("chat", models=[make_model("m-chat")])])

    adapter = router.resolve("m-chat").adapter

    # Synchronous call sites (tests, scripts) keep the old self-managed client.
    assert adapter._client is None
    assert router._clients == {}
