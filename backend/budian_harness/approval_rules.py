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

import os
import re
import shlex
from pathlib import Path
from typing import Any

from .path_policy import read_access_reason_resolved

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

# Git 处理仓库/全局配置时可能触发外部程序的键/环境变量。只读子命令也可能
# 触发 fsmonitor、textconv、external diff 或 filter；发现风险就拒绝自动放行，
# 交给人工审批（不尝试在判定层改写用户的命令）。
_GIT_RISKY_ENV = frozenset({
    "GIT_EXTERNAL_DIFF",
    "GIT_CONFIG_PARAMETERS",
    "GIT_CONFIG_COUNT",
    "GIT_CONFIG_GLOBAL",
    "GIT_CONFIG_SYSTEM",
    "GIT_DIR",
    "GIT_WORK_TREE",
    "GIT_COMMON_DIR",
    "GIT_OBJECT_DIRECTORY",
    "GIT_ALTERNATE_OBJECT_DIRECTORIES",
    "GIT_INDEX_FILE",
})

_GIT_RISKY_CONFIG_KEYS = frozenset({
    "diff.external",
    "core.fsmonitor",
    "core.fsmonitorhookversion",
    "core.hookspath",
})

# gpg.*.program 一类的签名辅助程序配置：git log/show --show-signature（以及
# log.showSignature=true 时的普通 git log）会按配置执行这些程序。
_GIT_RISKY_CONFIG_SUFFIXES = (".program",)

# `git lfs install` writes these exact global filter commands. They are
# ubiquitous on developer machines and GitHub-hosted runners; any different
# filter command (including overrides under the lfs section) stays risky.
_GIT_STANDARD_FILTER_COMMANDS = {
    "filter.lfs.clean": "git-lfs clean -- %f",
    "filter.lfs.smudge": "git-lfs smudge -- %f",
    "filter.lfs.process": "git-lfs filter-process",
}

_GIT_FALSE_VALUES = frozenset({"", "false", "no", "off", "0"})

_SECTION_RE = re.compile(
    r'^\s*\[([A-Za-z0-9.-]+)(?:\s+"((?:[^"\\]|\\.)*)")?\]\s*(?:[#;].*)?$'
)
_KEY_RE = re.compile(r"^\s*([A-Za-z][A-Za-z0-9-]*)\s*(?:=\s*(.*))?$")

# 这些选项的值是模式/数字，不是文件路径；检查只读 shell 的路径策略时跳过，
# 避免把 grep 的正则或 sort 的键误判成工作区外文件。
_NON_PATH_VALUE_FLAGS: dict[str, frozenset[str]] = {
    "date": frozenset({"-d", "--date"}),
    "grep": frozenset({
        "-e", "--regexp", "-m", "--max-count", "-A", "-B", "-C",
        "--context", "--color", "--colour",
    }),
    "rg": frozenset({
        "-e", "--regexp", "-g", "--glob", "-t", "--type", "-T",
        "--type-not", "-A", "-B", "-C", "-m", "--max-count", "--color",
        "--context", "--replace", "--max-depth", "--threads", "-j",
    }),
    "uniq": frozenset({
        "-f", "--skip-fields", "-s", "--skip-chars", "-w", "--check-chars",
    }),
    "sort": frozenset({
        "-k", "--key", "-t", "--field-separator", "-S", "--buffer-size",
        "--parallel",
    }),
    "xxd": frozenset({
        "-c", "--cols", "-g", "--groupsize", "-l", "--len", "-o", "--offset",
        "-n", "--name",
    }),
}

_PATTERN_COMMANDS = frozenset({"grep", "rg"})

_RAW_PATH_RE = re.compile(
    r"""(?:~[^\s"'`|;&<>()]*|/[^\s"'`|;&<>()]+|"""
    r"""(?:[A-Za-z0-9_.-]+/)+[^\s"'`|;&<>()]*|\.[A-Za-z0-9_.-]+)"""
)

_TRUSTED_BIN_DIRS = ("/bin", "/usr/bin", "/sbin", "/usr/sbin")


def _is_under_dir(path: str, directory: str) -> bool:
    return path == directory or path.startswith(directory.rstrip("/") + "/")


def _trusted_system_executable(program: str) -> bool:
    """Whether a path-qualified argv[0] is a real executable in a system bin dir.

    只按 basename 信任 argv[0] 会让 ``./ls``、``/tmp/cat`` 伪装成白名单里的只读
    命令。带路径的程序必须解析到可信系统目录里真实可执行的文件；bare command
    name（不含 ``/``）仍由 shell 通过 PATH 解析，保持原先的白名单语义。
    """

    if not program.startswith("/"):
        return False
    try:
        normalized = os.path.normpath(program)
    except (OSError, ValueError):
        return False
    if not any(_is_under_dir(normalized, root) for root in _TRUSTED_BIN_DIRS):
        return False
    try:
        real = os.path.realpath(normalized)
    except (OSError, ValueError):
        return False
    resolved_roots: list[str] = []
    for root in _TRUSTED_BIN_DIRS:
        try:
            resolved_roots.append(os.path.realpath(root))
        except (OSError, ValueError):
            resolved_roots.append(root)
    if not any(_is_under_dir(real, root) for root in resolved_roots):
        return False
    try:
        if not os.path.isfile(real):
            return False
        return os.access(real, os.X_OK) and os.access(normalized, os.X_OK)
    except OSError:
        return False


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


def _matches_sensitive_option(arg: str, options: tuple[str, ...]) -> bool:
    """Whether ``arg`` names (or is an unambiguous prefix of) a denied option.

    GNU long options accept unambiguous abbreviations and ``--opt=value``;
    checking only the full spelling lets ``date --se=...`` or
    ``sort --out=...`` slip through. For long options compare the name before
    ``=`` with every sensitive long option. Short options keep the historical
    exact/prefix behavior (including bundled flags such as ``-ofile``).
    """

    if arg.startswith("--"):
        name = arg.split("=", 1)[0]
        if len(name) <= 2:
            return False
        for option in options:
            if not option.startswith("--"):
                continue
            if name == option or option.startswith(name):
                return True
        return False
    if not arg.startswith("-"):
        return False
    for option in options:
        if not option.startswith("--") and arg.startswith(option):
            return True
    return False


def _denied_by_argv(verb: str, args: list[str]) -> bool:
    options = tuple(_DENY_FLAGS.get(verb, ())) + _WRITING_FLAGS
    for arg in args:
        if _matches_sensitive_option(arg, options):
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


def _parse_shell(command: Any) -> tuple[list[str], str, list[str]] | None:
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
    if "/" in argv[0] and not _trusted_system_executable(argv[0]):
        return None
    verb = argv[0].rsplit("/", 1)[-1]
    return argv, verb, argv[1:]


def _workspace_base(workspace: Any) -> Path:
    try:
        raw = Path(workspace).expanduser() if workspace is not None else Path.cwd()
        return raw.resolve()
    except (OSError, RuntimeError, ValueError):
        try:
            return Path(workspace).expanduser() if workspace is not None else Path.cwd()
        except (OSError, RuntimeError, ValueError):
            return Path.cwd()


def _looks_like_path(text: str) -> bool:
    return (
        text.startswith(("/", "~", "."))
        or "/" in text
        or "." in text
    )


def _add_assignment_candidates(
    out: list[tuple[str, bool]], raw: str, require_exists: bool,
) -> None:
    out.append((raw, require_exists))
    if "=" not in raw or raw.startswith("-"):
        return
    left, right = raw.split("=", 1)
    if right and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", left):
        out.append((right, require_exists))


def _path_argument_candidates(
    verb: str, args: list[str],
) -> list[tuple[str, bool]]:
    """Extract operands and file-valued option arguments from read-only argv.

    审计 H4/M8：以前只检查“看起来像路径”的裸参数，既漏掉 `cat keyfile`
    和 `date -fkeyfile`，也不检查工作区边界。这里按命令解析参数角色：
    位置操作数、文件型选项值（含 `-fvalue` / `--opt=value` 粘连形式）都
    参与路径策略；grep/rg 的搜索模式不是路径。纯裸词只有实际存在时才检查，
    避免把 echo/正则模式的普通词当成文件。
    """

    values = _VALUE_FLAGS.get(verb, frozenset())
    non_path = _NON_PATH_VALUE_FLAGS.get(verb, frozenset())
    is_pattern_cmd = verb in _PATTERN_COMMANDS
    out: list[tuple[str, bool]] = []
    pattern_from_option = False
    positions = 0
    end_options = False
    index = 0

    def add(raw: str) -> None:
        if not raw or raw in {"-", "--"}:
            return
        require_exists = not _looks_like_path(raw)
        _add_assignment_candidates(out, raw, require_exists)

    while index < len(args):
        arg = args[index]
        if not end_options and arg == "--":
            end_options = True
            index += 1
            continue
        if not end_options and arg.startswith("--"):
            name, sep, value = arg.partition("=")
            if is_pattern_cmd and name == "--regexp":
                pattern_from_option = True
                if not sep and index + 1 < len(args):
                    index += 1
                index += 1
                continue
            if name in values and name not in non_path:
                if sep:
                    if value:
                        add(value)
                elif index + 1 < len(args):
                    index += 1
                    add(args[index])
            elif sep and value:
                # 未知长选项的附着值仍可能是路径。
                add(value)
            index += 1
            continue
        if not end_options and arg.startswith("-") and arg != "-":
            if is_pattern_cmd and arg.startswith("-e") and not arg.startswith("--"):
                pattern_from_option = True
                if arg == "-e" and index + 1 < len(args):
                    index += 1
                index += 1
                continue
            matched = False
            for flag in values:
                if flag.startswith("--"):
                    continue
                if arg == flag:
                    matched = True
                    if index + 1 < len(args):
                        index += 1
                        if flag not in non_path:
                            add(args[index])
                    break
                if arg.startswith(flag) and len(arg) > len(flag):
                    matched = True
                    value = arg[len(flag):].lstrip("=")
                    if value and flag not in non_path:
                        add(value)
                    break
            if matched:
                index += 1
                continue
            # 通用粘连路径：-f/etc/shadow、-I~/.ssh、--opt=/path 等。
            tail = arg[2:] if len(arg) > 2 and not arg.startswith("--") else ""
            start = None
            for offset in range(1, len(arg)):
                if arg[offset] in "/~":
                    start = offset
                    break
            if start is not None:
                add(arg[start:])
            elif "=" in arg and arg.startswith("--"):
                value = arg.split("=", 1)[1]
                if value:
                    add(value)
            elif tail and _looks_like_path(tail):
                add(tail)
            index += 1
            continue
        positions += 1
        if is_pattern_cmd and positions == 1 and not pattern_from_option:
            index += 1
            continue
        add(arg)
        index += 1
    return out


def _path_policy_reason(
    raw: str, base: Path, *, require_exists: bool,
) -> str | None:
    text = raw.strip()
    if not text or text in {"-", "--"}:
        return None
    try:
        expanded = os.path.expanduser(text)
        candidate = Path(expanded)
        if not candidate.is_absolute():
            candidate = base / candidate
            if require_exists:
                try:
                    os.lstat(candidate)
                except OSError:
                    return None
        target = candidate.resolve(strict=False)
    except (OSError, RuntimeError, ValueError):
        return f"无法验证路径：{raw}"
    reason = read_access_reason_resolved(target, workspace=base)
    if reason:
        return f"{reason}（参数：{raw}）"
    return None


def _credential_access_reason(argv: list[str], workspace: Any = None) -> str | None:
    """Detect operands/option values naming credential, pseudo-fs or outside paths."""

    if not argv:
        return None
    base = _workspace_base(workspace)
    verb = argv[0].rsplit("/", 1)[-1]
    seen: set[str] = set()
    for raw, require_exists in _path_argument_candidates(verb, argv[1:]):
        if raw in seen:
            continue
        seen.add(raw)
        reason = _path_policy_reason(raw, base, require_exists=require_exists)
        if reason:
            return reason
    return None


def _raw_command_credential_reason(
    command: Any, workspace: Any = None,
) -> str | None:
    """Conservative path scan for shell text that cannot be parsed (M4).

    `~`、`$HOME`、管道和命令替换都会让 ``_parse_shell`` 返回 None；以前这时
    动态敏感原因直接丢失，开启自动审批裁决员时可能被降级放行。这里对原始
    文本里的路径片段做同样的凭据/工作区/伪文件系统检查。
    """

    if not isinstance(command, str) or not command.strip():
        return None
    base = _workspace_base(workspace)
    home = os.path.expanduser("~")
    views = [command]
    expanded = re.sub(
        r"\$\{HOME\}|\$HOME(?![A-Za-z0-9_])",
        lambda _match: home,
        command,
    )
    if expanded != command:
        views.append(expanded)
    seen: set[str] = set()
    for view in views:
        for match in _RAW_PATH_RE.finditer(view):
            raw = match.group(0).strip("\"'`").rstrip(".,;:)]}")
            if not raw or raw in seen:
                continue
            seen.add(raw)
            reason = _path_policy_reason(raw, base, require_exists=False)
            if reason:
                return f"无法完整解析的 shell 命令包含敏感路径：{reason}"
    return None


def _git_env_risk() -> str | None:
    for key, value in os.environ.items():
        upper = key.upper()
        if upper not in _GIT_RISKY_ENV and not upper.startswith("GIT_CONFIG_KEY_"):
            continue
        if upper == "GIT_CONFIG_COUNT" and value.strip() in {"", "0"}:
            continue
        if value.strip():
            return f"环境变量 {key}"
    return None


def _find_git_dir(base: Path) -> Path | None:
    try:
        current = base.resolve()
    except (OSError, RuntimeError, ValueError):
        current = base.absolute()
    for directory in (current, *current.parents):
        dotgit = directory / ".git"
        try:
            if dotgit.is_dir():
                return dotgit
            if dotgit.is_file():
                for line in dotgit.read_text(encoding="utf-8", errors="replace").splitlines():
                    if line.lower().startswith("gitdir:"):
                        raw = line.split(":", 1)[1].strip()
                        if not raw:
                            return None
                        path = Path(os.path.expanduser(raw))
                        if not path.is_absolute():
                            path = directory / path
                        return path.resolve(strict=False)
        except (OSError, RuntimeError, ValueError):
            return dotgit
    return None


def _config_value(raw: str | None) -> str:
    if raw is None:
        return ""
    text = raw.strip()
    if not text:
        return ""
    try:
        parts = shlex.split(text, comments=True, posix=True)
    except ValueError:
        parts = [text]
    return " ".join(parts).strip()


def _read_git_config(
    path: Path,
    *,
    seen: set[Path],
    depth: int,
) -> tuple[list[tuple[str, str]], str | None]:
    try:
        resolved = path.resolve(strict=False)
    except (OSError, RuntimeError, ValueError):
        resolved = path.absolute()
    if depth > 8:
        return [], "git 配置 include 嵌套过深"
    if resolved in seen:
        return [], "git 配置 include 循环"
    try:
        text = resolved.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return [], None
    # Git ignores a leading UTF-8 BOM; the old parser treated the first
    # ``[core]`` header as unknown and silently dropped every key in it
    # (including fsmonitor).  Strip it before splitting lines.
    text = text.lstrip("\ufeff")
    seen.add(resolved)
    entries: list[tuple[str, str]] = []
    section = ""
    section_sub = ""
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.lstrip().startswith(("#", ";")):
            continue
        match = _SECTION_RE.match(raw_line)
        if match:
            section = match.group(1).lower()
            section_sub = (match.group(2) or "").replace('\\"', '"').replace("\\\\", "\\").lower()
            continue
        match = _KEY_RE.match(raw_line)
        if not match or not section:
            # 非空但无法解析的行（例如损坏配置、异常续行）不能静默跳过：
            # fail-closed，交给人工审批，而不是把整段配置当成安全。
            return entries, f"git 配置无法解析：{line[:120]}"
        key = match.group(1).lower()
        value = _config_value(match.group(2))
        if section_sub:
            full_key = f"{section}.{section_sub}.{key}"
        else:
            full_key = f"{section}.{key}"
        entries.append((full_key, value))
        if (section == "include" and key == "path") or (
            section.startswith("includeif") and key == "path"
        ) and value:
            include_path = Path(os.path.expanduser(value))
            if not include_path.is_absolute():
                include_path = resolved.parent / include_path
            included, risk = _read_git_config(
                include_path, seen=seen, depth=depth + 1,
            )
            if risk:
                return entries + included, risk
            entries.extend(included)
    return entries, None


def _git_config_risk(entries: list[tuple[str, str]]) -> str | None:
    for key, value in entries:
        lowered = value.strip().lower()
        if key in _GIT_RISKY_CONFIG_KEYS:
            if key == "core.fsmonitor" and lowered in _GIT_FALSE_VALUES:
                continue
            if key in {"diff.external", "core.hookspath"} and not value.strip():
                continue
            if key == "core.fsmonitorhookversion":
                continue
            return f"git 风险配置 {key}"
        if (
            (key == "gpg.program" or key.startswith("gpg."))
            and key.endswith(_GIT_RISKY_CONFIG_SUFFIXES)
            and value.strip()
        ):
            # H3: gpg.*.program / gpg.program 会在 --show-signature 或
            # log.showSignature=true 时执行配置的程序。
            return f"git 风险配置 {key}"
        if key.startswith("diff.") and key.endswith((".textconv", ".command")) and value.strip():
            return f"git 风险配置 {key}"
        if (
            key.startswith("filter.")
            and key.endswith((".clean", ".smudge", ".process"))
            and value.strip()
        ):
            if _GIT_STANDARD_FILTER_COMMANDS.get(key) == " ".join(value.split()):
                continue
            return f"git 风险配置 {key}"
    return None


def _git_repo_risk(workspace: Any = None) -> str | None:
    env_risk = _git_env_risk()
    if env_risk:
        return env_risk
    try:
        base = Path(workspace).expanduser() if workspace is not None else Path.cwd()
    except (OSError, RuntimeError, ValueError):
        base = Path.cwd()
    config_paths: list[Path] = []
    git_dir = _find_git_dir(base)
    if git_dir is not None:
        config_paths.extend([git_dir / "config", git_dir / "config.worktree"])
    home = Path(os.path.expanduser("~"))
    xdg = os.environ.get("XDG_CONFIG_HOME")
    xdg_base = Path(xdg).expanduser() if xdg else home / ".config"
    config_paths.extend([xdg_base / "git" / "config", home / ".gitconfig"])
    if not os.environ.get("GIT_CONFIG_NOSYSTEM", "").strip():
        config_paths.append(Path("/etc/gitconfig"))
    seen: set[Path] = set()
    entries: list[tuple[str, str]] = []
    for path in config_paths:
        try:
            if not path.is_file():
                continue
        except OSError:
            continue
        parsed, risk = _read_git_config(path, seen=seen, depth=0)
        entries.extend(parsed)
        if risk:
            return risk
    return _git_config_risk(entries)


def shell_explicit_approval_reason(command: Any, workspace: Any = None) -> str | None:
    """Why a shell command must be explicitly approved rather than auto/ruled.

    Only returns a reason for security-relevant cases (credential paths, risky
    git repo/config/env).  Ordinary non-whitelisted commands return ``None`` so
    the existing auditor/human flow is unchanged.
    """

    parsed = _parse_shell(command)
    if parsed is None:
        return _raw_command_credential_reason(command, workspace)
    argv, verb, args = parsed
    credential_reason = _credential_access_reason(argv, workspace)
    if credential_reason:
        return credential_reason
    if verb == "git" and args and args[0] in _READ_ONLY_GIT_SUBCOMMANDS:
        return _git_repo_risk(workspace)
    return None


def classify_shell(command: Any, workspace: Any = None) -> tuple[bool, str] | None:
    """Return ``(True, reason)`` for a provably read-only command, else ``None``."""

    parsed = _parse_shell(command)
    if parsed is None:
        return None
    argv, verb, args = parsed

    if _touches_secrets(command, argv):
        return None
    if _credential_access_reason(argv, workspace):
        return None

    if verb == "git":
        if not args or args[0] not in _READ_ONLY_GIT_SUBCOMMANDS:
            return None
        if _denied_by_argv(verb, args):
            return None
        if _git_repo_risk(workspace):
            return None
        return True, f"read-only git {args[0]}"

    if verb in _READ_ONLY_COMMANDS:
        if _denied_by_argv(verb, args):
            return None
        return True, f"read-only {verb}"

    return None


def classify(
    tool: str,
    arguments: dict[str, Any] | None,
    workspace: Any = None,
) -> tuple[bool, str] | None:
    if not isinstance(arguments, dict):
        return None
    if tool == "shell":
        return classify_shell(arguments.get("command"), workspace=workspace)
    return None
