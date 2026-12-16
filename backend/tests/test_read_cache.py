from __future__ import annotations

import tempfile
import time
from pathlib import Path

import pytest

from budian_harness.config import Settings
from budian_harness.providers.mock import MockProvider
from budian_harness.runtime import Runtime
from budian_harness.store import EventStore
from budian_harness.tools.base import ToolResult


def _runtime(tmp: Path) -> Runtime:
    return Runtime(EventStore(tmp / "h.sqlite3"), MockProvider(),
                   Settings(data_dir=tmp, provider="mock", serve_ui=False))


def test_cached_read_returns_note_and_reuses_result(tmp_path: Path):
    runtime = _runtime(tmp_path)
    target = tmp_path / "a.txt"
    target.write_text("hello", encoding="utf-8")
    runtime._remember_read(tmp_path, {"path": "a.txt"}, ToolResult("hello"))

    cached = runtime._cached_read(tmp_path, {"path": "a.txt"})
    assert cached is not None
    assert "unchanged" in cached.content and cached.content.endswith("hello")

    time.sleep(0.01)
    target.write_text("changed", encoding="utf-8")
    assert runtime._cached_read(tmp_path, {"path": "a.txt"}) is None


def test_cached_read_ignores_missing_path(tmp_path: Path):
    runtime = _runtime(tmp_path)
    assert runtime._cached_read(tmp_path, {"path": "nope.txt"}) is None
    assert runtime._cached_read(tmp_path, {}) is None
