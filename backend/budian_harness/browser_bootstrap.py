"""Install and locate the native ``agent-browser`` CLI.

The browser tool needs the CLI executable, not a global npm installation.  A
source checkout gets it on the first ``start.sh`` run; a packaged desktop
sidecar gets it from the build script.  Both paths use this module so the
pinned version and platform binary lookup cannot drift apart.
"""

from __future__ import annotations

import argparse
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path

AGENT_BROWSER_PACKAGE = "agent-browser"
# Keep in sync with third_party/agent-browser/package.json (covered by tests).
AGENT_BROWSER_VERSION = "0.45.0"
TOOLS_DIR_ENV = "BUDIAN_BROWSER_TOOLS_DIR"
INSTALL_TIMEOUT_SECONDS = 300
MAX_ERROR_CHARS = 2000


class BrowserCliError(RuntimeError):
    """The managed CLI could not be installed or located."""


def tools_dir() -> Path:
    """Directory containing the managed ``node_modules`` tree."""
    configured = os.environ.get(TOOLS_DIR_ENV, "").strip()
    if configured:
        return Path(configured).expanduser()
    return Path.home() / ".budian-harness" / "tools" / "agent-browser"


def _is_executable(path: Path) -> bool:
    try:
        return path.is_file() and (os.name == "nt" or os.access(path, os.X_OK))
    except OSError:
        return False


def _arch_key() -> str | None:
    machine = platform.machine().lower()
    if machine in {"x86_64", "amd64"}:
        return "x64"
    if machine in {"arm64", "aarch64"}:
        return "arm64"
    return None


def _uses_musl_linux() -> bool:
    if platform.system() != "Linux":
        return False
    try:
        libc = (platform.libc_ver()[0] or "").lower()
        if libc == "musl":
            return True
    except Exception:  # pragma: no cover - platform probing must not be fatal
        pass
    try:
        return any(Path("/lib").glob("ld-musl-*.so.1"))
    except OSError:
        return False


def host_binary_names() -> list[str]:
    """Native binary names used inside the npm package's ``bin/`` directory."""
    arch = _arch_key()
    if arch is None:
        return []
    system = platform.system().lower()
    if system == "linux":
        glibc = f"agent-browser-linux-{arch}"
        musl = f"agent-browser-linux-musl-{arch}"
        return [musl, glibc] if _uses_musl_linux() else [glibc, musl]
    if system == "darwin":
        return [f"agent-browser-darwin-{arch}"]
    if system == "windows":
        names = [f"agent-browser-win32-{arch}.exe"]
        if arch == "arm64":
            # Windows ARM64 runs the published x64 binary through emulation.
            names.append("agent-browser-win32-x64.exe")
        return names
    return []


def _platform_package_dirs(tools: Path) -> list[Path]:
    """Optional npm platform packages, most specific first."""
    arch = _arch_key()
    if arch is None:
        return []
    system = platform.system().lower()
    if system == "linux":
        names = [f"cli-linux-{arch}-gnu", f"cli-linux-{arch}-musl"]
        if _uses_musl_linux():
            names.reverse()
    elif system == "darwin":
        names = [f"cli-darwin-{arch}"]
    elif system == "windows":
        names = ["cli-win32-x64-msvc"]
    else:
        return []
    roots = [
        tools / "node_modules" / "@agent-browser",
        tools / "node_modules" / "agent-browser" / "node_modules" / "@agent-browser",
    ]
    return [root / name for root in roots for name in names]


def resolve_managed_cli(tools: Path | None = None) -> Path | None:
    """Return the managed native CLI for this host, or ``None``."""
    root = Path(tools) if tools is not None else tools_dir()
    package_bin = root / "node_modules" / "agent-browser" / "bin"

    for name in host_binary_names():
        candidate = package_bin / name
        if _is_executable(candidate):
            return candidate

    # Installing with scripts disabled still leaves the platform package's
    # binary in node_modules; accept it directly instead of requiring Node at
    # runtime just to run the JS launcher.
    for directory in _platform_package_dirs(root):
        for name in ("agent-browser", "agent-browser.exe"):
            candidate = directory / "bin" / name
            if _is_executable(candidate):
                return candidate
    return None


def _npm_executable() -> str:
    configured = os.environ.get("BUDIAN_NPM", "").strip()
    if configured:
        return configured
    return shutil.which("npm") or ("npm.cmd" if os.name == "nt" else "npm")


def _clip_error(text: str) -> str:
    text = text.strip()
    return text[-MAX_ERROR_CHARS:] if len(text) > MAX_ERROR_CHARS else text


def install_cli(
    tools: Path | None = None, *, timeout: float = INSTALL_TIMEOUT_SECONDS
) -> Path:
    """Install the pinned npm package (if needed) and return its native binary."""
    root = Path(tools) if tools is not None else tools_dir()
    existing = resolve_managed_cli(root)
    if existing is not None:
        return existing

    root.mkdir(parents=True, exist_ok=True)
    npm = _npm_executable()
    spec = f"{AGENT_BROWSER_PACKAGE}@{AGENT_BROWSER_VERSION}"
    command = [
        npm,
        "install",
        "--prefix",
        str(root),
        "--no-audit",
        "--no-fund",
        "--include=optional",
        "--loglevel=error",
        spec,
    ]
    env = os.environ.copy()
    # The browser tool can also download Chrome; CLI installation itself is
    # independent of that setting, but start.sh respects the same opt-out.
    try:
        completed = subprocess.run(
            command,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            env=env,
        )
    except FileNotFoundError as exc:
        raise BrowserCliError(
            f"npm not found while installing {spec}; install Node.js 22+ or set BUDIAN_BROWSER_CLI"
        ) from exc
    except subprocess.TimeoutExpired as exc:
        raise BrowserCliError(
            f"installing {spec} timed out after {int(timeout)}s"
        ) from exc
    except OSError as exc:
        raise BrowserCliError(f"could not run npm: {exc}") from exc

    if completed.returncode != 0:
        detail = _clip_error(completed.stderr or completed.stdout or "")
        message = f"npm install {spec} failed (exit {completed.returncode})"
        raise BrowserCliError(f"{message}: {detail}" if detail else message)

    installed = resolve_managed_cli(root)
    if installed is None:
        target = f"{platform.system()} {platform.machine()}"
        raise BrowserCliError(
            f"npm install {spec} succeeded but no native binary was found for {target}"
        )
    return installed


def _auto_install_enabled() -> bool:
    value = os.environ.get("BUDIAN_BROWSER_AUTO_INSTALL", "").strip().lower()
    return value not in {"0", "false", "no", "off"}


def ensure_cli(tools: Path | None = None, *, auto_install: bool = True) -> Path | None:
    """Return the managed CLI, optionally installing it when absent."""
    existing = resolve_managed_cli(tools)
    if existing is not None or not auto_install:
        return existing
    return install_cli(tools)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m budian_harness.browser_bootstrap",
        description="Prepare the native agent-browser CLI for this machine.",
    )
    parser.add_argument(
        "--install",
        action="store_true",
        help="install the pinned CLI when it is missing (respects BUDIAN_BROWSER_AUTO_INSTALL)",
    )
    parser.add_argument(
        "--print-path",
        action="store_true",
        help="print only the CLI path on stdout (for build scripts)",
    )
    args = parser.parse_args(argv)

    try:
        path = ensure_cli(
            auto_install=args.install and _auto_install_enabled()
        )
    except BrowserCliError as exc:
        print(f"agent-browser CLI setup failed: {exc}", file=sys.stderr)
        return 1

    if path is None:
        if args.install and not _auto_install_enabled():
            print("agent-browser CLI auto-install disabled; skipping", file=sys.stderr)
            return 0
        print("agent-browser CLI not found", file=sys.stderr)
        return 1

    print(path if args.print_path else f"agent-browser CLI ready: {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
