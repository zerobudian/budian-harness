from __future__ import annotations

from pathlib import Path

DIST = Path(__file__).resolve().parents[2] / "dist"


def _read(name: str) -> str:
    return (DIST / name).read_text(encoding="utf-8")


def test_about_exposes_check_and_manual_update_actions():
    settings = _read("settings-page.js")
    assert "function updateAboutMarkup()" in settings
    assert "button('update-check',t('检查更新')" in settings
    assert "button('update-manual',t('手动更新')" in settings
    assert "if(action==='update-check')" in settings
    assert "if(action==='update-manual')" in settings
    assert "runUpdateCheck(false)" in settings
    assert "runUpdateCheck(true)" in settings


def test_update_dialog_has_update_and_skip_actions():
    settings = _read("settings-page.js")
    assert 'data-do="update-skip"' in settings
    assert 'data-do="update-apply"' in settings
    assert "t('更新')" in settings
    assert "t('跳过此版本')" in settings
    assert "if(action==='update-skip')" in settings
    assert "if(action==='update-apply')" in settings


def test_startup_auto_check_is_wired_and_24h_throttle_is_server_side():
    app = _read("app.js")
    settings = _read("settings-page.js")
    assert "window.maybeAutoCheckUpdates" in app
    assert "window.maybeAutoCheckUpdates=maybeAutoCheckUpdates" in settings
    assert "updateFetch('/api/update/check',{method:'POST',body:{force:false}})" in settings
    assert "if(result.checked&&result.update_available&&!result.skipped&&result.should_prompt&&result.latest)" in settings
    assert "body:{force:true}" in settings
    assert "CHECK_INTERVAL_SECONDS = 24 * 60 * 60" in (DIST.parent / "backend" / "budian_harness" / "updates.py").read_text(encoding="utf-8")


def test_desktop_update_prompt_links_to_github_release():
    settings = _read("settings-page.js")
    assert "function updateReleaseUrl(" in settings
    assert "data&&data.can_apply===false" in settings
    assert 'data-do="update-release"' in settings
    assert "t('前往 GitHub 下载')" in settings
    assert "当前运行方式无法自动更新；请前往 GitHub Releases 下载并安装新版本。" in settings
    assert "if(manual&&result.can_apply!==false)" in settings
    assert "window.open(updateReleaseUrl({release_url:value}),'_blank','noopener,noreferrer')" in settings
    assert "https://github.com/zerobudian/budian-harness/releases/latest" in settings
