from __future__ import annotations

import json
import os
import stat
from subprocess import CompletedProcess

import pytest

from budian_harness.settings_store import (
    KEYCHAIN_SERVICE,
    KeychainSecretStore,
    MemorySecretStore,
    ModelConfig,
    ProviderConfig,
    SettingsError,
    SettingsStore,
    default_settings,
)

SECRET = "sk-test-secret-value-123"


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
        "api_key_ref": None,
    }
    values.update(overrides)
    return ProviderConfig(**values)


@pytest.fixture()
def secrets() -> MemorySecretStore:
    return MemorySecretStore()


@pytest.fixture()
def settings_path(tmp_path):
    return tmp_path / "settings.json"


@pytest.fixture()
def store(settings_path, secrets) -> SettingsStore:
    return SettingsStore(settings_path, secrets)


def test_default_settings_match_prd_presets():
    providers = default_settings()

    assert [provider.id for provider in providers] == ["deepseek", "opencode-go"]
    deepseek, opencode_go = providers

    assert deepseek.name == "DeepSeek"
    assert deepseek.protocol == "openai-chat"
    assert deepseek.base_url == "https://api.deepseek.com"
    assert len(deepseek.models) == 1
    deepseek_model = deepseek.models[0]
    assert deepseek_model.id == "deepseek-flash"
    assert deepseek_model.context == 1_048_576
    assert deepseek_model.image is True
    assert deepseek_model.efforts == ["low", "high", "max"]
    assert deepseek_model.default_effort == "high"

    assert opencode_go.name == "OpenCode Go"
    assert opencode_go.protocol == "openai-chat"
    assert opencode_go.base_url == "https://opencode.ai/inference/go"
    assert [model.id for model in opencode_go.models] == [
        "deepseek-v4.1-flash",
        "glm-5.3",
        "kimi-k3.1-pro",
        "minimax-m4",
        "glm-5.4",
        "claude-haiku-5-5",
        "gpt-6-luna",
    ]
    by_id = {model.id: model for model in opencode_go.models}
    assert {model.id for model in opencode_go.models if model.enabled} == {
        "deepseek-v4.1-flash",
        "glm-5.3",
        "kimi-k3.1-pro",
        "minimax-m4",
    }
    assert by_id["glm-5.4"].context == 1_048_576
    assert by_id["minimax-m4"].output == 524_288
    assert by_id["deepseek-v4.1-flash"].context == 1_000_000
    assert by_id["deepseek-v4.1-flash"].output == 384_000
    assert by_id["glm-5.3"].output == 131_072
    assert by_id["kimi-k3.1-pro"].context == 1_048_576
    assert by_id["claude-haiku-5-5"].efforts == [
        "low",
        "medium",
        "high",
        "xhigh",
        "max",
    ]
    assert by_id["gpt-6-luna"].efforts[0] == "none"
    for model in opencode_go.models:
        assert model.default_effort in model.efforts
        assert len(model.efforts) == len(set(model.efforts))


def test_default_settings_are_not_written_automatically(
    tmp_path, settings_path, secrets
):
    defaults = default_settings()
    assert len(defaults) == 2
    assert not settings_path.exists()

    store = SettingsStore(settings_path, secrets)
    assert store.list_providers() == []
    assert not settings_path.exists()


def test_crud_roundtrip_and_reload(store, settings_path, secrets):
    saved = store.upsert_provider(make_provider("alpha"), api_key=SECRET)

    assert saved.api_key_ref == "alpha"
    assert store.get_provider("alpha").name == "alpha provider"
    assert [provider.id for provider in store.list_providers()] == ["alpha"]

    store.upsert_provider(make_provider("beta"))
    disabled = store.set_enabled("alpha", False)
    assert disabled.enabled is False
    assert store.get_provider("alpha").enabled is False
    assert store.get_provider("missing") is None

    reloaded = SettingsStore(settings_path, secrets)
    providers = reloaded.load()
    assert [provider.id for provider in providers] == ["alpha", "beta"]
    assert reloaded.get_provider("alpha").enabled is False
    assert reloaded.get_provider("alpha").api_key_ref == "alpha"
    assert secrets.get("alpha") == SECRET

    # Updating without a key keeps the existing ref and secret.
    reloaded.upsert_provider(make_provider("alpha", name="Alpha renamed"))
    assert reloaded.get_provider("alpha").name == "Alpha renamed"
    assert reloaded.get_provider("alpha").api_key_ref == "alpha"
    assert secrets.get("alpha") == SECRET

    # Supplying a new key rotates the secret at the same ref.
    reloaded.upsert_provider(make_provider("alpha"), api_key="sk-rotated")
    assert reloaded.get_provider("alpha").api_key_ref == "alpha"
    assert secrets.get("alpha") == "sk-rotated"


def test_model_economy_context_roundtrip(store, settings_path, secrets):
    store.upsert_provider(
        make_provider("eco", models=[make_model("eco-model", economy_context=True)])
    )
    raw = json.loads(settings_path.read_text(encoding="utf-8"))
    entry = next(p for p in raw["providers"] if p["id"] == "eco")
    assert entry["models"][0]["economy_context"] is True

    reloaded = SettingsStore(settings_path, secrets)
    assert reloaded.get_provider("eco").models[0].economy_context is True

    # 缺省与旧配置文件都按关闭处理，不抬高也不改写原 context。
    store.upsert_provider(make_provider("plain"))
    assert store.get_provider("plain").models[0].economy_context is False
    legacy = SettingsStore(settings_path, secrets)
    legacy_data = json.loads(settings_path.read_text(encoding="utf-8"))
    del legacy_data["providers"][-1]["models"][0]["economy_context"]
    settings_path.write_text(json.dumps(legacy_data), encoding="utf-8")
    assert legacy.load()[-1].models[0].economy_context is False


def test_model_enabled_defaults_and_roundtrip(store, settings_path, secrets):
    store.upsert_provider(
        make_provider("rules", models=[make_model("off", enabled=False), make_model("on")])
    )
    assert [model.enabled for model in store.get_provider("rules").models] == [False, True]

    reloaded = SettingsStore(settings_path, secrets)
    assert [model.enabled for model in reloaded.load()[0].models] == [False, True]

    data = json.loads(settings_path.read_text(encoding="utf-8"))
    del data["providers"][0]["models"][1]["enabled"]
    settings_path.write_text(json.dumps(data), encoding="utf-8")
    legacy = SettingsStore(settings_path, secrets)
    assert [model.enabled for model in legacy.load()[0].models] == [False, True]


def test_migrates_v1_opencode_preset_to_all_models(tmp_path, settings_path, secrets):
    store = SettingsStore(settings_path, secrets)
    deepseek, opencode = default_settings()
    store.upsert_provider(deepseek)
    store.upsert_provider(opencode)

    # Simulate a version-1 file: only the old five models, no per-model switch.
    data = json.loads(settings_path.read_text(encoding="utf-8"))
    data["version"] = 1
    for provider in data["providers"]:
        provider["models"] = [
            model
            for model in provider["models"]
            if model["id"] not in {"glm-5.4", "minimax-m4"}
        ]
        for model in provider["models"]:
            model.pop("enabled", None)
    settings_path.write_text(json.dumps(data), encoding="utf-8")

    migrated = SettingsStore(settings_path, secrets)
    assert migrated.load()[1].models[0].enabled is True
    assert migrated.migrate_presets() is True

    saved = json.loads(settings_path.read_text(encoding="utf-8"))
    assert saved["version"] == 4
    by_id = {
        model["id"]: model
        for provider in saved["providers"]
        if provider["id"] == "opencode-go"
        for model in provider["models"]
    }
    assert set(by_id) == {
        "deepseek-v4.1-flash",
        "glm-5.3",
        "kimi-k3.1-pro",
        "minimax-m4",
        "glm-5.4",
        "claude-haiku-5-5",
        "gpt-6-luna",
    }
    assert {model_id for model_id, model in by_id.items() if model["enabled"]} == {
        "deepseek-v4.1-flash",
        "glm-5.3",
        "kimi-k3.1-pro",
        "minimax-m4",
    }
    # Already migrated: a user's later enable/disable choices must survive restart.
    by_id["glm-5.4"]["enabled"] = True
    settings_path.write_text(json.dumps(saved), encoding="utf-8")
    kept = SettingsStore(settings_path, secrets)
    assert kept.migrate_presets() is False
    kept_models = {model.id: model for model in kept.load()[1].models}
    assert kept_models["glm-5.4"].enabled is True


def test_rejects_more_than_twenty_models(store):
    twenty = [make_model(f"model-{index}") for index in range(20)]
    store.upsert_provider(make_provider("twenty", models=twenty))
    assert len(store.get_provider("twenty").models) == 20

    twenty_one = [make_model(f"model-{index}") for index in range(21)]
    with pytest.raises(SettingsError, match="at most 20 models"):
        store.upsert_provider(make_provider("twenty-one", models=twenty_one))
    assert store.get_provider("twenty-one") is None
    assert len(store.get_provider("twenty").models) == 20


def test_custom_max_models_is_enforced(settings_path, secrets):
    store = SettingsStore(settings_path, secrets, max_models=2)
    store.upsert_provider(
        make_provider("two", models=[make_model("a"), make_model("b")])
    )
    with pytest.raises(SettingsError, match="at most 2 models"):
        store.upsert_provider(
            make_provider(
                "three",
                models=[make_model("a"), make_model("b"), make_model("c")],
            )
        )


def test_rejects_duplicate_model_ids(store):
    duplicate = make_provider(
        "duplicate",
        models=[make_model("same"), make_model("same", name="Other name")],
    )
    with pytest.raises(SettingsError, match="model ids must be unique"):
        store.upsert_provider(duplicate)
    assert store.get_provider("duplicate") is None


@pytest.mark.parametrize(
    "overrides",
    [
        {"efforts": [], "default_effort": "high"},
        {"efforts": ["low", "low"], "default_effort": "low"},
        {"efforts": ["low", "high"], "default_effort": "max"},
        {"efforts": ["low", " "], "default_effort": "low"},
    ],
)
def test_rejects_invalid_efforts(store, overrides):
    with pytest.raises(SettingsError):
        store.upsert_provider(
            make_provider("bad-efforts", models=[make_model(**overrides)])
        )


def test_rejects_invalid_provider_fields(store):
    with pytest.raises(SettingsError, match="protocol"):
        store.upsert_provider(make_provider("bad-protocol", protocol="grpc"))

    with pytest.raises(SettingsError, match="http"):
        store.upsert_provider(make_provider("bad-url", base_url="ftp://example.com"))

    with pytest.raises(SettingsError, match="context"):
        store.upsert_provider(
            make_provider("bad-context", models=[make_model(context=0)])
        )

    with pytest.raises(SettingsError, match="at least one model"):
        store.upsert_provider(make_provider("no-models", models=[]))

    with pytest.raises(SettingsError, match="must not be empty"):
        store.upsert_provider(make_provider("", name="No id"))

    with pytest.raises(SettingsError, match="boolean"):
        store.upsert_provider(
            make_provider("bad-flag", models=[make_model(image=1)])
        )

    with pytest.raises(SettingsError, match="economy_context"):
        store.upsert_provider(
            make_provider("bad-economy", models=[make_model(economy_context=1)])
        )


def test_api_key_lives_only_in_secret_store(store, settings_path, secrets):
    store.upsert_provider(make_provider("secret-provider"), api_key=SECRET)

    raw = settings_path.read_text(encoding="utf-8")
    assert SECRET not in raw

    data = json.loads(raw)
    entry = data["providers"][0]
    assert "api_key" not in entry
    assert entry["api_key_ref"] == "secret-provider"
    assert secrets.get("secret-provider") == SECRET
    assert len(secrets) == 1


@pytest.mark.skipif(os.name != "posix", reason="POSIX file mode bits only")
def test_settings_file_is_private_and_written_atomically(
    store, settings_path, tmp_path
):
    settings_path.write_text('{"providers": []}', encoding="utf-8")
    os.chmod(settings_path, 0o644)

    store.upsert_provider(make_provider("private"), api_key=SECRET)

    assert stat.S_IMODE(settings_path.stat().st_mode) == 0o600
    assert list(tmp_path.glob(".settings.json.*.tmp")) == []


def test_delete_provider_removes_secret_and_persists(store, settings_path, secrets):
    store.upsert_provider(make_provider("doomed"), api_key=SECRET)
    assert secrets.get("doomed") == SECRET

    assert store.delete_provider("doomed") is True
    assert store.get_provider("doomed") is None
    assert secrets.get("doomed") is None
    assert store.delete_provider("doomed") is False

    data = json.loads(settings_path.read_text(encoding="utf-8"))
    assert data["providers"] == []


def test_set_enabled_unknown_provider_raises(store):
    with pytest.raises(SettingsError, match="Unknown provider"):
        store.set_enabled("missing", True)


def test_keychain_store_uses_security_commands_without_real_keychain():
    calls: list[tuple[list[str], str | None]] = []

    def fake_runner(
        argv: list[str], stdin_text: str | None = None
    ) -> CompletedProcess:
        calls.append((argv, stdin_text))
        if argv[1] == "find-generic-password":
            if "missing" in argv:
                return CompletedProcess(argv, 44, "", "")
            return CompletedProcess(argv, 0, "keychain-secret\n", "")
        return CompletedProcess(argv, 0, "", "")

    keychain = KeychainSecretStore(runner=fake_runner)

    assert keychain.get("provider-a") == "keychain-secret"
    keychain.set("provider-a", "new-secret")
    keychain.delete("provider-a")
    assert keychain.get("missing") is None

    assert calls[0][0] == [
        "security",
        "find-generic-password",
        "-s",
        KEYCHAIN_SERVICE,
        "-a",
        "provider-a",
        "-w",
    ]
    assert calls[0][1] is None
    # L6：secret 只走 stdin，绝不进入 security argv。
    assert calls[1][0] == ["security", "-i"]
    assert "new-secret" not in " ".join(calls[1][0])
    assert calls[1][1] is not None and "new-secret" in calls[1][1]
    assert calls[2][0] == [
        "security",
        "delete-generic-password",
        "-s",
        KEYCHAIN_SERVICE,
        "-a",
        "provider-a",
    ]
    assert calls[2][1] is None
    assert all(argv[0] == "security" for argv, _stdin in calls)
