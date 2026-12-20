"""新增预设供应商的前端契约：GLM / MiniMax 各带国内站与国外站。

站点只决定 base_url，模型列表共用一份；这些字符串是用户点「添加供应商」后能
看到的内容，改错会导致选站后请求打到错误域名，所以锁住源码。
"""

from pathlib import Path

DIST = Path(__file__).resolve().parents[2] / "dist"


def _read(name: str) -> str:
    return (DIST / name).read_text(encoding="utf-8")


def test_glm_preset_has_two_sites_and_models():
    page = _read("settings-page.js")
    assert "glm:{name:'GLM'" in page
    assert "https://open.bigmodel.cn/api/paas/v4" in page
    assert "https://api.z.ai/api/paas/v4" in page
    assert "models:['glm-5.4','glm-5.3-flash']" in page
    # 站点是同一个预设的分支，不是两个独立供应商
    assert "sites:[{id:'cn',label:'国内站'" in page


def test_minimax_preset_has_two_sites_and_deepseek_flash():
    page = _read("settings-page.js")
    assert "minimax:{name:'MiniMax'" in page
    assert "https://api.minimax.cn/v1" in page
    assert "https://api.minimax.io/v1" in page
    assert "models:['MiniMax-M4','DeepSeek-Flash']" in page


def test_minimax_mplan_preset_uses_anthropic_endpoints():
    page = _read("settings-page.js")
    assert "'minimax-mplan':{name:'MiniMax M Plan'" in page
    assert "https://api.minimax.cn/anthropic" in page
    assert "https://api.minimax.io/anthropic" in page
    assert "platform.minimaxi.com/console/plan" in page
    # M Plan 订阅走 Anthropic 兼容协议，与按量计费预设的 /v1 端点区分。
    assert "protocol:'anthropic-messages'" in page
    # 模型能力沿用 MiniMax 预设（上下文、输出、档位与图片理解）。
    mplan = page.split("'minimax-mplan':{", 1)[1].split("custom:{", 1)[0]
    assert "models:['MiniMax-M4','DeepSeek-Flash']" in mplan
    # 添加供应商菜单有独立入口。
    assert "['minimax-mplan','MiniMax M Plan',t('预设')]" in page
    # 预设草稿的默认协议可被预设覆盖，而不是写死 openai-chat。
    assert "protocol:preset.protocol||'openai-chat'" in page
    # 保存后仅剩 base_url，按 /anthropic 区分 M Plan 与按量计费预设的 Key 链接。
    assert "includes('/anthropic')?'minimax-mplan':'minimax'" in page


def test_preset_provider_marks_include_minimax_svg():
    picker = _read("model-picker.js")
    assert "assets/minimax.svg" in picker
    assert "provider.preset==='minimax-mplan'" in picker
    assert (DIST / "assets" / "minimax.svg").is_file()
    assert "official-minimax" in picker
    # M Plan 的模型元数据映射到 Anthropic Messages 协议。
    assert "(preset==='minimax'||preset==='minimax-mplan')?minimaxPresetMetadata" in picker
    assert "preset==='minimax-mplan'?'Anthropic Messages'" in picker


def test_preset_provider_marks_include_glm_svg():
    picker = _read("model-picker.js")
    page = _read("settings-page.js")
    assert "assets/glm.svg" in picker
    assert "official-glm" in picker
    assert "function isGlmProvider(provider)" in picker
    assert "isGlmProvider(provider)" in picker
    assert (DIST / "assets" / "glm.svg").is_file()
    # 保存后的 GLM 供应商仍能识别回预设，用于模型页 Key 链接等。
    assert "isGlmProvider(p)?'glm'" in page


def test_preset_site_menu_anchors_to_stable_add_provider_trigger():
    """GLM/MiniMax 的二级站点菜单要贴着“添加供应商”，不能用已被替换的选项元素做锚点。"""
    page = _read("settings-page.js")
    assert "beginProviderPreset(value,document.querySelector('[data-do=\"add-provider\"]'))" in page


def test_onboarding_setup_offers_all_provider_presets():
    """首次配置向导的“选择供应商”页必须能选 GLM、MiniMax（按量）与 MiniMax M Plan。"""
    page = _read("settings-page.js")
    choices = (
        "const choices=[['deepseek','DeepSeek'],['opencode-go','OpenCode Go'],"
        "['glm','GLM'],['minimax','MiniMax'],['minimax-mplan','MiniMax M Plan'],"
        "['custom',t('自定义供应商')]];"
    )
    assert choices in page


def test_preset_site_selection_resolves_base_url():
    page = _read("settings-page.js")
    assert "function startProviderPresetDraft(kind,siteId)" in page
    assert "base_url:site?site.base_url:preset.base_url" in page
    assert "choose-preset-site" in page
    assert "t('选择站点')" in page


def test_preset_models_carry_capability_metadata():
    picker = _read("model-picker.js")
    assert "glmPresetMetadata" in picker and "minimaxPresetMetadata" in picker
    for model in ("'glm-5.4'", "'glm-5.3-flash'", "'MiniMax-M4'", "'DeepSeek-Flash'"):
        assert model in picker, model
    assert "preset==='glm'?glmPresetMetadata" in picker
