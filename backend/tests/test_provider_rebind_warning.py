"""Base URL rebind warning must gate the save, not just arrive after it."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

DIST = Path(__file__).resolve().parents[2] / "dist"


def _settings_source() -> str:
    return (DIST / "settings-page.js").read_text(encoding="utf-8")


def _function(source: str, name: str, next_name: str) -> str:
    start = source.index(f"function {name}(")
    end = source.index(f"\nfunction {next_name}(", start)
    return source[start:end]


def test_provider_rebind_message_requires_stored_key_and_no_new_key():
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not installed")
    function = _function(_settings_source(), "providerRebindMessage", "confirmProviderRebind")
    script = (
        "const t=(s,params={})=>s.replace(/\\{(\\w+)\\}/g,(_,k)=>params[k]??'');\n"
        + function
        + "\nconst previous={base_url:'https://old.example/v1',api_key_configured:true};\n"
        "console.log(JSON.stringify({\n"
        "changed:providerRebindMessage(previous,'https://new.example/v1',false),\n"
        "same:providerRebindMessage(previous,'https://old.example/v1/',false),\n"
        "newkey:providerRebindMessage(previous,'https://new.example/v1',true),\n"
        "nokey:providerRebindMessage({...previous,api_key_configured:false},'https://new.example/v1',false),\n"
        "newProvider:providerRebindMessage(null,'https://new.example/v1',false)\n"
        "}));\n"
    )
    completed = subprocess.run(
        [node, "-e", script], capture_output=True, text=True, check=True, timeout=20,
    )
    data = json.loads(completed.stdout)
    assert "old.example" in data["changed"] and "new.example" in data["changed"]
    assert data["same"] == data["newkey"] == data["nokey"] == data["newProvider"] == ""


def test_provider_save_asks_before_put_and_consumes_backend_warning():
    source = _settings_source()
    start = source.index("async function saveSettingsProvider(form){")
    end = source.index("\nfunction handleSettingsPageAction", start)
    save = source[start:end]
    confirm_at = save.index("await confirmProviderRebind(rebindWarning)")
    put_at = save.index("providerApi('/api/providers/'")
    assert confirm_at < put_at
    assert "if(rebindWarning&&!await confirmProviderRebind(rebindWarning))return;" in save
    assert "result.data?.warning" in save
    assert "toast(warning?t(warning):t('供应商配置已保存到后端'))" in save

    assert "button('cancel-provider-rebind'" in source
    assert "button('confirm-provider-rebind'" in source
    assert "resolve(action==='confirm-provider-rebind')" in source
    assert "if(providerRebindResolver){const resolve=providerRebindResolver;providerRebindResolver=null;resolve(false);}" in source
