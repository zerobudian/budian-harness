"""Detached source-update maintenance worker.

This file is launched as a plain script (not imported as a module) so it stays
self-contained while the checkout is being replaced.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import signal
import ssl
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import urllib.request
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

try:  # imported as ``budian_harness.update_worker`` (tests/API)
    from .process_liveness import process_alive
except ImportError:  # launched as a plain script from its own directory
    from process_liveness import process_alive  # type: ignore[no-redef]

PINNED_REPO_URL = "https://github.com/zerobudian/budian-harness"
MAX_ARCHIVE_BYTES = 200 * 1024 * 1024


class WorkerError(Exception):
    pass


def utc_iso() -> str:
    return datetime.now(tz=timezone.utc).isoformat(timespec="seconds")


def load_json(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(f".{path.name}.{os.getpid()}.{uuid.uuid4().hex}.tmp")
    flags = (
        os.O_WRONLY
        | os.O_CREAT
        | os.O_EXCL
        | getattr(os, "O_CLOEXEC", 0)
        | getattr(os, "O_NOFOLLOW", 0)
    )
    try:
        fd = os.open(temp, flags, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
            handle.flush()
            try:
                os.fsync(handle.fileno())
            except OSError:
                pass
        os.chmod(temp, 0o600)
        os.replace(temp, path)
    except BaseException:
        try:
            temp.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def write_status(data_dir: Path, **fields: Any) -> None:
    path = data_dir / "update-status.json"
    current = load_json(path)
    current.update(fields)
    current["updated_at"] = utc_iso()
    atomic_write_json(path, current)


def pid_alive(pid: int | None) -> bool:
    """Backward-compatible name for the shared portable liveness probe."""

    return process_alive(pid)


def run_git(
    repo: Path, *args: str, timeout: float = 120.0
) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env["GIT_TERMINAL_PROMPT"] = "0"
    try:
        return subprocess.run(
            ["git", "-C", str(repo), *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="surrogateescape",
            timeout=timeout,
            env=env,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise WorkerError("无法执行 Git 命令") from exc


def git_ok(
    repo: Path, *args: str, timeout: float = 120.0, strip: bool = True
) -> str:
    result = run_git(repo, *args, timeout=timeout)
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip().splitlines()
        message = detail[-1][:240] if detail else "Git 命令失败"
        raise WorkerError(message)
    return result.stdout.strip() if strip else result.stdout


def split_nul_paths(text: str) -> list[str]:
    if not text:
        return []
    parts = text.split("\0")
    if parts and parts[-1] == "":
        parts.pop()
    return [part for part in parts if part]


def parse_name_status_nul(text: str) -> list[tuple[str, str]]:
    """Parse ``git diff -z --name-status --no-renames`` output."""

    tokens = text.split("\0")
    if tokens and tokens[-1] == "":
        tokens.pop()
    entries: list[tuple[str, str]] = []
    index = 0
    while index + 1 < len(tokens):
        status = tokens[index]
        path = tokens[index + 1]
        index += 2
        if status:
            entries.append((status, path))
    return entries


def read_version(root: Path) -> str | None:
    try:
        source = (root / "dist" / "settings-page.js").read_text(encoding="utf-8")
    except OSError:
        return None
    match = re.search(r"const\s+APP_VERSION\s*=\s*['\"]([^'\"]+)['\"]", source)
    return match.group(1) if match else None


def validate_source(repo_url: str, archive_url: str, commit: str, sha256: str) -> None:
    repo = repo_url.rstrip("/")
    if repo.endswith(".git"):
        repo = repo[:-4]
    parsed = urlsplit(repo)
    if parsed.scheme != "https" or parsed.hostname != "github.com" or parsed.path != "/zerobudian/budian-harness":
        raise WorkerError("更新仓库不是固定官方仓库")
    if not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise WorkerError("更新提交号无效")
    if archive_url != f"{PINNED_REPO_URL}/archive/{commit}.tar.gz":
        raise WorkerError("更新源码包地址无效")
    if not re.fullmatch(r"[0-9a-f]{64}", sha256):
        raise WorkerError("更新源码包 sha256 无效")


def validate_arguments(args: argparse.Namespace) -> None:
    validate_source(args.repo_url, args.archive_url, args.commit, args.sha256)
    if not re.fullmatch(r"(\d+)\.(\d+)\.(\d+)(?:-(\d+))?", args.version):
        raise WorkerError("目标版本号无效")
    if not re.fullmatch(r"[A-Za-z0-9._/-]+", args.branch) or ".." in args.branch:
        raise WorkerError("更新分支名无效")
    argv = json.loads(args.restart_argv)
    if not isinstance(argv, list) or not argv or not all(isinstance(item, str) for item in argv):
        raise WorkerError("重启命令无效")


def fetch_target(repo: Path, branch: str, commit: str) -> str:
    """Fetch the release branch and verify the manifest commit can fast-forward."""

    status = git_ok(repo, "status", "--porcelain", "--untracked-files=no")
    if status:
        raise WorkerError("工作区有未提交的修改，无法自动更新")
    current_branch = git_ok(repo, "symbolic-ref", "--short", "HEAD")
    if current_branch != branch:
        raise WorkerError("当前分支与更新分支不一致，已取消更新")
    git_ok(repo, "fetch", "origin", branch, timeout=180.0)
    head = git_ok(repo, "rev-parse", "HEAD")
    check = run_git(repo, "cat-file", "-e", f"{commit}^{{commit}}")
    if check.returncode != 0:
        raise WorkerError("远端分支中找不到清单指定提交")
    reachable = run_git(repo, "merge-base", "--is-ancestor", commit, "FETCH_HEAD")
    if reachable.returncode != 0:
        raise WorkerError("清单提交不在更新分支上，已取消更新")
    if head == commit:
        raise WorkerError("本地已是目标提交，无需更新")
    ancestor = run_git(repo, "merge-base", "--is-ancestor", "HEAD", commit)
    if ancestor.returncode != 0:
        # Never reset/overwrite a checkout that is ahead of or diverged from
        # the release branch: a developer build must never be "updated" down.
        raise WorkerError("本地提交领先或分叉于线上版本，已取消更新，不会降级或覆盖本地修改")
    return head


def download_archive(
    url: str,
    destination: Path,
    expected_sha256: str,
    *,
    opener: Any = None,
) -> None:
    parsed = urlsplit(url)
    if parsed.scheme != "https":
        raise WorkerError("源码包地址必须使用 HTTPS")
    request = urllib.request.Request(
        url,
        headers={"Accept": "application/octet-stream", "User-Agent": "budian-harness-updater/1"},
    )
    digest = hashlib.sha256()
    total = 0
    open_url = opener or urllib.request.urlopen
    try:
        with open_url(request, timeout=120.0) as response:
            if getattr(response, "status", 200) != 200:
                raise WorkerError("下载源码包失败")
            archive_fd = os.open(
                destination,
                os.O_WRONLY
                | os.O_CREAT
                | os.O_TRUNC
                | getattr(os, "O_CLOEXEC", 0),
                0o600,
            )
            with os.fdopen(archive_fd, "wb") as handle:
                try:
                    os.chmod(destination, 0o600)
                except OSError:
                    pass
                while True:
                    chunk = response.read(64 * 1024)
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > MAX_ARCHIVE_BYTES:
                        raise WorkerError("源码包过大")
                    digest.update(chunk)
                    handle.write(chunk)
    except WorkerError:
        raise
    except Exception as exc:
        raise WorkerError(f"下载源码包失败（{type(exc).__name__}）") from exc
    actual = digest.hexdigest()
    if actual != expected_sha256.lower():
        raise WorkerError("源码包 sha256 校验失败，已拒绝应用")


def extract_archive(archive: Path, destination: Path) -> Path:
    destination.mkdir(parents=True, exist_ok=True)
    root = destination.resolve()
    try:
        with tarfile.open(archive, "r:gz") as tar:
            for member in tar.getmembers():
                if not (member.isfile() or member.isdir()):
                    raise WorkerError("源码包包含不支持的条目类型")
                target = (root / member.name).resolve()
                if not target.is_relative_to(root):
                    raise WorkerError("源码包路径越界")
                if member.isdir():
                    target.mkdir(parents=True, exist_ok=True)
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                source = tar.extractfile(member)
                if source is None:
                    raise WorkerError("源码包条目损坏")
                with source, target.open("wb") as handle:
                    shutil.copyfileobj(source, handle)
                try:
                    os.chmod(target, member.mode & 0o755)
                except OSError:
                    pass
    except WorkerError:
        raise
    except (OSError, tarfile.TarError) as exc:
        raise WorkerError(f"解压源码包失败（{type(exc).__name__}）") from exc
    candidates = [
        path for path in root.iterdir()
        if path.is_dir() and (path / "dist" / "settings-page.js").is_file()
    ]
    if len(candidates) != 1:
        raise WorkerError("源码包结构不符合预期")
    return candidates[0]


def verify_staged(root: Path, expected_version: str) -> None:
    version = read_version(root)
    if version != expected_version:
        raise WorkerError("源码包版本与更新清单不一致，已拒绝应用")
    backend = root / "backend" / "budian_harness"
    if not backend.is_dir():
        raise WorkerError("源码包缺少后端代码")
    try:
        result = subprocess.run(
            [sys.executable, "-m", "compileall", "-q", str(backend)],
            capture_output=True,
            text=True,
            timeout=120.0,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise WorkerError("新版本语法校验失败") from exc
    if result.returncode != 0:
        raise WorkerError("新版本语法校验失败，已拒绝应用")


def prepare_staged_files(repo: Path, staged_root: Path, old_commit: str, commit: str) -> list[str]:
    """Plan and verify worktree changes before stopping the backend."""

    names = git_ok(
        repo,
        "-c",
        "core.quotepath=false",
        "diff",
        "-z",
        "--name-status",
        "--no-renames",
        old_commit,
        commit,
        strip=False,
    )
    additions: list[str] = []
    deletions: list[str] = []
    for status, path in parse_name_status_nul(names):
        if status.startswith("A"):
            additions.append(path)
        elif status.startswith("D"):
            deletions.append(path)
    untracked = split_nul_paths(
        git_ok(
            repo,
            "-c",
            "core.quotepath=false",
            "ls-files",
            "-z",
            "--others",
            "--exclude-standard",
            strip=False,
        )
    )
    conflicts = sorted(set(additions) & set(untracked))
    if conflicts:
        raise WorkerError(f"未跟踪文件与更新内容冲突：{conflicts[0]}")
    return deletions


def apply_staged_files(
    repo: Path,
    staged_root: Path,
    old_commit: str,
    commit: str,
    deletions: list[str],
) -> None:
    repo_root = repo.resolve()
    for relative in deletions:
        target = (repo_root / relative).resolve()
        if not target.is_relative_to(repo_root):
            raise WorkerError("更新删除路径越界")
        if target.is_file() or target.is_symlink():
            target.unlink()
    for source in staged_root.rglob("*"):
        if not source.is_file():
            continue
        relative = source.relative_to(staged_root)
        target = (repo_root / relative).resolve()
        if not target.is_relative_to(repo_root):
            raise WorkerError("更新写入路径越界")
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
    # The archive is the applied source of truth. Move Git metadata only after
    # the verified bytes are in place, then prove the worktree matches it.
    git_ok(repo, "reset", "--mixed", commit, timeout=60.0)
    diff = run_git(repo, "diff", "--quiet")
    if diff.returncode != 0:
        raise WorkerError("应用后的源码与目标提交不一致，已回滚")
    leftover = git_ok(repo, "status", "--porcelain", "--untracked-files=no")
    if leftover:
        raise WorkerError("应用后的工作区不干净，已回滚")


def rollback_repo(repo: Path, old_commit: str) -> None:
    git_ok(repo, "reset", "--hard", old_commit, timeout=60.0)


def cleanup_applied_files(repo: Path, old_commit: str, commit: str) -> None:
    """Remove target-only paths when Git HEAD never reached ``commit``."""

    additions = git_ok(
        repo,
        "-c",
        "core.quotepath=false",
        "diff",
        "-z",
        "--name-only",
        "--diff-filter=A",
        "--no-renames",
        old_commit,
        commit,
        strip=False,
    )
    root = repo.resolve()
    for relative in split_nul_paths(additions):
        target = (root / relative).resolve()
        if target.is_relative_to(root) and (target.is_file() or target.is_symlink()):
            try:
                target.unlink()
            except OSError:
                pass


def stop_backend(pid: int, timeout: float = 15.0) -> None:
    if pid <= 0 or pid == os.getpid() or not pid_alive(pid):
        return
    try:
        os.kill(pid, signal.SIGTERM)
    except OSError as exc:
        raise WorkerError("无法停止旧后端进程") from exc
    deadline = time.time() + timeout
    while time.time() < deadline:
        if not pid_alive(pid):
            return
        time.sleep(0.2)
    try:
        os.kill(pid, signal.SIGKILL if hasattr(signal, "SIGKILL") else signal.SIGTERM)
    except OSError:
        pass
    deadline = time.time() + 3
    while time.time() < deadline and pid_alive(pid):
        time.sleep(0.1)
    if pid_alive(pid):
        raise WorkerError("旧后端进程未能停止")


def start_backend(
    restart_argv: list[str], repo: Path, data_dir: Path
) -> subprocess.Popen[bytes]:
    env = os.environ.copy()
    env.pop("BUDIAN_UPDATE_WORKER", None)
    env["PYTHONUNBUFFERED"] = "1"
    backend_path = str(repo / "backend")
    current = env.get("PYTHONPATH", "")
    parts = current.split(os.pathsep) if current else []
    if backend_path not in parts:
        parts.insert(0, backend_path)
    env["PYTHONPATH"] = os.pathsep.join(parts)
    log_path = data_dir / "update-backend.log"
    with log_path.open("ab") as log:
        return subprocess.Popen(
            restart_argv,
            cwd=str(repo),
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.STDOUT,
            start_new_session=(os.name != "nt"),
            close_fds=True,
            env=env,
        )


def _health_ssl_context(url: str, ca_file: Path | None) -> ssl.SSLContext | None:
    if urlsplit(url).scheme != "https":
        return None
    if ca_file is not None:
        try:
            if Path(ca_file).is_file():
                return ssl.create_default_context(cafile=str(ca_file))
        except OSError:
            pass
    return ssl.create_default_context()


def health_ok(
    url: str, timeout: float = 2.0, *, ca_file: Path | None = None
) -> bool:
    try:
        context = _health_ssl_context(url, ca_file)
        kwargs: dict[str, Any] = {"timeout": timeout}
        if context is not None:
            kwargs["context"] = context
        with urllib.request.urlopen(url, **kwargs) as response:
            return response.status == 200
    except Exception:
        return False


def wait_health(
    url: str, timeout: float = 45.0, *, ca_file: Path | None = None
) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if health_ok(url, ca_file=ca_file):
            return True
        time.sleep(0.5)
    return False


def kill_process(pid: int | None) -> None:
    if not pid or not pid_alive(pid):
        return
    try:
        os.kill(pid, signal.SIGTERM)
    except OSError:
        return
    deadline = time.time() + 3
    while time.time() < deadline and pid_alive(pid):
        time.sleep(0.1)
    if pid_alive(pid):
        try:
            os.kill(pid, signal.SIGKILL if hasattr(signal, "SIGKILL") else signal.SIGTERM)
        except OSError:
            pass


def register_worker_lock(lock_file: Path, token: str) -> None:
    payload = load_json(lock_file)
    now = time.time()
    payload.update({
        "token": token,
        "worker_pid": os.getpid(),
        "heartbeat_epoch": now,
        "heartbeat_at": utc_iso(),
    })
    atomic_write_json(lock_file, payload)


def touch_worker_lock(lock_file: Path, token: str) -> None:
    """Refresh the lock heartbeat while this worker is alive."""

    payload = load_json(lock_file)
    if payload.get("token") != token or payload.get("worker_pid") != os.getpid():
        return
    payload.update({"heartbeat_epoch": time.time(), "heartbeat_at": utc_iso()})
    atomic_write_json(lock_file, payload)


def release_worker_lock(lock_file: Path, token: str) -> None:
    payload = load_json(lock_file)
    if payload.get("token") == token:
        try:
            lock_file.unlink()
        except FileNotFoundError:
            pass


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="budian harness source update worker")
    parser.add_argument("--repo", required=True)
    parser.add_argument("--data-dir", required=True)
    parser.add_argument("--branch", required=True)
    parser.add_argument("--version", required=True)
    parser.add_argument("--commit", required=True)
    parser.add_argument("--sha256", required=True)
    parser.add_argument("--repo-url", required=True)
    parser.add_argument("--archive-url", required=True)
    parser.add_argument("--backend-pid", type=int, required=True)
    parser.add_argument("--health-url", required=True)
    parser.add_argument("--lock-file", required=True)
    parser.add_argument("--lock-token", required=True)
    parser.add_argument("--restart-argv", required=True)
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    repo = Path(args.repo).resolve()
    data_dir = Path(args.data_dir).resolve()
    lock_file = Path(args.lock_file).resolve()
    staging_root: Path | None = None
    archive_path: Path | None = None
    old_commit: str | None = None
    new_backend: subprocess.Popen[bytes] | None = None
    stop_attempted = False
    changed = False
    heartbeat_stop: threading.Event | None = None
    heartbeat_thread: threading.Thread | None = None
    try:
        validate_arguments(args)
        restart_argv = json.loads(args.restart_argv)
        register_worker_lock(lock_file, args.lock_token)
        heartbeat_stop = threading.Event()

        def _heartbeat_loop() -> None:
            assert heartbeat_stop is not None
            while not heartbeat_stop.wait(2.0):
                try:
                    touch_worker_lock(lock_file, args.lock_token)
                except Exception:
                    # 更新主流程会自行报告失败；心跳不能中断它。
                    pass

        heartbeat_thread = threading.Thread(
            target=_heartbeat_loop, name="update-heartbeat", daemon=True
        )
        heartbeat_thread.start()
        write_status(
            data_dir,
            state="pulling",
            target_version=args.version,
            message="正在拉取源码并校验 sha256…",
            error=None,
            rolled_back=False,
        )
        old_commit = fetch_target(repo, args.branch, args.commit)
        staging_root = Path(tempfile.mkdtemp(prefix="update-stage-", dir=str(data_dir)))
        archive_path = data_dir / f".update-{args.commit[:12]}.tar.gz"
        download_archive(args.archive_url, archive_path, args.sha256)
        staged = extract_archive(archive_path, staging_root)
        verify_staged(staged, args.version)
        deletions = prepare_staged_files(repo, staged, old_commit, args.commit)

        write_status(
            data_dir,
            state="applying",
            message="校验通过，正在应用更新…",
            old_commit=old_commit,
            new_commit=args.commit,
        )
        time.sleep(0.8)
        stop_attempted = True
        stop_backend(args.backend_pid)
        changed = True
        apply_staged_files(repo, staged, old_commit, args.commit, deletions)

        write_status(
            data_dir,
            state="restarting",
            message="更新已应用，正在重启服务…",
        )
        new_backend = start_backend(restart_argv, repo, data_dir)
        ca_file = data_dir / "tls" / "lan-ca.crt"
        if not wait_health(args.health_url, timeout=45.0, ca_file=ca_file):
            raise WorkerError("新版本后端启动失败")
        completed_version = read_version(repo)
        completion: dict[str, Any] = {
            "state": "completed",
            "message": "更新完成",
            "error": None,
            "rolled_back": False,
            "new_backend_pid": new_backend.pid,
        }
        if completed_version is not None:
            completion["current_version"] = completed_version
        write_status(
            data_dir,
            **completion,
        )
        return 0
    except Exception as exc:
        message = str(exc).strip()[:500] or type(exc).__name__
        rolled_back = False
        if old_commit and changed:
            try:
                cleanup_applied_files(repo, old_commit, args.commit)
                rollback_repo(repo, old_commit)
                rolled_back = True
            except Exception as rollback_exc:
                message += f"；回滚失败：{str(rollback_exc)[:120]}"
        if stop_attempted:
            if new_backend is not None:
                kill_process(new_backend.pid)
            ca_file = data_dir / "tls" / "lan-ca.crt"
            if not health_ok(args.health_url, ca_file=ca_file):
                try:
                    old_pid = args.backend_pid
                    if pid_alive(old_pid):
                        stop_backend(old_pid)
                    start_backend(json.loads(args.restart_argv), repo, data_dir)
                    if wait_health(args.health_url, timeout=45.0, ca_file=ca_file):
                        message += "；已恢复旧版本服务"
                    else:
                        message += "；旧版本服务启动失败"
                except Exception as restart_exc:
                    message += f"；旧版本服务启动失败：{str(restart_exc)[:120]}"
        write_status(
            data_dir,
            state="failed",
            message="更新失败",
            error=message,
            rolled_back=rolled_back,
        )
        return 1
    finally:
        if archive_path is not None:
            try:
                archive_path.unlink()
            except OSError:
                pass
        if staging_root is not None:
            shutil.rmtree(staging_root, ignore_errors=True)
        if heartbeat_stop is not None:
            heartbeat_stop.set()
        if heartbeat_thread is not None:
            heartbeat_thread.join(timeout=5.0)
        release_worker_lock(lock_file, args.lock_token)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    finally:
        pass
