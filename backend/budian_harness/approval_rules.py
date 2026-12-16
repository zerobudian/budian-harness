"""Deterministic approval rules for obviously read-only shell commands.

审计 A3：自动审批模式下每一次敏感调用都要走一次模型裁决（真实模型一次往返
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
# 方括号也是 glob：``.[b]udian-harness`` 可绕开后面的字面密钥路径拦截。
_UNSAFE_SYNTAX = re.compile(r"[;|&<>`$(){}[\]*?!~#\n\r]")

_READ_ONLY_COMMANDS = frozenset({
    "ls", "pwd", "cat", "head", "tail", "wc", "stat", "file", "du", "df",
    "grep", "rg", "which", "whoami", "uname", "date", "tree",
    "realpath", "readlink", "basename", "dirname", "diff", "find", "sort",
    "uniq", "cut", "tr", "md5sum", "sha256sum", "od", "xxd", "jq",
})

_READ_ONLY_GIT_SUBCOMMANDS = frozenset({
    "status", "diff", "log", "show", "blame", "rev-parse", "ls-files",
    "ls-tree", "describe", "shortlog", "grep", "cat-file", "whatchanged",
})

# 这些参数会把结果写进文件，白名单命令里也要拦。
_WRITING_FLAGS = ("--output", "-exec", "-execdir", "-delete", "-ok", "-fprint", "-fls", "-o")

# 审计（2026-12-14）：只按“命令名”放行不够。下列参数仍能写文件、改系统时钟，
# 或让工具执行任意子命令——白名单里必须逐个命令按 argv 拦掉。
_DENY_FLAGS: dict[str, tuple[str, ...]] = {
    "date": ("-s", "--set"),
    "rg": ("--pre", "--pre-glob", "--search-zip"),
    "sort": ("-o", "--output", "--compress-program"),
    "find": ("-exec", "-execdir", "-ok", "-okdir", "-delete", "-fprint", "-fprintf", "-fls"),
    "git": ("-O", "--open-files-in-pager", "--paginate", "--ext-diff", "--textconv", "--filters"),
    "xxd": ("--revert",),
    "file": ("--compile",),
}

# 短参数可以合写（-sz、-ro），按包含判定。
_DENY_BUNDLE: dict[str, str] = {"date": "s", "rg": "z", "sort": "o", "xxd": "rR", "file": "C"}

# 带值的参数：数位置参数时它们后面的值不算位置参数。
_VALUE_FLAGS: dict[str, frozenset[str]] = {
    "date": frozenset({"-d", "--date", "-f", "--file", "-r", "--reference"}),
    "uniq": frozenset({"-f", "--skip-fields", "-s", "--skip-chars", "-w", "--check-chars"}),
    "sort": frozenset({"-k", "--key", "-t", "--field-separator", "-T", "--temporary-directory",
                       "-S", "--buffer-size", "--parallel"}),
    "rg": frozenset({"-e", "--regexp", "-f", "--file", "-g", "--glob", "-t", "--type",
                     "-T", "--type-not", "-A", "-B", "-C", "-m", "--max-count", "--color",
                     "--context", "--replace", "-r", "--max-depth", "--threads", "-j"}),
    "xxd": frozenset({"-c", "--cols", "-g", "--groupsize", "-l", "--len", "-o", "--offset",
                      "-s", "--seek", "-n", "--name"}),
}

# 位置参数上限：uniq 的第二个位置参数是输出文件；date 的位置参数会改系统时间。
# xxd 的第二个位置参数是输出文件。
_POSITIONAL_LIMITS: dict[str, int] = {"uniq": 1, "date": 0, "xxd": 1}

# 应用自己的密钥/状态目录：任何命令都不该被“只读”规则自动放行。
_SECRET_MARKERS = (
    "secrets.json",
    "/.budian-harness/",
    ".budian-harness",
    "harness.sqlite3",
    "/settings.json",
)

_PSEUDO_FS_ROOTS = ("/proc", "/sys", "/dev")


def _mentions_pseudo_fs(text: str) -> bool:
    lowered = text.lower()
    return any(
        re.search(r"(?<![\w.])" + re.escape(root) + r"(?=/|\b)", lowered) is not None
        for root in _PSEUDO_FS_ROOTS
    )


def _positionals(verb: str, args: list[str]) -> list[str]:
    """Positional operands, skipping options and the values of value-taking flags."""

    value_flags = _VALUE_FLAGS.get(verb, frozenset())
    out: list[str] = []
    index = 0
    while index < len(args):
        arg = args[index]
        if arg == "--":
            out.extend(args[index + 1:])
            break
        if arg.startswith("-") and arg != "-":
            name = arg.split("=", 1)[0]
            if name in value_flags and "=" not in arg:
                index += 1
            index += 1
            continue
        out.append(arg)
        index += 1
    return out


def _denied_by_argv(verb: str, args: list[str]) -> bool:
    for arg in args:
        for prefix in _DENY_FLAGS.get(verb, ()):
            if arg == prefix or arg.startswith(prefix + "="):
                return True
        if verb == "git" and arg.startswith("-O"):
            # -O 可粘连分页器名：`git grep -Oless`、`git log -O/tmp/x`。
            return True
        if arg.startswith("-") and not arg.startswith("--") and len(arg) > 1:
            letters = _DENY_BUNDLE.get(verb)
            if letters and any(letter in arg[1:] for letter in letters):
                return True
    limit = _POSITIONAL_LIMITS.get(verb)
    if limit is not None:
        operands = _positionals(verb, args)
        if verb == "date":
            # `date +%s` 只是格式化，安全；其余位置参数都是“设置时间”的操作数。
            operands = [item for item in operands if not item.startswith("+")]
        if len(operands) > limit:
            return True
    return False


def _touches_secrets(command: str, argv: list[str]) -> bool:
    lowered = command.lower()
    if any(marker in lowered for marker in _SECRET_MARKERS):
        return True
    if any(marker.strip("/") in arg.lower() for arg in argv for marker in _SECRET_MARKERS):
        return True
    return _mentions_pseudo_fs(command) or any(_mentions_pseudo_fs(arg) for arg in argv)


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

    if _touches_secrets(command, argv):
        return None

    if verb == "git":
        if not args or args[0] not in _READ_ONLY_GIT_SUBCOMMANDS:
            return None
        if any(arg.startswith(_WRITING_FLAGS) for arg in args):
            return None
        if _denied_by_argv(verb, args):
            return None
        return True, f"read-only git {args[0]}"

    if verb in _READ_ONLY_COMMANDS:
        if any(arg.startswith(_WRITING_FLAGS) for arg in args):
            return None
        if _denied_by_argv(verb, args):
            return None
        return True, f"read-only {verb}"

    return None


def classify(tool: str, arguments: dict[str, Any] | None) -> tuple[bool, str] | None:
    if not isinstance(arguments, dict):
        return None
    if tool == "shell":
        return classify_shell(arguments.get("command"))
    return None
