"""Regression tests for the second tool audit (browser / MCP / grep)."""

from __future__ import annotations

import asyncio
import json
import os
import sys
import time
from pathlib import Path

import pytest

from budian_harness.mcp import MCPManager
from budian_harness.tools import browser as browser_module
from budian_harness.tools.base import ToolContext
from budian_harness.tools.browser import MAX_OUTPUT_CHARS, BrowserTool
from budian_harness.tools.files import GrepTool


def _ctx(workspace: Path) -> ToolContext:
    return ToolContext(session_id="s", run_id="r", workspace=workspace, store=None)


def _fake_cli(tmp_path: Path, body: str) -> Path:
    path = tmp_path / "fake-agent-browser"
    path.write_text("#!/usr/bin/env python3\n" + body, encoding="utf-8")
    path.chmod(0o755)
    return path


def _pid_gone(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    except PermissionError:
        return False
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
async def test_browser_large_output_is_bounded_and_truncated(tmp_path):
    cli = _fake_cli(
        tmp_path,
        "import sys\n"
        "chunk = 'A' * 65536\n"
        "for _ in range(200):\n"
        "    sys.stdout.write(chunk)\n"
        "sys.stdout.flush()\n",
    )
    tool = BrowserTool(cli_resolver=lambda: str(cli))
    started = time.monotonic()
    result = await asyncio.wait_for(
        tool.run({"command": "snapshot"}, _ctx(tmp_path)), timeout=30
    )
    elapsed = time.monotonic() - started
    assert not result.is_error
    assert result.data["exit_code"] == 0
    assert result.data["truncated"] is True
    assert "truncated" in result.content
    assert "A" * 1000 in result.content
    assert len(result.content) <= MAX_OUTPUT_CHARS + 4096
    assert elapsed < 15


@pytest.mark.asyncio
async def test_browser_stream_cap_discards_excess_before_return(tmp_path, monkeypatch):
    monkeypatch.setattr(browser_module, "_MAX_OUTPUT_BYTES", 4096)
    cli = _fake_cli(tmp_path, "import sys\nsys.stdout.write('B' * 50000)\n")
    tool = BrowserTool(cli_resolver=lambda: str(cli))
    result = await tool.run({"command": "snapshot"}, _ctx(tmp_path))
    assert not result.is_error
    assert result.data["truncated"] is True
    assert "truncated" in result.content
    assert "B" * 50000 not in result.content
    assert len(result.content) < 10000


@pytest.mark.asyncio
async def test_browser_hard_output_overflow_kills_process_group(tmp_path, monkeypatch):
    monkeypatch.setattr(browser_module, "_HARD_OUTPUT_BYTES", 200_000)
    pid_file = tmp_path / "leader.pid"
    child_file = tmp_path / "child.pid"
    cli = _fake_cli(
        tmp_path,
        "import os, subprocess, sys, time\n"
        f"open({str(pid_file)!r}, 'w').write(str(os.getpid()))\n"
        "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
        f"open({str(child_file)!r}, 'w').write(str(child.pid))\n"
        "while True:\n"
        "    sys.stdout.write('x' * 65536)\n"
        "    sys.stdout.flush()\n",
    )
    tool = BrowserTool(cli_resolver=lambda: str(cli))
    started = time.monotonic()
    result = await asyncio.wait_for(
        tool.run({"command": "snapshot", "timeout_ms": 30000}, _ctx(tmp_path)),
        timeout=10,
    )
    assert result.is_error
    assert "输出过大" in result.content
    assert time.monotonic() - started < 8
    assert await _wait_pid_gone(int(pid_file.read_text()))
    assert await _wait_pid_gone(int(child_file.read_text()))


@pytest.mark.asyncio
async def test_browser_timeout_kills_process_group(tmp_path):
    pid_file = tmp_path / "leader.pid"
    child_file = tmp_path / "child.pid"
    cli = _fake_cli(
        tmp_path,
        "import os, subprocess, sys, time\n"
        f"open({str(pid_file)!r}, 'w').write(str(os.getpid()))\n"
        "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
        f"open({str(child_file)!r}, 'w').write(str(child.pid))\n"
        "time.sleep(60)\n",
    )
    tool = BrowserTool(cli_resolver=lambda: str(cli))
    started = time.monotonic()
    result = await asyncio.wait_for(
        tool.run({"command": "snapshot", "timeout_ms": 1000}, _ctx(tmp_path)),
        timeout=10,
    )
    assert result.is_error
    assert "超时" in result.content
    assert time.monotonic() - started < 8
    assert await _wait_pid_gone(int(pid_file.read_text()))
    assert await _wait_pid_gone(int(child_file.read_text()))


@pytest.mark.asyncio
async def test_browser_child_env_strips_budian_secrets(tmp_path, monkeypatch):
    dump = tmp_path / "child-env.json"
    cli = _fake_cli(
        tmp_path,
        "import json, os\n"
        f"open({str(dump)!r}, 'w', encoding='utf-8').write(json.dumps(dict(os.environ)))\n"
        "print('ok')\n",
    )
    monkeypatch.setenv("BUDIAN_API_TOKEN", "parent-api-token")
    monkeypatch.setenv("BUDIAN_OPENCODE_API_KEY", "parent-opencode-key")
    monkeypatch.setenv("budian_lower_api_key", "parent-lower-key")
    monkeypatch.setenv("NORMAL_CHILD_VAR", "kept")
    tool = BrowserTool(cli_resolver=lambda: str(cli))
    result = await tool.run({"command": "get title"}, _ctx(tmp_path))
    assert not result.is_error
    env = json.loads(dump.read_text(encoding="utf-8"))
    leaked = {key: value for key, value in env.items() if key.upper().startswith("BUDIAN_")}
    assert leaked == {}
    serialized = json.dumps(env)
    assert "parent-api-token" not in serialized
    assert "parent-opencode-key" not in serialized
    assert "parent-lower-key" not in serialized
    assert env["NORMAL_CHILD_VAR"] == "kept"
    assert env.get("AGENT_BROWSER_HOME")


MCP_ENV_SERVER = '''#!/usr/bin/env python3
import json
import os
import sys

dump = sys.argv[1]
with open(dump, "w", encoding="utf-8") as fh:
    json.dump(dict(os.environ), fh)

for line in sys.stdin:
    if not line.strip():
        continue
    msg = json.loads(line)
    if msg.get("method") == "initialize":
        sys.stdout.write(json.dumps({
            "jsonrpc": "2.0",
            "id": msg["id"],
            "result": {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "serverInfo": {"name": "envcheck", "version": "1"},
            },
        }) + "\\n")
        sys.stdout.flush()
'''


@pytest.mark.asyncio
async def test_mcp_child_env_strips_inherited_secrets_but_keeps_config_env(
    tmp_path, monkeypatch
):
    server = tmp_path / "env_server.py"
    server.write_text(MCP_ENV_SERVER, encoding="utf-8")
    dump = tmp_path / "mcp-env.json"
    (tmp_path / "mcp_servers.json").write_text(
        json.dumps(
            {
                "servers": {
                    "envcheck": {
                        "command": sys.executable,
                        "args": [str(server), str(dump)],
                        "env": {
                            "MCP_EXPLICIT": "from-config",
                            "BUDIAN_API_TOKEN": "mcp-own-token",
                        },
                    }
                }
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("BUDIAN_API_TOKEN", "parent-secret-token")
    monkeypatch.setenv("BUDIAN_OPENCODE_API_KEY", "parent-secret-key")
    monkeypatch.setenv("budian_family_secret", "parent-lower-secret")

    manager = MCPManager(tmp_path)
    try:
        await asyncio.wait_for(manager.client("envcheck").start(), timeout=10)
    finally:
        await manager.close()

    env = json.loads(dump.read_text(encoding="utf-8"))
    assert env["MCP_EXPLICIT"] == "from-config"
    # Entries explicitly configured for this server are applied after stripping.
    assert env["BUDIAN_API_TOKEN"] == "mcp-own-token"
    assert "BUDIAN_OPENCODE_API_KEY" not in env
    assert "budian_family_secret" not in env
    remaining = {
        key
        for key in env
        if key.upper().startswith("BUDIAN_") and key != "BUDIAN_API_TOKEN"
    }
    assert remaining == set()
    serialized = json.dumps(env)
    assert "parent-secret-token" not in serialized
    assert "parent-secret-key" not in serialized
    assert "parent-lower-secret" not in serialized


@pytest.mark.asyncio
async def test_grep_worker_preserves_matches_include_limits_and_skips(tmp_path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    (workspace / "a.py").write_text(
        "alpha\nneedle first\nneedle third\n", encoding="utf-8"
    )
    (workspace / "b.txt").write_text("needle second\n", encoding="utf-8")
    (workspace / "binary.dat").write_bytes(b"needle\x00\x01")
    ctx = _ctx(workspace)
    tool = GrepTool()

    found = await tool.run({"pattern": "needle"}, ctx)
    assert not found.is_error
    assert "a.py:2: needle first" in found.content
    assert "a.py:3: needle third" in found.content
    assert "b.txt:1: needle second" in found.content
    assert "binary.dat" not in found.content
    assert "已跳过 1 个二进制、超大或不可读文件" in found.content

    limited = await tool.run(
        {"pattern": "needle", "include": "*.py", "max_results": 1}, ctx
    )
    assert not limited.is_error
    assert "a.py:2" in limited.content
    assert "b.txt" not in limited.content
    assert "仅显示前 1 处匹配" in limited.content
    match_lines = [
        line for line in limited.content.splitlines() if line.startswith(("a.py:", "b.txt:"))
    ]
    assert len(match_lines) == 1


@pytest.mark.asyncio
async def test_grep_catastrophic_regex_times_out_without_blocking_loop(tmp_path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    # Catastrophic backtracking for (a+)+$ : would spin for many seconds if
    # executed synchronously on the event loop.
    (workspace / "evil.txt").write_text("a" * 26 + "!\n", encoding="utf-8")
    ctx = _ctx(workspace)
    ticks = 0

    async def ticker() -> None:
        nonlocal ticks
        while True:
            await asyncio.sleep(0.02)
            ticks += 1

    tick_task = asyncio.create_task(ticker())
    started = time.monotonic()
    try:
        result = await asyncio.wait_for(
            GrepTool().run(
                {"pattern": "(a+)+$", "path": "evil.txt", "timeout_ms": 800},
                ctx,
            ),
            timeout=8,
        )
    finally:
        tick_task.cancel()
        await asyncio.gather(tick_task, return_exceptions=True)
    elapsed = time.monotonic() - started
    assert result.is_error
    assert "超时" in result.content
    assert elapsed < 5
    assert ticks >= 3
