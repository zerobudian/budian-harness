from __future__ import annotations

import json
from pathlib import Path

from budian_harness.config import Settings
from budian_harness.providers import MockProvider
from budian_harness.providers.anthropic_messages import AnthropicMessagesProvider
from budian_harness.providers.base import ChatRequest, Message
from budian_harness.runtime import Runtime
from budian_harness.store import EventStore
from budian_harness.tools.base import ToolResult, ToolSpec
from budian_harness.tools.registry import ToolRegistry


def _request(tools=None):
    return ChatRequest(
        model="claude-haiku-5-5",
        session_id="ses_cache",
        messages=[
            Message(role="system", content="规则一"),
            Message(role="system", content="规则二"),
            Message(role="user", content="你好"),
        ],
        tools=tools,
    )


def test_anthropic_caches_stable_tools_and_system_prefix():
    tools = [{
        "type": "function",
        "function": {
            "name": "read_file",
            "description": "读取文件",
            "parameters": {"type": "object", "properties": {}},
        },
    }]
    provider = AnthropicMessagesProvider(api_key="key")
    first = provider._body(_request(tools))
    second = provider._body(_request(tools))

    assert first["system"] == [{
        "type": "text",
        "text": "规则一\n\n规则二",
        "cache_control": {"type": "ephemeral"},
    }]
    assert first["tools"] == [{
        "name": "read_file",
        "description": "读取文件",
        "input_schema": {"type": "object", "properties": {}},
    }]
    assert first["messages"] == [{"role": "user", "content": "你好"}]
    assert "cache_control" not in first
    assert first["system"] == second["system"]
    assert sum(
        block.get("cache_control") is not None
        for block in first["system"]
    ) == 1


def test_anthropic_can_disable_prompt_caching_for_legacy_endpoints():
    provider = AnthropicMessagesProvider(api_key="key", prompt_caching=False)
    body = provider._body(_request())
    assert body["system"] == "规则一\n\n规则二"
    assert "cache_control" not in json.dumps(body, ensure_ascii=False)


def test_anthropic_without_system_does_not_add_empty_cache_block():
    request = ChatRequest(
        model="claude-haiku-5-5",
        session_id="ses_cache",
        messages=[Message(role="user", content="你好")],
    )
    body = AnthropicMessagesProvider(api_key="key")._body(request)
    assert "system" not in body


def _runtime(tmp_path: Path):
    settings = Settings(data_dir=tmp_path / "data", provider="mock", serve_ui=False)
    settings.ensure_dirs()
    store = EventStore(settings.db_path)
    session = store.create_session(title="tools", workspace=str(tmp_path), mode="full")
    runtime = Runtime(store, MockProvider(), settings, default_model="mock")
    return store, session["id"], runtime


async def test_unknown_tool_error_suggests_closest_available_tool(tmp_path: Path):
    _store, sid, runtime = _runtime(tmp_path)
    call = {
        "id": "call_typo",
        "type": "function",
        "function": {"name": "read_fil", "arguments": "{}"},
    }
    content = await runtime._execute_tool_call(
        call,
        session_id=sid,
        run_id="run_1",
        workspace=tmp_path,
        mode="full",
        step=1,
    )
    assert isinstance(content, str)
    assert "未知工具：read_fil" in content
    assert "read_file" in content


async def test_invalid_json_tool_error_names_tool_and_does_not_execute(tmp_path: Path):
    _store, sid, runtime = _runtime(tmp_path)
    target = tmp_path / "target.txt"
    target.write_text("original", encoding="utf-8")

    class _SpyWrite:
        spec = ToolSpec(
            name="write_file",
            description="spy",
            parameters={"type": "object", "properties": {}},
            sensitive=True,
        )

        def __init__(self) -> None:
            self.calls: list[dict] = []

        async def run(self, args, ctx):
            self.calls.append(args)
            (tmp_path / "tool-ran").write_text("executed", encoding="utf-8")
            return ToolResult("executed")

    spy = _SpyWrite()
    runtime.tools = ToolRegistry([spy])
    call = {
        "id": "call_bad_json",
        "type": "function",
        "function": {
            "name": "write_file",
            "arguments": '{"path": "target.txt", "content": "MUTATED",}',
        },
    }
    content = await runtime._execute_tool_call(
        call,
        session_id=sid,
        run_id="run_1",
        workspace=tmp_path,
        mode="full",
        step=1,
    )
    assert "write_file" in content
    assert "合法的 JSON object" in content
    assert "未执行任何操作" in content
    assert target.read_text(encoding="utf-8") == "original"
    assert spy.calls == []
    assert not (tmp_path / "tool-ran").exists()
