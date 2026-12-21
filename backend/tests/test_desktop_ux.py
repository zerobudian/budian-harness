"""Desktop UX contracts: full-window file drop overlay + native workspace picker.

Two layers, matching the repo's frontend testing style:

* ``backend/scripts/test-desktop-ux.mjs`` loads the real ``dist/app.js`` in the
  project's Node VM harness and drives drag/drop + picker flows end to end.
  This pytest wrapper runs it when Node is available.
* Static contracts below guard the pieces that are easy to regress: overlay
  markup in ``index.html``, the new ``file-drop.css`` (hidden by default, shown
  under ``html[data-file-drop]``, theme-aware, no card chrome), truthful image
  limits copied from the backend, English i18n, effort-drag preservation and
  the Tauri ``pick_folder`` bridge/fallback wiring in ``app.js``.
"""
from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from budian_harness.app import create_app
from budian_harness.config import Settings
from budian_harness.media import DEFAULT_MAX_IMAGE_BYTES
from budian_harness.providers import MockProvider

ROOT = Path(__file__).resolve().parents[2]
DIST = ROOT / "dist"
NODE_SCRIPT = ROOT / "backend" / "scripts" / "test-desktop-ux.mjs"
MEDIA_PY = ROOT / "backend" / "budian_harness" / "media.py"
APP_PY = ROOT / "backend" / "budian_harness" / "app.py"


def _read(name: str) -> str:
    return (DIST / name).read_text(encoding="utf-8")


def _rule(css: str, selector: str) -> str:
    """Return the declaration body of the first rule for ``selector``.

    The selector is matched followed by ``{`` so ``.file-drop-tile`` never
    matches ``.file-drop-tiles { ... }``.
    """
    parts = [re.escape(part) for part in selector.split()]
    match = re.search(r"\s+".join(parts) + r"\s*\{", css)
    assert match, f"missing CSS rule: {selector}"
    start = css.index("{", match.start())
    end = css.index("}", start)
    return re.sub(r"\s+", " ", css[start + 1 : end])


def _i18n_pairs(app: str) -> dict[str, str]:
    return dict(re.findall(r"'([^']+)':'([^']+)'", app))


# ---------------------------------------------------------------------------
# Behavioral suite (real Node VM run)
# ---------------------------------------------------------------------------


def test_node_desktop_ux_suite_passes():
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not installed")
    assert NODE_SCRIPT.is_file(), "backend/scripts/test-desktop-ux.mjs missing"
    completed = subprocess.run(
        [node, str(NODE_SCRIPT)],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        timeout=90,
    )
    assert completed.returncode == 0, completed.stdout + "\n" + completed.stderr
    assert "desktop UX checks passed" in completed.stdout


# ---------------------------------------------------------------------------
# Overlay markup + stylesheet
# ---------------------------------------------------------------------------


def test_overlay_markup_and_stylesheet_in_index():
    html = _read("index.html")
    css = _read("file-drop.css")

    assert '<div class="file-drop-overlay" id="fileDropOverlay" aria-hidden="true">' in html
    assert 'class="file-drop-card"' in html
    assert len(re.findall(r'class="file-drop-tile\b', html)) == 3, "expected 3 rounded icon tiles"
    assert "文件或图片拖动到此处即可添加" in html
    assert "图片限制：最多 8 张，每张 10MB" in html
    assert 'data-i18n="Drag files or images here to add them"' in html
    assert 'data-i18n="Image limit: up to 8 images, 10 MB each"' in html

    assert re.search(r'<link rel="stylesheet" href="file-drop\.css\?v=\d{8}[a-z]?">', html)
    assert 'href="file-drop.css?v=20261220d"' in html
    assert html.index("file-drop.css") < html.index("</head>"), "stylesheet link must be in <head>"
    assert "app.js?v=20261221b" in html, "app.js cache-bust query should be bumped"
    assert css.startswith("/* Full-window file drop overlay"), "unexpected file-drop.css content"
    # Overlay sits at the end of <body> after the app + dialog so it is an overlay,
    # not part of the layout (no layout shift).
    overlay_at = html.index('id="fileDropOverlay"')
    assert html.index('id="dialog"') < overlay_at < html.index("</body>")


def test_overlay_css_hidden_by_default_shown_on_data_flag():
    css = _read("file-drop.css")
    assert css.count("{") == css.count("}"), "unbalanced braces in file-drop.css"

    base = _rule(css, ".file-drop-overlay")
    assert "position: fixed;" in base
    assert "inset: 0;" in base
    assert "display: none;" in base, "overlay must be hidden by default"
    assert "pointer-events: none;" in base, "overlay must never block clicks/drops"
    assert "background: var(--fd-backdrop);" in base
    assert "backdrop-filter: blur(4px);" in base
    z_index = int(re.search(r"z-index:\s*(\d+)", base).group(1))
    assert z_index >= 1000, "overlay must sit above the app layers"

    shown = _rule(css, "html[data-file-drop] .file-drop-overlay")
    assert "display: flex;" in shown, "overlay must show under html[data-file-drop]"
    assert "html[data-file-drop] .file-drop-overlay" in css

    # Theme-aware dim + readable foreground on both themes (explicit dark theme
    # plus prefers-color-scheme fallback for before JS sets data-theme).
    assert ':root[data-theme="dark"] .file-drop-overlay' in css
    assert "@media (prefers-color-scheme: dark)" in css
    assert len(re.findall(r"--fd-backdrop:\s*rgba\(246, 246, 247", css)) >= 1
    assert len(re.findall(r"--fd-backdrop:\s*rgba\(8, 8, 9", css)) >= 2
    assert "--fd-fg: #171717;" in base and "--fd-fg-subtle: rgba(23, 23, 23, 0.62);" in base
    assert "--fd-fg: #f5f5f5;" in css and "--fd-fg-subtle: rgba(255, 255, 255, 0.66);" in css

    # DSH-like reference: 3 tiles + copy sit directly on the dimmed backdrop; no
    # card/dialog chrome around them.
    card = _rule(css, ".file-drop-card")
    assert "background: transparent;" in card, "no card box background"
    assert "border: 0;" in card, "no card border"
    assert "box-shadow: none;" in card, "no card shadow"
    assert "border-radius: 0;" in card, "no card radius"
    assert "flex-direction: column;" in card and "align-items: center;" in card
    assert "pointer-events: none;" in card

    title = _rule(css, ".file-drop-title")
    assert "font-size: 20px;" in title and "font-weight: 600;" in title
    hint = _rule(css, ".file-drop-hint")
    assert "font-size: 13px;" in hint
    tile = _rule(css, ".file-drop-tile")
    assert "width: 64px;" in tile and "height: 64px;" in tile
    tile_svg = _rule(css, ".file-drop-tile svg")
    assert "width: 30px;" in tile_svg and "height: 30px;" in tile_svg
    tiles = _rule(css, ".file-drop-tiles")
    assert "gap: 16px;" in tiles and "margin-bottom: 8px;" in tiles

    assert "!important" not in css, "avoid !important in the new stylesheet"
    reduced = _rule(css, "@media (prefers-reduced-motion: reduce)")
    assert "animation: none;" in reduced, "reduced-motion fallback missing"


# ---------------------------------------------------------------------------
# Truthful copy: overlay limits mirror backend media constants
# ---------------------------------------------------------------------------


def test_overlay_copy_matches_real_backend_limits():
    media = MEDIA_PY.read_text(encoding="utf-8")
    max_images = int(re.search(r"DEFAULT_MAX_IMAGES\s*=\s*(\d+)", media).group(1))
    max_image_bytes = int(re.search(r"DEFAULT_MAX_IMAGE_BYTES\s*=\s*([\d_]+)", media).group(1).replace("_", ""))

    # Keep the copy derived from the real constants: currently 8 images, 10MB each.
    assert max_images == 8
    assert max_image_bytes == 10_000_000
    assert max_image_bytes == DEFAULT_MAX_IMAGE_BYTES
    expected_zh = f"图片限制：最多 {max_images} 张，每张 {max_image_bytes // 1_000_000}MB"
    assert expected_zh == "图片限制：最多 8 张，每张 10MB"

    html = _read("index.html")
    assert expected_zh in html, "overlay subtext must state the backend's real limits"
    assert f"Image limit: up to {max_images} images, {max_image_bytes // 1_000_000} MB each" in html
    app = _read("app.js")
    assert f"'{expected_zh}':'Image limit: up to {max_images} images, {max_image_bytes // 1_000_000} MB each'" in app


def test_upload_endpoint_enforces_real_image_limit(tmp_path):
    """固定文案里的 10MB 必须与 /api/uploads 的真实边界一致，而不是源码常量巧合。"""
    settings = Settings(
        data_dir=tmp_path / "data", provider="mock", serve_ui=False,
    )
    with TestClient(create_app(settings, provider=MockProvider())) as client:
        accepted = client.post(
            "/api/uploads",
            data={"kind": "attachment"},
            files={"file": ("small.bin", b"x" * 16, "application/octet-stream")},
        )
        assert accepted.status_code == 200, accepted.text
        rejected = client.post(
            "/api/uploads",
            data={"kind": "attachment"},
            files={
                "file": (
                    "over.bin",
                    b"x" * (DEFAULT_MAX_IMAGE_BYTES + 1),
                    "application/octet-stream",
                ),
            },
        )
        assert rejected.status_code == 413, rejected.text


# ---------------------------------------------------------------------------
# i18n
# ---------------------------------------------------------------------------


def test_overlay_and_picker_copy_have_english_translations():
    app = _read("app.js")
    pairs = _i18n_pairs(app)
    expected = {
        "文件或图片拖动到此处即可添加": "Drag files or images here to add them",
        "图片限制：最多 8 张，每张 10MB": "Image limit: up to 8 images, 10 MB each",
        "无法打开文件夹选择器，请手动输入路径": "Could not open the folder picker. Enter the path manually.",
        "工作区已切换": "Workspace switched",
        "请输入绝对路径": "Enter an absolute path",
    }
    for zh, en in expected.items():
        assert pairs.get(zh) == en, f"missing/incorrect EN translation for {zh}: {pairs.get(zh)!r}"
    # Static overlay copy is translated by i18n.js via data-i18n (attribute holds EN).
    html = _read("index.html")
    assert f'data-i18n="{expected["文件或图片拖动到此处即可添加"]}"' in html
    assert f'data-i18n="{expected["图片限制：最多 8 张，每张 10MB"]}"' in html


# ---------------------------------------------------------------------------
# Drag & drop wiring
# ---------------------------------------------------------------------------


def _drag_section(app: str) -> str:
    start = app.index("let draggedEffort;")
    end = app.index("for(const [id,property,min,max,reverse] of [['leftGrip'", start)
    return app[start:end]


def test_drag_drop_handles_files_anywhere_with_depth_counter():
    app = _read("app.js")
    section = _drag_section(app)

    # Files are detected from dataTransfer.types; the old drop-zone restriction is gone.
    assert "Array.from(transfer.types||[]).includes('Files')" in section
    assert "closest('#feed,#conversation,#prompt,#composerArea')" not in app
    assert "fileDragDepth+=1" in section, "dragenter must increment the depth counter"
    assert "fileDragDepth=Math.max(0,fileDragDepth-1)" in section, "dragleave must decrement the counter"
    assert "event.relatedTarget===null" in section, "leaving-window check missing"
    for listener in ("dragenter", "dragleave", "dragover", "drop", "dragend", "dragstart"):
        assert f"document.addEventListener('{listener}'" in section, f"missing {listener} listener"
    assert "window.addEventListener('blur',hideFileDropOverlay)" in section

    # Overlay flag + aria-hidden toggling.
    assert "document.documentElement.dataset.fileDrop='true'" in section
    assert "delete document.documentElement.dataset.fileDrop" in section
    assert "overlay.setAttribute('aria-hidden','false')" in section
    assert "overlay.setAttribute('aria-hidden','true')" in section

    # Drop anywhere with files: consume, hide overlay, dispatch budian-files, focus prompt.
    assert "event.preventDefault();" in section
    assert "document.dispatchEvent(new CustomEvent('budian-files',{detail:files}))" in section
    assert "if(input&&typeof input.focus==='function')input.focus();" in section
    assert "document.documentElement.dataset.fileDrop" in section


def test_effort_drag_handling_preserved_and_not_hijacked():
    app = _read("app.js")
    section = _drag_section(app)

    # Dragging effort chips (text/plain) must still hit the existing [data-effort]
    # guards and reorder logic; file drops must not hijack them.
    assert "if(!isFileDrag(event))return;" in section
    assert "const effortTarget=closestTarget(event,'[data-effort]');" in section
    assert "if(effortTarget){event.preventDefault();return;}" in section
    assert "const effortDrop=closestTarget(event,'[data-effort]');" in section
    assert "if(effortDrop){hideFileDropOverlay();return;}" in section
    assert "efforts.splice(efforts.indexOf(draggedEffort),1);efforts.splice(to,0,draggedEffort);" in section
    assert "draggedEffort=target&&target.dataset?target.dataset.effort:undefined;" in section
    # Settings-page effort drag keeps its own handlers ([data-settings-effort]).
    settings = _read("settings-page.js")
    assert "closest('[data-settings-effort]')" in settings
    assert "draggedSettingLevel" in settings


# ---------------------------------------------------------------------------
# Native workspace folder picker
# ---------------------------------------------------------------------------


def _choose_function(app: str) -> str:
    start = app.index("async function chooseWorkspaceFolder()")
    end = app.index("function referenceName(ref)", start)
    return app[start:end]


def _apply_helper(app: str) -> str:
    start = app.index("function applyWorkspacePath(raw)")
    end = app.index("// 桌面壳（Tauri）桥", start)
    return app[start:end]


def test_choose_workspace_folder_uses_native_picker_bridge():
    app = _read("app.js")
    choose = _choose_function(app)
    helper = _apply_helper(app)

    # Same Tauri bridge detection as dist/xiaolan.js / dist/external-links.js.
    assert "window.__TAURI_INTERNALS__" in app
    assert "window.__TAURI__&&window.__TAURI__.core" in app
    assert "const invoke=tauriInvoke();" in choose
    assert "const picked=await invoke('pick_folder');" in choose
    assert "if(picked===null||picked===undefined||picked==='')return;" in choose, "cancel must be a silent no-op"
    assert "applyWorkspacePath(picked);" in choose

    # Error -> error toast + fallback to the manual dialog.
    assert "toast(t('无法打开文件夹选择器，请手动输入路径'));" in choose
    assert "openWorkspaceDialog();" in choose

    # Picker results are OS paths (Windows included): no startsWith('/') gate in choose.
    assert "startsWith" not in choose

    # Shared apply helper carries the full workspace-switch contract.
    for token in (
        "if(!workspaceNames.includes(path))workspaceNames.push(path);",
        "homeWorkspace=path;",
        "window.budianWorkspacePath=path;",
        "textPreview=null;",
        "notifyActiveSession();",
        "localStorage.setItem('budian-workspaces',JSON.stringify(workspaceNames));",
        "fetch('/api/workspaces',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({path,create:false})})",
        "closeDialog();renderStrip();renderSessions();renderFeed();toast(t('工作区已切换'));",
    ):
        assert token in helper, f"applyWorkspacePath missing: {token}"

    # Manual form submit reuses the same helper (single source of truth).
    submit = app[app.index("case 'workspacePathForm':") : app.index("case 'workspaceForm':")]
    assert "applyWorkspacePath(raw);break;" in submit
    assert "if(!raw.startsWith('/')){toast(t('请输入绝对路径'));$('workspacePath')?.focus();break;}" in submit

    # Normalisation strips trailing separators but preserves roots (Unix + Windows).
    assert "path=path.replace(/[\\\\/]+$/,'');" in app
    assert "if(/^[A-Za-z]:[\\\\/]$/.test(path))return path;" in app

    # "Add workspace" entry is still wired to the picker flow.
    assert "case 'choose-folder': chooseWorkspaceFolder();break;" in app


def test_browser_fallback_and_workspace_dialog_prefill():
    app = _read("app.js")
    choose = _choose_function(app)

    # No Tauri bridge -> manual path dialog (browser cannot get absolute paths).
    assert "if(!invoke){" in choose
    assert "openWorkspaceDialog();" in choose

    dialog_body = app[app.index("function openWorkspaceDialog(){") : app.index("function addWorkspaceName(name)")]
    # Only a real absolute path is prefilled; names like "不点 AI" stay empty.
    assert "const current=String(homeWorkspace||'').trim();" in dialog_body
    assert "const currentPath=current.startsWith('/')?current:'';" in dialog_body
    assert "escapeHTML(currentPath)" in dialog_body
    assert "const currentPath=String(homeWorkspace||'');" not in dialog_body, "old unconditional prefill still present"
