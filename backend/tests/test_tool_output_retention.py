"""外置工具输出回收 + shell 事件不再重复整段输出（审计 2026-12-14）。"""
from __future__ import annotations

import asyncio
import os
import time
from pathlib import Path

import pytest

from budian_harness.config import Settings
from budian_harness.retention import gc_tool_outputs
from budian_harness.tools.base import ToolContext
from budian_harness.tools.shell import ShellManager, ShellTool


def _touch(path: Path, age_days: float, content: str = "x") -> None:
    path.write_text(content, encoding="utf-8")
    stamp = time.time() - age_days * 86400
    os.utime(path, (stamp, stamp))


def test_gc_tool_outputs_respects_retention(tmp_path):
    directory = tmp_path / "tool-outputs"
    directory.mkdir()
    old = directory / "trc_old.txt"
    fresh = directory / "trc_new.txt"
    _touch(old, 40)
    _touch(fresh, 1)
    settings = Settings(data_dir=tmp_path, provider="mock", serve_ui=False)

    result = gc_tool_outputs(None, settings)

    assert result["deleted"] == 1
    assert result["freed_bytes"] == 1
    assert not old.exists() and fresh.exists()


def test_gc_tool_outputs_disabled_when_zero(tmp_path):
    directory = tmp_path / "tool-outputs"
    directory.mkdir()
    old = directory / "trc_old.txt"
    _touch(old, 400)
    settings = Settings(data_dir=tmp_path, provider="mock", serve_ui=False)
    object.__setattr__(settings, "tool_output_retention_days", 0)

    assert gc_tool_outputs(None, settings) == {"deleted": 0, "freed_bytes": 0}
    assert old.exists()


@pytest.mark.asyncio
async def test_shell_event_output_is_bounded(tmp_path):
    """事件里只留摘要；完整输出仍由 tool.result 的 data["shell"] 承担。"""
    manager = ShellManager()
    tool = ShellTool(manager)
    ctx = ToolContext(session_id="s", run_id="r", workspace=tmp_path, store=None)
    command = "head -c 20000 /dev/zero | tr '\\0' 'a'"

    result = await tool.run({"command": command}, ctx)
    await manager.shutdown()

    event_data = result.data["shell_event"]["data"]
    assert len(event_data["output"]) <= 8100
    assert event_data["output_chars"] == 20000
    assert "read_history" in event_data["output"]
    # 工具返回给人的那份仍然是全文
    assert len(result.data["shell"]["output"]) == 20000
