"""Path visibility rules shared by file tools and HTTP preview endpoints.

The app data directory contains credentials and settings, so it is not ordinary
workspace content. Two subtrees are intentionally readable by agents and the
preview API: user uploads and externalized tool output. Everything else under
the data directory stays private; write tools never get an exception.
"""

from __future__ import annotations

import re
from pathlib import Path

PSEUDO_FS_ROOTS = frozenset({"proc", "sys", "dev"})
DATA_READ_SUBDIRS = ("uploads", "tool-outputs")

AnyPath = str | Path


def _collapse_leading_slashes(path: AnyPath) -> Path:
    """Treat ``//x`` as ``/x`` for policy checks (POSIX may preserve ``//``)."""

    target = Path(path)
    text = str(target)
    if text.startswith("//"):
        return Path("/" + text.lstrip("/"))
    return target


def _resolve(path: AnyPath) -> Path:
    try:
        return Path(path).expanduser().resolve()
    except (OSError, RuntimeError, ValueError):
        return Path(path)


def _is_pseudo_fs_resolved(target: Path) -> bool:
    parts = _collapse_leading_slashes(target).parts
    return len(parts) > 1 and parts[0] == "/" and parts[1] in PSEUDO_FS_ROOTS


def is_pseudo_fs_resolved(target: Path) -> bool:
    """Resolved-path variant of :func:`is_pseudo_fs` (no extra syscalls)."""

    return _is_pseudo_fs_resolved(target)


def is_pseudo_fs(path: AnyPath) -> bool:
    """True for paths on /proc, /sys or /dev (including their contents)."""

    return _is_pseudo_fs_resolved(_resolve(path))


def _is_under_resolved(target: Path, base: Path) -> bool:
    target = _collapse_leading_slashes(target)
    base = _collapse_leading_slashes(base)
    return target == base or base in target.parents


def _in_data_read_dir_resolved(target: Path, base: Path) -> bool:
    for name in DATA_READ_SUBDIRS:
        try:
            sub = (base / name).resolve()
        except (OSError, RuntimeError, ValueError):
            continue
        if _is_under_resolved(target, sub):
            return True
    return False


def is_under_data_dir(path: AnyPath, data_dir: AnyPath) -> bool:
    base = _resolve(data_dir)
    target = _resolve(path)
    return _is_under_resolved(target, base)


def is_in_data_read_dir_resolved(target: Path, base: Path) -> bool:
    """Resolved-path variant of :func:`is_in_data_read_dir`."""

    return _in_data_read_dir_resolved(target, base)


def is_in_data_read_dir(path: AnyPath, data_dir: AnyPath) -> bool:
    """True only for paths inside the explicitly readable data subdirectories."""

    return _in_data_read_dir_resolved(_resolve(path), _resolve(data_dir))


# ---------------------------------------------------------------------------
# 审批策略：敏感凭据路径与工作区外读取
#
# 工具层的 _denied_path 只做硬拒绝（应用数据目录、伪文件系统）。凭据位置和
# 工作区外路径不能“因为 read_file/glob 声明只读就静默放行”，但用户明确批准
# 后仍应可读，所以分类放在这里，由 permissions.PermissionManager 转成人工审批。
# ---------------------------------------------------------------------------

# 目录名本身就是凭据容器的位置（出现在路径任意层级都算）。
_CREDENTIAL_DIR_PARTS = frozenset({
    ".ssh",
    ".aws",
    ".azure",
    ".gnupg",
    ".kube",
    ".docker",
    ".password-store",
})

# 家目录/系统里常见的凭据子树（按连续路径段匹配，大小写不敏感）。
_CREDENTIAL_PATH_SEQUENCES: tuple[tuple[str, ...], ...] = (
    (".config", "gcloud"),
    (".config", "gh"),
    (".config", "hub"),
    (".config", "azure"),
    (".config", "op"),
    (".config", "rclone"),
    (".config", "containers"),
    (".config", "google-chrome"),
    (".config", "chromium"),
    (".config", "bravesoftware"),
    (".config", "microsoft-edge"),
    (".config", "git", "credentials"),
    (".local", "share", "keyrings"),
    (".mozilla",),
    ("library", "application support", "google", "chrome"),
    ("library", "application support", "firefox"),
    ("library", "application support", "bravesoftware"),
    ("library", "application support", "microsoft edge"),
    ("library", "keychains"),
    ("library", "cookies"),
)

# System credential stores: never auto-allow via the read-only shell whitelist
# or treat as ordinary readable files without an explicit human approval.
SYSTEM_SENSITIVE_PATHS = frozenset({
    "/etc/shadow",
    "/etc/gshadow",
    "/etc/sudoers",
    "/etc/security/opasswd",
})
SYSTEM_SENSITIVE_PREFIXES = ("/etc/sudoers.d/",)

_CREDENTIAL_BASENAMES = frozenset({
    ".netrc",
    "_netrc",
    ".npmrc",
    ".pypirc",
    ".git-credentials",
    ".dockercfg",
    ".dockerconfigjson",
    ".authinfo",
    ".authinfo.gpg",
    "id_rsa",
    "id_dsa",
    "id_ecdsa",
    "id_ed25519",
    "id_ecdsa_sk",
    "id_ed25519_sk",
    "credentials",
    "credentials.json",
    "credentials.toml",
    "credentials.yaml",
    "credentials.yml",
    "secrets.json",
    "secrets.yaml",
    "secrets.yml",
    "secrets.toml",
    "token",
    "token.json",
    "token.txt",
    "access_token",
    "auth.json",
    "cookies.sqlite",
    "logins.json",
    "key4.db",
    "login data",
    "service-account.json",
    "service_account.json",
    "client_secret.json",
    "client-secret.json",
    "application_default_credentials.json",
    "gcloud-credentials.json",
})

_CREDENTIAL_SUFFIXES = frozenset({
    ".pem",
    ".key",
    ".p12",
    ".pfx",
    ".jks",
    ".keystore",
    ".ppk",
    ".kdbx",
})

_GENERIC_CREDENTIAL_NAME = re.compile(
    r"(?:^|[._-])(secret|secrets|credential|credentials|token|tokens|"
    r"apikey|api[_-]?key|private[_-]?key|passwd|password)(?:[._-]|$)"
)

# 普通源码文件名里出现 secret/token 等词（如 secrets.py、tokenizer.ts）不算
# 凭据文件，避免正常工区源码读取被误报成敏感。
_CODE_SUFFIXES = frozenset({
    ".py", ".pyi", ".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx", ".go",
    ".rs", ".java", ".kt", ".kts", ".c", ".h", ".cc", ".cpp", ".cxx",
    ".hpp", ".cs", ".rb", ".php", ".swift", ".scala", ".sh", ".bash",
    ".zsh", ".fish", ".sql", ".html", ".htm", ".css", ".scss", ".sass",
    ".less", ".md", ".markdown", ".rst", ".vue", ".svelte", ".lua",
})

_ENV_EXAMPLE_SUFFIXES = frozenset({".example", ".sample", ".template", ".dist"})


def _contains_sequence(parts: tuple[str, ...], sequence: tuple[str, ...]) -> bool:
    width = len(sequence)
    if width == 0 or width > len(parts):
        return False
    for index in range(len(parts) - width + 1):
        if parts[index:index + width] == sequence:
            return True
    return False


def is_credential_path_resolved(target: Path, *, home: Path | None = None) -> bool:
    """Policy check for an already canonical target path (and resolved home)."""

    target = _collapse_leading_slashes(target)
    normalized = str(target)
    if normalized in SYSTEM_SENSITIVE_PATHS or any(
        normalized.startswith(prefix) for prefix in SYSTEM_SENSITIVE_PREFIXES
    ):
        return True
    parts = tuple(part.lower() for part in target.parts)
    if any(part in _CREDENTIAL_DIR_PARTS for part in parts):
        return True
    if any(_contains_sequence(parts, sequence) for sequence in _CREDENTIAL_PATH_SEQUENCES):
        return True

    name = target.name
    lowered = name.lower()
    if lowered in _CREDENTIAL_BASENAMES:
        return True
    if lowered.startswith(".env") and not any(
        lowered.endswith(suffix) for suffix in _ENV_EXAMPLE_SUFFIXES
    ):
        return True
    suffix = target.suffix.lower()
    if suffix in _CREDENTIAL_SUFFIXES:
        return True
    if suffix not in _CODE_SUFFIXES and _GENERIC_CREDENTIAL_NAME.search(lowered):
        return True
    if lowered.endswith("_rsa") or lowered.endswith("_ed25519"):
        return True

    # 家目录本身是凭据目录下的精确文件（例如 ~/.config/gcloud/... 已由序列覆盖；
    # 这里补查外部传入的自定义 home，防止测试/嵌入方使用非标准 HOME）。
    if home is not None:
        try:
            rel = target.relative_to(home)
            rel_parts = tuple(part.lower() for part in rel.parts)
            if any(part in _CREDENTIAL_DIR_PARTS for part in rel_parts):
                return True
            if any(_contains_sequence(rel_parts, seq) for seq in _CREDENTIAL_PATH_SEQUENCES):
                return True
        except (OSError, RuntimeError, ValueError):
            pass
    return False


def is_credential_path(path: AnyPath, *, home: AnyPath | None = None) -> bool:
    """True for credential stores, key material and token/secret files.

    判定按路径而不是“当前工作区是否可读”：即使用户把 ``.ssh`` 或 ``.env``
    放在工作区里，读取它也需要显式审批。``home`` 可注入便于测试，默认使用
    当前 ``HOME``。
    """

    target = _resolve(path)
    home_resolved = _resolve(home) if home is not None else None
    return is_credential_path_resolved(target, home=home_resolved)


def read_access_reason_resolved(
    target: Path,
    *,
    workspace: Path | None = None,
    home: Path | None = None,
) -> str | None:
    """Same policy as :func:`read_access_reason` for canonical inputs.

    ``target``, ``workspace`` and ``home`` must already be resolved; callers
    that resolve the target once (tool approval checks) avoid repeating
    ``realpath`` syscalls while keeping identical decisions.
    """

    if _is_pseudo_fs_resolved(target):
        return f"拒绝访问伪文件系统：{target}"

    outside = False
    if workspace is not None:
        outside = not _is_under_resolved(target, workspace)

    if is_credential_path_resolved(target, home=home):
        scope = "工作区外" if outside else "工作区内"
        return f"敏感凭据路径（{scope}）：{target}"
    if outside:
        return f"读取工作区外路径：{target}"
    return None


def read_access_reason(
    path: AnyPath,
    *,
    workspace: AnyPath | None = None,
    home: AnyPath | None = None,
) -> str | None:
    """Reason a read/search target needs explicit approval; ``None`` if safe.

    正常工区内的普通文件返回 ``None``（保持只读工具免审批）。以下情况返回
    可读原因，调用方应转人工审批：

    * 伪文件系统（/proc、/sys、/dev）；
    * 凭据位置、密钥/令牌/secret 文件（即使位于工区内）；
    * 解析后落在工作区之外的任何路径（包括通过 ``..`` 或符号链接逃逸）。
    """

    return read_access_reason_resolved(
        _resolve(path),
        workspace=_resolve(workspace) if workspace is not None else None,
        home=_resolve(home) if home is not None else None,
    )
