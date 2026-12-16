from __future__ import annotations

from pathlib import Path

import pytest

from budian_harness.tools import ToolContext
from budian_harness.tools.files import EditFileTool, ReadFileTool, WriteFileTool


def _ctx(tmp_path: Path) -> ToolContext:
    return ToolContext(session_id="ses_h8", run_id="run_h8", workspace=tmp_path, store=None, mode="full")


@pytest.mark.asyncio
async def test_edit_rejects_non_utf8_and_keeps_original_bytes(tmp_path):
    target = tmp_path / "legacy.txt"
    original = b"caf\xe9 YES\n"
    target.write_bytes(original)

    result = await EditFileTool().run(
        {"path": "legacy.txt", "old_string": "YES", "new_string": "NO"}, _ctx(tmp_path),
    )

    assert result.is_error is True
    assert "非 UTF-8" in result.content
    assert result.data == {}
    assert target.read_bytes() == original


@pytest.mark.asyncio
async def test_edit_strict_utf8_still_edits_valid_text(tmp_path):
    target = tmp_path / "utf8.txt"
    target.write_text("你好世界\n", encoding="utf-8")

    result = await EditFileTool().run(
        {"path": "utf8.txt", "old_string": "世界", "new_string": "朋友"}, _ctx(tmp_path),
    )

    assert result.is_error is False
    assert target.read_text(encoding="utf-8") == "你好朋友\n"
    assert result.data["file_change"]["plus"] == 1
    assert result.data["file_change"]["minus"] == 1


@pytest.mark.asyncio
async def test_read_and_write_keep_tolerant_behavior_for_non_utf8(tmp_path):
    target = tmp_path / "legacy.txt"
    target.write_bytes(b"caf\xe9 old\n")
    ctx = _ctx(tmp_path)

    read = await ReadFileTool().run({"path": "legacy.txt"}, ctx)
    assert read.is_error is False
    assert "caf" in read.content

    written = await WriteFileTool().run({"path": "legacy.txt", "content": "new\n"}, ctx)
    assert written.is_error is False
    assert target.read_text(encoding="utf-8") == "new\n"
