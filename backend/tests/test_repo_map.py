from __future__ import annotations

import os
from pathlib import Path

import pytest

from budian_harness.acp import _tool_kind, _tool_title
from budian_harness.context import estimate_tokens
from budian_harness.permission_rules import build_scope
from budian_harness.permissions import dynamic_sensitive_reason
from budian_harness.runtime import READ_ONLY_TOOLS
from budian_harness.tools import ToolContext
from budian_harness.tools.registry import default_registry
from budian_harness.tools.repo_map import RepoMapTool
from budian_harness.tools.shell import ShellManager


def _ctx(workspace: Path, data_dir: Path | None = None) -> ToolContext:
    return ToolContext(
        session_id="ses_map",
        run_id="run_map",
        workspace=workspace,
        store=None,
        mode="full",
        data_dir=data_dir,
    )


@pytest.mark.asyncio
async def test_repo_map_extracts_signatures_bounded_and_skips_noise(tmp_path):
    ws = tmp_path / "ws"
    data_dir = tmp_path / "data"
    (ws / "pkg").mkdir(parents=True)
    data_dir.mkdir()
    (ws / "pkg" / "a.py").write_text(
        "import os, sys\n"
        "from .core import Thing as Alias\n\n"
        "SECRET_BODY = 'BODY-MUST-NOT-APPEAR'\n\n"
        "class Service(Base, metaclass=Meta):\n"
        "    def __init__(self, value: int = 0) -> None:\n"
        "        self.value = value\n"
        "    async def run(self, items: list[str]) -> dict[str, int]:\n"
        "        return {}\n\n"
        "async def helper(a: str, *, flag: bool = False) -> int:\n"
        "    return 1\n",
        encoding="utf-8",
    )
    (ws / "pkg" / "b.pyi").write_text(
        "def stub(x: int) -> str: ...\n", encoding="utf-8"
    )
    (ws / "pkg" / "broken.py").write_text("def broken(:\n", encoding="utf-8")
    (ws / "pkg" / "node_modules").mkdir()
    (ws / "pkg" / "node_modules" / "dep.py").write_text(
        "def dep(): pass\n", encoding="utf-8"
    )
    (ws / "pkg" / ".git").mkdir()
    (ws / "pkg" / ".git" / "hidden.py").write_text(
        "def hidden(): pass\n", encoding="utf-8"
    )
    (data_dir / "secret.py").write_text("def secret(): pass\n", encoding="utf-8")
    (ws / "pkg" / "leak").symlink_to(data_dir, target_is_directory=True)
    (ws / "pkg" / "link.py").symlink_to(data_dir / "secret.py")

    tool = RepoMapTool()
    ctx = _ctx(ws, data_dir)
    first = await tool.run({"path": "pkg", "max_tokens": 800}, ctx)
    assert not first.is_error
    assert "pkg/a.py" in first.content
    assert "imports: import os; import sys" in first.content
    assert "from .core import Thing as Alias" in first.content
    assert "class Service(Base, metaclass=Meta)" in first.content
    assert "  def __init__(self, value: int=0) -> None" in first.content
    assert "  async def run(self, items: list[str]) -> dict[str, int]" in first.content
    assert "  async def helper(a: str, *, flag: bool=False) -> int" in first.content
    assert "pkg/b.pyi" in first.content and "def stub(x: int) -> str" in first.content
    assert "BODY-MUST-NOT-APPEAR" not in first.content
    assert "broken.py" not in first.content
    assert "跳过 1 个" in first.content
    assert "dep.py" not in first.content
    assert "hidden.py" not in first.content
    assert "secret.py" not in first.content
    assert "link.py" not in first.content
    assert "leak" not in first.content
    assert first.data["python_files"] == 3
    assert first.data["skipped_files"] == 1

    second = await tool.run({"path": "pkg", "max_tokens": 800}, ctx)
    assert second.content == first.content

    # 直接传文件时只返回该文件；非 Python 文件明确拒绝。
    single = await tool.run({"path": "pkg/b.pyi"}, ctx)
    assert not single.is_error and "def stub" in single.content
    assert "a.py" not in single.content
    non_py = await tool.run({"path": "pkg/a.py", "max_tokens": 120}, ctx)
    assert estimate_tokens(non_py.content) <= 120
    (ws / "notes.txt").write_text("not python\n", encoding="utf-8")
    rejected = await tool.run(
        {"path": str(ws / "notes.txt")}, ctx
    )
    assert rejected.is_error and "只支持 Python" in rejected.content


@pytest.mark.asyncio
async def test_repo_map_enforces_token_budget_and_cli_validation(tmp_path):
    ws = tmp_path / "ws"
    ws.mkdir()
    for index in range(12):
        body = "\n".join(
            f"def function_{index}_{item}(argument_{item}: int = {item}) -> str:\n"
            f"    return 'hidden-{index}-{item}'\n"
            for item in range(8)
        )
        (ws / f"module_{index:02d}.py").write_text(body, encoding="utf-8")

    tool = RepoMapTool()
    ctx = _ctx(ws)
    small = await tool.run({"max_tokens": 100}, ctx)
    assert not small.is_error
    assert estimate_tokens(small.content) <= 100
    assert small.data["truncated"] is True
    assert "truncated" in small.content or "截断" in small.content
    assert "hidden-0-0" not in small.content

    large = await tool.run({"max_tokens": 2500}, ctx)
    assert not large.is_error
    assert estimate_tokens(large.content) <= 2500
    assert large.content.count("def function_") > small.content.count("def function_")
    assert large.data["truncated"] is False

    for bad in (
        {"path": "missing"},
        {"path": 123},
        {"path": ".", "max_tokens": True},
        {"path": ".", "max_tokens": 99},
        {"path": ".", "max_tokens": "100"},
        {"path": ".", "max_tokens": 4001},
    ):
        result = await tool.run(bad, ctx)
        assert result.is_error, bad

    if hasattr(os, "mkfifo"):
        fifo = ws / "pipe.py"
        os.mkfifo(fifo)
        special = await tool.run({"path": "pipe.py"}, ctx)
        assert special.is_error


@pytest.mark.asyncio
async def test_repo_map_protects_data_pseudo_fs_and_links(tmp_path):
    ws = (tmp_path / "ws").resolve()
    ws.mkdir()
    data_dir = (tmp_path / "data").resolve()
    data_dir.mkdir()
    (data_dir / "secret.py").write_text("def secret(): pass\n", encoding="utf-8")
    (ws / "ok.py").write_text("def ok(): pass\n", encoding="utf-8")
    (ws / "leakdir").symlink_to(data_dir, target_is_directory=True)
    outside = tmp_path / "outside.py"
    outside.write_text("def outside(): pass\n", encoding="utf-8")
    (ws / "outside_link.py").symlink_to(outside)
    ctx = _ctx(ws, data_dir)
    tool = RepoMapTool()

    denied_data = await tool.run({"path": str(data_dir)}, ctx)
    assert denied_data.is_error and "数据目录" in denied_data.content
    denied_link_dir = await tool.run({"path": "leakdir"}, ctx)
    assert denied_link_dir.is_error and "数据目录" in denied_link_dir.content
    denied_pseudo = await tool.run({"path": "/proc/self/environ"}, ctx)
    assert denied_pseudo.is_error

    allowed = await tool.run({"path": "."}, ctx)
    assert not allowed.is_error
    assert "ok.py" in allowed.content
    assert "outside.py" not in allowed.content
    assert "outside(): pass" not in allowed.content


@pytest.mark.asyncio
async def test_repo_map_skips_large_and_unreadable_files(tmp_path):
    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "good.py").write_text("def good(): pass\n", encoding="utf-8")
    (ws / "big.py").write_text("x = 1\n" * 120_000, encoding="utf-8")
    ctx = _ctx(ws)
    result = await RepoMapTool().run({"path": "."}, ctx)
    assert "good.py" in result.content
    assert "big.py" not in result.content
    assert "跳过 1 个" in result.content


def test_repo_map_registered_read_only_and_permission_wired(tmp_path):
    registry = default_registry(ShellManager())
    assert "repo_map" in registry.names()
    spec = registry.spec("repo_map")
    assert spec is not None and spec.read_only is True and spec.sensitive is False
    assert "repo_map" in READ_ONLY_TOOLS
    assert _tool_kind("repo_map") == "search"
    assert _tool_title("repo_map", {"path": "backend"}) == "repo_map · backend"

    ws = (tmp_path / "ws").resolve()
    ws.mkdir()
    (ws / "a.py").write_text("def a(): pass\n", encoding="utf-8")
    outside = (tmp_path / "outside.py").resolve()
    outside.write_text("def outside(): pass\n", encoding="utf-8")
    assert dynamic_sensitive_reason("repo_map", {"path": "a.py"}, workspace=ws) is None
    assert dynamic_sensitive_reason(
        "repo_map", {"path": str(outside)}, workspace=ws
    ) is not None
    scope = build_scope("repo_map", {"path": "a.py"}, workspace=ws, spec=spec)
    assert scope.scope_type == "file_path" and scope.rememberable is True
    dir_scope = build_scope("repo_map", {"path": "."}, workspace=ws, spec=spec)
    assert dir_scope.scope_type == "file_path" and dir_scope.rememberable is False


@pytest.mark.asyncio
async def test_repo_map_includes_bounded_nested_definitions(tmp_path):
    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "nested.py").write_text(
        "SECRET_NESTED_BODY = 'must-not-leak'\n\n"
        "class Outer(Base):\n"
        "    class Inner:\n"
        "        def inner_method(self, x: int) -> str:\n"
        "            def too_deep(a: int) -> int:\n"
        "                return a\n"
        "            return 'body-hidden'\n"
        "        class TooDeepInner:\n"
        "            def deep_method(self) -> None:\n"
        "                pass\n"
        "    def outer_method(self) -> None:\n"
        "        async def local_worker(y: str) -> None:\n"
        "            def deeper_than_limit(z: int) -> int:\n"
        "                return z\n"
        "            return None\n"
        "\n"
        "def top(a: int) -> int:\n"
        "    def top_local(b: int) -> int:\n"
        "        return b\n"
        "    return a\n",
        encoding="utf-8",
    )
    result = await RepoMapTool().run({"path": "nested.py", "max_tokens": 800}, _ctx(ws))
    assert result.is_error is False
    assert "class Outer(Base)" in result.content
    assert "  class Inner" in result.content
    assert "    def inner_method(self, x: int) -> str" in result.content
    assert "    class TooDeepInner" in result.content
    assert "deep_method" not in result.content
    assert "  def outer_method(self) -> None" in result.content
    assert "    async def local_worker(y: str) -> None" in result.content
    assert "def top(a: int) -> int" in result.content
    assert "  def top_local(b: int) -> int" in result.content
    assert "too_deep" not in result.content
    assert "deeper_than_limit" not in result.content
    assert "body-hidden" not in result.content
    assert "must-not-leak" not in result.content
    assert estimate_tokens(result.content) <= 800


@pytest.mark.asyncio
async def test_repo_map_handles_bom_coding_cookies_and_control_flow(tmp_path):
    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "bom.py").write_bytes(
        b"\xef\xbb\xbfdef bom_func() -> int:\n    return 1\n"
    )
    (ws / "latin.py").write_bytes(
        b"# -*- coding: latin-1 -*-\n"
        b"# caf\xe9 comment\n"
        b"def caf\xe9() -> str:\n"
        b"    return 'caf\xe9'\n"
    )
    (ws / "flow.py").write_text(
        "if True:\n"
        "    def cond_func(x: int) -> int:\n"
        "        return x\n"
        "try:\n"
        "    import conditional_dep\n"
        "except ImportError:\n"
        "    conditional_dep = None\n"
        "with open('x') as fh:\n"
        "    class WithClass:\n"
        "        def with_method(self) -> None:\n"
        "            pass\n"
        "for _item in range(1):\n"
        "    def loop_func() -> None:\n"
        "        pass\n"
        "while False:\n"
        "    def while_func() -> None:\n"
        "        pass\n"
        "match 1:\n"
        "    case 1:\n"
        "        def match_func() -> None:\n"
        "            pass\n"
        "    case _:\n"
        "        def wildcard_func() -> None:\n"
        "            pass\n"
        "class Outer:\n"
        "    if True:\n"
        "        class Inner:\n"
        "            if True:\n"
        "                def inner_method(self) -> None:\n"
        "                    if True:\n"
        "                        def too_deep_flow() -> None:\n"
        "                            pass\n"
        "        def conditional_method(self) -> None:\n"
        "            pass\n",
        encoding="utf-8",
    )

    result = await RepoMapTool().run(
        {"path": ".", "max_tokens": 2000}, _ctx(ws)
    )
    assert not result.is_error, result.content
    content = result.content
    assert "def bom_func() -> int" in content
    assert "def café() -> str" in content
    assert "cafÃ©" not in content and "\ufffd" not in content
    assert "def cond_func(x: int) -> int" in content
    assert "import conditional_dep" in content
    assert "class WithClass" in content
    assert "def with_method(self) -> None" in content
    assert "def loop_func() -> None" in content
    assert "def while_func() -> None" in content
    assert "def match_func() -> None" in content
    assert "def wildcard_func() -> None" in content
    assert "class Outer" in content
    assert "class Inner" in content
    assert "def inner_method(self) -> None" in content
    assert "def conditional_method(self) -> None" in content
    assert "too_deep_flow" not in content
