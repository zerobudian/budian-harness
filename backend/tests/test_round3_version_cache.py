"""Version-file cache regression (round 3)."""
from __future__ import annotations

import os
from pathlib import Path

from budian_harness.updates import read_app_version


def test_app_version_cache_hit_and_invalidation(tmp_path: Path) -> None:
    ui = tmp_path / "dist"
    ui.mkdir()
    page = ui / "settings-page.js"
    page.write_text("const APP_VERSION='1.0.0';\n", encoding="utf-8")
    assert read_app_version(ui) == "1.0.0"
    # Second read hits cache without changing the result.
    assert read_app_version(ui) == "1.0.0"

    page.write_text("const APP_VERSION='1.0.1';\n", encoding="utf-8")
    # Force a distinct mtime even on coarse-timestamp filesystems.
    stat = page.stat()
    os.utime(page, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000))
    assert read_app_version(ui) == "1.0.1"

    assert read_app_version(tmp_path / "missing") is None
