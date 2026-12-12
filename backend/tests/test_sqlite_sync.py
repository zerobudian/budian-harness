from __future__ import annotations

import os
from pathlib import Path

from budian_harness.db import connect


def _mode(tmp_path: Path) -> str:
    conn = connect(tmp_path / "s.db")
    try:
        return str(conn.execute("PRAGMA synchronous").fetchone()[0])
    finally:
        conn.close()


def test_default_sync_is_full(tmp_path: Path, monkeypatch):
    monkeypatch.delenv("BUDIAN_SQLITE_SYNC", raising=False)
    assert _mode(tmp_path) == "2"  # FULL


def test_opt_in_normal_sync(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("BUDIAN_SQLITE_SYNC", "normal")
    assert _mode(tmp_path) == "1"  # NORMAL
