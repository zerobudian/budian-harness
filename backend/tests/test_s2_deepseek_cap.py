"""S2 线索只读验证：MiniMax M Plan DeepSeek-Flash 未配置 output 时
Anthropic 默认 max_tokens=4096。

不修改任何生产文件、不访问真实端点；只验证本地配置与请求体组装。
"""

from __future__ import annotations

from pathlib import Path

from budian_harness.providers.anthropic_messages import AnthropicMessagesProvider
from budian_harness.providers.base import ChatRequest, Message
from budian_harness.providers.router import ProviderRouter
from budian_harness.settings_store import (
    MemorySecretStore,
    ModelConfig,
    ProviderConfig,
    SettingsStore,
)

REPO_ROOT = Path(__file__).resolve().parents[2]


def _mplan_provider() -> ProviderConfig:
    """复刻 UI 预设创建 MiniMax M Plan 后的草稿模型配置。

    settings-page.js 的 presetModelCapability('minimax-mplan', id) 对
    DeepSeek-Flash 返回 output: null（model-picker.js minimaxPresetMetadata）。
    """

    return ProviderConfig(
        id="minimax-mplan",
        name="MiniMax M Plan",
        protocol="anthropic-messages",
        base_url="https://api.minimax.cn/anthropic",
        enabled=True,
        models=[
            ModelConfig(
                id="MiniMax-M4",
                name="MiniMax-M4",
                context=1_000_000,
                output=524_288,
                image=True,
                efforts=["low", "medium", "high", "xhigh", "max"],
                default_effort="high",
                protocol="anthropic-messages",
            ),
            ModelConfig(
                id="DeepSeek-Flash",
                name="DeepSeek-Flash",
                context=1_000_000,
                output=None,
                image=True,
                efforts=["low", "high", "max"],
                default_effort="high",
                protocol="anthropic-messages",
            ),
        ],
        api_key_ref="minimax-mplan",
    )


def test_ui_preset_source_has_null_output_for_deepseek_flash():
    picker = (REPO_ROOT / "dist" / "model-picker.js").read_text(encoding="utf-8")
    settings = (REPO_ROOT / "dist" / "settings-page.js").read_text(encoding="utf-8")

    assert (
        "'DeepSeek-Flash':{context:1000000,output:null,image:true,search:false,"
        "efforts:['low','high','max'],protocol:'OpenAI Chat',effort_field:'reasoning_effort'}"
        in picker
    )
    assert "preset==='minimax-mplan'?'Anthropic Messages'" in picker
    assert "'minimax-mplan':{name:'MiniMax M Plan'" in settings
    assert "models:['MiniMax-M4','DeepSeek-Flash']" in settings
    # 模型编辑表单没有 output 输入，保存时原样保留（预设的 null 不会被补值）。
    assert 'output:previous?.output??null' in settings
    assert 'name="output"' not in settings


def test_mplan_deepseek_flash_output_limit_is_none(tmp_path):
    secrets = MemorySecretStore()
    secrets.set("minimax-mplan", "test-key")
    store = SettingsStore(tmp_path / "settings.json", secrets)
    store.save([_mplan_provider()])
    router = ProviderRouter(store, secrets)

    assert router.output_limit("DeepSeek-Flash") is None
    assert router.output_limit("MiniMax-M4") == 524_288


def test_deepseek_flash_anthropic_body_falls_back_to_4096(tmp_path):
    secrets = MemorySecretStore()
    secrets.set("minimax-mplan", "test-key")
    store = SettingsStore(tmp_path / "settings.json", secrets)
    store.save([_mplan_provider()])
    router = ProviderRouter(store, secrets)

    route = router.resolve("DeepSeek-Flash")
    assert isinstance(route.adapter, AnthropicMessagesProvider)
    assert route.adapter.endpoint == "https://api.minimax.cn/anthropic/v1/messages"

    max_tokens = router.output_limit("DeepSeek-Flash")
    request = ChatRequest(
        model="DeepSeek-Flash",
        messages=[
            Message(role="system", content="sys"),
            Message(role="user", content="hi"),
        ],
        session_id="s2",
        effort="high",
        max_tokens=max_tokens,
    )
    body = route.adapter._body(request)

    assert request.max_tokens is None
    assert body["max_tokens"] == 4096
    assert body["output_config"] == {"effort": "high"}
    # 适配器只发 output_config.effort，不显式发 thinking/budget_tokens。
    assert "thinking" not in body
    assert "budget_tokens" not in body


def test_minimax_m4_uses_configured_output(tmp_path):
    secrets = MemorySecretStore()
    secrets.set("minimax-mplan", "test-key")
    store = SettingsStore(tmp_path / "settings.json", secrets)
    store.save([_mplan_provider()])
    router = ProviderRouter(store, secrets)

    route = router.resolve("MiniMax-M4")
    request = ChatRequest(
        model="MiniMax-M4",
        messages=[Message(role="user", content="hi")],
        session_id="s2",
        max_tokens=router.output_limit("MiniMax-M4"),
    )
    body = route.adapter._body(request)
    assert body["max_tokens"] == 524_288
