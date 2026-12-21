from __future__ import annotations

import json
from pathlib import Path

import pytest

from budian_harness.mcp import MCPError, MCPManager, load_server_configs
from budian_harness.runtime import build_system_prompt
from budian_harness.tools.base import ToolContext, UNTRUSTED_PREFIX, UNTRUSTED_SUFFIX
from budian_harness.tools.mcp import MCPCallTool, MCPListTool

FAKE_SERVER = '''#!/usr/bin/env python3
import json, sys

TOOLS = [{
    "name": "echo",
    "description": "Echo back the given text",
    "inputSchema": {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]},
}]

def send(obj):
    sys.stdout.write(json.dumps(obj) + "\\n")
    sys.stdout.flush()

for line in sys.stdin:
    line = line.strip()
    if not line:
        continue
    msg = json.loads(line)
    method = msg.get("method")
    if method == "initialize":
        send({"jsonrpc": "2.0", "id": msg["id"], "result": {
            "protocolVersion": "2024-11-05",
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "fake", "version": "1"},
        }})
    elif method == "tools/list":
        send({"jsonrpc": "2.0", "id": msg["id"], "result": {"tools": TOOLS}})
    elif method == "tools/call":
        params = msg.get("params") or {}
        if params.get("name") != "echo":
            send({"jsonrpc": "2.0", "id": msg["id"], "error": {"code": -32601, "message": "unknown tool"}})
        else:
            text = (params.get("arguments") or {}).get("text", "")
            send({"jsonrpc": "2.0", "id": msg["id"], "result": {
                "content": [{"type": "text", "text": "echo:" + text}],
            }})
    elif "id" in msg:
        send({"jsonrpc": "2.0", "id": msg["id"], "error": {"code": -32601, "message": "unknown method"}})
'''


def _write_config(tmp_path: Path, command: str, args: list[str]) -> None:
    (tmp_path / "mcp_servers.json").write_text(
        json.dumps({"servers": {"fake": {"command": command, "args": args}}}), encoding="utf-8"
    )


def _fake_server(tmp_path: Path) -> Path:
    path = tmp_path / "fake_mcp.py"
    path.write_text(FAKE_SERVER, encoding="utf-8")
    return path


def _ctx(tmp_path: Path) -> ToolContext:
    return ToolContext(session_id="s", run_id="r", workspace=tmp_path, store=None)


@pytest.mark.asyncio
async def test_client_lists_tools_and_calls_them(tmp_path):
    server = _fake_server(tmp_path)
    _write_config(tmp_path, "python3", [str(server)])
    manager = MCPManager(tmp_path)
    try:
        tools = await manager.list_tools()
        assert [(t.server, t.name) for t in tools] == [("fake", "echo")]
        assert tools[0].input_schema["required"] == ["text"]

        result = await manager.client("fake").call_tool("echo", {"text": "hi"})
        assert result["content"][0]["text"] == "echo:hi"
    finally:
        await manager.close()


@pytest.mark.asyncio
async def test_tools_surface_text_and_errors(tmp_path):
    server = _fake_server(tmp_path)
    _write_config(tmp_path, "python3", [str(server)])
    manager = MCPManager(tmp_path)
    try:
        listed = await MCPListTool(manager).run({"server": "fake"}, _ctx(tmp_path))
        assert not listed.is_error and "echo" in listed.content and "inputSchema" not in listed.content
        assert "参数：" in listed.content

        called = await MCPCallTool(manager).run(
            {"server": "fake", "tool": "echo", "arguments": {"text": "你好"}}, _ctx(tmp_path)
        )
        assert not called.is_error
        # MCP 输出是第三方内容：必须带首尾不可信标记，标记内部逐字保留。
        assert called.content.startswith(UNTRUSTED_PREFIX)
        assert called.content.endswith(UNTRUSTED_SUFFIX)
        payload = called.content[len(UNTRUSTED_PREFIX):-len(UNTRUSTED_SUFFIX)]
        assert payload == "echo:你好"

        bad = await MCPCallTool(manager).run(
            {"server": "fake", "tool": "missing", "arguments": {}}, _ctx(tmp_path)
        )
        assert bad.is_error
        assert bad.content.startswith(UNTRUSTED_PREFIX)
        assert "unknown tool" in bad.content

        unknown = await MCPCallTool(manager).run(
            {"server": "nope", "tool": "x", "arguments": {}}, _ctx(tmp_path)
        )
        assert unknown.is_error and "未知的 MCP 服务器" in unknown.content
    finally:
        await manager.close()


@pytest.mark.asyncio
async def test_unknown_tool_returns_error_text(tmp_path):
    server = _fake_server(tmp_path)
    _write_config(tmp_path, "python3", [str(server)])
    manager = MCPManager(tmp_path)
    try:
        result = await MCPCallTool(manager).run(
            {"server": "fake", "tool": "missing", "arguments": {}}, _ctx(tmp_path)
        )
        assert result.is_error and "unknown tool" in result.content
    finally:
        await manager.close()


def test_load_config_skips_malformed_entries(tmp_path):
    (tmp_path / "mcp_servers.json").write_text(
        json.dumps({"servers": {"ok": {"command": "python3"}, "bad": {"args": []}, "x": "nope"}}),
        encoding="utf-8",
    )
    configs = load_server_configs(tmp_path)
    assert [c.name for c in configs] == ["ok"]


def test_load_config_missing_file(tmp_path):
    assert load_server_configs(tmp_path) == []


@pytest.mark.asyncio
async def test_bad_command_reports_actionable_error(tmp_path):
    _write_config(tmp_path, "definitely-not-a-real-binary", [])
    manager = MCPManager(tmp_path)
    try:
        with pytest.raises(MCPError, match="命令不存在"):
            await manager.list_tools()
    finally:
        await manager.close()


def test_system_prompt_indexes_servers_without_tool_schemas(tmp_path):
    prompt = build_system_prompt(tmp_path, mcp_servers=["filesystem", "db"])
    assert "filesystem, db" in prompt
    assert "mcp_list" in prompt
    # 冷门工具只留索引：具体工具名/参数不写进系统提示
    assert "inputSchema" not in prompt
    assert '"echo"' not in prompt
    assert "Echo back the given text" not in prompt
