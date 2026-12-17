from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import pytest

import budian_harness.browser_bootstrap as bootstrap
from budian_harness.browser_bootstrap import (
    AGENT_BROWSER_VERSION,
    BrowserCliError,
    ensure_cli,
    host_binary_names,
    install_cli,
    resolve_managed_cli,
)
from budian_harness.tools.browser import resolve_cli


def _native_cli(tools: Path, *, name: str | None = None) -> Path:
    filename = name or (host_binary_names() or ["agent-browser"])[0]
    path = tools / "node_modules" / "agent-browser" / "bin" / filename
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("", encoding="utf-8")
    path.chmod(0o755)
    return path


def test_pinned_version_matches_vendored_package():
    package = (
        Path(__file__).resolve().parents[2]
        / "third_party"
        / "agent-browser"
        / "package.json"
    )
    assert json.loads(package.read_text(encoding="utf-8"))["version"] == AGENT_BROWSER_VERSION


def test_install_cli_uses_pinned_npm_package_and_finds_native_binary(
    tmp_path, monkeypatch
):
    tools = tmp_path / "tools"
    calls: list[list[str]] = []

    def fake_run(command, **kwargs):
        calls.append(command)
        _native_cli(tools)
        return subprocess.CompletedProcess(command, 0, "", "")

    monkeypatch.setattr(bootstrap.subprocess, "run", fake_run)
    assert install_cli(tools) == _native_cli(tools)
    assert len(calls) == 1
    command = calls[0]
    assert command[0] == bootstrap._npm_executable()
    assert command[1] == "install"
    assert "--prefix" in command
    assert str(tools) in command
    assert f"agent-browser@{AGENT_BROWSER_VERSION}" in command
    assert "--include=optional" in command


def test_install_cli_reuses_existing_without_npm(tmp_path, monkeypatch):
    expected = _native_cli(tmp_path / "tools")

    def fail_run(*args, **kwargs):  # pragma: no cover - assertion path
        raise AssertionError("npm should not run when the native CLI already exists")

    monkeypatch.setattr(bootstrap.subprocess, "run", fail_run)
    assert install_cli(tmp_path / "tools") == expected
    assert ensure_cli(tmp_path / "tools") == expected


def test_install_cli_failure_surfaces_npm_stderr(tmp_path, monkeypatch):
    def fake_run(command, **kwargs):
        return subprocess.CompletedProcess(command, 1, "", "npm ERR! registry unavailable")

    monkeypatch.setattr(bootstrap.subprocess, "run", fake_run)
    with pytest.raises(BrowserCliError, match="registry unavailable"):
        install_cli(tmp_path / "tools")


def test_resolve_managed_cli_accepts_optional_platform_package(tmp_path):
    directories = bootstrap._platform_package_dirs(tmp_path)
    assert directories, "the host should have a supported agent-browser target"
    binary_name = "agent-browser.exe" if os.name == "nt" else "agent-browser"
    binary = directories[0] / "bin" / binary_name
    binary.parent.mkdir(parents=True)
    binary.write_text("", encoding="utf-8")
    binary.chmod(0o755)
    assert resolve_managed_cli(tmp_path) == binary


def test_browser_resolver_finds_managed_cli(tmp_path, monkeypatch):
    tools = tmp_path / "tools"
    expected = _native_cli(tools)
    monkeypatch.setenv(bootstrap.TOOLS_DIR_ENV, str(tools))
    monkeypatch.delenv("BUDIAN_BROWSER_CLI", raising=False)
    assert resolve_cli() == str(expected)
