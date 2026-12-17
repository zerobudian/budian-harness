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
