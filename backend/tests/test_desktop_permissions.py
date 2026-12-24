"""Desktop shell contracts: remote-origin ACL, native folder picker, window chrome.

The Tauri main window loads the web UI from ``http://127.0.0.1:8787``, which is a
remote origin for Tauri. Tauri 2's IPC rejects custom app commands coming from a
non-local origin unless the app declares an ACL manifest (``build.rs``
``AppManifest``) and the capability grants the generated ``allow-*`` permissions
(otherwise: ``Command X not allowed by ACL`` — external links and the Xiaolan
pet silently stop working). These static checks pin that contract without
running a cargo/tauri build.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

# Order matters: it is the order build.rs lists commands and the order they are
# registered in generate_handler!.
COMMANDS = [
    "open_external_url",
    "pick_folder",
    "xiaolan_open",
    "xiaolan_close",
    "xiaolan_set_size",
    "xiaolan_reset_position",
    "xiaolan_position",
    "xiaolan_drag_start",
    "desktop_auth_token",
]

ALLOW_PERMISSIONS = [f"allow-{command.replace('_', '-')}" for command in COMMANDS]

REMOTE_URLS = ["http://127.0.0.1:8787/*", "http://localhost:8787/*"]


def _read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


def test_build_rs_declares_app_acl_manifest_with_all_commands():
    source = _read("src-tauri/build.rs")
    assert "tauri_build::try_build" in source
    assert "tauri_build::Attributes::new()" in source
    assert "app_manifest" in source
    assert "tauri_build::AppManifest::new()" in source
    listed = re.search(r"\.commands\(&\[(.*?)\]\)", source, re.S)
    assert listed, "build.rs must list app commands in AppManifest::commands(&[...])"
    assert re.findall(r'"([^"]+)"', listed.group(1)) == COMMANDS


def test_capability_grants_app_commands_to_main_and_pet_windows_over_loopback():
    capability = json.loads(_read("src-tauri/capabilities/default.json"))
    assert capability["windows"] == ["main", "xiaolan"]
    assert capability["remote"]["urls"] == REMOTE_URLS
    permissions = capability["permissions"]
    assert "core:default" in permissions
    for permission in ALLOW_PERMISSIONS:
        assert permission in permissions, permission
    # Generated app permissions are prefixless (no plugin prefix) and one per command.
    assert [p for p in permissions if p.startswith("allow-")] == ALLOW_PERMISSIONS


def test_lib_rs_implements_native_pick_folder_command():
    source = _read("src-tauri/src/lib.rs")
    assert "fn pick_folder() -> Result<Option<String>, String>" in source
    assert "#[tauri::command]" in source
    # macOS: osascript choose folder, cancel detection, trailing slash trimming.
    assert "osascript" in source
    assert "choose folder" in source
    assert "POSIX path of" in source
    assert "-128" in source and "User canceled" in source
    assert '"选择工作区文件夹"' in source
    # Windows and Linux native pickers without extra crates.
    assert "FolderBrowserDialog" in source
    assert "powershell" in source
    assert "zenity" in source and "kdialog" in source
    assert "Stdio::null()" in source
    # Registered in generate_handler! before xiaolan_open.
    handler = re.search(r"generate_handler!\[(.*?)\]", source, re.S)
    assert handler, "generate_handler! list missing"
    registered = re.findall(r"\b([a-z_][a-z0-9_]*)\b", handler.group(1))
    assert registered == COMMANDS
    assert registered.index("pick_folder") < registered.index("xiaolan_open")


def test_tauri_window_hides_native_title_and_enables_html5_drag_drop():
    config = json.loads(_read("src-tauri/tauri.conf.json"))
    window = config["app"]["windows"][0]
    assert window["label"] == "main"
    assert window["title"] == "BUDIAN HARNESS"
    assert window["url"] == "desktop-splash.html"
    assert window["hiddenTitle"] is True
    assert window["dragDropEnabled"] is False
    assert (window["width"], window["height"]) == (1080, 720)
    assert (window["minWidth"], window["minHeight"]) == (900, 600)
    assert window["resizable"] is True
