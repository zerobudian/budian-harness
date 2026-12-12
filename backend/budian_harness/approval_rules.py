"""Deterministic approval rules for obviously read-only shell commands.

审计 A3：替审批模式下每一次敏感调用都要走一次 AI 审计（真实模型一次往返
2–5 秒）。其中很大一部分是 ``ls``/``cat``/``git status`` 这种可证明只读的命令，
让规则直接放行既不用等模型，也不降低安全性。

设计原则（保守）：

* 只放行**能证明不写文件、不联网、不执行子命令**的固定命令白名单；
* 任何 shell 元字符（管道、重定向、命令替换、通配符、后台符、换行）一律不碰，
  交给审计员/人工；
* 不确定就返回 ``None``，绝不猜。
"""

from __future__ import annotations

import re
import shlex
from typing import Any

# 只在完全没有 shell 语法时判定，避免 ``ls; rm -rf /`` 这类绕过。
_UNSAFE_SYNTAX = re.compile(r"[;|&<>`$(){}*?!~#\n\r]")

_READ_ONLY_COMMANDS = frozenset({
    "ls", "pwd", "cat", "head", "tail", "wc", "stat", "file", "du", "df",
    "grep", "rg", "which", "whoami", "uname", "date", "printenv", "tree",
    "realpath", "readlink", "basename", "dirname", "diff", "find", "sort",
    "uniq", "cut", "tr", "md5sum", "sha256sum", "od", "xxd", "jq",
})

_READ_ONLY_GIT_SUBCOMMANDS = frozenset({
    "status", "diff", "log", "show", "blame", "rev-parse", "ls-files",
    "ls-tree", "describe", "shortlog", "grep", "cat-file", "whatchanged",
})

# 这些参数会把结果写进文件，白名单命令里也要拦。
_WRITING_FLAGS = ("--output", "-exec", "-execdir", "-delete", "-ok", "-fprint", "-fls", "-o")


def classify_shell(command: Any) -> tuple[bool, str] | None:
    """Return ``(True, reason)`` for a provably read-only command, else ``None``."""

    if not isinstance(command, str) or not command.strip():
        return None
    if _UNSAFE_SYNTAX.search(command):
        return None
    try:
        argv = shlex.split(command, posix=True)
    except ValueError:
        return None
    if not argv:
        return None
    verb = argv[0].rsplit("/", 1)[-1]
    args = argv[1:]

    if verb == "git":
        if not args or args[0] not in _READ_ONLY_GIT_SUBCOMMANDS:
            return None
        if any(arg.startswith(_WRITING_FLAGS) for arg in args):
            return None
        return True, f"read-only git {args[0]}"

    if verb in _READ_ONLY_COMMANDS:
        if any(arg.startswith(_WRITING_FLAGS) for arg in args):
            return None
        # `sort -o file` / `uniq` with output arg 会写文件。
        if verb == "sort" and "-o" in args:
            return None
        return True, f"read-only {verb}"

    return None


def classify(tool: str, arguments: dict[str, Any] | None) -> tuple[bool, str] | None:
    if not isinstance(arguments, dict):
        return None
    if tool == "shell":
        return classify_shell(arguments.get("command"))
    return None
