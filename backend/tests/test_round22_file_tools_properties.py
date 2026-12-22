from __future__ import annotations

import os
import random
from pathlib import Path

import pytest

from budian_harness.tools import ToolContext
from budian_harness.tools import files as file_tools
from budian_harness.tools.files import (
    EditFileTool,
    ReadFileTool,
    WriteFileTool,
    _page_lines,
    _replace_text_once_or_all,
)


def _ctx(workspace: Path, data_dir: Path | None = None) -> ToolContext:
    return ToolContext(
        session_id="ses_r22_files",
        run_id="run_r22_files",
        workspace=workspace,
        store=None,
        mode="full",
        data_dir=data_dir,
    )


def _norm(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _normalized_index_to_raw(raw: str, index: int) -> int:
    position = 0
    seen = 0
    while seen < index:
        if raw[position] == "\r" and position + 1 < len(raw) and raw[position + 1] == "\n":
            position += 2
        else:
            position += 1
        seen += 1
    return position


@pytest.mark.asyncio
async def test_write_file_unencodable_content_leaves_file_and_parents_untouched(tmp_path):
    target = tmp_path / "existing.bin"
    original = b"preserve\r\nthis\xff\n"
    target.write_bytes(original)
    ctx = _ctx(tmp_path)

    failed = await WriteFileTool().run(
        {"path": "existing.bin", "content": "bad\ud800"}, ctx,
    )
    assert failed.is_error
    assert "UTF-8" in failed.content and "文件未修改" in failed.content
    assert target.read_bytes() == original

    failed_new = await WriteFileTool().run(
        {"path": "missing-dir/new.txt", "content": "bad\ud800"}, ctx,
    )
    assert failed_new.is_error
    assert not (tmp_path / "missing-dir").exists()

    ok = await WriteFileTool().run(
        {"path": "exact.txt", "content": "a\r\nb\r\n"}, ctx,
    )
    assert not ok.is_error, ok.content
    assert (tmp_path / "exact.txt").read_bytes() == b"a\r\nb\r\n"


@pytest.mark.asyncio
async def test_edit_file_unencodable_replacement_is_atomic(tmp_path):
    target = tmp_path / "edit.txt"
    original = b"one\r\ntwo\r\n"
    target.write_bytes(original)
    ctx = _ctx(tmp_path)

    single = await EditFileTool().run(
        {"path": "edit.txt", "old_string": "two", "new_string": "bad\ud800"},
        ctx,
    )
    assert single.is_error
    assert "UTF-8" in single.content and "文件未修改" in single.content
    assert target.read_bytes() == original

    batch = await EditFileTool().run({
        "path": "edit.txt",
        "edits": [
            {"old_string": "one", "new_string": "ONE"},
            {"old_string": "two", "new_string": "bad\ud800"},
        ],
    }, ctx)
    assert batch.is_error
    assert "UTF-8" in batch.content and "文件未修改" in batch.content
    assert target.read_bytes() == original


@pytest.mark.asyncio
async def test_edit_file_avoids_crlf_coalescing_at_splice_boundaries(tmp_path):
    ctx = _ctx(tmp_path)
    target = tmp_path / "mixed.txt"

    # Deleting text between a bare CR and an LF must keep both line breaks.
    target.write_bytes(b"a\rX\nb\n")
    result = await EditFileTool().run(
        {"path": "mixed.txt", "old_string": "X", "new_string": ""}, ctx,
    )
    assert not result.is_error, result.content
    assert target.read_bytes() == b"a\r\r\nb\n"
    assert _norm(target.read_bytes().decode("utf-8")) == "a\n\nb\n"

    # Replacement beginning with LF after a bare CR uses a safe separator.
    target.write_bytes(b"a\rb\nc\n")
    result = await EditFileTool().run(
        {"path": "mixed.txt", "old_string": "b", "new_string": "\nX"}, ctx,
    )
    assert not result.is_error, result.content
    assert _norm(target.read_bytes().decode("utf-8")) == "a\n\nX\nc\n"
    assert target.read_bytes().startswith(b"a\r") and target.read_bytes().endswith(b"\nc\n")

    # Replacement ending with CR before an LF uses a safe separator.
    target.write_bytes(b"a\rb\rX\nZ")
    result = await EditFileTool().run(
        {"path": "mixed.txt", "old_string": "b\nX", "new_string": "Y\n"}, ctx,
    )
    assert not result.is_error, result.content
    assert target.read_bytes() == b"a\rY\r\r\nZ"
    assert _norm(target.read_bytes().decode("utf-8")) == "a\nY\n\nZ"


@pytest.mark.asyncio
async def test_read_file_pagination_line_numbers_and_footer(tmp_path):
    target = tmp_path / "lines.txt"
    target.write_bytes(b"l1\nl2\nl3\nl4\nl5")
    ctx = _ctx(tmp_path)
    read = ReadFileTool()

    page = await read.run({"path": "lines.txt", "offset": 2, "limit": 2}, ctx)
    assert not page.is_error
    assert "lines.txt（5 行）" in page.content
    assert "2: l2\n3: l3" in page.content
    assert "[还有 2 行未显示，继续用 offset=4]" in page.content
    assert "1: l1" not in page.content and "4: l4" not in page.content

    last = await read.run({"path": "lines.txt", "offset": 5, "limit": 2}, ctx)
    assert not last.is_error
    assert "5: l5" in last.content and "未显示" not in last.content

    beyond = await read.run({"path": "lines.txt", "offset": 99}, ctx)
    assert not beyond.is_error
    assert "没有可显示的内容（共 5 行）" in beyond.content


@pytest.mark.asyncio
async def test_symlink_to_data_dir_is_rejected_for_all_file_mutations(tmp_path):
    workspace = tmp_path / "ws"
    data_dir = tmp_path / "data"
    workspace.mkdir()
    data_dir.mkdir()
    secret = data_dir / "secrets.json"
    original = b'{"key": "do-not-touch"}\n'
    secret.write_bytes(original)
    link = workspace / "linked.json"
    link.symlink_to(secret)
    ctx = _ctx(workspace, data_dir)

    read = await ReadFileTool().run({"path": "linked.json"}, ctx)
    assert read.is_error and "数据目录" in read.content
    written = await WriteFileTool().run(
        {"path": "linked.json", "content": "stolen"}, ctx,
    )
    assert written.is_error and "数据目录" in written.content
    edited = await EditFileTool().run(
        {"path": "linked.json", "old_string": "do-not-touch", "new_string": "x"},
        ctx,
    )
    assert edited.is_error and "数据目录" in edited.content
    assert secret.read_bytes() == original
    assert link.is_symlink()


@pytest.mark.asyncio
async def test_read_file_ignores_stale_pre_resolved_path_after_symlink_swap(tmp_path):
    workspace = tmp_path / "ws"
    data_dir = tmp_path / "data"
    workspace.mkdir()
    data_dir.mkdir()
    secret = data_dir / "secrets.json"
    secret.write_text('{"key": "nope"}', encoding="utf-8")
    safe = workspace / "safe.txt"
    safe.write_text("safe\n", encoding="utf-8")
    other = workspace / "other.txt"
    other.write_text("other\n", encoding="utf-8")
    link = workspace / "linked.json"
    link.symlink_to(secret)
    ctx = _ctx(workspace, data_dir)

    # Runtime may have cached the resolved path before the file was swapped
    # for a symlink to the private data directory.
    ctx.pre_resolved_path = safe.resolve()
    safe.unlink()
    safe.symlink_to(secret)
    swapped = await ReadFileTool().run({"path": "safe.txt"}, ctx)
    assert swapped.is_error and "数据目录" in swapped.content
    assert "nope" not in swapped.content

    # A stale allowed hint must not mask a denied argument either.
    ctx.pre_resolved_path = other.resolve()
    denied = await ReadFileTool().run({"path": "linked.json"}, ctx)
    assert denied.is_error and "数据目录" in denied.content

    ctx.pre_resolved_path = None
    ok = await ReadFileTool().run({"path": "other.txt"}, ctx)
    assert not ok.is_error and "other" in ok.content


@pytest.mark.asyncio
async def test_read_file_rechecks_actual_opened_target(tmp_path, monkeypatch):
    workspace = tmp_path / "ws"
    data_dir = tmp_path / "data"
    workspace.mkdir()
    data_dir.mkdir()
    allowed = workspace / "allowed.txt"
    allowed.write_text("public\n", encoding="utf-8")
    secret = data_dir / "secrets.json"
    secret.write_text("super-secret\n", encoding="utf-8")
    ctx = _ctx(workspace, data_dir)
    real_open = os.open
    allowed_resolved = str(allowed.resolve())

    def redirected(target, flags, *args, **kwargs):
        if str(target) == allowed_resolved:
            return real_open(secret, flags, *args, **kwargs)
        return real_open(target, flags, *args, **kwargs)

    monkeypatch.setattr(file_tools.os, "open", redirected)
    result = await ReadFileTool().run({"path": "allowed.txt"}, ctx)
    assert result.is_error and "数据目录" in result.content
    assert "super-secret" not in result.content


@pytest.mark.skipif(not hasattr(os, "O_NOFOLLOW"), reason="POSIX O_NOFOLLOW")
@pytest.mark.asyncio
async def test_read_file_opens_with_nofollow(tmp_path, monkeypatch):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    target = workspace / "plain.txt"
    target.write_text("plain\n", encoding="utf-8")
    ctx = _ctx(workspace)
    real_open = os.open
    resolved = str(target.resolve())
    seen_flags: list[int] = []

    def spy(path, flags, *args, **kwargs):
        if str(path) == resolved:
            seen_flags.append(flags)
        return real_open(path, flags, *args, **kwargs)

    monkeypatch.setattr(file_tools.os, "open", spy)
    result = await ReadFileTool().run({"path": "plain.txt"}, ctx)
    assert not result.is_error and "plain" in result.content
    assert seen_flags and seen_flags[0] & os.O_NOFOLLOW


def test_replace_text_randomized_preserves_normalized_result_and_edges():
    rng = random.Random(20261222)
    tokens = ["a", "b", "ab", " ", "中", "\n", "\r", "\r\n", "\n\r"]

    for _ in range(1200):
        raw = "".join(rng.choice(tokens) for _ in range(rng.randrange(0, 14)))
        needle = "".join(rng.choice(tokens) for _ in range(rng.randrange(1, 4)))
        replacement = "".join(rng.choice(tokens) for _ in range(rng.randrange(0, 4)))
        replace_all = rng.choice([False, True])

        new_raw, count, error = _replace_text_once_or_all(
            raw, needle, replacement, replace_all,
        )
        old_norm = _norm(raw)
        needle_norm = _norm(needle)
        replacement_norm = _norm(replacement)
        occurrences = old_norm.count(needle_norm)

        if occurrences == 0:
            assert new_raw is None and error == "没有找到 old_string" and count == 0
            continue
        if occurrences > 1 and not replace_all:
            assert new_raw is None and count == occurrences
            assert error is not None and "出现了" in error
            continue

        assert error is None and new_raw is not None
        expected = old_norm.replace(
            needle_norm, replacement_norm, -1 if replace_all else 1,
        )
        assert _norm(new_raw) == expected, (raw, needle, replacement, replace_all)
        assert count == (occurrences if replace_all else 1)

        first = old_norm.find(needle_norm)
        last = old_norm.rfind(needle_norm) if replace_all else first
        prefix = raw[:_normalized_index_to_raw(raw, first)]
        suffix = raw[_normalized_index_to_raw(raw, last + len(needle_norm)):]
        # Bytes outside the matched span are never rewritten; a guard byte may
        # only be inserted between a spliced boundary, never inside prefix/suffix.
        assert new_raw.startswith(prefix)
        assert new_raw.endswith(suffix)


@pytest.mark.asyncio
async def test_edit_file_randomized_batch_matches_reference_and_atomic(tmp_path):
    rng = random.Random(20261223)
    tokens = ["a", "b", "ab", "x", " ", "中", "\n", "\r", "\r\n"]
    ctx = _ctx(tmp_path)
    tool = EditFileTool()

    for trial in range(80):
        raw = "".join(rng.choice(tokens) for _ in range(rng.randrange(0, 18)))
        target = tmp_path / f"case-{trial}.txt"
        target.write_bytes(raw.encode("utf-8"))

        model = _norm(raw)
        edits: list[dict[str, object]] = []
        for _ in range(rng.randrange(1, 5)):
            if model and rng.random() < 0.15:
                old_string = "missing-needle"
            elif model and rng.random() < 0.5:
                start = rng.randrange(0, len(model))
                old_string = model[start:start + rng.randrange(1, 4)]
            else:
                old_string = "".join(rng.choice(tokens) for _ in range(rng.randrange(1, 3)))
            new_string = "".join(rng.choice(tokens) for _ in range(rng.randrange(0, 4)))
            replace_all = rng.choice([False, True])
            edits.append({
                "old_string": old_string,
                "new_string": new_string,
                "replace_all": replace_all,
            })
            needle_norm = _norm(old_string)
            replacement_norm = _norm(new_string)
            occurrences = model.count(needle_norm)
            if occurrences == 0 or (occurrences > 1 and not replace_all):
                break
            model = model.replace(
                needle_norm, replacement_norm, -1 if replace_all else 1,
            )
            if rng.random() < 0.2:
                break

        # Recompute the reference outcome from the same edit list the tool sees.
        expected = _norm(raw)
        should_fail = False
        for edit in edits:
            needle_norm = _norm(edit["old_string"])
            replacement_norm = _norm(edit["new_string"])
            occurrences = expected.count(needle_norm)
            if occurrences == 0 or (occurrences > 1 and not edit["replace_all"]):
                should_fail = True
                break
            expected = expected.replace(
                needle_norm, replacement_norm,
                -1 if edit["replace_all"] else 1,
            )

        result = await tool.run({"path": target.name, "edits": edits}, ctx)
        if should_fail:
            assert result.is_error, (trial, edits, result.content)
            assert target.read_bytes() == raw.encode("utf-8"), (trial, edits)
        else:
            assert not result.is_error, (trial, edits, result.content)
            assert _norm(target.read_bytes().decode("utf-8")) == expected, (
                trial, raw, edits,
            )


def test_page_lines_randomized_matches_decode_splitlines():
    rng = random.Random(20261224)
    byte_tokens = [
        b"a", b"b", b" ", b"\n", b"\r", b"\r\n", b"\xff", b"\x80",
        b"\xc2", b"\xe2", b"\x0b", b"\x0c", b"\x1c", "中".encode(),
        "\u0085".encode(), "\u2028".encode(), "\u2029".encode(),
    ]

    for _ in range(600):
        raw = b"".join(rng.choice(byte_tokens) for _ in range(rng.randrange(0, 22)))
        expected_lines = raw.decode("utf-8", errors="replace").splitlines()
        total = len(expected_lines)
        for _ in range(3):
            offset = rng.randrange(1, max(2, total + 3))
            limit = rng.randrange(1, 6)
            selected, got_total = _page_lines(raw, offset, limit)
            assert (selected, got_total) == (
                expected_lines[offset - 1:offset - 1 + limit], total,
            ), (raw, offset, limit)
