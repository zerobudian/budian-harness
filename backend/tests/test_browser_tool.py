from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest

from budian_harness.tools.base import ToolContext
from budian_harness.tools.browser import BrowserTool, find_cached_browser, resolve_cli

pytestmark = pytest.mark.asyncio


def _ctx(tmp_path: Path) -> ToolContext:
    return ToolContext(session_id="s", run_id="r", workspace=tmp_path, store=None)


def _fake_cli(tmp_path: Path, body: str) -> Path:
    path = tmp_path / "fake-agent-browser"
    path.write_text("#!/usr/bin/env python3\n" + body, encoding="utf-8")
    path.chmod(0o755)
    return path


def _logging_cli(tmp_path: Path, body: str, calls: Path) -> Path:
    return _fake_cli(
        tmp_path,
        "import json, os, sys\n"
        f"CALLS = {str(calls)!r}\n"
        "with open(CALLS, 'a', encoding='utf-8') as f:\n"
        "    f.write(json.dumps([sys.argv[1:], "
        "os.environ.get('AGENT_BROWSER_EXECUTABLE_PATH')]) + '\\n')\n"
        + body,
    )


def _read_calls(path: Path) -> list[list[object]]:
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


async def test_missing_cli_reports_actionable_error(tmp_path):
    tool = BrowserTool(cli_resolver=lambda: None)
    result = await tool.run({"command": "open example.com"}, _ctx(tmp_path))
    assert result.is_error
    assert "未找到 agent-browser CLI" in result.content


async def test_missing_cli_is_installed_once_then_used(tmp_path, monkeypatch):
    record = tmp_path / "argv.json"
    cli = _fake_cli(
        tmp_path,
        f"import json,sys\nopen({str(record)!r},'w').write(json.dumps(sys.argv[1:]))\nprint('ok')\n",
    )
    installed = False
    installs = 0

    def resolver():
        return str(cli) if installed else None

    def installer():
        nonlocal installed, installs
        installs += 1
        installed = True
        return str(cli)

    monkeypatch.delenv("BUDIAN_BROWSER_AUTO_INSTALL", raising=False)
    tool = BrowserTool(cli_resolver=resolver, cli_installer=installer)
    result = await tool.run({"command": "get url"}, _ctx(tmp_path))
    assert not result.is_error
    assert installs == 1
    assert json.loads(record.read_text()) == ["get", "url"]


async def test_cli_installation_failure_surfaces_reason(tmp_path, monkeypatch):
    def installer():
        raise RuntimeError("npm registry unavailable")

    monkeypatch.delenv("BUDIAN_BROWSER_AUTO_INSTALL", raising=False)
    tool = BrowserTool(cli_resolver=lambda: None, cli_installer=installer)
    result = await tool.run({"command": "open example.com"}, _ctx(tmp_path))
    assert result.is_error
    assert "未找到 agent-browser CLI" in result.content
    assert "自动准备 CLI 失败" in result.content
    assert "npm registry unavailable" in result.content


async def test_cli_installation_can_be_disabled(tmp_path, monkeypatch):
    installs = 0

    def installer():
        nonlocal installs
        installs += 1
        return "/unused"

    monkeypatch.setenv("BUDIAN_BROWSER_AUTO_INSTALL", "0")
    tool = BrowserTool(cli_resolver=lambda: None, cli_installer=installer)
    result = await tool.run({"command": "open example.com"}, _ctx(tmp_path))
    assert result.is_error
    assert installs == 0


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


async def test_resolve_cli_finds_sidecar_bundled_binary(tmp_path, monkeypatch):
    name = "agent-browser.exe" if os.name == "nt" else "agent-browser"
    exe = tmp_path / "agent-browser" / name
    exe.parent.mkdir(parents=True)
    exe.write_text("", encoding="utf-8")
    exe.chmod(0o755)
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path), raising=False)
    monkeypatch.delenv("BUDIAN_BROWSER_CLI", raising=False)
    assert resolve_cli() == str(exe)


async def test_missing_browser_reuses_cached_chromium(tmp_path, monkeypatch):
    calls = tmp_path / "calls.jsonl"
    cli = _logging_cli(
        tmp_path,
        "if not os.environ.get('AGENT_BROWSER_EXECUTABLE_PATH'):\n"
        "    print('Chrome not found. Checked: agent-browser cache', file=sys.stderr)\n"
        "    raise SystemExit(1)\n"
        "print('Example Domain')\n",
        calls,
    )
    monkeypatch.delenv("BUDIAN_BROWSER_AUTO_INSTALL", raising=False)
    tool = BrowserTool(
        cli_resolver=lambda: str(cli),
        browser_finder=lambda: "/fake/cached-chromium",
    )
    result = await tool.run({"command": "get title"}, _ctx(tmp_path))
    assert not result.is_error
    assert result.data["auto_executable_path"] == "/fake/cached-chromium"
    assert _read_calls(calls) == [
        [["get", "title"], None],
        [["get", "title"], "/fake/cached-chromium"],
    ]


async def test_missing_browser_auto_installs_and_retries(tmp_path, monkeypatch):
    calls = tmp_path / "calls.jsonl"
    marker = tmp_path / "installed"
    marker_literal = repr(str(marker))
    cli = _logging_cli(
        tmp_path,
        "if sys.argv[1:] == ['install']:\n"
        f"    open({marker_literal}, 'w').write('ok')\n"
        "    print('installed Chrome')\n"
        "    raise SystemExit(0)\n"
        f"if not os.path.exists({marker_literal}):\n"
        "    print('Auto-launch failed: Chrome not found.', file=sys.stderr)\n"
        "    raise SystemExit(1)\n"
        "print('page ok')\n",
        calls,
    )
    monkeypatch.delenv("BUDIAN_BROWSER_AUTO_INSTALL", raising=False)
    tool = BrowserTool(cli_resolver=lambda: str(cli), browser_finder=lambda: None)
    result = await tool.run({"command": "open example.com"}, _ctx(tmp_path))
    assert not result.is_error
    assert result.data["auto_installed"] is True
    assert _read_calls(calls) == [
        [["open", "example.com"], None],
        [["install"], None],
        [["open", "example.com"], None],
    ]


async def test_auto_install_can_be_disabled(tmp_path, monkeypatch):
    calls = tmp_path / "calls.jsonl"
    cli = _logging_cli(
        tmp_path,
        "print('Chrome not found.', file=sys.stderr)\nraise SystemExit(1)\n",
        calls,
    )
    monkeypatch.setenv("BUDIAN_BROWSER_AUTO_INSTALL", "0")
    tool = BrowserTool(cli_resolver=lambda: str(cli), browser_finder=lambda: None)
    result = await tool.run({"command": "open example.com"}, _ctx(tmp_path))
    assert result.is_error
    assert "Chrome not found" in result.content
    assert _read_calls(calls) == [[["open", "example.com"], None]]


async def test_auto_install_failure_surfaces_guidance(tmp_path, monkeypatch):
    calls = tmp_path / "calls.jsonl"
    cli = _logging_cli(
        tmp_path,
        "if sys.argv[1:] == ['install']:\n"
        "    print('Chrome for Testing does not provide Linux ARM64 builds.')\n"
        "    raise SystemExit(1)\n"
        "print('Chrome not found.', file=sys.stderr)\n"
        "raise SystemExit(1)\n",
        calls,
    )
    monkeypatch.delenv("BUDIAN_BROWSER_AUTO_INSTALL", raising=False)
    tool = BrowserTool(cli_resolver=lambda: str(cli), browser_finder=lambda: None)
    result = await tool.run({"command": "open example.com"}, _ctx(tmp_path))
    assert result.is_error
    assert result.data["setup_failed"] is True
    assert "Chrome for Testing does not provide Linux ARM64 builds." in result.content
    assert "--executable-path" in result.content
    assert _read_calls(calls) == [
        [["open", "example.com"], None],
        [["install"], None],
    ]


async def test_explicit_browser_is_not_overridden(tmp_path, monkeypatch):
    calls = tmp_path / "calls.jsonl"
    cli = _logging_cli(
        tmp_path,
        "print('Chrome not found.', file=sys.stderr)\nraise SystemExit(1)\n",
        calls,
    )
    monkeypatch.setenv("AGENT_BROWSER_EXECUTABLE_PATH", "/custom/chrome")
    monkeypatch.delenv("BUDIAN_BROWSER_AUTO_INSTALL", raising=False)
    tool = BrowserTool(
        cli_resolver=lambda: str(cli),
        browser_finder=lambda: "/cached/chrome",
    )
    result = await tool.run({"command": "open example.com"}, _ctx(tmp_path))
    assert result.is_error
    assert _read_calls(calls) == [[["open", "example.com"], "/custom/chrome"]]


async def test_find_cached_browser_finds_playwright_headless_shell(tmp_path, monkeypatch):
    executable = (
        tmp_path
        / "chromium_headless_shell-1259"
        / "chrome-headless-shell-linux-arm64"
        / "chrome-headless-shell"
    )
    executable.parent.mkdir(parents=True)
    executable.write_text("", encoding="utf-8")
    executable.chmod(0o755)
    monkeypatch.setenv("PLAYWRIGHT_BROWSERS_PATH", str(tmp_path))
    assert find_cached_browser() == str(executable)
