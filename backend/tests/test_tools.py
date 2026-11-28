from __future__ import annotations

import asyncio

import pytest

from budian_harness.store import EventStore
from budian_harness.tools import ToolContext
from budian_harness.tools.files import EditFileTool, ListDirTool, ReadFileTool, WriteFileTool
from budian_harness.tools.history import ReadHistoryTool, SearchHistoryTool
from budian_harness.tools.shell import ShellManager, WaitTool


def _ctx(tmp_path, store=None) -> ToolContext:
    return ToolContext(
        session_id="ses_test",
        run_id="run_test",
        workspace=tmp_path,
        store=store,
        mode="full",
    )


@pytest.mark.asyncio
async def test_write_edit_read_and_diff_stats(tmp_path):
    ctx = _ctx(tmp_path)
    write = WriteFileTool()
    result = await write.run({"path": "a.txt", "content": "one\ntwo\nthree"}, ctx)
    assert (tmp_path / "a.txt").read_text() == "one\ntwo\nthree"
    assert result.data["file_change"]["plus"] == 3
    assert result.data["file_change"]["minus"] == 0

    edit = EditFileTool()
    result = await edit.run({"path": "a.txt", "old_string": "two", "new_string": "TWO"}, ctx)
    assert (tmp_path / "a.txt").read_text() == "one\nTWO\nthree"
    change = result.data["file_change"]
    assert change["plus"] == 1
    assert change["minus"] == 1
    assert "-two" in change["patch"]
    assert "+TWO" in change["patch"]

    read = ReadFileTool()
    content = await read.run({"path": "a.txt", "offset": 2, "limit": 1}, ctx)
    assert "2: TWO" in content.content

    listing = await ListDirTool().run({"path": "."}, ctx)
    assert "a.txt" in listing.content


@pytest.mark.asyncio
async def test_edit_rejects_missing_or_ambiguous_strings(tmp_path):
    ctx = _ctx(tmp_path)
    await WriteFileTool().run({"path": "b.txt", "content": "x x"}, ctx)
    edit = EditFileTool()

    missing = await edit.run({"path": "b.txt", "old_string": "zzz", "new_string": "y"}, ctx)
    assert missing.is_error is True

    ambiguous = await edit.run({"path": "b.txt", "old_string": "x", "new_string": "y"}, ctx)
    assert ambiguous.is_error is True
    assert "2" in ambiguous.content

    replaced = await edit.run({
        "path": "b.txt", "old_string": "x", "new_string": "y", "replace_all": True,
    }, ctx)
    assert replaced.is_error is False
    assert (tmp_path / "b.txt").read_text() == "y y"


@pytest.mark.asyncio
async def test_shell_foreground_and_background(tmp_path):
    manager = ShellManager()
    try:
        foreground = await manager.run_foreground("printf shell-ok", cwd=tmp_path, timeout=5)
        assert foreground["status"] == "completed"
        assert foreground["exit_code"] == 0
        assert foreground["output"] == "shell-ok"

        failed = await manager.run_foreground("exit 3", cwd=tmp_path, timeout=5)
        assert failed["status"] == "failed"
        assert failed["exit_code"] == 3

        job = await manager.start_background(
            "printf bg; sleep 0.1; printf done", cwd=tmp_path, session_id="ses_test",
        )
        deadline = asyncio.get_running_loop().time() + 3
        while asyncio.get_running_loop().time() < deadline:
            info = manager.read(job.id)
            if info["status"] != "running":
                break
            await asyncio.sleep(0.02)
        assert info["status"] == "completed"
        assert "bg" in info["output"] and "done" in info["output"]

        slow = await manager.start_background("sleep 10", cwd=tmp_path, session_id="ses_test")
        stopped = await manager.stop(slow.id)
        assert stopped["status"] == "stopped"
    finally:
        await manager.shutdown()


@pytest.mark.asyncio
async def test_wait_tool_clamps(tmp_path):
    result = await WaitTool().run({"seconds": 0.01, "reason": "test"}, _ctx(tmp_path))
    assert "已等待" in result.content


@pytest.mark.asyncio
async def test_history_search_and_read(tmp_path):
    store = EventStore(tmp_path / "harness.sqlite3")
    session = store.create_session(title="history")
    event = store.append_event(session["id"], "user.message", {"text": "查找这段内容"})
    ctx = ToolContext(
        session_id=session["id"], run_id="run", workspace=tmp_path, store=store,
    )

    found = await SearchHistoryTool().run({"query": "这段内容"}, ctx)
    assert event["id"] in found.content

    full = await ReadHistoryTool().run({"event_id": event["id"]}, ctx)
    assert "查找这段内容" in full.content
