from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from budian_harness.tools.base import ToolContext
from budian_harness.tools.browser import BrowserTool, resolve_cli

pytestmark = pytest.mark.asyncio


def _ctx(tmp_path: Path) -> ToolContext:
    return ToolContext(session_id="s", run_id="r", workspace=tmp_path, store=None)


def _fake_cli(tmp_path: Path, body: str) -> Path:
    path = tmp_path / "fake-agent-browser"
    path.write_text("#!/usr/bin/env python3\n" + body, encoding="utf-8")
    path.chmod(0o755)
    return path


async def test_missing_cli_reports_actionable_error(tmp_path):
    tool = BrowserTool(cli_resolver=lambda: None)
    result = await tool.run({"command": "open example.com"}, _ctx(tmp_path))
    assert result.is_error
    assert "未找到 agent-browser CLI" in result.content


async def test_forwards_argv_and_returns_full_output(tmp_path):
    record = tmp_path / "argv.json"
    cli = _fake_cli(
        tmp_path,
        f"import json,sys\nopen({str(record)!r},'w').write(json.dumps(sys.argv[1:]))\n"
        "print('page \\\"Example\\\"')\nprint('- button \\\"Go\\\" [ref=e1]')\n",
    )
    tool = BrowserTool(cli_resolver=lambda: str(cli))
    result = await tool.run({"command": 'snapshot -i --filter "Sign in"'}, _ctx(tmp_path))
    assert not result.is_error
    assert "ref=e1" in result.content
    assert json.loads(record.read_text()) == ["snapshot", "-i", "--filter", "Sign in"]


async def test_session_flag_is_appended(tmp_path):
    record = tmp_path / "argv.json"
    cli = _fake_cli(
        tmp_path,
        f"import json,sys\nopen({str(record)!r},'w').write(json.dumps(sys.argv[1:]))\nprint('ok')\n",
    )
    tool = BrowserTool(cli_resolver=lambda: str(cli))
    await tool.run({"command": "open example.com", "session": "work"}, _ctx(tmp_path))
    assert json.loads(record.read_text()) == ["open", "example.com", "--session", "work"]


async def test_nonzero_exit_surfaces_stderr(tmp_path):
    cli = _fake_cli(tmp_path, "import sys\nprint('no such element', file=sys.stderr)\nraise SystemExit(2)\n")
    tool = BrowserTool(cli_resolver=lambda: str(cli))
    result = await tool.run({"command": "click @e9"}, _ctx(tmp_path))
    assert result.is_error
    assert "no such element" in result.content
    assert result.data["exit_code"] == 2


async def test_shell_metacharacters_are_not_expanded(tmp_path):
    record = tmp_path / "argv.json"
    cli = _fake_cli(
        tmp_path,
        f"import json,sys\nopen({str(record)!r},'w').write(json.dumps(sys.argv[1:]))\nprint('ok')\n",
    )
    tool = BrowserTool(cli_resolver=lambda: str(cli))
    await tool.run({"command": "open 'https://example.com/?a=1&b=$(whoami)'"}, _ctx(tmp_path))
    assert json.loads(record.read_text()) == ["open", "https://example.com/?a=1&b=$(whoami)"]


async def test_empty_command_is_rejected(tmp_path):
    tool = BrowserTool(cli_resolver=lambda: str(tmp_path / "x"))
    result = await tool.run({"command": "   "}, _ctx(tmp_path))
    assert result.is_error
    assert "不能为空" in result.content


async def test_resolve_cli_prefers_env(monkeypatch, tmp_path):
    exe = _fake_cli(tmp_path, "print('hi')\n")
    monkeypatch.setenv("BUDIAN_BROWSER_CLI", str(exe))
    assert resolve_cli() == str(exe)
