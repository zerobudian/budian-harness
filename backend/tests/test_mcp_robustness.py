"""Regression tests for MCP client robustness against real-world servers.

The fake server in ``test_mcp.py`` only ever returns tiny messages, so the
failure modes that real servers trigger stayed invisible: a single JSON-RPC
line above asyncio's 64 KiB default (reading a 100 KB file already does it),
a server that dies mid-session, and a handshake that never completes. These
tests are fully offline and use small Python scripts as servers.
"""

from __future__ import annotations

import asyncio
import json
import os
import time
from pathlib import Path

import pytest

from budian_harness.mcp import MCPClient, MCPError, MCPManager, MCPServerConfig
from budian_harness.tools.base import ToolContext, UNTRUSTED_PREFIX, UNTRUSTED_SUFFIX
from budian_harness.tools.mcp import MCPCallTool

BIG_CHARS = 200_000

BIG_SERVER = '''#!/usr/bin/env python3
import json, sys

def send(obj):
    sys.stdout.write(json.dumps(obj) + "\\n")
    sys.stdout.flush()

for line in sys.stdin:
    if not line.strip():
        continue
    msg = json.loads(line)
    method = msg.get("method")
    if method == "initialize":
        send({"jsonrpc": "2.0", "id": msg["id"], "result": {
            "protocolVersion": "2024-11-05",
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "big", "version": "1"},
        }})
    elif method == "tools/list":
        send({"jsonrpc": "2.0", "id": msg["id"], "result": {"tools": [{
            "name": "big", "description": "return a big payload",
            "inputSchema": {"type": "object"},
        }]}})
    elif method == "tools/call":
        send({"jsonrpc": "2.0", "id": msg["id"], "result": {
            "content": [{"type": "text", "text": "x" * %d}],
        }})
''' % BIG_CHARS

FLAKY_SERVER = '''#!/usr/bin/env python3
import json, os, sys

count_file = sys.argv[1]

def send(obj):
    sys.stdout.write(json.dumps(obj) + "\\n")
    sys.stdout.flush()

for line in sys.stdin:
    if not line.strip():
        continue
    msg = json.loads(line)
    method = msg.get("method")
    if method == "initialize":
        send({"jsonrpc": "2.0", "id": msg["id"], "result": {
            "protocolVersion": "2024-11-05",
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "flaky", "version": "1"},
        }})
    elif method == "tools/list":
        seen = int(open(count_file).read()) if os.path.exists(count_file) else 0
        open(count_file, "w").write(str(seen + 1))
        if seen == 0:
            os._exit(0)  # crash mid-session, after a successful handshake
        send({"jsonrpc": "2.0", "id": msg["id"], "result": {"tools": [{
            "name": "ping", "description": "p", "inputSchema": {"type": "object"},
        }]}})
'''

SILENT_SERVER = '''import os, sys, time
open(sys.argv[1], "w").write(str(os.getpid()))
sys.stderr.write("silent server started\\n")
sys.stderr.flush()
time.sleep(60)
'''


def _write_config(tmp_path: Path, command: str, args: list[str]) -> None:
    (tmp_path / "mcp_servers.json").write_text(
        json.dumps({"servers": {"fake": {"command": command, "args": args}}}), encoding="utf-8"
    )


def _script(tmp_path: Path, name: str, source: str) -> Path:
    path = tmp_path / name
    path.write_text(source, encoding="utf-8")
    return path


def _pid_gone(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    try:
        return Path(f"/proc/{pid}/stat").read_text().split()[2] == "Z"
    except OSError:
        return False


async def _wait_pid_gone(pid: int, timeout: float = 5.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if _pid_gone(pid):
            return True
        await asyncio.sleep(0.05)
    return False


@pytest.mark.asyncio
async def test_large_result_line_beyond_64k(tmp_path):
    """A 200 KB text block is one line; asyncio's 64 KiB default used to kill
    the reader task and leave the call hanging until the 30 s timeout."""
    server = _script(tmp_path, "big_server.py", BIG_SERVER)
    _write_config(tmp_path, "python3", [str(server)])
    manager = MCPManager(tmp_path)
    try:
        result = await asyncio.wait_for(
            manager.client("fake").call_tool("big", {}), timeout=10
        )
        text = result["content"][0]["text"]
        assert len(text) == BIG_CHARS

        called = await asyncio.wait_for(
            MCPCallTool(manager).run(
                {"server": "fake", "tool": "big", "arguments": {}},
                ToolContext(session_id="s", run_id="r", workspace=tmp_path, store=None),
            ),
            timeout=10,
        )
        assert not called.is_error
        # 大结果不能被截断：只多了首尾标记，正文必须完整且未被改写。
        assert called.content.startswith(UNTRUSTED_PREFIX)
        assert called.content.endswith(UNTRUSTED_SUFFIX)
        payload = called.content[len(UNTRUSTED_PREFIX):-len(UNTRUSTED_SUFFIX)]
        assert len(payload) == BIG_CHARS
        assert payload == "x" * BIG_CHARS
    finally:
        await manager.close()


@pytest.mark.asyncio
async def test_initialize_timeout_reaps_child_and_reports_stderr(tmp_path):
    pid_file = tmp_path / "silent.pid"
    server = _script(tmp_path, "silent_server.py", SILENT_SERVER)
    config = MCPServerConfig(name="silent", command="python3", args=[str(server), str(pid_file)])
    # 0.5s 在高负载机器上连子进程解释器都来不及启动，stderr 断言会先输掉；
    # 这里测的是「超时后杀子进程并带出 stderr」，不是启动速度，余量放宽到 5s。
    client = MCPClient(config, timeout=5.0)
    try:
        with pytest.raises(MCPError) as excinfo:
            await asyncio.wait_for(client.start(), timeout=20)
        message = str(excinfo.value)
        assert "没有响应 initialize" in message
        # stderr is drained incrementally, so it is available while the child
        # is still running instead of only at EOF.
        assert "silent server started" in message
        assert client._process is None
        pid = int(pid_file.read_text())
        assert await _wait_pid_gone(pid), f"child {pid} leaked after initialize timeout"
    finally:
        await client.close()


@pytest.mark.asyncio
async def test_child_crash_fails_call_and_next_call_restarts(tmp_path):
    server = _script(tmp_path, "flaky_server.py", FLAKY_SERVER)
    _write_config(tmp_path, "python3", [str(server), str(tmp_path / "count")])
    manager = MCPManager(tmp_path)
    client = manager.client("fake")
    try:
        with pytest.raises(MCPError) as excinfo:
            await asyncio.wait_for(manager.list_tools(), timeout=10)
        assert "已断开" in str(excinfo.value)
        assert client._process is None

        tools = await asyncio.wait_for(manager.list_tools(), timeout=10)
        assert [(tool.server, tool.name) for tool in tools] == [("fake", "ping")]
    finally:
        await manager.close()
