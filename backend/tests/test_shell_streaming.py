"""Shell 输出必须有界：以前 communicate() 会把整段输出先缓冲到内存。

审计实测：120MB 输出 → +225MB RSS，一条 `yes` 或 `cat 大日志` 就能把引擎 OOM 掉，
而 OOM 会连带触发孤儿 run / 悬空 tool_call（本轮已修的两个砖化问题）。
现在改为流式读取，只保留尾部 MAX_BUFFER 字节，并报告 dropped_bytes。
"""
from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace

import pytest

from budian_harness.tools.shell import ShellManager


@pytest.mark.asyncio
async def test_large_output_is_capped_and_reports_dropped_bytes(tmp_path):
    manager = ShellManager()
    try:
        # 10MB 输出、上限 1MB：必须只留尾部 1MB，并如实报告丢弃量
        result = await manager.run_foreground(
            "yes x | head -c 10000000", cwd=tmp_path, timeout=120, max_output=1_000_000,
        )
    finally:
        await manager.shutdown()
    assert result["status"] == "completed"
    assert len(result["output"]) == 1_000_000
    assert result["output"] == "x\n" * 500_000
    assert result["dropped_bytes"] == 9_000_000
    assert result["truncated"] is True


@pytest.mark.asyncio
async def test_output_is_the_tail_not_the_head(tmp_path):
    manager = ShellManager()
    try:
        result = await manager.run_foreground(
            "printf 'HEAD'; yes y | head -c 3000000; printf 'TAIL-END'",
            cwd=tmp_path, timeout=120, max_output=100_000,
        )
    finally:
        await manager.shutdown()
    assert len(result["output"]) == 100_000
    assert result["output"].endswith("TAIL-END"), "保留的应是尾部输出"
    assert "HEAD" not in result["output"]
    assert result["output"] == "y\n" * 49_996 + "TAIL-END"
    assert result["dropped_bytes"] == 3_000_012 - 100_000


@pytest.mark.asyncio
async def test_small_output_is_untouched(tmp_path):
    manager = ShellManager()
    try:
        result = await manager.run_foreground("echo hello", cwd=tmp_path, timeout=30)
    finally:
        await manager.shutdown()
    assert result["output"].strip() == "hello"
    assert result["dropped_bytes"] == 0 and result["truncated"] is False
