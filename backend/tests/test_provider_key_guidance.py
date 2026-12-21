"""Provider Key guidance: send precheck, auto-open setup, preset dedupe.

Runs ``backend/scripts/test-provider-key-guard.mjs`` (real api-bridge.js + model-picker.js
loader/auto-open + settings-page.js preset/onboarding code in Node VM sandboxes) and keeps
a few source contracts so regressions surface even if the Node script is skipped.
"""

from __future__ import annotations

import shutil
import subprocess
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
DIST = ROOT / "dist"
NODE_SCRIPT = ROOT / "backend" / "scripts" / "test-provider-key-guard.mjs"


def _read(name: str) -> str:
    return (DIST / name).read_text(encoding="utf-8")


def test_send_precheck_contracts():
    bridge = _read("api-bridge.js")
    # Guard only in real router mode with a configured provider list.
    assert 'if (typeof providerData === "undefined" || !providerData) return null;' in bridge
    assert 'if (providerData.mode !== "router" || !Array.isArray(providerData.configured)) return null;' in bridge
    # Any enabled provider containing the model with api_key_configured===true wins.
    assert "function providerKeyBlock()" in bridge
    assert "if (serving.some(provider => provider.api_key_configured === true)) return null;" in bridge
    assert "providerKeyBlock();" in bridge
    # All real send entry points are guarded before their request/impl call.
    send_fn = bridge[bridge.index("window.send = async function bridgeSend"):]
    assert send_fn.index("blockSendForMissingProviderKey()") < send_fn.index("const origin = draftContext();")
    for start_marker, gate in (
        ("async function sendQueuedNow(sid, queueId) {", "/promote"),
        ("window.send = async function bridgeSend", "await sendImpl("),
        ("async function enqueueMessage(sid, text, selected = []) {", "/messages"),
    ):
        start = bridge.index(start_marker)
        end = bridge.index(gate, start)
        body = bridge[start:end]
        assert re.search(
            r"if \(blockSendForMissingProviderKey\(\)\) return\b", body
        ), start_marker
    # Prompt is preserved: the guard returns before sendImpl can clear #prompt / set busy.
    assert "if (blockSendForMissingProviderKey()) return;" in bridge
    # Guidance has a registered English translation in the bridge's own i18n map.
    assert '"当前模型没有可用的 API Key，请先在供应商设置中配置后再发送。": "No API key is available for the current model.' in bridge


def test_auto_open_contracts():
    picker = _read("model-picker.js")
    assert "function providerHasUsableKeyedProvider()" in picker
    assert "provider.enabled!==false&&provider.api_key_configured===true&&Array.isArray(provider.models)&&provider.models.length>0" in picker
    assert "function attemptAutoOpenProviderSetup()" in picker
    assert "function maybeAutoOpenProviderSetup()" in picker
    assert "try{maybeAutoOpenProviderSetup();}catch(_){/* ignore */}" in picker
    assert "installProviderSetupAutoSettleGuards();\nloadProviderData();" in picker
    # Only router mode, only idle home, retry while startup loading, once per page load.
    assert "if(providerData.mode!=='router'||!Array.isArray(providerData.configured))return;" in picker
    assert "if(onboardingStep==='loading'){scheduleProviderSetupAutoRetry();return;}" in picker
    assert "if(typeof isHome!=='undefined'&&isHome!==true){markProviderSetupAutoSettled();return;}" in picker
    assert "if(typeof busy!=='undefined'&&busy===true){markProviderSetupAutoSettled();return;}" in picker
    assert "onboardingStep='provider'" in picker
    assert "const selector='[data-do=\"settings\"],[data-do=\"picker-settings\"],[data-do=\"finish-api-setup\"]';" in picker


def test_preset_dedupe_contracts():
    page = _read("settings-page.js")
    assert "function findExistingProviderForPreset(kind,site)" in page
    assert "function providerMatchesPresetIdentity(kind,provider)" in page
    assert "const existing=findExistingProviderForPreset(kind,site);" in page
    assert "selectSettingsProvider(existing.id);" in page
    assert "settingsDraft.preset=settingsDraft.preset||kind;" in page
    # Preset id / same site / identity matching, not a new provider when one exists.
    assert "const byId=list.find(provider=>provider&&provider.id===kind);" in page
    assert "if(sameSite.length)return sameSite.find(provider=>provider.api_key_configured===true)||sameSite[0];" in page
    # Unmatched presets still mint provider-<uuid> through randomUUID() (LAN HTTP fallback).
    assert "'provider-'+randomUUID()" in page
    assert "'provider-'+crypto.randomUUID()" not in page
    # Existing preset contracts preserved.
    assert "base_url:site?site.base_url:preset.base_url" in page
    assert "protocol:preset.protocol||'openai-chat'" in page


def test_provider_key_guard_node_script_passes():
    if not NODE_SCRIPT.is_file():
        pytest.fail("missing Node test script: backend/scripts/test-provider-key-guard.mjs")
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not available; skipping provider key guidance VM tests")
    proc = subprocess.run(
        [node, str(NODE_SCRIPT)],
        cwd=str(ROOT / "backend"),
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert proc.returncode == 0, f"provider key guard script failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    assert "provider key guidance: PASS" in proc.stdout
    for marker in (
        "send blocked without API key",
        "keyed provider wins over keyless defaults",
        "unserved/stale model blocked",
        "mock/loading modes never blocked",
        "auto-open only for router+no-key+idle-home",
        "provider presets reuse existing providers",
        "onboarding setup flow still works",
    ):
        assert marker in proc.stdout, f"missing coverage marker: {marker}"
