"""Phase 3 前端行为回归（审计 M30）：Node VM + 最小 DOM 桩驱动真实 dist 脚本。

与既有静态契约测试互补：这里不匹配源码字符串，而是在 Node vm 里加载
`dist/i18n.js`、`app.js`、`api-bridge.js`（及设置页/模型选择器）执行真实点击、
发送、WS 事件与 HTTP 回执，再断言用户可见结果和实际请求目标。
"""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

FIXTURES = Path(__file__).resolve().parent / "fixtures"
SCENARIOS = FIXTURES / "phase3_scenarios.js"


def _run(scenario: str) -> dict:
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not installed")
    completed = subprocess.run(
        [node, str(SCENARIOS), scenario],
        capture_output=True,
        text=True,
        check=True,
        timeout=40,
    )
    try:
        return json.loads(completed.stdout)
    except json.JSONDecodeError as exc:  # pragma: no cover - fixture diagnostics
        raise AssertionError(
            f"scenario {scenario} did not return JSON\nstdout={completed.stdout!r}\nstderr={completed.stderr!r}"
        ) from exc


def test_switch_race_sends_to_newly_selected_session():
    data = _run("switch_race")
    assert data["postUrls"], "send() did not issue POST /api/sessions/.../messages"
    assert all(url.startswith("/api/sessions/s2/messages") for url in data["postUrls"]), data
    assert not any("/api/sessions/s1/" in url for url in data["postUrls"]), data
    assert data["state"]["active"] == "s2"
    assert data["state"]["s1Count"] == 0, "switched-away session received the message"
    assert data["state"]["s2Count"] == 1
    assert data["state"]["s2Texts"] == ["hello"]


def test_switch_race_compact_targets_newly_selected_session():
    data = _run("switch_race_compact")
    assert data["compactUrls"], "send('/compact') did not issue POST /compact"
    assert all(url.startswith("/api/sessions/s2/compact") for url in data["compactUrls"]), data
    assert not any("/api/sessions/s1/" in url for url in data["compactUrls"]), data


def test_model_preference_survives_reload():
    data = _run("model_preference")
    assert data["saved"] == {"model": "m2", "effort": "low", "providerId": "p2"}, data
    assert data["restored"] == {
        "model": "m2",
        "effort": "low",
        "providerId": "p2",
        "label": "m2",
    }, data


def test_ultra_survives_run_started_sync():
    data = _run("ultra_after_run_started")
    assert data["effort"] == "ultra", data
    assert data["label"] == "Ultra", data
    assert "ultra" in data["levels"], data
    assert json.loads(data["pref"])["effort"] == "ultra", data


def test_persistent_survives_run_started_sync():
    data = _run("persistent_after_run_started")
    assert data["effort"] == "persistent", data
    assert data["label"] == "persistent", data
    assert "persistent" in data["levels"], data
    assert json.loads(data["pref"])["effort"] == "persistent", data


def test_route_flow_syncs_store_and_browser_history():
    data = _run("route_flow")
    initial = data["initial"]
    assert initial["active"] == "s2" and initial["isHome"] is False
    assert initial["hash"] == "#session/s2"
    assert initial["route"] == {
        "page": "session", "id": "s2", "hash": "#session/s2", "sessionId": "s2",
    }
    assert initial["storeActive"] == "s2"
    assert initial["storeRoute"]["page"] == "session"
    assert initial["storeRoute"]["sessionId"] == "s2"

    settings = data["settings"]
    assert settings["hash"] == "#settings"
    assert settings["route"]["page"] == "settings"
    assert settings["route"]["sessionId"] == "s2"
    assert settings["history"] == {
        "page": "settings",
        "returnHash": "#session/s2",
        "sessionId": "s2",
        "fromApp": True,
    }
    assert settings["settingsHidden"] is False
    assert settings["usageHidden"] is True
    assert settings["appHidden"] is True
    assert settings["active"] == "s2"

    usage = data["usage"]
    assert usage["hash"] == "#usage"
    assert usage["route"]["page"] == "usage"
    assert usage["route"]["sessionId"] == "s2"
    assert usage["history"]["returnHash"] == "#settings"
    assert usage["history"]["sessionId"] == "s2"
    assert usage["usageHidden"] is False
    assert usage["settingsHidden"] is True
    assert usage["appHidden"] is True

    for state in (data["backSettings"], data["forwardSettings"]):
        assert state["hash"] == "#settings"
        assert state["settingsHidden"] is False
        assert state["usageHidden"] is True
        assert state["appHidden"] is True
        assert state["active"] == "s2"
        assert state["storeRoute"]["page"] == "settings"
    for state in (data["backSession"],):
        assert state["hash"] == "#session/s2"
        assert state["settingsHidden"] is True
        assert state["usageHidden"] is True
        assert state["appHidden"] is False
        assert state["active"] == "s2"
        assert state["storeRoute"] == {
            "page": "session", "id": "s2", "hash": "#session/s2", "sessionId": "s2",
        }
    assert data["forwardUsage"]["hash"] == "#usage"
    assert data["forwardUsage"]["usageHidden"] is False
    assert data["forwardUsage"]["settingsHidden"] is True


def test_refresh_restores_session_behind_settings_and_usage():
    data = _run("route_refresh")
    settings = data["settingsState"]
    assert settings["active"] == "s2" and settings["isHome"] is False
    assert settings["hash"] == "#settings"
    assert settings["route"]["page"] == "settings"
    assert settings["route"]["sessionId"] == "s2"
    assert settings["history"]["sessionId"] == "s2"
    assert settings["settingsHidden"] is False
    assert settings["appHidden"] is True

    settings_back = data["settingsBack"]
    assert settings_back["hash"] == "#session/s2"
    assert settings_back["active"] == "s2"
    assert settings_back["settingsHidden"] is True
    assert settings_back["appHidden"] is False

    usage = data["usageState"]
    assert usage["active"] == "s2" and usage["isHome"] is False
    assert usage["hash"] == "#usage"
    assert usage["route"]["page"] == "usage"
    assert usage["route"]["sessionId"] == "s2"
    assert usage["history"]["sessionId"] == "s2"
    assert usage["usageHidden"] is False
    assert usage["settingsHidden"] is True
    assert usage["appHidden"] is True

    usage_back_settings = data["usageBackSettings"]
    assert usage_back_settings["hash"] == "#settings"
    assert usage_back_settings["active"] == "s2"
    assert usage_back_settings["settingsHidden"] is False
    assert usage_back_settings["usageHidden"] is True
    assert usage_back_settings["appHidden"] is True

    usage_back_session = data["usageBackSession"]
    assert usage_back_session["hash"] == "#session/s2"
    assert usage_back_session["active"] == "s2"
    assert usage_back_session["settingsHidden"] is True
    assert usage_back_session["usageHidden"] is True
    assert usage_back_session["appHidden"] is False


def test_prompt_drafts_survive_session_switch_and_reload():
    data = _run("draft_persistence")
    assert data["s1Draft"] == ""
    assert data["restored"] == "s2 draft"
    assert data["saved"] == {"s2": "s2 draft"}
    assert data["reloaded"] == "s2 draft"
    assert data["reloadedState"]["active"] == "s2"
    assert data["reloadedState"]["hash"] == "#session/s2"
    assert data["reloadedState"]["route"]["id"] == "s2"
    assert data["reloadedState"]["storeActive"] == "s2"
    assert json.loads(data["shared"]) == {"active": "s2", "sessions": 2}


def test_running_session_switch_allows_returning_to_running_session():
    data = _run("running_session_switch")
    assert data["running"] == {"busy": True, "active": "s1", "isHome": False}
    assert data["directBlocked"] == {
        "busy": True,
        "active": "s1",
        "isHome": False,
        "toast": "请先停止当前运行，再切换会话",
    }
    # 首页会清掉旧会话的本地 busy 状态，不让首页残留运行态。
    assert data["home"] == {"busy": False, "active": "s1", "isHome": True}
    # 从首页切到其它会话不再被旧 busy 阻挡。
    assert data["awayFromHome"] == {"busy": False, "active": "s2", "isHome": False}
    # 返回仍在运行的会话时按该会话的 activeRun 元数据恢复运行态。
    assert data["returning"] == {"busy": True, "active": "s1", "isHome": False}


def test_queue_withdraw_targets_ids_and_keeps_local_indexes_synced():
    data = _run("queue_withdraw_by_id")
    assert data["afterFirst"]["queue"] == ["same", "same"]
    assert data["afterSecond"]["queue"] == ["same"]
    assert data["afterSecond"]["toast"] == "已撤回排队消息"
    assert data["deletes"] == ["q1", "q3"]
    assert data["remaining"] == ["q2"]


def test_network_error_keeps_pending_user_message_when_run_may_be_alive():
    data = _run("network_error_keeps_pending")
    assert data["afterError"]["userCount"] == 1
    assert data["afterError"]["toast"] == "网络中断，运行仍在继续"
    assert data["afterReceipt"] == {"userCount": 1, "ids": ["m1"]}


def test_stale_transient_after_terminal_does_not_resurrect_busy():
    data = _run("stale_transient_after_terminal")
    assert data["busy"] is False
    assert data["assistantText"] == ""


def test_late_receipts_after_terminal_do_not_rearm_busy():
    data = _run("late_receipt_after_terminal")
    assert data["accepted"] == {"terminalBusy": False, "after": False}
    assert data["conflict"] == {"terminalBusy": False, "after": False}


def test_cancel_ack_clears_busy_only_for_the_same_run():
    data = _run("cancel_ack_clears_busy")
    assert data["ended"] == {"busy": False, "toast": "运行已结束"}
    assert data["newRun"]["busy"] is True


def test_reasoning_replay_rebuilds_thinking_step():
    data = _run("reasoning_replay")
    assert data["text"] == "answer"
    assert data["reasoning"] == "thought body"
    assert len(data["tools"]) == 1
    tool = data["tools"][0]
    assert tool["type"] == "thinking"
    assert tool["id"] == "think-m1-1"
    assert tool["reasoning"] == "thought body"
    assert tool["seconds"] == 3
    assert tool["active"] is False


def test_picker_filters_disabled_preset_models():
    data = _run("picker_filtering_and_presets")
    enabled = ["deepseek-v4.1-flash", "glm-5.3", "kimi-k3.1-pro", "minimax-m4"]
    assert data["routerIds"] == enabled
    assert data["previewIds"] == enabled
    assert data["routerQuota"] is True
    assert data["previewQuota"] is False
    assert data["presets"] == enabled + ["glm-5.4", "claude-haiku-5-5", "gpt-6-luna"]
    assert data["metadata"] == {
        "deepseek-v4.1-flash": True,
        "glm-5.3": True,
        "kimi-k3.1-pro": True,
        "minimax-m4": True,
        "glm-5.4": False,
        "claude-haiku-5-5": False,
        "gpt-6-luna": False,
    }


def test_session_memory_panel_loads_edits_clears_and_stays_isolated():
    data = _run("session_memory_flow")
    assert data["initialHasSections"] is True
    assert data["initial"]["sessionId"] == "s1"
    assert data["initial"]["status"] == "ready"
    assert data["initial"]["drafts"] == {
        "user_instruction": "", "session_rules": "", "experience": "",
    }
    assert data["saved"]["drafts"] == {
        "user_instruction": "先完成记忆入口",
        "session_rules": "只改当前会话",
        "experience": "第一条\n第二条",
    }
    assert data["saved"]["notice"] == "已保存当前会话经验"
    assert data["saved"]["error"] == ""
    assert data["onS2"]["sessionId"] == "s2"
    assert data["onS2"]["drafts"] == {
        "user_instruction": "", "session_rules": "", "experience": "",
    }
    assert data["backOnS1"]["drafts"] == data["saved"]["drafts"]
    assert data["cleared"]["drafts"] == {
        "user_instruction": "", "session_rules": "", "experience": "",
    }
    assert data["cleared"]["notice"] == "已清空当前会话经验"
    assert data["puts"] == [
        {"sid": "s1", "kind": "directives", "body": {
            "user_instruction": "先完成记忆入口", "session_rules": "只改当前会话",
        }},
        {"sid": "s1", "kind": "experience", "body": {"entries": ["第一条", "第二条"]}},
        {"sid": "s1", "kind": "directives", "body": {
            "user_instruction": "", "session_rules": "",
        }},
        {"sid": "s1", "kind": "experience", "body": {"entries": []}},
    ]
    assert all(put["sid"] == "s1" for put in data["puts"])
    assert data["memory"]["s2"]["directives"]["updated_at"] == ""
    assert data["memory"]["s2"]["experience"]["entries"] == []


def test_session_memory_ignores_stale_save_after_session_round_trip():
    data = _run("session_memory_stale_response")
    assert data["saveStarted"] is True
    assert data["before"]["sessionId"] == "s1"
    assert data["before"]["drafts"] == {
        "user_instruction": "", "session_rules": "", "experience": "",
    }
    assert data["after"] == {
        "sessionId": "s1",
        "drafts": {"user_instruction": "", "session_rules": "", "experience": ""},
        "notice": "",
        "saving": "",
    }


def test_compaction_markers_live_replay_and_recovery():
    data = _run("compaction_markers")
    pending = data["pending"]
    assert [m["compaction"] for m in pending["compactions"]] == ["running"], pending
    assert pending["compactions"][0]["text"] == "正在压缩上下文"
    assert not pending["toast"], "compaction success must not use a toast"

    after_event = data["afterEvent"]
    assert [m["compaction"] for m in after_event["compactions"]] == ["done"], after_event
    assert after_event["compactions"][0]["text"] == "已压缩上下文"
    assert after_event["compactions"][0]["eventId"] == "evt-c1"
    assert not after_event["toast"], after_event

    # HTTP 回执与 WS 完成事件必须合并为同一条标记。
    after_response = data["afterResponse"]
    assert [m["compaction"] for m in after_response["compactions"]] == ["done"], after_response
    assert not after_response["toast"], after_response

    # 重启后只回放持久 context.compacted：标记仍在，不出现进行中状态。
    replay = data["replay"]
    assert [m["compaction"] for m in replay["compactions"]] == ["done"], replay
    assert replay["compactions"][0]["text"] == "已压缩上下文"

    # 自动压缩的模型重写把已有确定性标记切换为进行中，回退后恢复为已完成。
    auto_running = data["autoRunning"]
    assert [m["compaction"] for m in auto_running["compactions"]] == ["done", "running"], auto_running
    assert auto_running["compactions"][1]["eventId"] == "evt-det-1"
    auto_finished = data["autoFinished"]
    assert [m["compaction"] for m in auto_finished["compactions"]] == ["done", "done"], auto_finished

    # 无增益时清除进行中占位，不伪造已完成标记。
    no_gain = data["noGain"]
    assert no_gain["compactions"] == [], no_gain
    assert "未达到压缩阈值" in no_gain["toast"]


def test_real_session_file_diff_renders_content_inline_and_sidebar():
    data = _run("diff_rendering")
    inline = data["inline"]
    sidebar = data["sidebar"]
    assert "diff-row" in inline, "inline tool detail lost the real file diff"
    assert "new line" in inline and "old line" in inline, "inline diff content missing"
    assert "未收到差异内容" not in inline
    assert "diff-row" in sidebar, "right sidebar lost the real file diff"
    assert "new line" in sidebar and "old line" in sidebar, "sidebar diff content missing"
    assert "未收到差异内容" not in sidebar


def test_provider_rebind_requires_confirmation_before_put_and_cancel_skips_save():
    data = _run("confirm_dialog")
    before = data["beforeDecision"]
    assert before["putCalls"] == 0, "PUT was sent before the user confirmed the rebind warning"
    assert before["dialogOpen"] is True
    body = before["dialogBody"]
    assert "old.example" in body and "new.example" in body
    assert "cancel-provider-rebind" in body and "confirm-provider-rebind" in body

    after = data["afterConfirm"]
    assert after["putCalls"] == 1
    sent = json.loads(after["body"])
    assert sent["base_url"] == "https://new.example/v1"

    assert data["cancelPutBefore"] == 0
    assert data["cancelPutAfter"] == 0, "cancel still sent PUT"


def test_202_receipt_keeps_message_already_confirmed_by_ws():
    data = _run("send_202_race")
    messages = data["state"]["messages"]
    assert messages == [{"id": "m-1", "text": "hello"}], (
        "late 202 receipt deleted the user message already confirmed by WS user.message"
    )


def test_queue_withdraw_failure_reports_error_and_restores_local_item():
    data = _run("queue_withdraw_failure")
    assert "待撤回消息" in data["before"]["queue"]
    assert data["deletes"] >= 1, "remove-queue did not send DELETE for the queued item"
    after = data["after"]
    assert "待撤回消息" in after["queue"], "failed DELETE removed the local queue item without restoring it"
    assert after["toast"], "failed DELETE was swallowed without user-visible feedback"
    assert "失败" in after["toast"], after["toast"]
    assert "已撤回排队消息" not in after["toast"]
    assert data["queueGets"] >= 3, "queue was not refreshed after the failed withdrawal"


def test_ws_reconnect_transient_failure_and_4401_block():
    data = _run("reconnect")
    transient = data["transient"]
    assert transient["afterCount"] > transient["beforeCount"], "abnormal close did not schedule a reconnect"
    assert transient["urls"][-1].startswith("ws://127.0.0.1:8787/ws/sessions/s1")

    blocked = data["blocked4401"]
    assert blocked["count"] == 1, "4401 close kept reconnecting"
    assert blocked["toast"], "4401 close gave no user-visible reason"


def test_ws_handshake_403_stops_infinite_reconnect():
    data = _run("reconnect")
    forbidden = data["forbidden"]
    assert forbidden["count"] <= 3, (
        "HTTP 401/403 WS handshake appears to browser as close 1006; "
        f"frontend reconnected {forbidden['count'] - 1} times without stopping"
    )
