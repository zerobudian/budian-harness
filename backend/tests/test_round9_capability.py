from __future__ import annotations

from pathlib import Path

import pytest

from budian_harness.tools import ToolContext
from budian_harness.tools.files import EditFileTool
from budian_harness.tools.registry import default_registry
from budian_harness.tools.shell import ShellManager


def _ctx(workspace: Path) -> ToolContext:
    return ToolContext(
        session_id="ses_r9",
        run_id="run_r9",
        workspace=workspace,
        store=None,
        mode="full",
    )


def _batch_schema() -> dict:
    specs = default_registry(ShellManager()).specs()
    edit = next(spec["function"] for spec in specs if spec["function"]["name"] == "edit_file")
    return edit["parameters"]


def test_edit_file_schema_advertises_atomic_batch_with_legacy_path():
    params = _batch_schema()
    assert params["required"] == ["path"]
    edits = params["properties"]["edits"]
    assert edits["type"] == "array"
    assert edits["minItems"] == 1 and edits["maxItems"] == 50
    item = edits["items"]
    assert item["required"] == ["old_string", "new_string"]
    assert set(item["properties"]) == {"old_string", "new_string", "replace_all"}
    assert {"old_string", "new_string", "replace_all"} <= set(params["properties"])


@pytest.mark.asyncio
async def test_edit_file_batch_is_sequential_and_reports_single_diff(tmp_path):
    path = tmp_path / "batch.txt"
    path.write_text("red green red\nsecond line\n", encoding="utf-8")
    tool = EditFileTool()
    result = await tool.run({
        "path": "batch.txt",
        "edits": [
            {"old_string": "red", "new_string": "RED", "replace_all": True},
            {"old_string": "RED green", "new_string": "crimson green"},
            {"old_string": "second line", "new_string": "changed line"},
        ],
    }, _ctx(tmp_path))
    assert not result.is_error
    assert path.read_text(encoding="utf-8") == "crimson green RED\nchanged line\n"
    assert "3 条编辑" in result.content
    change = result.data["file_change"]
    assert change["edits"] == 3
    assert change["path"] == "batch.txt"
    assert change["plus"] == 2 and change["minus"] == 2
    assert "-red green red" in change["patch"]
    assert "+crimson green RED" in change["patch"]
    assert "-second line" in change["patch"]
    assert "+changed line" in change["patch"]


@pytest.mark.asyncio
async def test_edit_file_batch_failure_is_atomic(tmp_path):
    path = tmp_path / "atomic.txt"
    original = b"one two two\r\nthree\r\n"
    path.write_bytes(original)
    tool = EditFileTool()
    ctx = _ctx(tmp_path)

    missing = await tool.run({
        "path": "atomic.txt",
        "edits": [
            {"old_string": "one", "new_string": "ONE"},
            {"old_string": "does-not-exist", "new_string": "X"},
        ],
    }, ctx)
    assert missing.is_error
    assert "第 2 条编辑失败" in missing.content and "没有找到 old_string" in missing.content
    assert path.read_bytes() == original

    ambiguous = await tool.run({
        "path": "atomic.txt",
        "edits": [
            {"old_string": "one", "new_string": "ONE"},
            {"old_string": "two", "new_string": "TWO"},
        ],
    }, ctx)
    assert ambiguous.is_error
    assert "第 2 条编辑失败" in ambiguous.content and "出现了 2 次" in ambiguous.content
    assert path.read_bytes() == original


@pytest.mark.asyncio
async def test_edit_file_batch_preserves_crlf_and_untouched_bytes(tmp_path):
    path = tmp_path / "windows.txt"
    original = b"first\r\nsecond\r\nthird\r\n"
    path.write_bytes(original)
    tool = EditFileTool()
    result = await tool.run({
        "path": "windows.txt",
        "edits": [
            {"old_string": "first\nsecond", "new_string": "1\n2"},
            {"old_string": "third", "new_string": "3"},
        ],
    }, _ctx(tmp_path))
    assert not result.is_error
    assert path.read_bytes() == b"1\r\n2\r\n3\r\n"
    assert result.data["file_change"]["plus"] == 3
    assert result.data["file_change"]["minus"] == 3


@pytest.mark.asyncio
async def test_edit_file_batch_rejects_invalid_shapes_without_writing(tmp_path):
    path = tmp_path / "invalid.txt"
    original = b"alpha\nbeta\n"
    path.write_bytes(original)
    tool = EditFileTool()
    ctx = _ctx(tmp_path)
    invalid_args = [
        ({"path": "invalid.txt"}, "必须提供 old_string"),
        ({"path": "invalid.txt", "edits": None}, "edits 必须是数组"),
        ({"path": "invalid.txt", "edits": []}, "1 到 50"),
        ({"path": "invalid.txt", "edits": [{"old_string": "a", "new_string": "b"}] * 51}, "1 到 50"),
        ({"path": "invalid.txt", "edits": ["alpha"]}, "必须是对象"),
        ({"path": "invalid.txt", "edits": [{"old_string": "alpha"}]}, "必须有字符串 old_string 和 new_string"),
        ({"path": "invalid.txt", "edits": [{"old_string": "", "new_string": "b"}]}, "old_string 不能为空"),
        ({"path": "invalid.txt", "edits": [{"old_string": "alpha", "new_string": "b", "replace_all": "false"}]}, "replace_all 必须是布尔值"),
        ({"path": "invalid.txt", "edits": [{"old_string": "alpha", "new_string": "b", "extra": 1}]}, "未知字段：extra"),
        ({"path": "invalid.txt", "edits": [{"old_string": 1, "new_string": "b"}]}, "必须有字符串 old_string 和 new_string"),
        (
            {
                "path": "invalid.txt",
                "old_string": "alpha",
                "new_string": "A",
                "edits": [{"old_string": "beta", "new_string": "B"}],
            },
            "不能与 old_string/new_string 同时提供",
        ),
    ]
    for args, expected in invalid_args:
        result = await tool.run(args, ctx)
        assert result.is_error, args
        assert expected in result.content, (args, result.content)
        assert path.read_bytes() == original, args
