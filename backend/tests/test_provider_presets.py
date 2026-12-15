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


def test_preset_site_menu_anchors_to_stable_add_provider_trigger():
    """GLM/MiniMax 的二级站点菜单要贴着“添加供应商”，不能用已被替换的选项元素做锚点。"""
    page = _read("settings-page.js")
    assert "beginProviderPreset(value,document.querySelector('[data-do=\"add-provider\"]'))" in page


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
