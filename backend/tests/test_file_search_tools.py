from __future__ import annotations

import os
from pathlib import Path

import pytest

from budian_harness.acp import _tool_kind, _tool_title
from budian_harness.runtime import READ_ONLY_TOOLS
from budian_harness.tools import ToolContext
from budian_harness.tools.files import GlobTool, GrepTool
from budian_harness.tools.registry import default_registry
from budian_harness.tools.shell import ShellManager


def _ctx(workspace: Path, data_dir: Path | None = None) -> ToolContext:
    return ToolContext(
        session_id="ses_search",
        run_id="run_search",
        workspace=workspace,
        store=None,
        mode="full",
        data_dir=data_dir,
    )


@pytest.mark.asyncio
async def test_glob_matches_patterns_skips_dependencies_links_and_data(tmp_path):
    workspace = tmp_path / "ws"
    data_dir = tmp_path / "data"
    (workspace / "src" / "deep").mkdir(parents=True)
    data_dir.mkdir()
    (workspace / "a.py").write_text("a\n", encoding="utf-8")
    (workspace / "src" / "b.py").write_text("b\n", encoding="utf-8")
    (workspace / "src" / "deep" / "c.py").write_text("c\n", encoding="utf-8")
    (workspace / "src" / "deep" / "note.txt").write_text("n\n", encoding="utf-8")
    (workspace / "node_modules").mkdir()
    (workspace / "node_modules" / "x.py").write_text("x\n", encoding="utf-8")
    (workspace / ".git").mkdir()
    (workspace / ".git" / "hidden.py").write_text("h\n", encoding="utf-8")
    (data_dir / "secret.py").write_text("secret\n", encoding="utf-8")
    (workspace / "leak").symlink_to(data_dir, target_is_directory=True)

    ctx = _ctx(workspace, data_dir)
    tool = GlobTool()
    recursive = await tool.run({"pattern": "*.py"}, ctx)
    assert not recursive.is_error
    assert "a.py" in recursive.content
    assert "src/b.py" in recursive.content
    assert "src/deep/c.py" in recursive.content
    assert "node_modules/x.py" not in recursive.content
    assert ".git/hidden.py" not in recursive.content
    assert "secret.py" not in recursive.content
    assert "leak" not in recursive.content

    one_level = await tool.run({"pattern": "src/*.py"}, ctx)
    assert "src/b.py" in one_level.content
    assert "src/deep/c.py" not in one_level.content

    deep = await tool.run({"pattern": "src/**/*.py"}, ctx)
    assert "src/b.py" in deep.content
    assert "src/deep/c.py" in deep.content

    scoped = await tool.run({"pattern": "*.py", "path": "src"}, ctx)
    assert "src/b.py" in scoped.content
    assert "src/deep/c.py" in scoped.content
    assert "a.py" not in scoped.content

    limited = await tool.run({"pattern": "*.py", "max_results": 1}, ctx)
    assert "仅显示前 1 项（共 3 项）" in limited.content
    assert len([line for line in limited.content.splitlines() if line.endswith(".py")]) == 1

    directory = await tool.run({"pattern": "src"}, ctx)
    assert "src/" in directory.content

    for bad in ("../outside", "/etc/passwd", "src/../a.py", ""):
        failed = await tool.run({"pattern": bad}, ctx)
        assert failed.is_error
    denied = await tool.run({"pattern": "*.py", "path": str(data_dir)}, ctx)
    assert denied.is_error and "数据目录" in denied.content
    missing = await tool.run({"pattern": "*.py", "path": "missing"}, ctx)
    assert missing.is_error


@pytest.mark.asyncio
async def test_grep_regex_filters_skips_binary_large_and_protects_data(tmp_path):
    workspace = tmp_path / "ws"
    data_dir = tmp_path / "data"
    (workspace / "src").mkdir(parents=True)
    data_dir.mkdir()
    (workspace / "a.py").write_text("Alpha\nalpha needle a\nbeta\n", encoding="utf-8")
    (workspace / "src" / "b.py").write_text("needle b\n", encoding="utf-8")
    (workspace / "notes.txt").write_text("needle txt\n", encoding="utf-8")
    (workspace / "binary.dat").write_bytes(b"needle\x00\x01")
    (workspace / "big.py").write_bytes(b"needle\n" * 300_000)
    (workspace / "node_modules").mkdir()
    (workspace / "node_modules" / "x.py").write_text("needle\n", encoding="utf-8")
    (workspace / ".git").mkdir()
    (workspace / ".git" / "hidden.py").write_text("needle\n", encoding="utf-8")
    (data_dir / "secret.py").write_text("needle\n", encoding="utf-8")
    (workspace / "leak").symlink_to(data_dir, target_is_directory=True)
    (workspace / "secret-link.py").symlink_to(data_dir / "secret.py")

    ctx = _ctx(workspace, data_dir)
    tool = GrepTool()
    found = await tool.run({"pattern": "needle"}, ctx)
    assert not found.is_error
    assert "a.py:2: alpha needle a" in found.content
    assert "src/b.py:1: needle b" in found.content
    assert "notes.txt:1: needle txt" in found.content
    assert "binary.dat" not in found.content
    assert "big.py" not in found.content
    assert "node_modules" not in found.content
    assert ".git" not in found.content
    assert "secret.py" not in found.content
    assert "leak" not in found.content
    assert "已跳过 2 个二进制、超大或不可读文件" in found.content

    include_py = await tool.run({"pattern": "needle", "include": "*.py"}, ctx)
    assert "a.py:2" in include_py.content
    assert "src/b.py:1" in include_py.content
    assert "notes.txt" not in include_py.content

    include_src = await tool.run({"pattern": "needle", "include": "src/*.py"}, ctx)
    assert "src/b.py:1" in include_src.content
    assert "a.py" not in include_src.content

    case_sensitive = await tool.run({"pattern": "alpha"}, ctx)
    assert "a.py:2" in case_sensitive.content
    assert "a.py:1" not in case_sensitive.content
    ignoring = await tool.run(
        {"pattern": "alpha", "ignore_case": True}, ctx
    )
    assert "a.py:1: Alpha" in ignoring.content
    assert "a.py:2" in ignoring.content

    limited = await tool.run({"pattern": "needle", "max_results": 1}, ctx)
    assert "仅显示前 1 处匹配" in limited.content
    match_lines = [
        line
        for line in limited.content.splitlines()
        if line.startswith(("a.py:", "src/", "notes.txt:"))
    ]
    assert len(match_lines) == 1

    explicit = await tool.run({"pattern": "needle", "path": "src/b.py"}, ctx)
    assert "src/b.py:1: needle b" in explicit.content
    denied = await tool.run({"pattern": "needle", "path": str(data_dir)}, ctx)
    assert denied.is_error and "数据目录" in denied.content
    linked = await tool.run({"pattern": "needle", "path": "secret-link.py"}, ctx)
    assert linked.is_error and "数据目录" in linked.content

    invalid = await tool.run({"pattern": "("}, ctx)
    assert invalid.is_error and "正则表达式无效" in invalid.content
    empty = await tool.run({"pattern": ""}, ctx)
    assert empty.is_error
    bad_include = await tool.run(
        {"pattern": "needle", "include": "../*.py"}, ctx
    )
    assert bad_include.is_error and "include" in bad_include.content
    missing = await tool.run({"pattern": "needle", "path": "missing"}, ctx)
    assert missing.is_error

    if hasattr(os, "mkfifo"):
        fifo = workspace / "pipe"
        os.mkfifo(fifo)
        special = await tool.run({"pattern": "needle", "path": "pipe"}, ctx)
        assert special.is_error and "普通文件" in special.content


def test_file_search_tools_are_registered_read_only_and_wired():
    registry = default_registry(ShellManager())
    assert {"grep", "glob"} <= set(registry.names())
    for name in ("grep", "glob"):
        spec = registry.spec(name)
        assert spec is not None
        assert spec.read_only is True
        assert spec.sensitive is False
    assert {"grep", "glob"} <= READ_ONLY_TOOLS
    assert _tool_kind("grep") == "search"
    assert _tool_kind("glob") == "search"
    assert _tool_title("grep", {"pattern": "needle", "path": "src"}) == (
        "grep · needle · src"
    )
    assert _tool_title("glob", {"pattern": "**/*.py"}) == "glob · **/*.py"

    bridge = Path(__file__).resolve().parents[2] / "dist" / "api-bridge.js"
    text = bridge.read_text(encoding="utf-8")
    assert 'case "grep"' in text
    assert 'case "glob"' in text
    assert "搜索文本 {pattern}" in text and "Search text {pattern}" in text
    assert "查找文件 {pattern}" in text and "Find files {pattern}" in text
    assert 'name === "grep" || name === "glob"' in text
