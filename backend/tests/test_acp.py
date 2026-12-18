from __future__ import annotations

import asyncio
import base64
import json
import sys
from pathlib import Path

from budian_harness.acp import AcpServer
from budian_harness.config import Settings
from budian_harness.permission_rules import list_rules
from budian_harness.providers.base import Chunk

PNG_B64 = (
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/aX8AAAAASUVORK5CYII="
)


def _last_user_text(request) -> str:
    for message in reversed(request.messages):
        if message.role != "user":
            continue
        content = message.content
        if isinstance(content, str):
            if "<context-reminder>" in content:
                continue
            return content
        text = " ".join(
            part.get("text", "") for part in content if isinstance(part, dict)
        )
        if text and "<context-reminder>" not in text:
            return text
    return ""


def _assert_turn_result(result: dict, stop_reason: str) -> dict:
    assert result["stopReason"] == stop_reason
    assert isinstance(result.get("usage"), dict)
    meta = result["_meta"]["budian/turn"]
    assert meta["schemaVersion"] == 1
    assert meta["turnId"].startswith("turn_")
    assert isinstance(meta["events"], list)
    assert meta["status"] == ("cancelled" if stop_reason == "cancelled" else "completed")
    return meta


class TextProvider:
    name = "script-text"

    def __init__(self, text: str = "收到：你好") -> None:
        self.text = text
        self.requests = []

    async def stream(self, request):
        self.requests.append(request)
        yield Chunk(type="text", text=self.text[:2])
        yield Chunk(type="text", text=self.text[2:])
        yield Chunk(type="usage", usage={"prompt_tokens": 12, "completion_tokens": 4})
        yield Chunk(type="done")


class ToolProvider:
    name = "script-tool"

    def __init__(self, tool_name: str = "write_file", args: dict | None = None) -> None:
        self.tool_name = tool_name
        self.args = args or {"path": "out.txt", "content": "hi"}
        self.calls = 0

    async def stream(self, request):
        self.calls += 1
        if self.calls == 1:
            yield Chunk(type="tool_call", tool_call={
                "index": 0,
                "id": "call_write_1",
                "type": "function",
                "function": {
                    "name": self.tool_name,
                    "arguments": json.dumps(self.args),
                },
            })
            yield Chunk(type="usage", usage={"prompt_tokens": 10, "completion_tokens": 3})
            yield Chunk(type="done")
            return
        last_user = _last_user_text(request)
        yield Chunk(type="text", text=f"工具后回复：{last_user[:20]}")
        yield Chunk(type="usage", usage={"prompt_tokens": 15, "completion_tokens": 4})
        yield Chunk(type="done")


class QuestionProvider:
    name = "script-question"

    def __init__(self) -> None:
        self.calls = 0

    async def stream(self, request):
        self.calls += 1
        if self.calls == 1:
            yield Chunk(type="tool_call", tool_call={
                "index": 0,
                "id": "call_question_1",
                "type": "function",
                "function": {
                    "name": "ask_user",
                    "arguments": json.dumps({
                        "questions": [{
                            "question": "选择方案",
                            "options": [
                                {"label": "方案 A", "description": "第一个"},
                                {"label": "方案 B"},
                            ],
                            "allow_custom": False,
                        }],
                    }),
                },
            })
            yield Chunk(type="done")
            return
        yield Chunk(type="text", text="收到回答")
        yield Chunk(type="done")


class SlowProvider:
    name = "script-slow"

    async def stream(self, request):
        await asyncio.sleep(30)
        yield Chunk(type="text", text="late")
        yield Chunk(type="done")


class AcpClient:
    def __init__(self, settings: Settings, provider=None) -> None:
        self.inbox: asyncio.Queue[str | None] = asyncio.Queue()
        self.outbox: asyncio.Queue[dict] = asyncio.Queue()
        self.backlog: list[dict] = []
        self.next_id = 1
        self.server = AcpServer(
            settings,
            provider=provider,
            read_line=self._read_line,
            write_line=self._write_line,
        )
        self.task: asyncio.Task | None = None

    async def _read_line(self) -> str | None:
        return await self.inbox.get()

    def _write_line(self, line: str) -> None:
        self.outbox.put_nowait(json.loads(line))

    async def start(self) -> "AcpClient":
        self.task = asyncio.create_task(self.server.run())
        return self

    async def close(self) -> None:
        await self.inbox.put(None)
        if self.task is not None:
            try:
                await asyncio.wait_for(self.task, timeout=5)
            except asyncio.TimeoutError:
                self.task.cancel()
                await asyncio.gather(self.task, return_exceptions=True)

    async def send(self, message: dict) -> None:
        await self.inbox.put(json.dumps(message, ensure_ascii=False))

    async def request(self, method: str, params: dict | None = None) -> int:
        request_id = self.next_id
        self.next_id += 1
        await self.send({
            "jsonrpc": "2.0",
            "id": request_id,
            "method": method,
            "params": params or {},
        })
        return request_id

    async def respond(self, request_id, result: dict) -> None:
        await self.send({"jsonrpc": "2.0", "id": request_id, "result": result})

    async def wait_for(self, predicate, timeout: float = 5.0) -> dict:
        for index, message in enumerate(self.backlog):
            if predicate(message):
                return self.backlog.pop(index)
        deadline = asyncio.get_running_loop().time() + timeout
        while True:
            remaining = deadline - asyncio.get_running_loop().time()
            if remaining <= 0:
                raise AssertionError(f"timed out waiting for message; backlog={self.backlog}")
            try:
                message = await asyncio.wait_for(self.outbox.get(), remaining)
            except asyncio.TimeoutError:
                raise AssertionError(
                    f"timed out waiting for message; backlog={self.backlog}"
                ) from None
            if predicate(message):
                return message
            self.backlog.append(message)

    async def call(self, method: str, params: dict | None = None, timeout: float = 10.0) -> dict:
        request_id = await self.request(method, params)
        response = await self.wait_for(
            lambda m: m.get("id") == request_id and "method" not in m,
            timeout=timeout,
        )
        return response


def _settings(tmp_path: Path) -> Settings:
    return Settings(data_dir=tmp_path / "data", provider="mock", serve_ui=False)


async def _ready_client(tmp_path: Path, provider) -> tuple[AcpClient, str]:
    client = await AcpClient(_settings(tmp_path), provider).start()
    await client.call("initialize", {"protocolVersion": 1, "clientCapabilities": {}})
    created = await client.call("session/new", {
        "cwd": str(tmp_path),
        "mcpServers": [],
    })
    return client, created["result"]["sessionId"]


async def test_initialize_and_session_new(tmp_path):
    client = await AcpClient(_settings(tmp_path), TextProvider()).start()
    try:
        init = await client.call("initialize", {
            "protocolVersion": 1,
            "clientCapabilities": {"fs": {"readTextFile": True}},
            "clientInfo": {"name": "test", "version": "1.0"},
        })
        result = init["result"]
        assert result["protocolVersion"] == 1
        assert result["agentInfo"]["name"] == "budian-harness"
        assert result["authMethods"] == []
        caps = result["agentCapabilities"]
        assert caps["promptCapabilities"]["image"] is True
        assert caps["loadSession"] is True
        for key in ("options", "resume", "close", "list", "delete", "title"):
            assert key in caps["sessionCapabilities"]

        bad = await client.call("session/new", {"cwd": "relative", "mcpServers": []})
        assert bad["error"]["code"] == -32602

        created = await client.call("session/new", {"cwd": str(tmp_path), "mcpServers": []})
        session_id = created["result"]["sessionId"]
        session = client.server.store.get_session(session_id)
        assert session is not None
        assert session["workspace"] == str(tmp_path)
        assert session["title"] == tmp_path.name
        commands = await client.wait_for(
            lambda m: m.get("method") == "session/update"
            and m["params"]["update"].get("sessionUpdate") == "available_commands_update",
        )
        assert commands["params"]["sessionId"] == session_id
        names = [c["name"] for c in commands["params"]["update"]["availableCommands"]]
        assert {"plan", "goal", "compact", "model", "context"} <= set(names)
    finally:
        await client.close()


async def test_prompt_streams_agent_chunks_and_persists(tmp_path):
    provider = TextProvider("收到：你好")
    client, session_id = await _ready_client(tmp_path, provider)
    try:
        response = await client.call("session/prompt", {
            "sessionId": session_id,
            "prompt": [{"type": "text", "text": "你好"}],
        })
        _assert_turn_result(response["result"], "end_turn")
        chunks = []
        while True:
            try:
                message = await client.wait_for(
                    lambda m: m.get("method") == "session/update", timeout=0.2,
                )
            except AssertionError:
                break
            update = message["params"]["update"]
            if update.get("sessionUpdate") == "agent_message_chunk":
                chunks.append(update["content"]["text"])
        assert "".join(chunks) == "收到：你好"
        events = client.server.store.all_events(session_id)
        types = [event["type"] for event in events]
        assert "user.message" in types
        assert "assistant.message" in types
        assert "run.completed" in types
    finally:
        await client.close()


async def test_prompt_content_blocks_and_image(tmp_path):
    provider = TextProvider("ok")
    client, session_id = await _ready_client(tmp_path, provider)
    try:
        response = await client.call("session/prompt", {
            "sessionId": session_id,
            "prompt": [
                {"type": "text", "text": "看看这些"},
                {
                    "type": "resource",
                    "resource": {
                        "uri": "file:///tmp/embedded.txt",
                        "mimeType": "text/plain",
                        "text": "embedded body",
                    },
                },
                {
                    "type": "resource_link",
                    "name": "notes.txt",
                    "uri": "file:///tmp/notes.txt",
                },
                {
                    "type": "resource_link",
                    "name": "site",
                    "uri": "https://example.com/doc",
                    "description": "参考文档",
                },
                {"type": "image", "data": PNG_B64, "mimeType": "image/png"},
            ],
        })
        assert response["result"]["stopReason"] == "end_turn"
        text = _last_user_text(provider.requests[0])
        assert "看看这些" in text
        assert "embedded body" in text
        assert "/tmp/notes.txt" in text
        assert "https://example.com/doc" in text
        uploads = list((tmp_path / "data" / "uploads").glob("*.png"))
        assert len(uploads) == 1
    finally:
        await client.close()


async def test_tool_call_permission_allow_always_and_file_write(tmp_path):
    provider = ToolProvider()
    client, session_id = await _ready_client(tmp_path, provider)
    try:
        prompt_id = await client.request("session/prompt", {
            "sessionId": session_id,
            "prompt": [{"type": "text", "text": "写文件"}],
        })
        permission = await client.wait_for(
            lambda m: m.get("method") == "session/request_permission",
        )
        params = permission["params"]
        assert params["sessionId"] == session_id
        assert params["toolCall"]["toolCallId"] == "call_write_1"
        assert "out.txt" in params["toolCall"]["title"]
        kinds = {option["kind"] for option in params["options"]}
        assert kinds == {"allow_once", "allow_always", "reject_once"}
        assert (tmp_path / "out.txt").exists() is False
        await client.respond(permission["id"], {
            "outcome": {"outcome": "selected", "optionId": "allow_always"},
        })
        result = await client.wait_for(
            lambda m: m.get("id") == prompt_id and "method" not in m,
        )
        _assert_turn_result(result["result"], "end_turn")
        assert (tmp_path / "out.txt").read_text() == "hi"
        assert client.server.store.is_tool_remembered(session_id, "write_file") is False
        rules = list_rules(client.server.store, session_id)
        assert len(rules) == 1
        assert rules[0]["tool"] == "write_file"
        assert rules[0]["scope_type"] == "file_path"
        assert rules[0]["scope"] == str((tmp_path / "out.txt").resolve())
        assert rules[0]["effect"] == "allow"
        updates = [
            m["params"]["update"] for m in client.backlog
            if m.get("method") == "session/update"
            and m["params"]["update"].get("sessionUpdate") == "tool_call_update"
        ]
        assert any(u["status"] == "completed" for u in updates)

        second = await client.call("session/prompt", {
            "sessionId": session_id,
            "prompt": [{"type": "text", "text": "再写一次"}],
        })
        _assert_turn_result(second["result"], "end_turn")
        assert not any(
            m.get("method") == "session/request_permission"
            for m in client.backlog
        )
    finally:
        await client.close()


async def test_tool_call_permission_deny_blocks_write(tmp_path):
    provider = ToolProvider()
    client, session_id = await _ready_client(tmp_path, provider)
    try:
        prompt_id = await client.request("session/prompt", {
            "sessionId": session_id,
            "prompt": [{"type": "text", "text": "写文件"}],
        })
        permission = await client.wait_for(
            lambda m: m.get("method") == "session/request_permission",
        )
        await client.respond(permission["id"], {
            "outcome": {"outcome": "selected", "optionId": "deny"},
        })
        result = await client.wait_for(
            lambda m: m.get("id") == prompt_id and "method" not in m,
        )
        _assert_turn_result(result["result"], "end_turn")
        assert not (tmp_path / "out.txt").exists()
        events = client.server.store.all_events(session_id)
        tool_result = next(e for e in events if e["type"] == "tool.result")
        assert tool_result["data"]["is_error"] is True
    finally:
        await client.close()


async def test_session_cancel_returns_cancelled_stop_reason(tmp_path):
    client, session_id = await _ready_client(tmp_path, SlowProvider())
    try:
        prompt_id = await client.request("session/prompt", {
            "sessionId": session_id,
            "prompt": [{"type": "text", "text": "慢慢来"}],
        })
        deadline = asyncio.get_running_loop().time() + 3
        while client.server.store.active_run(session_id) is None:
            if asyncio.get_running_loop().time() > deadline:
                raise AssertionError("run did not start")
            await asyncio.sleep(0.01)
        await client.send({
            "jsonrpc": "2.0",
            "method": "session/cancel",
            "params": {"sessionId": session_id},
        })
        result = await client.wait_for(
            lambda m: m.get("id") == prompt_id and "method" not in m,
            timeout=5,
        )
        _assert_turn_result(result["result"], "cancelled")
        types = [event["type"] for event in client.server.store.all_events(session_id)]
        assert "run.cancelled" in types
    finally:
        await client.close()


async def test_session_cancel_completes_pending_tool_call_exactly_once(tmp_path):
    client, session_id = await _ready_client(tmp_path, ToolProvider())
    try:
        prompt_id = await client.request("session/prompt", {
            "sessionId": session_id,
            "prompt": [{"type": "text", "text": "写文件"}],
        })
        permission = await client.wait_for(
            lambda m: m.get("method") == "session/request_permission",
        )
        assert permission["params"]["toolCall"]["toolCallId"] == "call_write_1"
        await client.send({
            "jsonrpc": "2.0",
            "method": "session/cancel",
            "params": {"sessionId": session_id},
        })
        result = await client.wait_for(
            lambda m: m.get("id") == prompt_id and "method" not in m,
        )
        meta = _assert_turn_result(result["result"], "cancelled")
        updates = [
            message["params"]["update"]
            for message in client.backlog
            if message.get("method") == "session/update"
            and message["params"]["update"].get("sessionUpdate") == "tool_call_update"
            and message["params"]["update"].get("toolCallId") == "call_write_1"
        ]
        assert len(updates) == 1
        assert updates[0]["status"] == "failed"
        text = updates[0]["content"][0]["content"]["text"]
        assert "run_cancelled" in text
        synthetic = [
            item for item in meta["events"]
            if item.get("type") == "item.completed"
            and item["data"].get("itemType") == "tool_call"
            and item["data"].get("synthetic")
        ]
        assert len(synthetic) == 1
        assert synthetic[0]["data"]["itemId"] == "call_write_1"
        assert synthetic[0]["data"]["status"] == "cancelled"
        assert not (tmp_path / "out.txt").exists()
    finally:
        await client.close()


async def test_unknown_session_and_method_errors(tmp_path):
    client, session_id = await _ready_client(tmp_path, TextProvider())
    try:
        missing = await client.call("session/prompt", {
            "sessionId": "ses_missing",
            "prompt": [{"type": "text", "text": "hi"}],
        })
        assert missing["error"]["code"] == -32002
        unknown = await client.call("session/unknown", {"sessionId": session_id})
        assert unknown["error"]["code"] == -32601
        busy = await client.call("session/prompt", {
            "sessionId": session_id,
            "prompt": [],
        })
        assert busy["error"]["code"] == -32602
    finally:
        await client.close()


async def test_question_asked_maps_to_permission_and_answer(tmp_path):
    provider = QuestionProvider()
    client, session_id = await _ready_client(tmp_path, provider)
    try:
        prompt_id = await client.request("session/prompt", {
            "sessionId": session_id,
            "prompt": [{"type": "text", "text": "问我"}],
        })
        permission = await client.wait_for(
            lambda m: m.get("method") == "session/request_permission",
        )
        params = permission["params"]
        assert params["toolCall"]["title"] == "选择方案"
        names = [option["name"] for option in params["options"]]
        assert names == ["方案 A", "方案 B"]
        await client.respond(permission["id"], {
            "outcome": {"outcome": "selected", "optionId": "q1"},
        })
        result = await client.wait_for(
            lambda m: m.get("id") == prompt_id and "method" not in m,
        )
        assert result["result"]["stopReason"] == "end_turn"
        deadline = asyncio.get_running_loop().time() + 3
        while True:
            events = client.server.store.all_events(session_id)
            if any(event["type"] == "question.answered" for event in events):
                break
            if asyncio.get_running_loop().time() > deadline:
                raise AssertionError("question.answered was not persisted in time")
            await asyncio.sleep(0.02)
    finally:
        await client.close()


async def test_session_config_options_select_model_and_reasoning(tmp_path):
    provider = TextProvider("ok")
    client = await AcpClient(_settings(tmp_path), provider).start()
    try:
        await client.call("initialize", {"protocolVersion": 1, "clientCapabilities": {}})
        options_before = await client.call("session/options", {"cwd": str(tmp_path)})
        before_opts = options_before["result"]["configOptions"]
        model_opt = next(opt for opt in before_opts if opt["category"] == "model")
        assert model_opt["currentValue"] == "deepseek-v4.1-flash"
        values = [option["value"] for option in model_opt["options"]]
        assert "deepseek-v4.1-flash" in values
        assert "glm-5.3" in values
        assert "claude-haiku-5-5" in values
        assert len(client.server.store.list_sessions()) == 0

        created = await client.call("session/new", {
            "cwd": str(tmp_path),
            "mcpServers": [],
            "configOptions": [{"configId": "model", "value": "glm-5.3"}],
        })
        session_id = created["result"]["sessionId"]
        config_options = created["result"]["configOptions"]
        model_state = next(opt for opt in config_options if opt["category"] == "model")
        assert model_state["currentValue"] == "glm-5.3"
        reasoning_state = next(
            opt for opt in config_options if opt["category"] == "thought_level"
        )
        assert reasoning_state["currentValue"] == "low"
        assert {opt["value"] for opt in reasoning_state["options"]} == {
            "low", "high", "max", "ultra", "persistent",
        }

        selected = await client.call("session/set_config_option", {
            "sessionId": session_id,
            "configId": "model",
            "value": "claude-haiku-5-5",
        })
        updated = selected["result"]["configOptions"]
        assert next(
            opt for opt in updated if opt["category"] == "model"
        )["currentValue"] == "claude-haiku-5-5"
        session = client.server.store.get_session(session_id)
        assert session["model"] == "claude-haiku-5-5"
        assert session["effort"] == "low"

        effort = await client.call("session/set_config_option", {
            "sessionId": session_id,
            "configId": "reasoning",
            "value": "xhigh",
        })
        assert next(
            opt for opt in effort["result"]["configOptions"]
            if opt["category"] == "thought_level"
        )["currentValue"] == "xhigh"
        assert client.server.store.get_session(session_id)["effort"] == "xhigh"

        ultra = await client.call("session/set_config_option", {
            "sessionId": session_id,
            "configId": "reasoning",
            "value": "ultra",
        })
        assert next(
            opt for opt in ultra["result"]["configOptions"]
            if opt["category"] == "thought_level"
        )["currentValue"] == "ultra"
        assert client.server.store.get_session(session_id)["effort"] == "ultra"

        persistent = await client.call("session/set_config_option", {
            "sessionId": session_id,
            "configId": "reasoning",
            "value": "persistent",
        })
        assert next(
            opt for opt in persistent["result"]["configOptions"]
            if opt["category"] == "thought_level"
        )["currentValue"] == "persistent"
        assert client.server.store.get_session(session_id)["effort"] == "persistent"

        bad_model = await client.call("session/set_config_option", {
            "sessionId": session_id, "configId": "model", "value": "nope",
        })
        assert bad_model["error"]["code"] == -32602
        bad_effort = await client.call("session/set_config_option", {
            "sessionId": session_id, "configId": "reasoning", "value": "extreme",
        })
        assert bad_effort["error"]["code"] == -32602
        bad_option = await client.call("session/set_config_option", {
            "sessionId": session_id, "configId": "temperature", "value": "1",
        })
        assert bad_option["error"]["code"] == -32602
        missing = await client.call("session/set_config_option", {
            "sessionId": "ses_missing", "configId": "model", "value": "glm-5.3",
        })
        assert missing["error"]["code"] == -32002
    finally:
        await client.close()


async def test_saved_session_load_replays_history_and_continues(tmp_path):
    first, session_id = await _ready_client(tmp_path, TextProvider("第一轮回复"))
    try:
        response = await first.call("session/prompt", {
            "sessionId": session_id,
            "prompt": [{"type": "text", "text": "第一轮问题"}],
        })
        assert response["result"]["stopReason"] == "end_turn"
    finally:
        await first.close()

    second = await AcpClient(_settings(tmp_path), TextProvider("第二轮回复")).start()
    try:
        init = await second.call("initialize", {"protocolVersion": 1, "clientCapabilities": {}})
        assert init["result"]["agentCapabilities"]["loadSession"] is True
        loaded = await second.call("session/load", {
            "sessionId": session_id,
            "cwd": str(tmp_path),
            "mcpServers": [],
        })
        assert loaded["result"]["configOptions"]
        updates = [
            m["params"]["update"] for m in second.backlog
            if m.get("method") == "session/update"
        ]
        kinds = [update["sessionUpdate"] for update in updates]
        assert "user_message_chunk" in kinds
        assert "agent_message_chunk" in kinds
        assert any(
            update["sessionUpdate"] == "user_message_chunk"
            and "第一轮问题" in update["content"]["text"]
            for update in updates
        )
        assert any(
            update["sessionUpdate"] == "agent_message_chunk"
            and "第一轮回复" in update["content"]["text"]
            for update in updates
        )
        continued = await second.call("session/prompt", {
            "sessionId": session_id,
            "prompt": [{"type": "text", "text": "第二轮问题"}],
        })
        assert continued["result"]["stopReason"] == "end_turn"
        missing = await second.call("session/load", {
            "sessionId": "ses_missing",
            "cwd": str(tmp_path),
            "mcpServers": [],
        })
        assert missing["error"]["code"] == -32002
        assert missing["error"]["data"]["sessionId"] == "ses_missing"
    finally:
        await second.close()


async def test_session_resume_without_history_replay(tmp_path):
    first, session_id = await _ready_client(tmp_path, TextProvider("ok"))
    try:
        await first.call("session/prompt", {
            "sessionId": session_id,
            "prompt": [{"type": "text", "text": "hi"}],
        })
    finally:
        await first.close()

    second = await AcpClient(_settings(tmp_path), TextProvider("again")).start()
    try:
        await second.call("initialize", {"protocolVersion": 1, "clientCapabilities": {}})
        resumed = await second.call("session/resume", {
            "sessionId": session_id,
            "cwd": str(tmp_path),
            "mcpServers": [],
        })
        assert resumed["result"]["configOptions"]
        commands = await second.wait_for(
            lambda m: m.get("method") == "session/update"
            and m["params"]["update"].get("sessionUpdate") == "available_commands_update",
        )
        assert commands["params"]["sessionId"] == session_id
        updates = [
            m["params"]["update"] for m in second.backlog
            if m.get("method") == "session/update"
        ]
        assert not any(
            update["sessionUpdate"] in {"user_message_chunk", "agent_message_chunk"}
            for update in updates
        )
        response = await second.call("session/prompt", {
            "sessionId": session_id,
            "prompt": [{"type": "text", "text": "继续"}],
        })
        assert response["result"]["stopReason"] == "end_turn"
    finally:
        await second.close()


async def test_session_list_title_mode_close_delete(tmp_path):
    client, session_id = await _ready_client(tmp_path, TextProvider("ok"))
    try:
        created = await client.call("session/new", {
            "cwd": str(tmp_path),
            "mcpServers": [],
        })
        assert created["result"]["modes"]["currentModeId"] == "approval"
        assert {mode["id"] for mode in created["result"]["modes"]["availableModes"]} == {
            "approval", "full",
        }

        mode_result = await client.call("session/set_mode", {
            "sessionId": session_id,
            "modeId": "full",
        })
        assert mode_result["result"] == {}
        assert client.server.store.get_session(session_id)["mode"] == "full"
        mode_update = await client.wait_for(
            lambda m: m.get("method") == "session/update"
            and m["params"]["update"].get("sessionUpdate") == "current_mode_update"
            and m["params"]["sessionId"] == session_id,
        )
        assert mode_update["params"]["update"]["currentModeId"] == "full"
        bad_mode = await client.call("session/set_mode", {
            "sessionId": session_id,
            "modeId": "yolo",
        })
        assert bad_mode["error"]["code"] == -32602
        missing_mode = await client.call("session/set_mode", {
            "sessionId": "ses_missing",
            "modeId": "full",
        })
        assert missing_mode["error"]["code"] == -32002

        renamed = await client.call("session/set_title", {
            "sessionId": session_id,
            "title": "  我的会话  ",
        })
        assert renamed["result"] == {"title": "我的会话"}
        assert client.server.store.get_session(session_id)["title"] == "我的会话"
        empty_title = await client.call("session/set_title", {
            "sessionId": session_id,
            "title": "   ",
        })
        assert empty_title["error"]["code"] == -32602
        missing_title = await client.call("session/set_title", {
            "sessionId": "ses_missing",
            "title": "x",
        })
        assert missing_title["error"]["code"] == -32002

        listed = await client.call("session/list", {"cwd": str(tmp_path)})
        ids = [item["sessionId"] for item in listed["result"]["sessions"]]
        assert session_id in ids
        item = next(
            item for item in listed["result"]["sessions"]
            if item["sessionId"] == session_id
        )
        assert item["cwd"] == str(tmp_path)
        assert item["title"] == "我的会话"
        assert item["updatedAt"]
        bad_cwd = await client.call("session/list", {"cwd": "relative"})
        assert bad_cwd["error"]["code"] == -32602
        other_cwd = await client.call("session/list", {"cwd": str(tmp_path / "other")})
        assert other_cwd["result"]["sessions"] == []

        closed = await client.call("session/close", {"sessionId": session_id})
        assert closed["result"] == {}
        after_close = await client.call("session/prompt", {
            "sessionId": session_id,
            "prompt": [{"type": "text", "text": "hi"}],
        })
        assert after_close["error"]["code"] == -32002
        reopened = await client.call("session/load", {
            "sessionId": session_id,
            "cwd": str(tmp_path),
            "mcpServers": [],
        })
        assert reopened["result"]["modes"]["currentModeId"] == "full"

        deleted = await client.call("session/delete", {"sessionId": session_id})
        assert deleted["result"] == {}
        listed_after = await client.call("session/list", {"cwd": str(tmp_path)})
        assert session_id not in [
            item["sessionId"] for item in listed_after["result"]["sessions"]
        ]
        deleted_missing = await client.call("session/delete", {"sessionId": "ses_missing"})
        assert deleted_missing["result"] == {}
        closed_missing = await client.call("session/close", {"sessionId": "ses_missing"})
        assert closed_missing["result"] == {}
    finally:
        await client.close()


def test_cli_acp_flag_routes_to_stdio(monkeypatch, tmp_path):
    from budian_harness import main as cli
    from budian_harness import acp

    captured = {}
    monkeypatch.setattr(acp, "run_acp_stdio", lambda settings: captured.setdefault("settings", settings))
    monkeypatch.setattr(sys, "argv", [
        "budian-harness", "--acp", "--mock", "--data-dir", str(tmp_path),
    ])
    cli.main()
    assert captured["settings"].provider == "mock"
    assert captured["settings"].mock_only is True
    assert captured["settings"].data_dir == tmp_path


async def test_stdio_subprocess_smoke(tmp_path):
    backend_dir = Path(__file__).resolve().parents[1]
    proc = await asyncio.create_subprocess_exec(
        sys.executable,
        "-m",
        "budian_harness",
        "--acp",
        "--mock",
        "--data-dir",
        str(tmp_path / "data"),
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        cwd=str(backend_dir),
    )

    async def roundtrip(message: dict) -> dict:
        proc.stdin.write((json.dumps(message) + "\n").encode())
        await proc.stdin.drain()
        line = await asyncio.wait_for(proc.stdout.readline(), timeout=15)
        return json.loads(line)

    try:
        init = await roundtrip({
            "jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"protocolVersion": 1, "clientCapabilities": {}},
        })
        assert init["result"]["protocolVersion"] == 1
        created = await roundtrip({
            "jsonrpc": "2.0", "id": 2, "method": "session/new",
            "params": {"cwd": str(tmp_path), "mcpServers": []},
        })
        session_id = created["result"]["sessionId"]
        proc.stdin.write((json.dumps({
            "jsonrpc": "2.0", "id": 3, "method": "session/prompt",
            "params": {
                "sessionId": session_id,
                "prompt": [{"type": "text", "text": "你好"}],
            },
        }) + "\n").encode())
        await proc.stdin.drain()
        final = None
        while final is None:
            line = await asyncio.wait_for(proc.stdout.readline(), timeout=15)
            message = json.loads(line)
            if message.get("id") == 3:
                final = message
        _assert_turn_result(final["result"], "end_turn")
    finally:
        try:
            proc.stdin.close()
        except Exception:
            pass
        try:
            await asyncio.wait_for(proc.wait(), timeout=5)
        except asyncio.TimeoutError:
            proc.kill()
            await proc.wait()
