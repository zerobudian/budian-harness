"""Deterministic and randomized properties for the round-24 shell audit.

Pins the invariants that make shell output truncation/model-facing feedback
trustworthy:

* byte-capped tails (foreground, background, detached) never begin with a
  UTF-8 continuation byte or a spurious U+FFFD, and report the exact dropped
  byte count;
* a reader timeout after streamed output still reports ``dropped_bytes``;
* ``shell_read`` clamps offsets, paginates Unicode by characters, and exposes
  truncation/incomplete flags plus a continuation hint in its content;
* invalid model-supplied arguments return deterministic ToolResult errors
  without executing commands or raising out of the tool boundary.
"""

from __future__ import annotations

import asyncio
import os
import random
import shlex
import signal
import time
from pathlib import Path

import pytest
from budian_harness.tools.base import ToolContext
from budian_harness.tools.shell import (
    ShellManager,
    ShellReadTool,
    ShellStartTool,
    ShellStopTool,
    ShellTool,
    WaitTool,
    _trim_tail_buffer,
)

SESSION = "ses_r24_shell"


def _ctx(
    tmp_path: Path,
    *,
    session_id: str = SESSION,
    run_id: str = "run_r24",
    tool_call_id: str = "call_r24",
) -> ToolContext:
    return ToolContext(
        session_id=session_id,
        run_id=run_id,
        workspace=tmp_path,
        store=None,
        mode="full",
        tool_call_id=tool_call_id,
    )


async def _wait_done(manager: ShellManager, shell_id: str, *, timeout: float = 10.0) -> dict:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        info = manager.read(shell_id, session_id=SESSION)
        if info is not None and info["status"] != "running":
            return info
        await asyncio.sleep(0.02)
    raise AssertionError(f"shell job {shell_id} did not finish in {timeout}s")


def _cat_command(path: Path) -> str:
    return f"cat {shlex.quote(str(path))}"


# -- truncation properties -------------------------------------------------


def test_tail_trim_preserves_utf8_boundary_and_exact_drop_count():
    rng = random.Random(20261222)
    alphabet = ["a", "你", "🙂", "é", "\n", "β", "z"]
    for _ in range(250):
        text = "".join(rng.choice(alphabet) for _ in range(rng.randint(0, 80)))
        raw = text.encode("utf-8")
        cap = rng.randint(0, max(1, len(raw) + 8))
        buffer = bytearray(raw)
        dropped = _trim_tail_buffer(buffer, cap)
        kept = bytes(buffer)
        assert len(kept) <= cap
        assert dropped == len(raw) - len(kept)
        assert raw.endswith(kept)
        if len(raw) <= cap:
            assert dropped == 0 and kept == raw
            continue
        decoded = kept.decode("utf-8")
        assert text.endswith(decoded)
        assert "\ufffd" not in decoded
        # Only the leading continuation bytes of one split character may be
        # dropped on top of the byte-cap excess, so the tail is maximal.
        if cap >= 4 and raw:
            assert len(kept) >= cap - 3

    # Buffers already within cap stay byte-for-byte untouched (even if they
    # intentionally contain invalid UTF-8).
    invalid = bytearray(b"\xff\x80abc")
    assert _trim_tail_buffer(invalid, 10) == 0
    assert bytes(invalid) == b"\xff\x80abc"
    empty = bytearray()
    assert _trim_tail_buffer(empty, 0) == 0


@pytest.mark.asyncio
async def test_foreground_utf8_tail_cap_is_boundary_safe_and_reports_dropped(tmp_path):
    manager = ShellManager()
    try:
        # Deterministic split: 100 % 3 == 1 lands in the middle of a 3-byte char.
        payload_path = tmp_path / "chinese.bin"
        text = "你" * 1000
        payload = text.encode("utf-8")
        payload_path.write_bytes(payload)
        result = await manager.run_foreground(
            _cat_command(payload_path), cwd=tmp_path, timeout=20, max_output=100,
        )
        assert result["status"] == "completed"
        assert "\ufffd" not in result["output"]
        assert result["output"] == "你" * 33
        assert len(result["output"].encode("utf-8")) == 99
        assert result["dropped_bytes"] == len(payload) - 99
        assert result["truncated"] is True

        rng = random.Random(20261223)
        for index in range(4):
            chars = ["你", "好", "🙂", "a", "é", "β"]
            text = "".join(rng.choice(chars) for _ in range(rng.randint(60, 140)))
            payload = text.encode("utf-8")
            path = tmp_path / f"random-{index}.bin"
            path.write_bytes(payload)
            cap = rng.randint(20, len(payload) - 5)
            res = await manager.run_foreground(
                _cat_command(path), cwd=tmp_path, timeout=20, max_output=cap,
            )
            out = res["output"]
            out_bytes = out.encode("utf-8")
            assert res["status"] == "completed"
            assert "\ufffd" not in out
            assert text.endswith(out)
            assert len(out_bytes) <= cap
            assert len(out_bytes) > cap - 4
            assert res["dropped_bytes"] == len(payload) - len(out_bytes)
            assert res["truncated"] is True
    finally:
        await manager.shutdown()


@pytest.mark.asyncio
async def test_background_utf8_tail_cap_is_boundary_safe_and_reports_dropped(
    tmp_path, monkeypatch,
):
    manager = ShellManager()
    monkeypatch.setattr(manager, "MAX_BUFFER", 100)
    try:
        payload_path = tmp_path / "bg-unicode.bin"
        text = "你🙂" * 200
        payload = text.encode("utf-8")
        payload_path.write_bytes(payload)
        job = await manager.start_background(
            _cat_command(payload_path), cwd=tmp_path, session_id=SESSION,
        )
        info = await _wait_done(manager, job.id)
        out = info["output"]
        out_bytes = out.encode("utf-8")
        assert info["status"] == "completed"
        assert "\ufffd" not in out
        assert text.endswith(out)
        assert len(out_bytes) <= 100
        assert len(out_bytes) > 96
        assert info["dropped_bytes"] == len(payload) - len(out_bytes)
        assert info["truncated"] is True
    finally:
        await manager.shutdown()


@pytest.mark.asyncio
async def test_reader_timeout_reports_streamed_dropped_bytes(tmp_path):
    manager = ShellManager()
    output_path = tmp_path / "500-a.bin"
    output_path.write_bytes(b"A" * 500)
    pidfile = tmp_path / "holder.pid"
    command = (
        f"{_cat_command(output_path)}; sleep 5 & echo $! > {shlex.quote(str(pidfile))}; "
        "exit 0"
    )
    try:
        result = await manager.run_foreground(
            command,
            cwd=tmp_path,
            timeout=20,
            max_output=100,
            reader_timeout=0.3,
        )
        assert result["status"] == "completed"
        assert result["exit_code"] == 0
        assert result["reader_timed_out"] is True
        assert result["incomplete"] is True
        assert result["truncated"] is True
        # 500 bytes streamed through a 100-byte cap => exactly 400 dropped,
        # even though the wait_for() timeout path cannot return the reader's
        # dropped count directly.
        assert result["dropped_bytes"] == 400
        assert result["output"].startswith("A" * 100)
        assert "output incomplete" in result["output"]
    finally:
        try:
            pid = int(pidfile.read_text(encoding="utf-8").strip())
            os.kill(pid, signal.SIGKILL)
        except (FileNotFoundError, ValueError, OSError):
            pass
        await manager.shutdown()


# -- shell_read pagination and flags -------------------------------------


@pytest.mark.asyncio
async def test_read_pagination_clamps_offsets_and_roundtrips_unicode(tmp_path):
    manager = ShellManager()
    try:
        alphabet = "你🙂abcé"
        text = "".join(alphabet[i % len(alphabet)] for i in range(240))
        payload_path = tmp_path / "paging.txt"
        payload_path.write_text(text, encoding="utf-8")
        job = await manager.start_background(
            _cat_command(payload_path), cwd=tmp_path, session_id=SESSION,
        )
        info = await _wait_done(manager, job.id)
        assert info["output"] == text
        assert info["total_chars"] == len(text)

        rng = random.Random(20261224)
        for _ in range(60):
            offset = rng.choice([-7, 0, rng.randint(0, len(text) + 30)])
            limit = rng.choice([0, 1, rng.randint(1, len(text) + 30), 10**9])
            page = manager.read(
                job.id, offset=offset, limit=limit, session_id=SESSION,
            )
            expected_offset = min(max(0, offset), len(text))
            expected_limit = min(2_000_000, max(0, limit))
            chunk = text[expected_offset:expected_offset + expected_limit]
            assert page["output"] == chunk
            assert page["offset"] == expected_offset
            assert page["next_offset"] == expected_offset + len(chunk)
            assert page["total_chars"] == len(text)
    finally:
        await manager.shutdown()


class _StubReadManager:
    def __init__(self, info: dict):
        self.info = info

    def read(self, shell_id: str, *, offset: int = 0, limit: int = 20_000, session_id=None):
        return dict(self.info)


@pytest.mark.asyncio
async def test_shell_read_surfaces_flags_and_continuation_hint(tmp_path):
    info = {
        "shell_id": "sh_flags",
        "command": "make test",
        "label": "",
        "status": "failed",
        "exit_code": 2,
        "started_at": "2026-01-01T00:00:00.000+00:00",
        "ended_at": "2026-01-01T00:00:01.000+00:00",
        "output": "x" * 20,
        "offset": 0,
        "next_offset": 20,
        "total_chars": 100,
        "dropped_bytes": 42,
        "incomplete": True,
        "reader_timed_out": True,
        "truncated": True,
    }
    ctx = _ctx(tmp_path)
    result = await ShellReadTool(_StubReadManager(info)).run(
        {"shell_id": "sh_flags", "limit": 20}, ctx,
    )
    assert result.is_error is False
    assert "$ make test" in result.content
    assert "status: failed · exit 2 · chars 0-20/100" in result.content
    assert "flags: capture truncated (dropped_bytes=42); output incomplete" in result.content
    assert "shell_read(shell_id=sh_flags, offset=20)" in result.content
    assert "还有 80 字符未读" in result.content
    assert result.data["shell"]["shell_id"] == "sh_flags"

    final_info = {
        **info,
        "status": "completed",
        "exit_code": 0,
        "offset": 80,
        "next_offset": 100,
        "output": "y" * 20,
        "dropped_bytes": 0,
        "incomplete": False,
        "reader_timed_out": False,
        "truncated": False,
    }
    final = await ShellReadTool(_StubReadManager(final_info)).run(
        {"shell_id": "sh_flags", "offset": 80, "limit": 20}, ctx,
    )
    assert final.is_error is False
    assert "flags:" not in final.content
    assert "next:" not in final.content
    assert "chars 80-100/100" in final.content


# -- argument validation and deterministic failures ----------------------


@pytest.mark.asyncio
async def test_shell_tool_argument_validation_is_deterministic_and_side_effect_free(tmp_path):
    manager = ShellManager()
    ctx = _ctx(tmp_path)
    marker = tmp_path / "should-not-exist"
    try:
        command = f"touch {shlex.quote(str(marker))}"
        bad_timeout = await ShellTool(manager).run(
            {"command": command, "timeout_seconds": "abc"}, ctx,
        )
        assert bad_timeout.is_error is True
        assert "timeout_seconds" in bad_timeout.content
        assert "整数" in bad_timeout.content
        assert "未执行" in bad_timeout.content
        assert not marker.exists()

        for args in ({}, {"command": 123}, {"command": ["echo", "x"]}, {"command": "  "}):
            bad_command = await ShellTool(manager).run(args, ctx)
            assert bad_command.is_error is True
            assert "command" in bad_command.content
            assert "未执行" in bad_command.content
        assert not marker.exists()

        # Numeric strings from model output are accepted; out-of-range ints clamp.
        numeric = await ShellTool(manager).run(
            {"command": "printf ok", "timeout_seconds": "1"}, ctx,
        )
        assert numeric.is_error is False
        assert numeric.data["shell"]["status"] == "completed"
        assert "ok" in numeric.content

        start_bad = await ShellStartTool(manager).run({}, ctx)
        assert start_bad.is_error is True
        assert "command" in start_bad.content
        assert manager.jobs == {}

        start_label_none = await ShellStartTool(manager).run(
            {"command": "printf bg-ok", "label": None}, ctx,
        )
        assert start_label_none.is_error is False
        assert start_label_none.data["shell"]["label"] == ""

        read_missing = await ShellReadTool(manager).run({"shell_id": ""}, ctx)
        assert read_missing.is_error is True
        assert "shell_id" in read_missing.content
        read_bad_offset = await ShellReadTool(manager).run(
            {"shell_id": "sh_x", "offset": "abc"}, ctx,
        )
        assert read_bad_offset.is_error is True
        assert "offset" in read_bad_offset.content
        read_bad_limit = await ShellReadTool(manager).run(
            {"shell_id": "sh_x", "limit": "abc"}, ctx,
        )
        assert read_bad_limit.is_error is True
        assert "limit" in read_bad_limit.content
        stop_missing = await ShellStopTool(manager).run({}, ctx)
        assert stop_missing.is_error is True
        assert "shell_id" in stop_missing.content

        wait_missing = await WaitTool().run({}, ctx)
        assert wait_missing.is_error is True
        assert "seconds" in wait_missing.content
        wait_bad = await WaitTool().run({"seconds": "abc"}, ctx)
        assert wait_bad.is_error is True
        assert "seconds" in wait_bad.content
        wait_bool = await WaitTool().run({"seconds": True}, ctx)
        assert wait_bool.is_error is True
        wait_negative = await WaitTool().run({"seconds": -5, "reason": None}, ctx)
        assert wait_negative.is_error is False
        assert "已等待 0 秒" in wait_negative.content
    finally:
        await manager.shutdown()


@pytest.mark.asyncio
async def test_spawn_failure_result_shape_and_recovery_hint(tmp_path):
    manager = ShellManager()
    missing = tmp_path / "missing-cwd"
    try:
        direct = await manager.run_foreground("echo hi", cwd=missing, timeout=5)
        assert direct["status"] == "failed"
        assert direct["exit_code"] is None
        assert "命令未执行" in direct["output"]
        for key in (
            "truncated", "dropped_bytes", "incomplete", "reader_timed_out",
        ):
            assert key in direct

        tool_result = await ShellTool(manager).run(
            {"command": "echo hi"}, _ctx(missing),
        )
        assert tool_result.is_error is True
        assert "无法启动 Shell" in tool_result.content
        assert "未执行" in tool_result.content
        shell = tool_result.data["shell"]
        assert shell["status"] == "failed"
        assert shell["truncated"] is False
        assert shell["dropped_bytes"] == 0
        assert shell["incomplete"] is False

        start_result = await ShellStartTool(manager).run(
            {"command": "echo hi"}, _ctx(missing),
        )
        assert start_result.is_error is True
        assert "无法启动后台 Shell" in start_result.content
        assert "任务未启动" in start_result.content
    finally:
        await manager.shutdown()
