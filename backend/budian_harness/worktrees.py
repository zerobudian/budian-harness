"""Isolated git worktrees for delegated child sessions.

Design goals
------------
* A child worktree is created from a *snapshot* of the parent's current state:
  HEAD plus tracked working-tree changes become a dangling commit, while
  untracked files are left out.  The parent's HEAD and real index are never
  touched.
* The child works in a separate directory/branch and is not required to commit.
* ``diff`` builds a tree from the child's working tree (including its untracked
  non-ignored files) and produces a patch against the base tree.
* ``merge`` only applies that patch to the parent when the parent's current
  tracked snapshot still matches ``base_tree``.  It never commits, never
  resolves conflicts, and never modifies the child worktree.
* Worktrees are retained after merge for audit; removal is explicit.
"""

from __future__ import annotations

import codecs
import os
import re
import selectors
import shutil
import sqlite3
import subprocess
import tempfile
import time
from contextlib import suppress
from pathlib import Path
from typing import Any

from .db import connect
from .ids import new_id
from .store import EventStore, utc_now
from .workspaces import WorkspaceError
from .approval_rules import (
    _find_git_dir,
    _git_config_risk,
    _read_git_config,
)

# Patches larger than this are bounded while reading git output: ``diff()``
# truncates them and ``merge()`` rejects them cleanly.
MAX_PATCH_CHARS = 2_000_000
DEFAULT_GIT_TIMEOUT = 120
GIT_ERROR_LIMIT = 2000


def _safe_git_config_args() -> list[str]:
    """Global options that neutralize hooks/fsmonitor/external diff for git."""

    return [
        "-c",
        f"core.hooksPath={os.devnull}",
        "-c",
        "core.fsmonitor=false",
        "-c",
        "diff.external=",
        "-c",
        f"core.attributesFile={os.devnull}",
    ]


def _repo_config_risk(repo: Any) -> str | None:
    """Check only the repository config git will actually read.

    The manager pins GIT_CONFIG_GLOBAL=/dev/null and GIT_CONFIG_NOSYSTEM=1
    and strips inherited GIT_* variables, so user/system config cannot run
    code; the repository-local config (and includes) still must be vetted.
    """

    try:
        git_dir = _find_git_dir(Path(repo))
    except (OSError, RuntimeError, ValueError):
        return None
    if git_dir is None:
        return None
    entries: list[tuple[str, str]] = []
    seen: set[Path] = set()
    for path in (git_dir / "config", git_dir / "config.worktree"):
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


class WorktreeError(WorkspaceError):
    """Worktree failure with a structured ``code`` and HTTP-like status."""


def _within(path: str, parent: str) -> bool:
    if path == parent:
        return True
    if parent == os.sep:
        return True
    return path.startswith(parent + os.sep)


def _sanitize_component(value: Any, *, fallback: str = "x", max_len: int = 80) -> str:
    text = re.sub(r"[^A-Za-z0-9_-]+", "-", str(value)).strip("-")
    if not text:
        text = fallback
    return text[:max_len]


def _parse_name_status(text: str) -> list[dict[str, Any]]:
    """Parse ``git diff-tree -z --name-status --no-renames`` output."""

    tokens = text.split("\0")
    files: list[dict[str, Any]] = []
    index = 0
    while index < len(tokens):
        status = tokens[index]
        if not status:
            index += 1
            continue
        if status[0] in ("R", "C"):
            if index + 2 >= len(tokens):
                break
            files.append(
                {
                    "status": status,
                    "path": tokens[index + 2],
                    "old_path": tokens[index + 1],
                }
            )
            index += 3
        else:
            if index + 1 >= len(tokens):
                break
            files.append({"status": status, "path": tokens[index + 1]})
            index += 2
    return files


def _parse_worktree_list(text: str) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    current: dict[str, Any] = {}
    for line in text.splitlines():
        if not line.strip():
            if current:
                entries.append(current)
                current = {}
            continue
        if line.startswith("worktree "):
            if current:
                entries.append(current)
            current = {"path": line[len("worktree "):]}
        elif line.startswith("branch "):
            current["branch_ref"] = line[len("branch "):]
        elif line.startswith("detached"):
            current["detached"] = True
        elif line.startswith("bare"):
            current["bare"] = True
        elif line.startswith("prunable"):
            current["prunable"] = True
    if current:
        entries.append(current)
    return entries


class WorktreeManager:
    """Create, inspect, merge and clean up child worktrees."""

    def __init__(
        self,
        store: EventStore,
        workspace_service: Any = None,
        *,
        worktree_base: Path | None = None,
    ) -> None:
        self.store = store
        self.workspace_service = workspace_service
        self.worktree_base = (
            Path(worktree_base).expanduser() if worktree_base is not None else None
        )
        self.timeout = DEFAULT_GIT_TIMEOUT

    # -- git helpers -------------------------------------------------------
    @staticmethod
    def _git_env(**overrides: Any) -> dict[str, str]:
        env = os.environ.copy()
        # Strip every inherited GIT_* variable: GIT_CONFIG_* can inject
        # filter/hook/external-diff commands and GIT_*_OBJECT_DIRECTORY etc.
        # can redirect repository reads/writes.
        for key in list(env):
            if key.upper().startswith("GIT_"):
                env.pop(key, None)
        env["GIT_CONFIG_NOSYSTEM"] = "1"
        env["GIT_CONFIG_GLOBAL"] = os.devnull
        env.setdefault("GIT_TERMINAL_PROMPT", "0")
        for key, value in overrides.items():
            env[key] = str(value)
        return env

    @staticmethod
    def _git_repo_arg(args: list[str]) -> Path | None:
        for index, arg in enumerate(args[:-1]):
            if arg == "-C":
                try:
                    return Path(args[index + 1])
                except (TypeError, ValueError):
                    return None
        return None

    def _guard_git_config(self, args: list[str]) -> None:
        repo = self._git_repo_arg(args)
        if repo is None:
            return
        risk = _repo_config_risk(repo)
        if risk:
            raise WorktreeError(
                "git_config_risk",
                f"仓库存在可执行代码的 git 配置，拒绝执行 worktree 操作：{risk}",
                409,
            )

    @staticmethod
    def _git_error_detail(completed: subprocess.CompletedProcess) -> str:
        detail = (
            (completed.stderr or "").strip()
            or (completed.stdout or "").strip()
            or f"exit {completed.returncode}"
        )
        return detail[:GIT_ERROR_LIMIT]

    def _run_git(
        self,
        args: list[str],
        *,
        env: dict[str, str] | None = None,
        input_text: str | None = None,
        check: bool = True,
        error_code: str = "git_failed",
        status_code: int = 500,
        error_message: str | None = None,
    ) -> subprocess.CompletedProcess:
        run_env = env if env is not None else self._git_env()
        self._guard_git_config(list(args))
        try:
            completed = subprocess.run(
                ["git", *_safe_git_config_args(), *args],
                env=run_env,
                input=input_text,
                check=False,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="surrogateescape",
                timeout=self.timeout,
            )
        except subprocess.TimeoutExpired as exc:
            raise WorktreeError(
                error_code,
                f"{error_message or 'git 命令超时'}：{' '.join(args[:3])}（{self.timeout}s）",
                status_code,
            ) from exc
        except OSError as exc:
            raise WorktreeError(
                error_code,
                f"{error_message or '无法执行 git'}：{exc}",
                status_code,
            ) from exc
        if check and completed.returncode != 0:
            raise WorktreeError(
                error_code,
                f"{error_message or 'git 命令失败'}：{self._git_error_detail(completed)}",
                status_code,
            )
        return completed

    def _run_git_bounded(
        self,
        args: list[str],
        *,
        max_chars: int,
        error_code: str = "git_failed",
        status_code: int = 500,
        error_message: str | None = None,
        env: dict[str, str] | None = None,
    ) -> tuple[str, bool]:
        """Run git and keep at most ``max_chars`` of stdout in memory.

        Returns ``(stdout, overflow)`` where ``overflow`` means more output
        existed past the character cap.  The child is killed as soon as the
        cap is exceeded instead of materializing unbounded diff output.
        """

        max_chars = max(0, int(max_chars))
        run_env = env if env is not None else self._git_env()
        self._guard_git_config(list(args))
        try:
            process = subprocess.Popen(
                ["git", *_safe_git_config_args(), *args],
                env=run_env,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
        except OSError as exc:
            raise WorktreeError(
                error_code,
                f"{error_message or '无法执行 git'}：{exc}",
                status_code,
            ) from exc
        assert process.stdout is not None and process.stderr is not None
        decoder = codecs.getincrementaldecoder("utf-8")("surrogateescape")
        selector = selectors.DefaultSelector()
        stderr_bytes = bytearray()
        stderr_limit = max(4096, GIT_ERROR_LIMIT * 2)
        stdout_parts: list[str] = []
        stdout_chars = 0
        overflow = False
        timed_out = False
        deadline = time.monotonic() + float(self.timeout)
        try:
            os.set_blocking(process.stdout.fileno(), False)
            os.set_blocking(process.stderr.fileno(), False)
            selector.register(process.stdout, selectors.EVENT_READ)
            selector.register(process.stderr, selectors.EVENT_READ)
            while selector.get_map():
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    timed_out = True
                    break
                events = selector.select(remaining)
                if not events:
                    timed_out = True
                    break
                for key, _ in events:
                    stream = key.fileobj
                    read_size = (
                        65536 if stdout_chars < max_chars else 1
                    ) if stream is process.stdout else 8192
                    try:
                        chunk = os.read(stream.fileno(), read_size)
                    except BlockingIOError:
                        continue
                    except OSError:
                        try:
                            selector.unregister(stream)
                        except Exception:
                            pass
                        continue
                    if not chunk:
                        try:
                            selector.unregister(stream)
                        except Exception:
                            pass
                        continue
                    if stream is process.stderr:
                        if len(stderr_bytes) < stderr_limit:
                            stderr_bytes.extend(
                                chunk[: stderr_limit - len(stderr_bytes)]
                            )
                        continue
                    text = decoder.decode(chunk, final=False)
                    if not text:
                        continue
                    room = max_chars - stdout_chars
                    if len(text) <= room:
                        stdout_parts.append(text)
                        stdout_chars += len(text)
                    else:
                        if room > 0:
                            stdout_parts.append(text[:room])
                            stdout_chars += room
                        overflow = True
                        try:
                            process.kill()
                        except OSError:
                            pass
                        break
                if overflow:
                    break
            if overflow:
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    pass
                return "".join(stdout_parts), True
            if timed_out:
                try:
                    process.kill()
                except OSError:
                    pass
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    pass
                raise WorktreeError(
                    error_code,
                    f"{error_message or 'git 命令超时'}：{' '.join(args[:3])}"
                    f"（{self.timeout}s）",
                    status_code,
                )
            tail = decoder.decode(b"", final=True)
            if tail:
                room = max_chars - stdout_chars
                if len(tail) <= room:
                    stdout_parts.append(tail)
                    stdout_chars += len(tail)
                else:
                    if room > 0:
                        stdout_parts.append(tail[:room])
                    overflow = True
            try:
                returncode = process.wait(
                    timeout=max(0.1, deadline - time.monotonic())
                )
            except subprocess.TimeoutExpired:
                try:
                    process.kill()
                except OSError:
                    pass
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    pass
                raise WorktreeError(
                    error_code,
                    f"{error_message or 'git 命令超时'}：{' '.join(args[:3])}"
                    f"（{self.timeout}s）",
                    status_code,
                )
            output = "".join(stdout_parts)
            if returncode != 0:
                detail = (
                    bytes(stderr_bytes).decode("utf-8", "surrogateescape").strip()
                    or output.strip()
                    or f"exit {returncode}"
                )
                raise WorktreeError(
                    error_code,
                    f"{error_message or 'git 命令失败'}："
                    f"{detail[:GIT_ERROR_LIMIT]}",
                    status_code,
                )
            return output, overflow
        finally:
            try:
                selector.close()
            except Exception:
                pass
            for stream in (process.stdout, process.stderr):
                try:
                    if not stream.closed:
                        stream.close()
                except Exception:
                    pass
            if process.poll() is None:
                try:
                    process.kill()
                except OSError:
                    pass
                try:
                    process.wait(timeout=5)
                except Exception:
                    pass

    def is_git_root(self, path: Any) -> bool:
        try:
            path_text = os.fspath(path)
        except TypeError:
            return False
        try:
            completed = self._run_git(
                ["-C", path_text, "rev-parse", "--show-toplevel"], check=False
            )
        except WorktreeError as exc:
            if exc.code == "git_config_risk":
                raise
            return False
        except Exception:  # noqa: BLE001 - probe must never raise
            return False
        if completed.returncode != 0:
            return False
        toplevel = (completed.stdout or "").strip()
        if not toplevel:
            return False
        return os.path.realpath(toplevel) == os.path.realpath(path_text)

    # -- snapshots ---------------------------------------------------------
    def snapshot_tree(self, workspace: Any) -> tuple[str, str]:
        """Return ``(commit, tree)`` for HEAD + tracked working-tree changes.

        A temporary index file is used, so the repository's real index, HEAD
        and branches are untouched.  Untracked files are not included.
        """

        ws = Path(workspace)
        if not ws.exists() or not ws.is_dir():
            raise WorktreeError("not_git_repo", f"工作区不存在或不是目录：{ws}", 400)
        probe = self._run_git(["-C", str(ws), "rev-parse", "--git-dir"], check=False)
        if probe.returncode != 0:
            raise WorktreeError("not_git_repo", f"不是 git 仓库：{ws}", 400)
        head = self._run_git(["-C", str(ws), "rev-parse", "--verify", "HEAD"], check=False)
        if head.returncode != 0 or not (head.stdout or "").strip():
            raise WorktreeError("no_head", f"仓库没有 HEAD（尚无提交）：{ws}", 400)

        identity = {
            "GIT_AUTHOR_NAME": "Budian",
            "GIT_AUTHOR_EMAIL": "budian@localhost",
            "GIT_COMMITTER_NAME": "Budian",
            "GIT_COMMITTER_EMAIL": "budian@localhost",
        }
        with tempfile.TemporaryDirectory(prefix="budian-snapshot-") as tmp:
            index_path = os.path.join(tmp, "index")
            env = self._git_env(GIT_INDEX_FILE=index_path, **identity)
            git_dir = self._run_git(
                ["-C", str(ws), "rev-parse", "--absolute-git-dir"], check=False
            )
            seeded = False
            if git_dir.returncode == 0 and (git_dir.stdout or "").strip():
                real_index = Path(git_dir.stdout.strip()) / "index"
                if real_index.is_file():
                    try:
                        shutil.copyfile(real_index, index_path)
                        seeded = True
                    except OSError:
                        seeded = False
            if not seeded:
                self._run_git(["-C", str(ws), "read-tree", "HEAD"], env=env)
            self._run_git(["-C", str(ws), "add", "-u", "--", "."], env=env)
            tree = (self._run_git(["-C", str(ws), "write-tree"], env=env).stdout or "").strip()
            if not tree:
                raise WorktreeError("git_failed", "git write-tree 未返回 tree", 500)
            commit = (
                self._run_git(
                    [
                        "-C",
                        str(ws),
                        "commit-tree",
                        tree,
                        "-p",
                        "HEAD",
                        "-m",
                        "budian snapshot",
                    ],
                    env=env,
                ).stdout
                or ""
            ).strip()
            if not commit:
                raise WorktreeError("git_failed", "git commit-tree 未返回 commit", 500)
        return commit, tree

    # -- database helpers --------------------------------------------------
    def _open(self):
        return connect(self.store.db_path)

    def _all_rows(self) -> list[dict[str, Any]]:
        conn = self._open()
        try:
            rows = conn.execute(
                "SELECT * FROM workspace_worktrees ORDER BY created_at ASC, id ASC"
            ).fetchall()
            return [dict(row) for row in rows]
        finally:
            conn.close()

    def _insert_creating_row(
        self,
        *,
        project_id: str,
        project_root_id: str,
        session_id: str,
        parent_session_id: str,
        repo_root: str,
        path: str,
        branch: str,
        base_commit: str,
        base_tree: str,
    ) -> str:
        worktree_id = new_id("wt")
        now = utc_now()
        conn = self._open()
        try:
            with conn:
                conn.execute(
                    "INSERT INTO workspace_worktrees"
                    "(id, project_id, project_root_id, session_id, parent_session_id, "
                    "repo_root, path, branch, base_commit, base_tree, status, "
                    "created_at, updated_at) "
                    "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        worktree_id,
                        project_id,
                        project_root_id,
                        session_id,
                        parent_session_id,
                        repo_root,
                        path,
                        branch,
                        base_commit,
                        base_tree,
                        "creating",
                        now,
                        now,
                    ),
                )
        except sqlite3.IntegrityError as exc:
            raise WorktreeError(
                "path_exists", f"工作树路径已存在：{path}", 409
            ) from exc
        finally:
            conn.close()
        return worktree_id

    def _set_status(
        self,
        worktree_id: str,
        status: str,
        *,
        removed: bool = False,
    ) -> dict[str, Any]:
        now = utc_now()
        conn = self._open()
        try:
            with conn:
                if removed:
                    conn.execute(
                        "UPDATE workspace_worktrees SET status=?, removed_at=?, updated_at=? "
                        "WHERE id=?",
                        (status, now, now, worktree_id),
                    )
                else:
                    conn.execute(
                        "UPDATE workspace_worktrees SET status=?, updated_at=? WHERE id=?",
                        (status, now, worktree_id),
                    )
        finally:
            conn.close()
        return self.get(worktree_id)

    def get(self, worktree_id: str) -> dict[str, Any]:
        conn = self._open()
        try:
            row = conn.execute(
                "SELECT * FROM workspace_worktrees WHERE id=?", (worktree_id,)
            ).fetchone()
        finally:
            conn.close()
        if row is None:
            raise WorktreeError("worktree_not_found", f"工作树不存在：{worktree_id}", 404)
        return dict(row)

    def list_for_parent(self, parent_session_id: str) -> list[dict[str, Any]]:
        conn = self._open()
        try:
            rows = conn.execute(
                "SELECT * FROM workspace_worktrees WHERE parent_session_id=? "
                "ORDER BY created_at ASC, id ASC",
                (parent_session_id,),
            ).fetchall()
            return [dict(row) for row in rows]
        finally:
            conn.close()

    def list_for_session(self, session_id: str) -> list[dict[str, Any]]:
        conn = self._open()
        try:
            rows = conn.execute(
                "SELECT * FROM workspace_worktrees WHERE session_id=? "
                "ORDER BY created_at ASC, id ASC",
                (session_id,),
            ).fetchall()
            return [dict(row) for row in rows]
        finally:
            conn.close()

    # -- cleanup helpers ---------------------------------------------------
    def _base_for(self, repo_root: Path) -> Path:
        if self.worktree_base is not None:
            return self.worktree_base
        return repo_root.parent / ".budian-worktrees"

    @staticmethod
    def _best_effort_path_remove(path: Path) -> None:
        try:
            if path.is_symlink() or path.is_file():
                path.unlink(missing_ok=True)
            elif path.is_dir():
                shutil.rmtree(path, ignore_errors=True)
        except OSError:
            pass

    def _remove_worktree_git(
        self,
        repo: Path,
        path: Path,
        branch: str | None,
        *,
        force: bool,
        base_commit: str | None = None,
    ) -> None:
        repo_text = str(repo)
        path_text = str(path)
        if path.exists() or path.is_symlink():
            args = ["-C", repo_text, "worktree", "remove"]
            if force:
                args.append("--force")
            args.append(path_text)
            completed = self._run_git(args, check=False)
            if completed.returncode != 0:
                raise WorktreeError(
                    "git_failed",
                    "git worktree remove 失败："
                    + self._git_error_detail(completed),
                    500,
                )
        else:
            self._run_git(["-C", repo_text, "worktree", "prune"], check=False)
        if branch and self._branch_merged(repo, branch, base_commit):
            # Delete only when the branch is just the synthetic snapshot
            # baseline or is already merged into HEAD; unmerged user commits
            # keep their branch even when a force removal deletes the tree.
            self._run_git(["-C", repo_text, "branch", "-D", branch], check=False)

    def _branch_merged(
        self,
        repo: Path,
        branch: str | None,
        base_commit: str | None = None,
    ) -> bool:
        """True when deleting ``branch`` cannot lose user commits.

        The branch is created at the synthetic snapshot commit
        (``base_commit``), which is a child of the main HEAD and therefore not
        an ancestor of it. A tip equal to that baseline has no user commits;
        any later commit must be merged into HEAD first.
        """

        if not branch:
            return True
        verify = self._run_git(
            [
                "-C",
                str(repo),
                "rev-parse",
                "--verify",
                "--quiet",
                f"refs/heads/{branch}",
            ],
            check=False,
        )
        if verify.returncode != 0:
            return True
        if base_commit:
            tip = self._run_git(
                ["-C", str(repo), "rev-parse", "--verify", f"refs/heads/{branch}"],
                check=False,
            )
            if tip.returncode == 0 and tip.stdout.strip() == base_commit.strip():
                return True
        merged = self._run_git(
            [
                "-C",
                str(repo),
                "merge-base",
                "--is-ancestor",
                f"refs/heads/{branch}",
                "HEAD",
            ],
            check=False,
        )
        return merged.returncode == 0

    def _best_effort_remove(
        self,
        repo: Path,
        path: Path,
        branch: str | None,
        base_commit: str | None = None,
    ) -> None:
        with suppress(Exception):
            self._remove_worktree_git(
                repo, path, branch, force=True, base_commit=base_commit
            )
        if path.exists() or path.is_symlink():
            self._best_effort_path_remove(path)

    def _cleanliness(self, path: Path) -> tuple[str, str | None]:
        """Return (clean|dirty|error, detail)."""

        if not path.exists():
            return "clean", None
        try:
            completed = self._run_git(
                [
                    "-C",
                    str(path),
                    "status",
                    "--porcelain",
                    "--untracked-files=all",
                    "--ignored=matching",
                ],
                check=False,
            )
        except Exception as exc:  # noqa: BLE001 - reconcile must not raise
            return "error", str(exc)
        if completed.returncode != 0:
            return "error", self._git_error_detail(completed)
        lines = [
            line for line in (completed.stdout or "").splitlines() if line.strip()
        ]
        if lines:
            names = [
                line[3:] if len(line) > 3 and line[2] == " " else line
                for line in lines
            ]
            preview = "、".join(names[:10])
            if len(names) > 10:
                preview += f" 等 {len(names)} 项"
            return "dirty", preview
        return "clean", None

    # -- creation ----------------------------------------------------------
    def create(
        self,
        project_root_id: str,
        parent_session_id: str,
        *,
        session_id: str,
        worktree_base: Path | None = None,
    ) -> dict[str, Any]:
        if not isinstance(session_id, str) or not session_id.strip():
            raise WorktreeError("invalid_session_id", "session_id 不能为空", 400)

        conn = self._open()
        try:
            root_row = conn.execute(
                "SELECT * FROM project_roots WHERE id=?", (project_root_id,)
            ).fetchone()
        finally:
            conn.close()
        if root_row is None:
            raise WorkspaceError(
                "root_not_found", f"项目根不存在：{project_root_id}", 404
            )
        root = dict(root_row)
        project_root = Path(root["path"])
        repo_root = os.path.realpath(str(project_root))

        if not self.is_git_root(repo_root):
            raise WorktreeError("not_git_repo", f"项目根不是 git 仓库根：{repo_root}", 400)

        parent = self.store.get_session(parent_session_id)
        if parent is None:
            raise WorktreeError(
                "session_not_found", f"父会话不存在：{parent_session_id}", 404
            )
        parent_workspace = parent.get("workspace")
        parent_ws_real: str | None = None
        if parent_workspace:
            try:
                if os.path.isdir(parent_workspace):
                    parent_ws_real = os.path.realpath(parent_workspace)
            except (OSError, TypeError, ValueError):
                parent_ws_real = None
        parent_project = parent.get("project_id")
        parent_root = parent.get("project_workspace_id")
        project_matches = (
            parent_project is None or parent_project == root["project_id"]
        )
        root_matches = parent_root is None or parent_root == root["id"]
        workspace_matches = bool(
            parent_ws_real is not None
            and parent_ws_real == repo_root
            and project_matches
            and root_matches
        )
        parent_in_child_worktree = False
        if (
            not workspace_matches
            and parent_ws_real is not None
            and parent.get("run_location") == "worktree"
            and parent_project == root["project_id"]
            and parent_root == root["id"]
        ):
            conn = self._open()
            try:
                candidates = conn.execute(
                    "SELECT path, repo_root, project_id, project_root_id "
                    "FROM workspace_worktrees "
                    "WHERE session_id=? AND status='active'",
                    (parent_session_id,),
                ).fetchall()
            finally:
                conn.close()
            for candidate in candidates:
                try:
                    if (
                        candidate["project_root_id"] == root["id"]
                        and candidate["project_id"] == root["project_id"]
                        and os.path.realpath(candidate["path"]) == parent_ws_real
                        and os.path.realpath(candidate["repo_root"]) == repo_root
                    ):
                        parent_in_child_worktree = True
                        break
                except (OSError, TypeError, ValueError):
                    continue
        if not (workspace_matches or parent_in_child_worktree):
            raise WorktreeError(
                "parent_mismatch",
                "父会话的工作目录不在该项目根（或其 worktree）中",
                400,
            )

        # Nested worktree: the baseline must come from the parent worktree's
        # checked-out tree (including tracked changes), not the main repo HEAD.
        baseline_workspace = (
            Path(parent_ws_real)
            if parent_in_child_worktree and parent_ws_real
            else Path(repo_root)
        )
        base_commit, base_tree = self.snapshot_tree(baseline_workspace)

        if worktree_base is not None:
            base_dir = Path(worktree_base).expanduser()
        elif self.worktree_base is not None:
            base_dir = self.worktree_base
        else:
            base_dir = self._base_for(Path(repo_root))
        try:
            base_dir.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise WorktreeError(
                "git_failed", f"无法创建工作树基目录：{base_dir}：{exc}", 500
            ) from exc
        base_dir = Path(os.path.realpath(str(base_dir)))

        repo_name = _sanitize_component(Path(repo_root).name, fallback="repo")
        safe_session = _sanitize_component(session_id, fallback="session")
        path = base_dir / f"{repo_name}-{safe_session}"
        branch = f"budian/wt/{safe_session}"

        branch_check = self._run_git(
            [
                "-C",
                repo_root,
                "show-ref",
                "--verify",
                "--quiet",
                f"refs/heads/{branch}",
            ],
            check=False,
        )
        if branch_check.returncode == 0:
            raise WorktreeError(
                "branch_exists", f"工作树分支已存在：{branch}", 409
            )
        if path.exists() or path.is_symlink():
            raise WorktreeError("path_exists", f"工作树路径已存在：{path}", 409)

        worktree_id = self._insert_creating_row(
            project_id=root["project_id"],
            project_root_id=project_root_id,
            session_id=session_id,
            parent_session_id=parent_session_id,
            repo_root=repo_root,
            path=str(path),
            branch=branch,
            base_commit=base_commit,
            base_tree=base_tree,
        )

        try:
            self._run_git(
                [
                    "-C",
                    repo_root,
                    "worktree",
                    "add",
                    "-b",
                    branch,
                    str(path),
                    base_commit,
                ],
                error_code="git_failed",
                status_code=500,
                error_message="git worktree add 失败",
            )
        except WorktreeError:
            self._best_effort_remove(
                Path(repo_root), path, branch, base_commit=base_commit
            )
            conn = self._open()
            try:
                with suppress(Exception), conn:
                    conn.execute(
                        "DELETE FROM workspace_worktrees WHERE id=?",
                        (worktree_id,),
                    )
            finally:
                conn.close()
            raise

        return self.get(worktree_id)

    def activate(self, worktree_id: str) -> dict[str, Any]:
        row = self.get(worktree_id)
        if row["status"] == "active":
            return row
        if row["status"] != "creating":
            raise WorktreeError(
                "invalid_state",
                f"工作树状态是 {row['status']}，不能激活",
                409,
            )
        return self._set_status(worktree_id, "active")

    def abort(self, worktree_id: str) -> dict[str, Any]:
        row = self.get(worktree_id)
        if row["status"] == "removed":
            return row
        path = Path(row["path"])
        state, detail = self._cleanliness(path)
        if state == "error":
            raise WorktreeError(
                "git_failed", f"无法检查工作树状态：{detail}", 500
            )
        if state == "dirty":
            raise WorktreeError(
                "worktree_dirty",
                "工作树有未提交修改或被忽略文件，不能中止清理"
                + (f"：{detail}" if detail else ""),
                409,
            )
        if not self._branch_merged(
            Path(row["repo_root"]), row.get("branch"), row.get("base_commit")
        ):
            raise WorktreeError(
                "worktree_unmerged",
                "工作树分支包含尚未合并的提交，不能中止清理（请先合并或保留分支）",
                409,
            )
        self._remove_worktree_git(
            Path(row["repo_root"]),
            path,
            row["branch"],
            force=True,
            base_commit=row.get("base_commit"),
        )
        return self._set_status(worktree_id, "removed", removed=True)

    # -- diff / merge ------------------------------------------------------
    def _diff_data(
        self, row: dict[str, Any], *, allow_truncated: bool = False
    ) -> dict[str, Any]:
        worktree_path = Path(row["path"])
        repo = Path(row["repo_root"])
        if not worktree_path.is_dir():
            raise WorktreeError(
                "worktree_missing", f"工作树目录已丢失：{worktree_path}", 409
            )
        base_tree = row["base_tree"]
        with tempfile.TemporaryDirectory(prefix="budian-diff-") as tmp:
            index_path = os.path.join(tmp, "index")
            env = self._git_env(
                GIT_INDEX_FILE=index_path, GIT_WORK_TREE=str(worktree_path)
            )
            self._run_git(
                ["-C", str(worktree_path), "read-tree", base_tree], env=env
            )
            self._run_git(
                ["-C", str(worktree_path), "add", "-A", "--", "."], env=env
            )
            child_tree = (
                self._run_git(
                    ["-C", str(worktree_path), "write-tree"], env=env
                ).stdout
                or ""
            ).strip()
        if not child_tree:
            raise WorktreeError("git_failed", "git write-tree 未返回 tree", 500)

        limit = max(0, int(MAX_PATCH_CHARS))
        raw_patch, overflow = self._run_git_bounded(
            [
                "-C",
                str(repo),
                "diff-tree",
                "-r",
                "-p",
                "--binary",
                "--no-renames",
                "--full-index",
                "--no-ext-diff",
                "--no-textconv",
                base_tree,
                child_tree,
            ],
            max_chars=limit + 1,
        )
        if len(raw_patch) > limit or overflow:
            if not allow_truncated:
                raise WorktreeError(
                    "patch_too_large",
                    f"工作树补丁超过大小上限（{limit} 字符），已拒绝",
                    413,
                )
            patch = raw_patch[:limit]
            truncated = True
            patch_chars = max(len(raw_patch), limit + 1)
        else:
            patch = raw_patch
            truncated = False
            patch_chars = len(patch)
        name_status = (
            self._run_git(
                [
                    "-C",
                    str(repo),
                    "diff-tree",
                    "-r",
                    "-z",
                    "--name-status",
                    "--no-renames",
                    base_tree,
                    child_tree,
                ]
            ).stdout
            or ""
        )
        files = _parse_name_status(name_status)
        return {
            "base_tree": base_tree,
            "base_commit": row["base_commit"],
            "child_tree": child_tree,
            "files": files,
            "patch": patch,
            "dirty": child_tree != base_tree,
            "patch_chars": patch_chars,
            "truncated": truncated,
        }

    def diff(self, worktree_id: str) -> dict[str, Any]:
        row = self.get(worktree_id)
        return self._diff_data(row, allow_truncated=True)

    def _parent_workspace_matches(
        self,
        conn,
        row: dict[str, Any],
        parent: dict[str, Any],
        parent_workspace: str,
    ) -> bool:
        try:
            ws_real = os.path.realpath(parent_workspace)
            repo_real = os.path.realpath(row["repo_root"])
        except (OSError, TypeError, ValueError):
            return False
        parent_project = parent.get("project_id")
        if parent_project is not None and parent_project != row["project_id"]:
            return False
        parent_root = parent.get("project_workspace_id")
        if parent_root is not None and parent_root != row["project_root_id"]:
            return False
        if ws_real == repo_real:
            return True
        if (
            parent_project == row["project_id"]
            and parent_root == row["project_root_id"]
            and parent.get("run_location") == "worktree"
        ):
            candidates = conn.execute(
                "SELECT path, repo_root, project_id, project_root_id "
                "FROM workspace_worktrees WHERE session_id=? AND status='active'",
                (parent["id"],),
            ).fetchall()
            for candidate in candidates:
                try:
                    if (
                        os.path.realpath(candidate["path"]) == ws_real
                        and os.path.realpath(candidate["repo_root"]) == repo_real
                        and candidate["project_id"] == row["project_id"]
                        and candidate["project_root_id"] == row["project_root_id"]
                    ):
                        return True
                except (OSError, TypeError, ValueError):
                    continue
        return False

    def merge(
        self,
        worktree_id: str,
        *,
        parent_session_id: str | None = None,
    ) -> dict[str, Any]:
        conn = self._open()
        patch_applied = False
        committed = False
        applied_patch: str | None = None
        applied_parent_workspace: str | None = None
        try:
            # Serialize the active-run check, snapshot, apply and status update
            # with run creation / workspace rebinding writes.
            conn.execute("BEGIN IMMEDIATE")
            row_row = conn.execute(
                "SELECT * FROM workspace_worktrees WHERE id=?", (worktree_id,)
            ).fetchone()
            if row_row is None:
                raise WorktreeError(
                    "worktree_not_found", f"工作树不存在：{worktree_id}", 404
                )
            row = dict(row_row)
            if row["status"] not in ("active", "merged"):
                raise WorktreeError(
                    "invalid_state",
                    f"工作树状态是 {row['status']}，不能合并",
                    409,
                )
            parent_id = parent_session_id or row.get("parent_session_id")
            if not parent_id:
                raise WorktreeError("session_not_found", "未找到父会话", 404)
            parent_row = conn.execute(
                "SELECT * FROM sessions WHERE id=?", (parent_id,)
            ).fetchone()
            if parent_row is None:
                raise WorktreeError(
                    "session_not_found", f"父会话不存在：{parent_id}", 404
                )
            parent = dict(parent_row)
            active = conn.execute(
                "SELECT 1 FROM runs WHERE session_id=? AND status='running' LIMIT 1",
                (parent_id,),
            ).fetchone()
            if active is not None:
                raise WorktreeError("parent_busy", "父会话正在运行，不能合并", 409)

            parent_workspace = parent.get("workspace")
            if not parent_workspace or not os.path.isdir(parent_workspace):
                raise WorktreeError(
                    "parent_mismatch",
                    f"父会话的工作目录不可用：{parent_workspace}",
                    400,
                )
            if not self._parent_workspace_matches(
                conn, row, parent, parent_workspace
            ):
                raise WorktreeError(
                    "parent_mismatch",
                    "父会话的工作目录不在该项目根（或其 worktree）中",
                    400,
                )

            parent_commit, parent_tree = self.snapshot_tree(parent_workspace)
            if parent_tree != row["base_tree"]:
                raise WorktreeError(
                    "parent_drift",
                    "父工作区自快照后已发生变化，拒绝合并",
                    409,
                )

            child = self._diff_data(row)
            if not child["patch"] or not child["files"]:
                raise WorktreeError(
                    "nothing_to_merge", "子工作树没有可合并的修改", 409
                )

            check = self._run_git(
                ["-C", parent_workspace, "apply", "--check", "--index", "-"],
                input_text=child["patch"],
                check=False,
            )
            if check.returncode != 0:
                raise WorktreeError(
                    "merge_conflict",
                    "补丁无法干净地应用到父工作区："
                    + self._git_error_detail(check),
                    409,
                )
            applied_result = self._run_git(
                ["-C", parent_workspace, "apply", "--index", "-"],
                input_text=child["patch"],
                check=False,
            )
            if applied_result.returncode != 0:
                raise WorktreeError(
                    "merge_conflict",
                    "应用补丁失败："
                    + self._git_error_detail(applied_result),
                    409,
                )
            patch_applied = True
            applied_patch = child["patch"]
            applied_parent_workspace = parent_workspace

            now = utc_now()
            conn.execute(
                "UPDATE workspace_worktrees SET status='merged', updated_at=? "
                "WHERE id=?",
                (now, worktree_id),
            )
            conn.commit()
            committed = True
        except BaseException as exc:
            try:
                conn.rollback()
            except Exception:
                pass
            if (
                patch_applied
                and not committed
                and applied_patch is not None
                and applied_parent_workspace is not None
            ):
                try:
                    reverted = self._run_git(
                        [
                            "-C",
                            applied_parent_workspace,
                            "apply",
                            "-R",
                            "--index",
                            "-",
                        ],
                        input_text=applied_patch,
                        check=False,
                    )
                except Exception as revert_exc:  # noqa: BLE001
                    raise WorktreeError(
                        "merge_rollback_failed",
                        "合并补丁已应用到父工作区，但写入数据库失败且无法回滚"
                        f"父工作区：{revert_exc}",
                        500,
                    ) from exc
                if reverted.returncode != 0:
                    raise WorktreeError(
                        "merge_rollback_failed",
                        "合并补丁已应用到父工作区，但写入数据库失败且无法回滚"
                        "父工作区：" + self._git_error_detail(reverted),
                        500,
                    ) from exc
            raise
        finally:
            conn.close()
        return {
            "worktree_id": worktree_id,
            "status": "merged",
            "files": child["files"],
            "base_tree": row["base_tree"],
            "base_commit": row["base_commit"],
            "parent_tree": parent_tree,
            "parent_commit": parent_commit,
            "child_tree": child["child_tree"],
            "merged_at": now,
        }

    # -- removal / reconciliation -----------------------------------------
    def remove(self, worktree_id: str, *, force: bool = False) -> dict[str, Any]:
        row = self.get(worktree_id)
        if row["status"] == "removed":
            return row
        path = Path(row["path"])
        state, detail = self._cleanliness(path)
        if state == "error":
            raise WorktreeError(
                "git_failed", f"无法检查工作树状态：{detail}", 500
            )
        if state == "dirty" and not force:
            raise WorktreeError(
                "worktree_dirty",
                "工作树有未提交修改或被忽略文件，不能删除（确需删除请显式 force=True）"
                + (f"：{detail}" if detail else ""),
                409,
            )
        if not force and not self._branch_merged(
            Path(row["repo_root"]), row.get("branch"), row.get("base_commit")
        ):
            raise WorktreeError(
                "worktree_unmerged",
                "工作树分支包含尚未合并的提交，拒绝删除分支"
                "（请先合并，或显式 force=True 删除工作树但保留分支）",
                409,
            )
        self._remove_worktree_git(
            Path(row["repo_root"]),
            path,
            row["branch"],
            force=bool(force) or state == "dirty",
            base_commit=row.get("base_commit"),
        )
        return self._set_status(worktree_id, "removed", removed=True)

    def _reconcile_managed_repos(self, rows: list[dict[str, Any]]) -> list[str]:
        repos: set[str] = set()
        for row in rows:
            repo_root = row.get("repo_root")
            if repo_root:
                repos.add(os.path.realpath(repo_root))
        conn = self._open()
        try:
            roots = conn.execute("SELECT path FROM project_roots").fetchall()
        finally:
            conn.close()
        for root in roots:
            path = root["path"]
            if path and os.path.isdir(path) and self.is_git_root(path):
                repos.add(os.path.realpath(path))
        return sorted(repos)

    def reconcile(self) -> dict[str, list[dict[str, Any]]]:
        """Best-effort cleanup of half-created and orphaned worktrees.

        Never raises: failures are reported in ``errors``.
        """

        report: dict[str, list[dict[str, Any]]] = {
            "removed": [],
            "skipped": [],
            "errors": [],
        }
        try:
            rows = self._all_rows()
        except Exception as exc:  # noqa: BLE001
            report["errors"].append({"id": None, "path": None, "error": str(exc)})
            return report

        known_paths: set[str] = set()
        for row in rows:
            try:
                known_paths.add(os.path.realpath(row["path"]))
            except Exception:  # noqa: BLE001
                known_paths.add(str(row.get("path")))

        for row in rows:
            row_id = row.get("id")
            row_path = row.get("path")
            try:
                if row["status"] == "creating":
                    session = None
                    if row.get("session_id"):
                        session = self.store.get_session(row["session_id"])
                    workspace_match = bool(
                        session
                        and session.get("workspace")
                        and row_path
                        and os.path.realpath(session["workspace"])
                        == os.path.realpath(row_path)
                        and os.path.isdir(row_path)
                    )
                    if workspace_match:
                        self._set_status(row_id, "active")
                        continue
                    state, detail = self._cleanliness(Path(row_path or ""))
                    if state == "clean":
                        if not self._branch_merged(
                            Path(row["repo_root"]),
                            row.get("branch"),
                            row.get("base_commit"),
                        ):
                            report["skipped"].append(
                                {"id": row_id, "path": row_path, "reason": "unmerged"}
                            )
                            continue
                        self._remove_worktree_git(
                            Path(row["repo_root"]),
                            Path(row_path),
                            row.get("branch"),
                            force=True,
                            base_commit=row.get("base_commit"),
                        )
                        self._set_status(row_id, "removed", removed=True)
                        report["removed"].append(
                            {
                                "id": row_id,
                                "path": row_path,
                                "reason": "creating_without_session",
                            }
                        )
                    elif state == "dirty":
                        report["skipped"].append(
                            {"id": row_id, "path": row_path, "reason": "dirty"}
                        )
                    else:
                        report["errors"].append(
                            {
                                "id": row_id,
                                "path": row_path,
                                "error": detail or "无法检查工作树状态",
                            }
                        )
                elif row["status"] == "active":
                    if row.get("session_id") and self.store.get_session(
                        row["session_id"]
                    ) is not None:
                        continue
                    state, detail = self._cleanliness(Path(row_path or ""))
                    if state == "clean":
                        if not self._branch_merged(
                            Path(row["repo_root"]),
                            row.get("branch"),
                            row.get("base_commit"),
                        ):
                            report["skipped"].append(
                                {"id": row_id, "path": row_path, "reason": "unmerged"}
                            )
                            continue
                        self._remove_worktree_git(
                            Path(row["repo_root"]),
                            Path(row_path),
                            row.get("branch"),
                            force=True,
                            base_commit=row.get("base_commit"),
                        )
                        self._set_status(row_id, "removed", removed=True)
                        report["removed"].append(
                            {
                                "id": row_id,
                                "path": row_path,
                                "reason": "session_missing",
                            }
                        )
                    elif state == "dirty":
                        report["skipped"].append(
                            {"id": row_id, "path": row_path, "reason": "dirty"}
                        )
                    else:
                        report["errors"].append(
                            {
                                "id": row_id,
                                "path": row_path,
                                "error": detail or "无法检查工作树状态",
                            }
                        )
            except Exception as exc:  # noqa: BLE001 - reconcile must not raise
                report["errors"].append(
                    {"id": row_id, "path": row_path, "error": str(exc)}
                )

        try:
            repos = self._reconcile_managed_repos(rows)
        except Exception as exc:  # noqa: BLE001
            report["errors"].append({"id": None, "path": None, "error": str(exc)})
            return report

        for repo_text in repos:
            repo = Path(repo_text)
            try:
                listed = self._run_git(
                    ["-C", repo_text, "worktree", "list", "--porcelain"], check=False
                )
                if listed.returncode != 0:
                    report["errors"].append(
                        {
                            "id": None,
                            "path": repo_text,
                            "error": self._git_error_detail(listed),
                        }
                    )
                    continue
                base = self._base_for(repo)
                base_real = os.path.realpath(str(base))
                repo_real = os.path.realpath(repo_text)
                for entry in _parse_worktree_list(listed.stdout or ""):
                    wt_path = entry.get("path")
                    if not wt_path:
                        continue
                    wt_real = os.path.realpath(wt_path)
                    if wt_real == repo_real:
                        continue
                    if not _within(wt_real, base_real):
                        continue
                    if wt_real in known_paths:
                        continue
                    branch_ref = entry.get("branch_ref") or ""
                    branch = (
                        branch_ref[len("refs/heads/"):]
                        if branch_ref.startswith("refs/heads/")
                        else None
                    )
                    state, detail = self._cleanliness(Path(wt_path))
                    if state == "clean":
                        branch_to_delete = (
                            branch
                            if branch and branch.startswith("budian/wt/")
                            else None
                        )
                        if not self._branch_merged(repo, branch_to_delete):
                            report["skipped"].append(
                                {"id": None, "path": wt_path, "reason": "unmerged"}
                            )
                            continue
                        self._remove_worktree_git(
                            repo,
                            Path(wt_path),
                            branch_to_delete,
                            force=True,
                        )
                        report["removed"].append(
                            {"id": None, "path": wt_path, "reason": "orphan"}
                        )
                    elif state == "dirty":
                        report["skipped"].append(
                            {"id": None, "path": wt_path, "reason": "dirty"}
                        )
                    else:
                        report["errors"].append(
                            {
                                "id": None,
                                "path": wt_path,
                                "error": detail or "无法检查工作树状态",
                            }
                        )
            except Exception as exc:  # noqa: BLE001 - reconcile must not raise
                report["errors"].append(
                    {"id": None, "path": repo_text, "error": str(exc)}
                )

        return report
