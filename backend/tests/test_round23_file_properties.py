from __future__ import annotations

import errno
import os
import random
import stat
import threading
from pathlib import Path

import pytest

from budian_harness.tools import ToolContext
from budian_harness.tools import files as file_tools
from budian_harness.tools.files import EditFileTool, ListDirTool, WriteFileTool

POSIX = os.name == "posix"


def _ctx(workspace: Path) -> ToolContext:
    return ToolContext(
        session_id="ses_r23_files",
        run_id="run_r23_files",
        workspace=workspace,
        store=None,
        mode="full",
    )


def _temp_leftovers(directory: Path) -> list[str]:
    return sorted(
        path.name
        for path in directory.iterdir()
        if path.name.startswith(".") and path.name.endswith(".tmp")
    )


def _mode(path: Path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


@pytest.mark.asyncio
async def test_list_dir_reports_truncation_and_stops_walking(tmp_path):
    first = tmp_path / "a"
    first.mkdir()
    for index in range(1001):
        (first / f"f{index:04d}.txt").touch()
    second = tmp_path / "b"
    second.mkdir()
    (second / "marker.txt").touch()

    result = await ListDirTool().run({"path": ".", "depth": 2}, _ctx(tmp_path))
    assert not result.is_error
    lines = result.content.splitlines()
    assert lines[0] == "./"
    assert lines[-1] == "[仅显示前 1000 项，目录内容未完全列出]"
    assert len(lines) - 2 == 1000
    assert "a/" in lines
    # The walk must stop at the bound instead of scanning later siblings.
    assert "marker.txt" not in result.content
    assert "b/" not in result.content
    assert "f1000.txt" not in result.content


@pytest.mark.asyncio
async def test_list_dir_at_exact_limit_has_no_truncation_notice(tmp_path):
    for index in range(1000):
        (tmp_path / f"f{index:04d}.txt").touch()

    result = await ListDirTool().run({"path": "."}, _ctx(tmp_path))
    assert not result.is_error
    assert "仅显示前" not in result.content
    assert len(result.content.splitlines()) == 1001
    assert "f0999.txt" in result.content


@pytest.mark.skipif(not POSIX, reason="POSIX permission bits")
@pytest.mark.asyncio
async def test_atomic_write_and_edit_preserve_existing_mode(tmp_path):
    ctx = _ctx(tmp_path)
    target = tmp_path / "perm.txt"
    target.write_bytes(b"old\n")
    os.chmod(target, 0o640)

    written = await WriteFileTool().run(
        {"path": "perm.txt", "content": "new\n"}, ctx,
    )
    assert not written.is_error, written.content
    assert target.read_bytes() == b"new\n"
    assert _mode(target) == 0o640
    assert _temp_leftovers(tmp_path) == []

    edited = await EditFileTool().run(
        {"path": "perm.txt", "old_string": "new", "new_string": "edited"}, ctx,
    )
    assert not edited.is_error, edited.content
    assert target.read_bytes() == b"edited\n"
    assert _mode(target) == 0o640
    assert _temp_leftovers(tmp_path) == []


@pytest.mark.skipif(not POSIX, reason="POSIX permission bits")
@pytest.mark.asyncio
async def test_new_file_mode_matches_normal_creation(tmp_path):
    control = tmp_path / "control.bin"
    control.write_bytes(b"x")
    target = tmp_path / "created.txt"

    result = await WriteFileTool().run(
        {"path": "created.txt", "content": "x"}, _ctx(tmp_path),
    )
    assert not result.is_error, result.content
    assert _mode(target) == _mode(control)


@pytest.mark.asyncio
async def test_failed_replace_leaves_original_and_no_temp(tmp_path, monkeypatch):
    ctx = _ctx(tmp_path)
    target = tmp_path / "keep.txt"
    original = b"original\r\nbytes\n"
    target.write_bytes(original)

    def fail_replace(_src, _dst):
        raise OSError("simulated replace failure")

    monkeypatch.setattr(file_tools.os, "replace", fail_replace)
    result = await WriteFileTool().run(
        {"path": "keep.txt", "content": "replacement"}, ctx,
    )
    assert result.is_error
    assert "原文件未修改" in result.content
    assert target.read_bytes() == original
    assert _temp_leftovers(tmp_path) == []


@pytest.mark.asyncio
async def test_failed_sync_leaves_original_and_no_temp(tmp_path, monkeypatch):
    ctx = _ctx(tmp_path)
    target = tmp_path / "keep-edit.txt"
    original = b"alpha\nbeta\n"
    target.write_bytes(original)

    def fail_sync(_fd):
        raise OSError("simulated fsync failure")

    monkeypatch.setattr(file_tools.os, "fsync", fail_sync)
    result = await EditFileTool().run(
        {"path": "keep-edit.txt", "old_string": "beta", "new_string": "BETA"},
        ctx,
    )
    assert result.is_error
    assert "原文件未修改" in result.content
    assert target.read_bytes() == original
    assert _temp_leftovers(tmp_path) == []


@pytest.mark.asyncio
async def test_randomized_write_edit_preserves_bytes_mode_and_no_temp(tmp_path):
    rng = random.Random(20261225)
    ctx = _ctx(tmp_path)
    tokens = ["a", "b", "中", " ", "\n", "\r", "\r\n", "\t", "X"]
    write = WriteFileTool()
    edit = EditFileTool()

    for trial in range(40):
        target = tmp_path / f"case-{trial}.txt"
        content = "".join(rng.choice(tokens) for _ in range(rng.randrange(1, 12)))
        content += "MARK"
        target.write_bytes(content.encode("utf-8"))
        mode = rng.choice([0o600, 0o640, 0o644, 0o755]) if POSIX else None
        if mode is not None:
            os.chmod(target, mode)

        for _ in range(4):
            if rng.random() < 0.5 or "MARK" not in content:
                content = "".join(
                    rng.choice(tokens) for _ in range(rng.randrange(1, 12))
                ) + "MARK"
                result = await write.run(
                    {"path": target.name, "content": content}, ctx,
                )
            else:
                replacement = "".join(
                    rng.choice(["A", "B", "中", " ", "\t"])
                    for _ in range(rng.randrange(0, 5))
                )
                result = await edit.run(
                    {
                        "path": target.name,
                        "old_string": "MARK",
                        "new_string": replacement,
                    },
                    ctx,
                )
                content = content.replace("MARK", replacement, 1)
            assert not result.is_error, (trial, result.content)
            assert target.read_bytes() == content.encode("utf-8"), trial
            if mode is not None:
                assert _mode(target) == mode, trial

        assert _temp_leftovers(tmp_path) == [], trial


@pytest.mark.skipif(
    not POSIX or not hasattr(os, "mkfifo"), reason="POSIX FIFO semantics"
)
def test_atomic_write_preserves_non_regular_fifo(tmp_path):
    fifo = tmp_path / "pipe"
    os.mkfifo(fifo)
    received: list[bytes] = []

    def reader():
        received.append(fifo.read_bytes())

    thread = threading.Thread(target=reader, daemon=True)
    thread.start()
    file_tools._write_bytes_atomic(fifo, b"hello")
    thread.join(timeout=5)
    assert received == [b"hello"]
    assert stat.S_ISFIFO(fifo.stat().st_mode)


@pytest.mark.asyncio
async def test_atomic_write_handles_long_basename(tmp_path):
    name = "a" * 236 + ".txt"
    assert len(name.encode()) == 240

    result = await WriteFileTool().run(
        {"path": name, "content": "long name ok"}, _ctx(tmp_path),
    )

    assert not result.is_error, result.content
    target = tmp_path / name
    assert target.read_bytes() == b"long name ok"
    assert _temp_leftovers(tmp_path) == []


@pytest.mark.skipif(not POSIX, reason="POSIX permission bits")
@pytest.mark.asyncio
async def test_non_writable_target_writes_in_place_instead_of_rename(
    tmp_path, monkeypatch
):
    ctx = _ctx(tmp_path)
    target = tmp_path / "readonly.txt"
    target.write_bytes(b"old\n")
    os.chmod(target, 0o644)
    monkeypatch.setattr(file_tools, "_path_is_writable", lambda _path: False)

    def fail_replace(_src, _dst):
        raise AssertionError("a non-writable target must not be replaced by rename")

    monkeypatch.setattr(file_tools.os, "replace", fail_replace)
    result = await WriteFileTool().run(
        {"path": "readonly.txt", "content": "new\n"}, ctx,
    )
    assert not result.is_error, result.content
    assert target.read_bytes() == b"new\n"


@pytest.mark.skipif(
    not POSIX or os.geteuid() != 0,
    reason="root can write read-only files in place",
)
@pytest.mark.asyncio
async def test_readonly_mode_target_remains_writable_for_root(tmp_path):
    target = tmp_path / "ro.txt"
    target.write_bytes(b"old\n")
    os.chmod(target, 0o444)

    result = await WriteFileTool().run(
        {"path": "ro.txt", "content": "new\n"}, _ctx(tmp_path),
    )
    assert not result.is_error, result.content
    assert target.read_bytes() == b"new\n"
    assert _mode(target) == 0o444
    assert _temp_leftovers(tmp_path) == []


@pytest.mark.skipif(not POSIX, reason="POSIX permission simulation")
@pytest.mark.asyncio
async def test_non_writable_parent_falls_back_to_in_place_write(
    tmp_path, monkeypatch
):
    ctx = _ctx(tmp_path)
    target = tmp_path / "keep.txt"
    target.write_bytes(b"old\n")
    real_open = os.open
    temp_prefix = str(tmp_path / ".dsh-")

    def open_without_temp_dir_entry(path, flags, *args, **kwargs):
        if str(path).startswith(temp_prefix) and str(path).endswith(".tmp"):
            raise PermissionError(
                errno.EACCES, "simulated non-writable directory", str(path)
            )
        return real_open(path, flags, *args, **kwargs)

    monkeypatch.setattr(file_tools.os, "open", open_without_temp_dir_entry)
    result = await WriteFileTool().run(
        {"path": "keep.txt", "content": "new\n"}, ctx,
    )
    assert not result.is_error, result.content
    assert target.read_bytes() == b"new\n"
    assert _temp_leftovers(tmp_path) == []


@pytest.mark.skipif(not POSIX, reason="POSIX permission simulation")
@pytest.mark.asyncio
async def test_non_writable_parent_access_check_skips_rename(
    tmp_path, monkeypatch
):
    ctx = _ctx(tmp_path)
    target = tmp_path / "keep-access.txt"
    target.write_bytes(b"old\n")
    target_resolved = target.resolve()
    parent_resolved = tmp_path.resolve()
    real_access = os.access

    def access(path, mode, *args, **kwargs):
        try:
            resolved = Path(path).resolve()
        except OSError:
            resolved = Path(path)
        if mode == os.W_OK and resolved == parent_resolved and resolved != target_resolved:
            return False
        return real_access(path, mode, *args, **kwargs)

    def fail_replace(_src, _dst):
        raise AssertionError("non-writable parent must not use rename")

    monkeypatch.setattr(file_tools.os, "access", access)
    monkeypatch.setattr(file_tools.os, "replace", fail_replace)
    result = await WriteFileTool().run(
        {"path": "keep-access.txt", "content": "new\n"}, ctx,
    )
    assert not result.is_error, result.content
    assert target.read_bytes() == b"new\n"
    assert _temp_leftovers(tmp_path) == []


@pytest.mark.skipif(not POSIX or not hasattr(os, "link"), reason="POSIX hardlinks")
@pytest.mark.asyncio
async def test_atomic_write_preserves_hardlink_aliases(tmp_path):
    target = tmp_path / "orig.txt"
    alias = tmp_path / "alias.txt"
    target.write_bytes(b"old\n")
    os.link(target, alias)
    inode = target.stat().st_ino

    result = await WriteFileTool().run(
        {"path": "orig.txt", "content": "new\n"}, _ctx(tmp_path),
    )
    assert not result.is_error, result.content
    assert target.read_bytes() == b"new\n"
    assert alias.read_bytes() == b"new\n"
    assert target.stat().st_ino == alias.stat().st_ino == inode
    assert _temp_leftovers(tmp_path) == []
