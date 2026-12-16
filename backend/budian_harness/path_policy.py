"""Path visibility rules shared by file tools and HTTP preview endpoints.

The app data directory contains credentials and settings, so it is not ordinary
workspace content. Two subtrees are intentionally readable by agents and the
preview API: user uploads and externalized tool output. Everything else under
the data directory stays private; write tools never get an exception.
"""

from __future__ import annotations

from pathlib import Path

PSEUDO_FS_ROOTS = frozenset({"proc", "sys", "dev"})
DATA_READ_SUBDIRS = ("uploads", "tool-outputs")

AnyPath = str | Path


def _resolve(path: AnyPath) -> Path:
    try:
        return Path(path).resolve()
    except OSError:
        return Path(path)


def is_pseudo_fs(path: AnyPath) -> bool:
    """True for paths on /proc, /sys or /dev (including their contents)."""

    target = _resolve(path)
    parts = target.parts
    return len(parts) > 1 and parts[0] == "/" and parts[1] in PSEUDO_FS_ROOTS


def is_under_data_dir(path: AnyPath, data_dir: AnyPath) -> bool:
    base = _resolve(data_dir)
    target = _resolve(path)
    return target == base or base in target.parents


def is_in_data_read_dir(path: AnyPath, data_dir: AnyPath) -> bool:
    """True only for paths inside the explicitly readable data subdirectories."""

    base = _resolve(data_dir)
    target = _resolve(path)
    for name in DATA_READ_SUBDIRS:
        try:
            target.relative_to((base / name).resolve())
            return True
        except (OSError, ValueError):
            continue
    return False
