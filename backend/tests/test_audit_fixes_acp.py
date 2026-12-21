from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest

from budian_harness.acp import (
    MAX_STREAMED_ENTRIES,
    MAX_STREAMED_MESSAGE_CHARS,
    MAX_STREAMED_TOTAL_CHARS,
)
from budian_harness.config import Settings
from test_acp import AcpClient, TextProvider, ToolProvider, _ready_client, _settings


def _updates(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        message["params"]["update"]
        for message in messages
        if message.get("method") == "session/update"
        and isinstance(message.get("params"), dict)
        and isinstance(message["params"].get("update"), dict)
    ]


def _update_text(update: dict[str, Any]) -> str:
    content = update.get("content")
    if not isinstance(content, dict):
        return ""
    if content.get("type") == "text":
        return str(content.get("text") or "")
    return ""


async def _wait_until(predicate, *, timeout: float = 3.0) -> None:
    deadline = asyncio.get_running_loop().time() + timeout
    while True:
        if predicate():
            return
        if asyncio.get_running_loop().time() >= deadline:
            raise AssertionError("condition was not met before timeout")
        await asyncio.sleep(0.01)


class MultiQuestionProvider:
    name = "script-multi-question"

    def __init__(self, questions: list[dict[str, Any]]) -> None:
        self.questions = questions
        self.calls = 0

    async def stream(self, request):
        from budian_harness.providers.base import Chunk

        self.calls += 1
        if self.calls == 1:
            yield Chunk(type="tool_call", tool_call={
                "index": 0,
                "id": "call_q_multi",
                "type": "function",
                "function": {
                    "name": "ask_user",
                    "arguments": json.dumps({"questions": self.questions}),
                },
            })
            yield Chunk(type="done")
            return
        yield Chunk(type="text", text="提问已处理")
        yield Chunk(type="done")


@pytest.mark.asyncio
async def test_overflow_resync_replays_persisted_updates_and_prompts(tmp_path):
    client, session_id = await _ready_client(tmp_path, TextProvider())
    try:
        bridge = client.server._bridges[session_id]
        store = client.server.store
        store.append_event(session_id, "tool.call", {
            "tool_call_id": "call_ov",
            "run_id": "run_ov",
            "name": "write_file",
            "arguments": "{}",
            "step": 1,
            "sensitive": True,
        })
        store.append_event(session_id, "approval.requested", {
            "approval_id": "appr_ov",
            "run_id": "run_ov",
            "session_id": session_id,
            "tool": "write_file",
            "arguments": {},
            "options": ["allow", "allow_always", "deny"],
        })
        store.append_event(session_id, "tool.result", {
            "tool_call_id": "call_ov",
            "run_id": "run_ov",
            "name": "write_file",
            "content": "written",
            "is_error": False,
            "step": 1,
        })
        store.append_event(session_id, "assistant.message", {
            "message_id": "msg_ov",
            "run_id": "run_ov",
            "text": "溢出后重放文本",
            "finish_reason": "stop",
        })
        # Simulate the slow-consumer overflow: the queue dropped events and
        # wakes the pump; the bridge must replay them from EventStore.
        bridge.queue.dropped_events = 1
        await bridge.queue.put({"type": "noop", "data": {}})

        permission = await client.wait_for(
            lambda m: m.get("method") == "session/request_permission",
            timeout=5,
        )
        assert permission["params"]["toolCall"]["toolCallId"] == "call_ov"
        await client.respond(permission["id"], {
            "outcome": {"outcome": "selected", "optionId": "allow"},
        })
        text_update = await client.wait_for(
            lambda m: m.get("method") == "session/update"
            and m["params"]["update"].get("sessionUpdate") == "agent_message_chunk"
            and _update_text(m["params"]["update"]) == "溢出后重放文本",
            timeout=5,
        )
        assert text_update["params"]["sessionId"] == session_id
        tool_update = await client.wait_for(
            lambda m: m.get("method") == "session/update"
            and m["params"]["update"].get("sessionUpdate") == "tool_call_update"
            and m["params"]["update"].get("toolCallId") == "call_ov"
            and m["params"]["update"].get("status") == "completed",
            timeout=5,
        )
        assert tool_update["params"]["update"]["content"][0]["content"]["text"] == "written"
        assert bridge.queue.dropped_events == 0

        # A bare OVERFLOW_WAKEUP sentinel also triggers replay without forward.
        store.append_event(session_id, "assistant.message", {
            "message_id": "msg_ov2",
            "run_id": "run_ov",
            "text": "哨兵重放文本",
            "finish_reason": "stop",
        })
        await bridge.queue.put(bridge.queue.OVERFLOW_WAKEUP)
        await client.wait_for(
            lambda m: m.get("method") == "session/update"
            and m["params"]["update"].get("sessionUpdate") == "agent_message_chunk"
            and _update_text(m["params"]["update"]) == "哨兵重放文本",
            timeout=5,
        )
    finally:
        await client.close()


@pytest.mark.asyncio
async def test_slash_command_results_visible_live_and_after_reload(tmp_path):
    client, session_id = await _ready_client(tmp_path, TextProvider())
    try:
        # Normal prompt output is preserved without echoing the user prompt.
        prompt_id = await client.request("session/prompt", {
            "sessionId": session_id,
            "prompt": [{"type": "text", "text": "你好"}],
        })
        response = await client.wait_for(
            lambda m: m.get("id") == prompt_id and "method" not in m, timeout=10,
        )
        assert response["result"]["stopReason"] == "end_turn"
        live_text = "".join(
            _update_text(update)
            for update in _updates(client.backlog)
            if update.get("sessionUpdate") == "agent_message_chunk"
        )
        assert "收到：你好" in live_text
        assert not any(
            update.get("sessionUpdate") == "user_message_chunk"
            for update in _updates(client.backlog)
        )
        client.backlog.clear()

        model_id = await client.request("session/prompt", {
            "sessionId": session_id,
            "prompt": [{"type": "text", "text": "/model glm-5.3"}],
        })
        model_update = await client.wait_for(
            lambda m: m.get("method") == "session/update"
            and m["params"]["update"].get("sessionUpdate") == "agent_message_chunk"
            and "模型已切换" in _update_text(m["params"]["update"]),
            timeout=10,
        )
        model_response = await client.wait_for(
            lambda m: m.get("id") == model_id and "method" not in m, timeout=10,
        )
        assert model_response["result"]["stopReason"] == "end_turn"
        assert model_update["params"]["update"]["content"]["type"] == "text"
        client.backlog.clear()

        context_id = await client.request("session/prompt", {
            "sessionId": session_id,
            "prompt": [{"type": "text", "text": "/context"}],
        })
        await client.wait_for(
            lambda m: m.get("method") == "session/update"
            and m["params"]["update"].get("sessionUpdate") == "agent_message_chunk"
            and "上下文状态" in _update_text(m["params"]["update"]),
            timeout=10,
        )
        await client.wait_for(
            lambda m: m.get("id") == context_id and "method" not in m, timeout=10,
        )
        client.backlog.clear()

        compact_id = await client.request("session/prompt", {
            "sessionId": session_id,
            "prompt": [{"type": "text", "text": "/compact"}],
        })
        compact_update = await client.wait_for(
            lambda m: m.get("method") == "session/update"
            and m["params"]["update"].get("sessionUpdate") == "agent_message_chunk"
            and (
                "上下文已压缩" in _update_text(m["params"]["update"])
                or "上下文压缩未执行" in _update_text(m["params"]["update"])
            ),
            timeout=15,
        )
        await client.wait_for(
            lambda m: m.get("id") == compact_id and "method" not in m, timeout=10,
        )
        compact_text = _update_text(compact_update["params"]["update"])
    finally:
        await client.close()

    second = await AcpClient(_settings(tmp_path), TextProvider()).start()
    try:
        await second.call("initialize", {"protocolVersion": 1, "clientCapabilities": {}})
        loaded = await second.call("session/load", {
            "sessionId": session_id,
            "cwd": str(tmp_path),
            "mcpServers": [],
        }, timeout=15)
        assert "result" in loaded
        replay_updates = _updates(second.backlog)
        agent_text = "".join(
            _update_text(u) for u in replay_updates
            if u.get("sessionUpdate") == "agent_message_chunk"
        )
        assert "模型已切换" in agent_text
        assert "上下文状态" in agent_text
        assert compact_text in agent_text
        user_texts = [
            _update_text(u) for u in replay_updates
            if u.get("sessionUpdate") == "user_message_chunk"
        ]
        assert "你好" in user_texts
        assert not any(
            marker in text
            for text in user_texts
            for marker in ("模型已切换", "上下文状态", "上下文已压缩", "上下文压缩未执行")
        )
        # Normal user prompt is replayed once, not hidden or duplicated.
        assert user_texts.count("你好") == 1
    finally:
        await second.close()


@pytest.mark.asyncio
async def test_multi_question_and_optionless_questions_are_supported_or_cancelled(tmp_path):
    questions = [
        {
            "question": "选择语言？",
            "options": [
                {"label": "Python", "description": "解释型"},
                {"label": "Rust"},
            ],
        },
        {
            "question": "还有偏好吗？",
            "options": [{"label": "强调性能"}, {"label": "强调可读性"}],
            "allow_custom": True,
        },
    ]
    provider = MultiQuestionProvider(questions)
    client, session_id = await _ready_client(tmp_path, provider)
    try:
        prompt_id = await client.request("session/prompt", {
            "sessionId": session_id,
            "prompt": [{"type": "text", "text": "问两个问题"}],
        })
        first = await client.wait_for(
            lambda m: m.get("method") == "session/request_permission",
            timeout=8,
        )
        assert first["params"]["toolCall"]["title"] == "选择语言？"
        assert [o["name"] for o in first["params"]["options"]] == ["Python", "Rust"]
        await client.respond(first["id"], {
            "outcome": {"outcome": "selected", "optionId": "q2"},
        })
        second = await client.wait_for(
            lambda m: m.get("method") == "session/request_permission",
            timeout=8,
        )
        assert second["params"]["toolCall"]["title"] == "还有偏好吗？"
        assert [o["name"] for o in second["params"]["options"]] == [
            "强调性能", "强调可读性",
        ]
        await client.respond(second["id"], {
            "outcome": {"outcome": "selected", "optionId": "q1"},
        })
        response = await client.wait_for(
            lambda m: m.get("id") == prompt_id and "method" not in m, timeout=10,
        )
        assert response["result"]["stopReason"] == "end_turn"
        store = client.server.store
        await _wait_until(lambda: any(
            event["type"] == "question.answered"
            for event in store.all_events(session_id)
        ))
        answered = next(
            event for event in store.all_events(session_id)
            if event["type"] == "question.answered"
        )
        assert answered["data"]["answers"] == [
            {"question_id": "q1", "choice": "Rust"},
            {"question_id": "q2", "choice": "强调性能"},
        ]
        assert client.server.runtime.questions.pending(session_id) == []
    finally:
        await client.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("allow_custom", [True])
async def test_optionless_question_is_declined_and_not_left_pending(tmp_path, allow_custom):
    provider = MultiQuestionProvider([{
        "question": "请自由描述需求",
        "options": [],
        "allow_custom": allow_custom,
    }])
    client, session_id = await _ready_client(tmp_path, provider)
    try:
        prompt_id = await client.request("session/prompt", {
            "sessionId": session_id,
            "prompt": [{"type": "text", "text": "提问"}],
        })
        explanation = await client.wait_for(
            lambda m: m.get("method") == "session/update"
            and m["params"]["update"].get("sessionUpdate") == "agent_message_chunk"
            and "无法回答该问题" in _update_text(m["params"]["update"]),
            timeout=8,
        )
        assert "已取消此提问" in _update_text(explanation["params"]["update"])
        await client.wait_for(
            lambda m: m.get("id") == prompt_id and "method" not in m, timeout=10,
        )
        await _wait_until(
            lambda: client.server.runtime.questions.pending(session_id) == []
        )
        await _wait_until(lambda: not client.server._bridges[session_id]._ui_tasks)
        assert not any(
            message.get("method") == "session/request_permission"
            for message in client.backlog
        )
        events = client.server.store.all_events(session_id)
        timeouts = [e for e in events if e["type"] == "question.timeout"]
        assert timeouts and timeouts[-1]["data"]["reason"] == "cancelled"
    finally:
        await client.close()


@pytest.mark.asyncio
async def test_finish_reason_uses_completed_payload_and_resets_on_all_terminals(tmp_path):
    client, session_id = await _ready_client(tmp_path, TextProvider())
    try:
        bridge = client.server._bridges[session_id]

        await bridge._handle_event({
            "type": "assistant.message",
            "data": {"message_id": "m1", "text": "x", "finish_reason": "stop"},
        })
        await bridge._handle_event({
            "type": "run.completed",
            "data": {"run_id": "run_payload", "finish_reason": "length"},
        })
        assert (await bridge._wait_outcome("run_payload"))["stopReason"] == "max_tokens"

        await bridge._handle_event({
            "type": "assistant.message",
            "data": {"message_id": "m2", "text": "x", "finish_reason": "length"},
        })
        await bridge._handle_event({
            "type": "run.failed",
            "data": {"run_id": "run_fail", "error": "boom", "error_code": "provider_error"},
        })
        outcome = await bridge._wait_outcome("run_fail")
        assert outcome["error_code"] == "provider_error"
        assert bridge._last_finish_reason is None
        await bridge._handle_event({
            "type": "run.completed",
            "data": {"run_id": "run_after_fail"},
        })
        assert (await bridge._wait_outcome("run_after_fail"))["stopReason"] == "end_turn"

        await bridge._handle_event({
            "type": "assistant.message",
            "data": {"message_id": "m3", "text": "x", "finish_reason": "length"},
        })
        await bridge._handle_event({
            "type": "run.cancelled",
            "data": {"run_id": "run_cancel"},
        })
        outcome = await bridge._wait_outcome("run_cancel")
        assert outcome["stopReason"] == "cancelled"
        assert bridge._last_finish_reason is None
        await bridge._handle_event({
            "type": "run.completed",
            "data": {"run_id": "run_after_cancel"},
        })
        assert (await bridge._wait_outcome("run_after_cancel"))["stopReason"] == "end_turn"

        await bridge._handle_event({
            "type": "assistant.message",
            "data": {"message_id": "m4", "text": "x", "finish_reason": "length"},
        })
        await bridge._handle_event({
            "type": "run.interrupted",
            "data": {"run_id": "run_interrupted"},
        })
        assert bridge._last_finish_reason is None
        await bridge._handle_event({
            "type": "run.completed",
            "data": {"run_id": "run_after_interrupt"},
        })
        assert (await bridge._wait_outcome("run_after_interrupt"))["stopReason"] == "end_turn"

        for index, (raw_reason, expected) in enumerate([
            ("max_output_tokens", "max_tokens"),
            ("  MAX_OUTPUT_TOKENS  ", "max_tokens"),
            ("Length", "max_tokens"),
            ("\tmax_tokens\n", "max_tokens"),
            ("stop", "end_turn"),
            ("", "end_turn"),
            ("   ", "end_turn"),
            ("max_output_tokens_extra", "end_turn"),
        ]):
            await bridge._handle_event({
                "type": "assistant.message",
                "data": {
                    "message_id": f"m_norm_{index}",
                    "text": "x",
                    "finish_reason": raw_reason,
                },
            })
            run_id = f"run_norm_{index}"
            await bridge._handle_event({
                "type": "run.completed",
                "data": {"run_id": run_id},
            })
            assert (await bridge._wait_outcome(run_id))["stopReason"] == expected
            assert bridge._last_finish_reason is None

        await bridge._handle_event({
            "type": "assistant.message",
            "data": {"message_id": "m_norm_payload", "text": "x", "finish_reason": "stop"},
        })
        await bridge._handle_event({
            "type": "run.completed",
            "data": {
                "run_id": "run_norm_payload",
                "finish_reason": " MAX_OUTPUT_TOKENS ",
            },
        })
        assert (await bridge._wait_outcome("run_norm_payload"))["stopReason"] == "max_tokens"

        await bridge._handle_event({
            "type": "run.completed",
            "data": {"run_id": "run_norm_blank_payload", "finish_reason": "   "},
        })
        assert (
            await bridge._wait_outcome("run_norm_blank_payload")
        )["stopReason"] == "end_turn"
    finally:
        await client.close()


@pytest.mark.asyncio
async def test_history_replay_closes_unclosed_tool_calls_and_preserves_matched(tmp_path):
    first = await AcpClient(_settings(tmp_path), TextProvider()).start()
    try:
        await first.call("initialize", {"protocolVersion": 1, "clientCapabilities": {}})
        created = await first.call("session/new", {
            "cwd": str(tmp_path), "mcpServers": [],
        })
        session_id = created["result"]["sessionId"]
        store = first.server.store
        store.append_event(session_id, "user.message", {
            "message_id": "msg_u", "text": "做两件事",
        })
        store.append_event(session_id, "assistant.message", {
            "message_id": "msg_a", "text": "调用工具", "run_id": "run_fail",
        })
        store.append_event(session_id, "tool.call", {
            "tool_call_id": "call_fail", "run_id": "run_fail",
            "name": "shell", "arguments": '{"command":"sleep 9"}', "step": 1,
        })
        store.append_event(session_id, "run.failed", {
            "run_id": "run_fail", "error": "boom", "error_code": "provider_error",
        })
        store.append_event(session_id, "tool.call", {
            "tool_call_id": "call_cancel", "run_id": "run_cancel",
            "name": "read_file", "arguments": '{"path":"a.txt"}', "step": 1,
        })
        store.append_event(session_id, "tool.call", {
            "tool_call_id": "call_ok", "run_id": "run_cancel",
            "name": "read_file", "arguments": '{"path":"b.txt"}', "step": 1,
        })
        store.append_event(session_id, "tool.result", {
            "tool_call_id": "call_ok", "run_id": "run_cancel",
            "name": "read_file", "content": "内容", "is_error": False, "step": 1,
        })
        store.append_event(session_id, "run.cancelled", {"run_id": "run_cancel"})
        store.append_event(session_id, "tool.call", {
            "tool_call_id": "call_int", "run_id": "run_int",
            "name": "shell", "arguments": "{}", "step": 1,
        })
        store.append_event(session_id, "run.interrupted", {
            "run_id": "run_int", "reason": "restart",
        })
        store.append_event(session_id, "tool.call", {
            "tool_call_id": "call_late", "run_id": "run_late",
            "name": "shell", "arguments": "{}", "step": 1,
        })
        store.append_event(session_id, "run.failed", {
            "run_id": "run_late", "error": "late boom",
        })
        store.append_event(session_id, "tool.result", {
            "tool_call_id": "call_late", "run_id": "run_late",
            "name": "shell", "content": "late result", "is_error": False, "step": 1,
        })
        store.append_event(session_id, "tool.call", {
            "tool_call_id": "call_legacy", "run_id": "run_legacy",
            "name": "shell", "arguments": "{}", "step": 1,
        })
    finally:
        await first.close()

    second = await AcpClient(_settings(tmp_path), TextProvider()).start()
    try:
        await second.call("initialize", {"protocolVersion": 1, "clientCapabilities": {}})
        loaded = await second.call("session/load", {
            "sessionId": session_id,
            "cwd": str(tmp_path),
            "mcpServers": [],
        }, timeout=15)
        assert "result" in loaded
        updates = _updates(second.backlog)
        tool_results = {
            u.get("toolCallId"): u for u in updates
            if u.get("sessionUpdate") == "tool_call_update"
        }
        assert tool_results["call_fail"]["status"] == "failed"
        assert "run_failed" in tool_results["call_fail"]["content"][0]["content"]["text"]
        assert tool_results["call_cancel"]["status"] == "failed"
        assert "run_cancelled" in tool_results["call_cancel"]["content"][0]["content"]["text"]
        assert tool_results["call_int"]["status"] == "failed"
        assert "run_interrupted" in tool_results["call_int"]["content"][0]["content"]["text"]
        assert tool_results["call_legacy"]["status"] == "failed"
        assert (
            "missing_tool_result"
            in tool_results["call_legacy"]["content"][0]["content"]["text"]
        )
        assert tool_results["call_ok"]["status"] == "completed"
        assert tool_results["call_ok"]["content"][0]["content"]["text"] == "内容"
        late_updates = [
            u for u in updates
            if u.get("toolCallId") == "call_late"
            and u.get("sessionUpdate") == "tool_call_update"
        ]
        assert len(late_updates) == 1
        assert late_updates[0]["status"] == "failed"
        late_text = late_updates[0]["content"][0]["content"]["text"]
        assert "run_failed" in late_text
        assert "late result" not in late_text
        call_ids = [
            u.get("toolCallId") for u in updates
            if u.get("sessionUpdate") == "tool_call"
        ]
        assert call_ids == [
            "call_fail", "call_cancel", "call_ok", "call_int",
            "call_late", "call_legacy",
        ]
        user_text = [u for u in updates if u.get("sessionUpdate") == "user_message_chunk"]
        assert len(user_text) == 1
        assert _update_text(user_text[0]) == "做两件事"
    finally:
        await second.close()


@pytest.mark.asyncio
async def test_failed_run_keeps_structured_limit_details(tmp_path):
    settings = Settings(
        data_dir=tmp_path / "data",
        provider="mock",
        serve_ui=False,
        max_tool_steps=1,
    )
    client = await AcpClient(settings, ToolProvider()).start()
    try:
        await client.call("initialize", {"protocolVersion": 1, "clientCapabilities": {}})
        created = await client.call("session/new", {
            "cwd": str(tmp_path), "mcpServers": [],
        })
        session_id = created["result"]["sessionId"]
        await client.call("session/set_mode", {
            "sessionId": session_id, "modeId": "full",
        })
        prompt_id = await client.request("session/prompt", {
            "sessionId": session_id,
            "prompt": [{"type": "text", "text": "一直调用工具"}],
        })
        response = await client.wait_for(
            lambda m: m.get("id") == prompt_id and "method" not in m, timeout=15,
        )
        error = response["error"]
        assert error["code"] == -32603
        assert "error_code=max_tool_steps" in error["message"]
        assert "limit_exceeded=max_tool_steps" in error["message"]
        data = error["data"]
        assert data["error_code"] == "max_tool_steps"
        assert data["limit_exceeded"] == {"kind": "max_tool_steps"}
        assert isinstance(data["run_id"], str) and data["run_id"]
        assert "usage" in data
        meta = data["_meta"]["budian/turn"]
        assert meta["status"] == "failed"
        turn_completed = next(
            item for item in meta["events"] if item["type"] == "turn.completed"
        )
        assert turn_completed["data"]["limit_exceeded"] == {"kind": "max_tool_steps"}
    finally:
        await client.close()


@pytest.mark.asyncio
async def test_ignored_client_requests_timeout_and_cleanup(tmp_path):
    settings = Settings(
        data_dir=tmp_path / "data",
        provider="mock",
        serve_ui=False,
        approval_timeout=0.15,
        question_timeout=0.15,
    )
    # Permission request ignored by the client must resolve cleanly.
    client = await AcpClient(settings, ToolProvider()).start()
    try:
        await client.call("initialize", {"protocolVersion": 1, "clientCapabilities": {}})
        created = await client.call("session/new", {
            "cwd": str(tmp_path), "mcpServers": [],
        })
        session_id = created["result"]["sessionId"]
        bridge = client.server._bridges[session_id]
        with pytest.raises(asyncio.TimeoutError):
            await client.server.request_client(
                "session/request_permission",
                {"sessionId": session_id},
                timeout=0.05,
            )
        assert client.server._client_requests == {}
        prompt_id = await client.request("session/prompt", {
            "sessionId": session_id,
            "prompt": [{"type": "text", "text": "写文件"}],
        })
        await client.wait_for(
            lambda m: m.get("method") == "session/request_permission",
            timeout=5,
        )
        response = await client.wait_for(
            lambda m: m.get("id") == prompt_id and "method" not in m, timeout=10,
        )
        assert response["result"]["stopReason"] == "end_turn"
        await _wait_until(lambda: not bridge._ui_tasks)
        assert client.server.runtime.permissions.pending() == []
        assert client.server._client_requests == {}
        store = client.server.store
        failed_results = [
            e for e in store.all_events(session_id)
            if e["type"] == "tool.result" and e["data"].get("is_error")
        ]
        assert failed_results
    finally:
        await client.close()

    # Question request ignored by the client must not remain pending forever.
    client2 = await AcpClient(settings, MultiQuestionProvider([{
        "question": "选一个",
        "options": [{"label": "A"}, {"label": "B"}],
    }])).start()
    try:
        await client2.call("initialize", {"protocolVersion": 1, "clientCapabilities": {}})
        created = await client2.call("session/new", {
            "cwd": str(tmp_path), "mcpServers": [],
        })
        session_id = created["result"]["sessionId"]
        bridge = client2.server._bridges[session_id]
        prompt_id = await client2.request("session/prompt", {
            "sessionId": session_id,
            "prompt": [{"type": "text", "text": "提问"}],
        })
        await client2.wait_for(
            lambda m: m.get("method") == "session/request_permission",
            timeout=5,
        )
        await client2.wait_for(
            lambda m: m.get("id") == prompt_id and "method" not in m, timeout=10,
        )
        await _wait_until(
            lambda: client2.server.runtime.questions.pending(session_id) == []
        )
        await _wait_until(lambda: not bridge._ui_tasks)
        assert client2.server._client_requests == {}
        timeouts = [
            e for e in client2.server.store.all_events(session_id)
            if e["type"] == "question.timeout"
        ]
        assert timeouts and timeouts[-1]["data"]["reason"] == "timeout"
    finally:
        await client2.close()


@pytest.mark.asyncio
async def test_streamed_cache_is_bounded_and_session_options_cwd_checked(tmp_path):
    client, session_id = await _ready_client(tmp_path, TextProvider())
    try:
        bridge = client.server._bridges[session_id]
        await bridge._handle_event({
            "type": "assistant.delta",
            "data": {"message_id": "m_stream", "text": "hel"},
        })
        assert "m_stream" in bridge._streamed
        await bridge._handle_event({
            "type": "assistant.message",
            "data": {
                "message_id": "m_stream",
                "text": "hello",
                "finish_reason": "stop",
            },
        })
        assert "m_stream" not in bridge._streamed
        await client.wait_for(
            lambda m: m.get("method") == "session/update"
            and m["params"]["update"].get("sessionUpdate") == "agent_message_chunk"
            and _update_text(m["params"]["update"]) == "lo",
            timeout=5,
        )

        await bridge._handle_event({
            "type": "assistant.delta",
            "data": {"message_id": "m_abort", "text": "partial"},
        })
        assert "m_abort" in bridge._streamed
        await bridge._handle_event({
            "type": "run.failed",
            "data": {"run_id": "run_abort", "error": "boom"},
        })
        assert bridge._streamed == {}

        not_dir = tmp_path / "file.txt"
        not_dir.write_text("x", encoding="utf-8")
        response = await client.call("session/options", {
            "sessionId": session_id,
            "cwd": str(not_dir),
        })
        assert response["error"]["code"] == -32602
        assert "not a directory" in response["error"]["message"]
    finally:
        await client.close()


@pytest.mark.asyncio
async def test_streamed_cache_enforces_entry_char_limits_and_remainder(tmp_path):
    client, session_id = await _ready_client(tmp_path, TextProvider())
    try:
        bridge = client.server._bridges[session_id]

        # A long streamed message keeps a bounded prefix and total count, so
        # the final message still emits only the unstreamed tail.
        chunks = [f"seg{index:03d}-" + "a" * 3_990 for index in range(10)]
        full = "".join(chunks)
        for chunk in chunks:
            await bridge._handle_event({
                "type": "assistant.delta",
                "data": {"message_id": "m_long", "text": chunk},
            })
        entry = bridge._streamed["m_long"]
        assert len(entry["text"]) == MAX_STREAMED_MESSAGE_CHARS
        assert entry["text_chars"] == len(full)
        assert full.startswith(entry["text"])
        assert bridge._streamed_total_chars() <= MAX_STREAMED_TOTAL_CHARS

        client.backlog.clear()
        tail = "尾巴补充"
        await bridge._handle_event({
            "type": "assistant.message",
            "data": {
                "message_id": "m_long",
                "text": full + tail,
                "finish_reason": "stop",
            },
        })
        assert "m_long" not in bridge._streamed
        await client.wait_for(
            lambda m: m.get("method") == "session/update"
            and m["params"]["update"].get("sessionUpdate") == "agent_message_chunk"
            and _update_text(m["params"]["update"]) == tail,
            timeout=5,
        )
        seen_chunks = [
            _update_text(u) for u in _updates(client.backlog)
            if u.get("sessionUpdate") == "agent_message_chunk"
            and u.get("messageId") == "m_long"
        ]
        assert "".join(seen_chunks) + tail == full + tail

        # Entry-count cap evicts the oldest message ids.
        bridge._streamed.clear()
        for index in range(MAX_STREAMED_ENTRIES + 5):
            await bridge._handle_event({
                "type": "assistant.delta",
                "data": {"message_id": f"many-{index}", "text": "x"},
            })
        assert len(bridge._streamed) == MAX_STREAMED_ENTRIES
        assert "many-0" not in bridge._streamed
        assert f"many-{MAX_STREAMED_ENTRIES + 4}" in bridge._streamed

        # A final assistant.message without prior deltas must not evict an
        # active streamed entry.
        await bridge._handle_event({
            "type": "assistant.message",
            "data": {"message_id": "unstreamed", "text": "fresh reply"},
        })
        assert len(bridge._streamed) == MAX_STREAMED_ENTRIES
        assert "many-5" in bridge._streamed
        assert "unstreamed" not in bridge._streamed

        # Total stored-char cap evicts oldest entries as well.
        bridge._streamed.clear()
        for index in range(40):
            await bridge._handle_event({
                "type": "assistant.delta",
                "data": {"message_id": f"big-{index}", "text": "b" * 10_000},
            })
        assert len(bridge._streamed) <= MAX_STREAMED_ENTRIES
        assert bridge._streamed_total_chars() <= MAX_STREAMED_TOTAL_CHARS
        assert "big-0" not in bridge._streamed
        assert "big-39" in bridge._streamed
    finally:
        await client.close()


@pytest.mark.asyncio
async def test_blocking_question_cancel_emits_requested_reason_once(tmp_path):
    client, session_id = await _ready_client(tmp_path, TextProvider())
    try:
        bridge = client.server._bridges[session_id]
        manager = client.server.runtime.questions
        for index, reason in enumerate(("timeout", "cancelled")):
            run_id = f"run_blocking_q_{index}"
            prompt_text = f"阻塞问题{index}"
            ask_task = asyncio.create_task(manager.ask(
                session_id,
                run_id,
                [{
                    "question": prompt_text,
                    "options": [{"label": "A"}, {"label": "B"}],
                }],
            ))
            await _wait_until(
                lambda: any(
                    q.get("run_id") == run_id
                    for q in manager.pending(session_id)
                )
            )
            question_id = next(
                q["question_id"] for q in manager.pending(session_id)
                if q.get("run_id") == run_id
            )
            permission = await client.wait_for(
                lambda m: m.get("method") == "session/request_permission"
                and m["params"]["toolCall"]["rawInput"]["questions"][0]["question"]
                == prompt_text,
                timeout=5,
            )
            assert bridge._cancel_question(question_id, run_id, reason) is True
            result = await asyncio.wait_for(ask_task, timeout=5)
            assert result["status"] == "timeout"
            assert result["question_id"] == question_id
            assert manager.pending(session_id) == []
            await client.respond(permission["id"], {
                "outcome": {"outcome": "selected", "optionId": "deny"},
            })
            await _wait_until(lambda: not bridge._ui_tasks)
            await asyncio.sleep(0.05)
            timeouts = [
                e for e in client.server.store.all_events(session_id)
                if e["type"] == "question.timeout"
                and e["data"].get("question_id") == question_id
            ]
            assert len(timeouts) == 1
            assert timeouts[0]["data"]["reason"] == reason
    finally:
        await client.close()
