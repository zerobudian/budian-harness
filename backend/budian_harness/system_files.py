"""Open a registered deliverable with the OS default app or reveal it."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path


class SystemFileActionError(RuntimeError):
    """The operating system could not open or reveal the requested file."""


def open_command(target: Path, platform: str | None = None) -> list[str] | None:
    """Return the argv used to open ``target``; ``None`` means Windows startfile."""

    name = sys.platform if platform is None else platform
    if name == "darwin":
        return ["open", str(target)]
    if name.startswith("win"):
        return None
    return ["xdg-open", str(target)]


def reveal_command(target: Path, platform: str | None = None) -> list[str]:
    """Return the argv used to show ``target`` in Finder / File Explorer."""

    name = sys.platform if platform is None else platform
    if name == "darwin":
        return ["open", "-R", str(target)]
    if name.startswith("win"):
        return ["explorer", f"/select,{target}"]
    return ["xdg-open", str(target.parent)]


def _launch(argv: list[str]) -> None:
    try:
        subprocess.Popen(
            argv,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            close_fds=os.name != "nt",
        )
    except OSError as exc:
        raise SystemFileActionError(f"无法启动系统命令：{exc}") from exc


def _startfile(target: Path) -> None:
    startfile = getattr(os, "startfile", None)
    if startfile is None:
        raise SystemFileActionError("当前平台不支持用默认应用打开文件")
    try:
        startfile(str(target))
    except OSError as exc:
        raise SystemFileActionError(f"无法打开文件：{exc}") from exc


def open_with_default_app(path: Path) -> None:
    target = path.expanduser().resolve()
    command = open_command(target)
    if command is None:
        _startfile(target)
    else:
        _launch(command)


def reveal_in_file_manager(path: Path) -> None:
    target = path.expanduser().resolve()
    _launch(reveal_command(target))
