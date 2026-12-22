"""Version-file cache regression (round 3)."""
from __future__ import annotations

import os
import time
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


def test_app_version_cache_invalidates_on_same_inode_size_mtime_rewrite(
    tmp_path: Path,
) -> None:
    ui = tmp_path / "dist"
    ui.mkdir()
    page = ui / "settings-page.js"
    page.write_text("const APP_VERSION='1.0.0';\n", encoding="utf-8")
    assert read_app_version(ui) == "1.0.0"
    before = page.stat()

    page.write_text("const APP_VERSION='1.0.1';\n", encoding="utf-8")
    # In-place same-size rewrite that restores the exact original mtime:
    # inode, size, and mtime all match the cached key, leaving ctime as the
    # signal that the content changed.
    os.utime(page, ns=(before.st_atime_ns, before.st_mtime_ns))
    after = page.stat()
    if after.st_ctime_ns == before.st_ctime_ns:
        time.sleep(0.01)
        os.utime(page, ns=(before.st_atime_ns, before.st_mtime_ns))
        after = page.stat()
    assert after.st_ino == before.st_ino
    assert after.st_size == before.st_size
    assert after.st_mtime_ns == before.st_mtime_ns
    assert after.st_ctime_ns != before.st_ctime_ns
    assert read_app_version(ui) == "1.0.1"
