"""Quick-command presets in basic settings and the # picker backend API."""

from __future__ import annotations

from pathlib import Path

import pytest
from budian_harness.app import create_app
from budian_harness.config import Settings
from budian_harness.providers import MockProvider
from budian_harness.settings_store import (
    BASIC_QUICK_COMMANDS_MAX,
    SettingsError,
    load_basic_settings,
    save_basic_settings,
)
from fastapi.testclient import TestClient


def _client(tmp_path: Path) -> TestClient:
    settings = Settings(data_dir=tmp_path / "data", provider="mock", serve_ui=False)
    return TestClient(create_app(settings, provider=MockProvider()))


def test_default_quick_commands_include_requested_bilingual_presets(tmp_path: Path):
    data = load_basic_settings(tmp_path / "data")
    commands = data["quick_commands"]
    by_trigger = {item["trigger"]: item for item in commands}

    assert {"fuck", "review", "code-audit", "ui-audit"} <= set(by_trigger)
    assert all(item["enabled"] is True and item["preset"] is True for item in commands)

    fuck = by_trigger["fuck"]
    assert "死脑筋的傻逼 coding agent" in fuck["prompt"]
    assert "少废话、少浪费 token、少让我重复" in fuck["prompt"]
    assert fuck["prompt_en"].startswith("You stubborn, fucking idiot coding agent!")
    assert "stop wasting tokens" in fuck["prompt_en"]

    review = by_trigger["review"]
    assert "审视你刚才的回答、修改和工具调用" in review["prompt"]
    assert "review your previous answer" in review["prompt_en"]

    code_audit = by_trigger["code-audit"]
    assert "对相关代码做一次严格审计" in code_audit["prompt"]
    assert "strict audit of the relevant code" in code_audit["prompt_en"]

    ui_audit = by_trigger["ui-audit"]
    assert "对界面做一次严格审计" in ui_audit["prompt"]
    assert "strict UI audit" in ui_audit["prompt_en"]


def test_quick_commands_api_roundtrip_partial_update_and_clear(tmp_path: Path):
    with _client(tmp_path) as client:
        initial = client.get("/api/settings/basic")
        assert initial.status_code == 200
        assert len(initial.json()["quick_commands"]) == 4

        commands = [
            {
                "id": "preset-fuck",
                "trigger": "fuck",
                "prompt": "中文提示词",
                "prompt_en": "English prompt",
                "enabled": False,
                "preset": True,
            },
            {
                "id": "custom-release",
                "trigger": "ShipIt",
                "prompt": "发布前核对全部测试与变更日志。",
                "enabled": True,
                "preset": False,
            },
        ]
        saved = client.put("/api/settings/basic", json={"quick_commands": commands})
        assert saved.status_code == 200, saved.text
        saved_commands = saved.json()["quick_commands"]
        assert saved_commands[0]["enabled"] is False
        assert saved_commands[0]["prompt_en"] == "English prompt"
        assert saved_commands[1]["trigger"] == "ShipIt"
        assert saved_commands[1]["prompt_en"] == ""

        # 只写自定义指令时不能把快捷指令覆盖回默认列表或空列表。
        partial = client.put(
            "/api/settings/basic", json={"custom_instructions": "KEEP INSTRUCTIONS"}
        )
        assert partial.status_code == 200, partial.text
        data = client.get("/api/settings/basic").json()
        assert data["custom_instructions"] == "KEEP INSTRUCTIONS"
        assert [item["id"] for item in data["quick_commands"]] == [
            "preset-fuck",
            "custom-release",
        ]

        # 显式清空会持久化空列表；以后再读取不能自动复活预设。
        cleared = client.put("/api/settings/basic", json={"quick_commands": []})
        assert cleared.status_code == 200, cleared.text
        assert cleared.json()["quick_commands"] == []
        assert client.get("/api/settings/basic").json()["quick_commands"] == []

        # 非法内容返回 400，并且不破坏已经保存的空列表。
        invalid_lists = [
            [
                {"id": "a", "trigger": "review", "prompt": "one"},
                {"id": "b", "trigger": "Review", "prompt": "two"},
            ],
            [{"id": "a", "trigger": "has space", "prompt": "one"}],
            [{"id": "a", "trigger": "has#hash", "prompt": "one"}],
            [{"id": "a", "trigger": "empty", "prompt": "   "}],
            [{"id": "a", "trigger": "#", "prompt": "one"}],
        ]
        for invalid in invalid_lists:
            rejected = client.put(
                "/api/settings/basic", json={"quick_commands": invalid}
            )
            assert rejected.status_code == 400, (invalid, rejected.text)
        assert client.get("/api/settings/basic").json()["quick_commands"] == []


def test_quick_command_limits_and_normalization(tmp_path: Path):
    data_dir = tmp_path / "data"
    saved = save_basic_settings(
        data_dir,
        {
            "quick_commands": [
                {
                    "trigger": " #Demo ",
                    "prompt": "  keep\n\nthis\tprompt  ",
                    "prompt_en": "  keep english  ",
                }
            ]
        },
    )
    command = saved["quick_commands"][0]
    assert command["trigger"] == "Demo"
    assert command["prompt"] == "keep\n\nthis\tprompt"
    assert command["prompt_en"] == "keep english"
    assert command["id"] == "quick-1"
    assert command["enabled"] is True and command["preset"] is False

    with pytest.raises(SettingsError):
        save_basic_settings(
            data_dir,
            {"quick_commands": [{"trigger": "a", "prompt": "x" * 8001}]},
        )
    with pytest.raises(SettingsError):
        save_basic_settings(
            data_dir,
            {
                "quick_commands": [
                    {"trigger": f"word-{index}", "prompt": "ok"}
                    for index in range(BASIC_QUICK_COMMANDS_MAX + 1)
                ]
            },
        )

    # 文件里缺少字段时给默认预设；列表里的脏条目被跳过。
    data_dir.mkdir(parents=True, exist_ok=True)
    (data_dir / "basic.json").write_text(
        '{"custom_instructions":"kept"}', encoding="utf-8"
    )
    assert len(load_basic_settings(data_dir)["quick_commands"]) == 4
    (data_dir / "basic.json").write_text(
        '{"quick_commands":[{"trigger":"ok","prompt":"valid"},{"trigger":"bad space","prompt":"x"}]}',
        encoding="utf-8",
    )
    commands = load_basic_settings(data_dir)["quick_commands"]
    assert [item["trigger"] for item in commands] == ["ok"]


def test_quick_commands_api_rejects_oversized_inputs(tmp_path: Path):
    with _client(tmp_path) as client:
        assert (
            client.put(
                "/api/settings/basic",
                json={"quick_commands": [{"trigger": "x" * 33, "prompt": "ok"}]},
            ).status_code
            == 422
        )
        assert (
            client.put(
                "/api/settings/basic",
                json={"quick_commands": [{"trigger": "ok", "prompt": "x" * 8001}]},
            ).status_code
            == 422
        )
        assert (
            client.put(
                "/api/settings/basic",
                json={
                    "quick_commands": [
                        {"trigger": f"t{index}", "prompt": "ok"}
                        for index in range(BASIC_QUICK_COMMANDS_MAX + 1)
                    ]
                },
            ).status_code
            == 422
        )
