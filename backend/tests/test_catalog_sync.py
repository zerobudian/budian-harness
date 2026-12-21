from __future__ import annotations

from fastapi.testclient import TestClient

from budian_harness.app import create_app
from budian_harness.config import Settings
from budian_harness.providers.mock import MockProvider
from budian_harness.settings_store import ModelConfig, ProviderConfig, default_settings

LIVE = [
    {"id": "deepseek-v4.1-flash", "name": "DeepSeek V4.1 Flash", "protocol": "chat-completions",
     "context": 1_000_000, "output": 384_000,
     "input_modalities": ["text", "image/jpeg"], "efforts": ["low", "high", "max"]},
    {"id": "glm-5.4", "name": "GLM-5.4", "protocol": "chat-completions",
     "context": 1_000_000, "output": 131_072,
     "input_modalities": ["text"], "efforts": ["low", "high"]},
]


def _app(tmp_path):
    return create_app(Settings(data_dir=tmp_path, provider="mock", serve_ui=False),
                      provider=MockProvider())


def test_default_presets_keep_all_opencode_models():
    """预设保留全部模型；默认启用规则交给模型级开关。"""
    opencode = next(p for p in default_settings() if p.id == "opencode-go")
    assert [m.id for m in opencode.models] == [
        "deepseek-v4.1-flash", "glm-5.3", "kimi-k3.1-pro", "minimax-m4",
        "glm-5.4", "claude-haiku-5-5", "gpt-6-luna",
    ]
    assert {m.id for m in opencode.models if m.enabled} == {
        "deepseek-v4.1-flash", "glm-5.3", "kimi-k3.1-pro", "minimax-m4",
    }


def test_sync_merges_and_never_drops_entitled_models(tmp_path, monkeypatch):
    async def fake_list(self, api_key=None):
        return LIVE, "live"

    monkeypatch.setattr("budian_harness.providers.catalog.ModelCatalog.list_models", fake_list)

    with TestClient(_app(tmp_path)) as client:
        store = client.app.state.settings_store
        store.upsert_provider(ProviderConfig(
            id="opencode-go", name="OpenCode Go", protocol="openai-chat",
            base_url="https://opencode.ai/inference/go",
            models=[
                ModelConfig(id="claude-haiku-5-5", name="Claude Haiku 5.5", context=1000,
                            efforts=["low"], default_effort="low",
                            protocol="anthropic-messages", enabled=False,
                            native_search=True, economy_context=True),
                ModelConfig(id="deepseek-v4.1-flash", name="old name", context=1000,
                            efforts=["low"], default_effort="low",
                            protocol="openai-chat", enabled=False, native_search=True,
                            economy_context=True),
            ],
        ), api_key="test-key")

        response = client.post("/api/providers/opencode-go/sync-models")
        assert response.status_code == 200
        data = response.json()
        ids = [m["id"] for m in data["provider"]["models"]]
        # 被禁用的模型保留，命中的模型更新元数据，目录里新增的追加
        assert ids == ["claude-haiku-5-5", "deepseek-v4.1-flash", "glm-5.4"]
        assert data["provider"]["models"][1]["name"] == "DeepSeek V4.1 Flash"
        assert data["provider"]["models"][1]["image"] is True
        assert data["provider"]["models"][0]["enabled"] is False
        assert data["provider"]["models"][0]["protocol"] == "anthropic-messages"
        assert data["provider"]["models"][0]["efforts"] == ["low"]
        assert data["provider"]["models"][0]["default_effort"] == "low"
        assert data["provider"]["models"][0]["native_search"] is True
        assert data["provider"]["models"][0]["economy_context"] is True
        # 命中目录的模型：更新元数据，但用户开关/保留字段及默认 effort 不能丢。
        assert data["provider"]["models"][1]["enabled"] is False
        assert data["provider"]["models"][1]["native_search"] is True
        assert data["provider"]["models"][1]["economy_context"] is True
        assert data["provider"]["models"][1]["efforts"] == ["low", "high", "max"]
        assert data["provider"]["models"][1]["default_effort"] == "low"
        assert data["provider"]["models"][1]["protocol"] == "openai-chat"
        # 新目录追加项保持启用。
        assert data["provider"]["models"][2]["enabled"] is True
        assert data["added"] == ["glm-5.4"]
        assert "claude-haiku-5-5" not in data["updated"]


def test_sync_requires_key_and_known_provider(tmp_path):
    with TestClient(_app(tmp_path)) as client:
        assert client.post("/api/providers/nope/sync-models").status_code == 404
        store = client.app.state.settings_store
        store.upsert_provider(default_settings()[0])
        assert client.post("/api/providers/deepseek/sync-models").status_code == 400
