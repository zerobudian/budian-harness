"""Project / project-root management and session workspace binding.

The schema (v5) stores projects, their roots and the session binding columns in
SQLite.  This module owns the validation rules around those rows:

* a project root must be an existing absolute directory (symlinks resolved);
* filesystem roots, system directories, over-broad home roots and anything
  related to ``data_dir`` are refused;
* roots cannot be equal to or nested inside each other (globally across
  unarchived projects, which is stricter than required but avoids surprises);
* sessions may only be (re)bound while idle and session workspaces must stay in
  sync with the bound root / worktree row.

All SQL is parameterised.  Timestamps come from ``store.utc_now`` and ids from
``ids.new_id``.
"""

from __future__ import annotations

import os
import sqlite3
from collections.abc import Iterable
from typing import Any

from .db import connect
from .ids import new_id
from .store import EventStore, utc_now

# Directories that are never acceptable as a project root, including all of
# their descendants.
SYSTEM_DIRECTORIES = (
    "/bin",
    "/boot",
    "/dev",
    "/etc",
    "/lib",
    "/lib32",
    "/lib64",
    "/proc",
    "/run",
    "/sbin",
    "/sys",
    "/usr",
    "/var",
)

# Over-broad locations: the directory itself is refused, but a normal project
# folder below them (e.g. /home/alice/code) is allowed.
TOO_BROAD_DIRECTORIES = (
    "/root",
    "/home",
    "/sdcard",
)


class WorkspaceError(Exception):
    """Structured error carrying a machine-readable code and HTTP status."""

    def __init__(self, code: str, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = int(status_code)

    def __str__(self) -> str:  # pragma: no cover - trivial
        return self.message


def _within(path: str, parent: str) -> bool:
    """True when ``path`` equals ``parent`` or is below it (both absolute)."""

    if path == parent:
        return True
    if parent == os.sep:
        return True
    return path.startswith(parent + os.sep)


def _nested(first: str, second: str) -> bool:
    return _within(first, second) or _within(second, first)


def canonical_workspace_root(path: Any, *, data_dir: Any = None) -> str:
    """Validate and canonicalise a project root path.

    Returns ``os.path.realpath`` of the path (so symlinks are resolved).
    Raises :class:`WorkspaceError` with codes ``invalid_root``, ``root_missing``
    or ``root_forbidden``.
    """

    if isinstance(path, os.PathLike):
        path = os.fspath(path)
    if not isinstance(path, str) or not path.strip():
        raise WorkspaceError("invalid_root", "工作区根目录不能为空", 400)
    text = path.strip()
    if not os.path.isabs(text):
        raise WorkspaceError("invalid_root", f"工作区根目录必须是绝对路径：{text}", 400)

    raw = os.path.normpath(text)
    resolved = os.path.realpath(text)

    # Forbidden locations are checked before existence so that e.g.
    # /etc/does-not-exist or /sdcard on a host without it still yields
    # root_forbidden rather than root_missing.
    if raw == os.sep or resolved == os.sep:
        raise WorkspaceError("root_forbidden", "不能把文件系统根目录作为项目根", 400)
    for directory in SYSTEM_DIRECTORIES:
        if _within(raw, directory) or _within(resolved, directory):
            raise WorkspaceError(
                "root_forbidden", f"不能把系统目录作为项目根：{directory}", 400
            )
    for directory in TOO_BROAD_DIRECTORIES:
        if raw == directory or resolved == directory:
            raise WorkspaceError(
                "root_forbidden", f"这个目录过宽，不能作为项目根：{directory}", 400
            )

    if data_dir is not None:
        data_text = os.fspath(data_dir) if isinstance(data_dir, os.PathLike) else str(data_dir)
        if data_text:
            data_resolved = os.path.realpath(os.path.expanduser(data_text))
            if _within(resolved, data_resolved) or _within(data_resolved, resolved):
                raise WorkspaceError(
                    "root_forbidden",
                    f"项目根不能是应用数据目录、其父目录或其子目录：{data_resolved}",
                    400,
                )

    if not os.path.exists(resolved):
        raise WorkspaceError("root_missing", f"工作区根目录不存在：{resolved}", 400)
    if not os.path.isdir(resolved):
        raise WorkspaceError("invalid_root", f"工作区根路径不是目录：{resolved}", 400)
    return resolved


class WorkspaceService:
    """Projects, project roots and session workspace bindings."""

    def __init__(self, store: EventStore, *, data_dir: Any = None) -> None:
        self.store = store
        self.data_dir = data_dir

    # -- low-level helpers -------------------------------------------------
    def _open(self):
        return connect(self.store.db_path)

    @staticmethod
    def _root_dicts(conn, project_ids: Iterable[str]) -> dict[str, list[dict[str, Any]]]:
        ids = list(project_ids)
        if not ids:
            return {}
        placeholders = ",".join("?" for _ in ids)
        rows = conn.execute(
            "SELECT * FROM project_roots WHERE project_id IN (" + placeholders + ") "
            "ORDER BY is_primary DESC, created_at ASC, id ASC",
            ids,
        ).fetchall()
        grouped: dict[str, list[dict[str, Any]]] = {pid: [] for pid in ids}
        for row in rows:
            grouped.setdefault(row["project_id"], []).append(dict(row))
        return grouped

    def _project_with_roots(self, conn, row: Any) -> dict[str, Any]:
        project = dict(row)
        project["roots"] = self._root_dicts(conn, [project["id"]]).get(project["id"], [])
        return project

    def _require_project(self, conn, project_id: str) -> dict[str, Any]:
        row = conn.execute("SELECT * FROM projects WHERE id=?", (project_id,)).fetchone()
        if row is None:
            raise WorkspaceError("project_not_found", f"项目不存在：{project_id}", 404)
        return dict(row)

    def _existing_roots(
        self,
        conn,
        *,
        project_id: str | None = None,
        unarchive_project_id: str | None = None,
    ) -> list[dict[str, Any]]:
        if unarchive_project_id is not None:
            rows = conn.execute(
                "SELECT r.id, r.project_id, r.path FROM project_roots r "
                "JOIN projects p ON p.id=r.project_id "
                "WHERE p.archived=0 AND r.project_id != ?",
                (unarchive_project_id,),
            ).fetchall()
        elif project_id is not None:
            rows = conn.execute(
                "SELECT r.id, r.project_id, r.path FROM project_roots r "
                "JOIN projects p ON p.id=r.project_id "
                "WHERE r.project_id = ? OR p.archived = 0",
                (project_id,),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT r.id, r.project_id, r.path FROM project_roots r "
                "JOIN projects p ON p.id=r.project_id WHERE p.archived=0"
            ).fetchall()
        return [dict(row) for row in rows]

    @staticmethod
    def _ensure_no_conflicts(new_paths: list[str], existing: list[dict[str, Any]]) -> None:
        seen: dict[str, None] = {}
        for path in new_paths:
            if path in seen:
                raise WorkspaceError(
                    "root_duplicate", f"同一个项目里有重复的根目录：{path}", 409
                )
            for previous in seen:
                if _nested(path, previous):
                    raise WorkspaceError(
                        "root_nested",
                        f"项目根目录不能互相嵌套：{previous} 和 {path}",
                        409,
                    )
            seen[path] = None
        for other in existing:
            other_path = other.get("path")
            if not isinstance(other_path, str) or not other_path:
                continue
            for path in new_paths:
                if path == other_path:
                    raise WorkspaceError(
                        "root_duplicate", f"根目录已被其他项目使用：{path}", 409
                    )
                if _nested(path, other_path):
                    raise WorkspaceError(
                        "root_nested",
                        f"根目录与其他项目的根目录嵌套：{other_path} 和 {path}",
                        409,
                    )

    @staticmethod
    def _clean_project_name(name: Any) -> str:
        if not isinstance(name, str) or not name.strip():
            raise WorkspaceError("invalid_name", "项目名称不能为空", 400)
        return name.strip()

    # -- projects ----------------------------------------------------------
    def list_projects(self, include_archived: bool = False) -> list[dict[str, Any]]:
        conn = self._open()
        try:
            if include_archived:
                rows = conn.execute(
                    "SELECT * FROM projects ORDER BY created_at ASC, id ASC"
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM projects WHERE archived=0 ORDER BY created_at ASC, id ASC"
                ).fetchall()
            projects = [dict(row) for row in rows]
            roots_by_project = self._root_dicts(conn, [p["id"] for p in projects])
            for project in projects:
                project["roots"] = roots_by_project.get(project["id"], [])
            return projects
        finally:
            conn.close()

    def get_project(self, project_id: str) -> dict[str, Any]:
        conn = self._open()
        try:
            row = conn.execute("SELECT * FROM projects WHERE id=?", (project_id,)).fetchone()
            if row is None:
                raise WorkspaceError("project_not_found", f"项目不存在：{project_id}", 404)
            return self._project_with_roots(conn, row)
        finally:
            conn.close()

    def get_root(self, root_id: str) -> dict[str, Any]:
        conn = self._open()
        try:
            row = conn.execute(
                "SELECT * FROM project_roots WHERE id=?", (root_id,)
            ).fetchone()
            if row is None:
                raise WorkspaceError("root_not_found", f"项目根不存在：{root_id}", 404)
            return dict(row)
        finally:
            conn.close()

    def list_roots(self, project_id: str) -> list[dict[str, Any]]:
        conn = self._open()
        try:
            self._require_project(conn, project_id)
            return self._root_dicts(conn, [project_id]).get(project_id, [])
        finally:
            conn.close()

    def create_project(
        self,
        name: str,
        roots: Any,
        primary_index: int = 0,
    ) -> dict[str, Any]:
        project_name = self._clean_project_name(name)
        if not isinstance(roots, (list, tuple)) or not roots:
            raise WorkspaceError("invalid_root", "项目至少需要一个根目录", 400)

        parsed: list[dict[str, str]] = []
        for entry in roots:
            if isinstance(entry, (str, os.PathLike)):
                raw_path: Any = entry
                label = ""
            elif isinstance(entry, dict):
                raw_path = entry.get("path")
                label = entry.get("label", "") or ""
                if not isinstance(label, str):
                    raise WorkspaceError("invalid_root", "根目录 label 必须是字符串", 400)
            else:
                raise WorkspaceError(
                    "invalid_root", "根目录必须是路径字符串或 {path,label} 对象", 400
                )
            canonical = canonical_workspace_root(raw_path, data_dir=self.data_dir)
            parsed.append({"path": canonical, "label": label.strip()})

        if (
            not isinstance(primary_index, int)
            or isinstance(primary_index, bool)
            or primary_index < 0
            or primary_index >= len(parsed)
        ):
            raise WorkspaceError(
                "invalid_primary",
                f"primary_index 越界：{primary_index!r}（根目录数量 {len(parsed)}）",
                400,
            )

        conn = self._open()
        try:
            existing = self._existing_roots(conn)
            self._ensure_no_conflicts([item["path"] for item in parsed], existing)
            project_id = new_id("prj")
            now = utc_now()
            with conn:
                conn.execute(
                    "INSERT INTO projects(id, name, created_at, updated_at, archived) "
                    "VALUES(?,?,?,?,0)",
                    (project_id, project_name, now, now),
                )
                for index, item in enumerate(parsed):
                    conn.execute(
                        "INSERT INTO project_roots"
                        "(id, project_id, label, path, is_primary, created_at) "
                        "VALUES(?,?,?,?,?,?)",
                        (
                            new_id("root"),
                            project_id,
                            item["label"],
                            item["path"],
                            1 if index == primary_index else 0,
                            now,
                        ),
                    )
            return self.get_project(project_id)
        finally:
            conn.close()

    def update_project(
        self,
        project_id: str,
        name: str | None = None,
        archived: Any = None,
    ) -> dict[str, Any]:
        conn = self._open()
        try:
            row = self._require_project(conn, project_id)
            updates: dict[str, Any] = {}
            if name is not None:
                updates["name"] = self._clean_project_name(name)
            if archived is not None:
                new_archived = 1 if archived else 0
                if row["archived"] and not new_archived:
                    roots = conn.execute(
                        "SELECT path FROM project_roots WHERE project_id=?",
                        (project_id,),
                    ).fetchall()
                    self._ensure_no_conflicts(
                        [item["path"] for item in roots],
                        self._existing_roots(conn, unarchive_project_id=project_id),
                    )
                updates["archived"] = new_archived
            if not updates:
                return self._project_with_roots(conn, row)
            updates["updated_at"] = utc_now()
            assignments = ", ".join(f"{key}=?" for key in updates)
            with conn:
                conn.execute(
                    f"UPDATE projects SET {assignments} WHERE id=?",
                    (*updates.values(), project_id),
                )
            return self.get_project(project_id)
        finally:
            conn.close()

    def delete_project(self, project_id: str) -> dict[str, Any]:
        conn = self._open()
        try:
            self._require_project(conn, project_id)
            session_row = conn.execute(
                "SELECT COUNT(*) AS count FROM sessions WHERE project_id=?",
                (project_id,),
            ).fetchone()
            worktree_row = conn.execute(
                "SELECT COUNT(*) AS count FROM workspace_worktrees "
                "WHERE project_id=? AND status != 'removed'",
                (project_id,),
            ).fetchone()
            if int(session_row["count"] or 0) > 0 or int(worktree_row["count"] or 0) > 0:
                raise WorkspaceError(
                    "project_in_use",
                    "项目仍被会话或工作树引用，不能删除",
                    409,
                )
            with conn:
                conn.execute("DELETE FROM projects WHERE id=?", (project_id,))
            return {"id": project_id, "deleted": True}
        finally:
            conn.close()

    # -- roots -------------------------------------------------------------
    def add_root(
        self,
        project_id: str,
        path: str,
        label: str = "",
        primary: bool = False,
    ) -> dict[str, Any]:
        if not isinstance(label, str):
            raise WorkspaceError("invalid_root", "根目录 label 必须是字符串", 400)
        canonical = canonical_workspace_root(path, data_dir=self.data_dir)
        conn = self._open()
        try:
            self._require_project(conn, project_id)
            self._ensure_no_conflicts(
                [canonical], self._existing_roots(conn, project_id=project_id)
            )
            root_id = new_id("root")
            now = utc_now()
            with conn:
                if primary:
                    conn.execute(
                        "UPDATE project_roots SET is_primary=0 WHERE project_id=?",
                        (project_id,),
                    )
                conn.execute(
                    "INSERT INTO project_roots"
                    "(id, project_id, label, path, is_primary, created_at) "
                    "VALUES(?,?,?,?,?,?)",
                    (root_id, project_id, label.strip(), canonical, 1 if primary else 0, now),
                )
                conn.execute(
                    "UPDATE projects SET updated_at=? WHERE id=?", (now, project_id)
                )
            return self.get_root(root_id)
        except sqlite3.IntegrityError as exc:
            raise WorkspaceError(
                "root_duplicate", f"根目录已存在于项目中：{canonical}", 409
            ) from exc
        finally:
            conn.close()

    def remove_root(self, project_id: str, root_id: str) -> dict[str, Any]:
        conn = self._open()
        try:
            self._require_project(conn, project_id)
            row = conn.execute(
                "SELECT * FROM project_roots WHERE id=? AND project_id=?",
                (root_id, project_id),
            ).fetchone()
            if row is None:
                raise WorkspaceError("root_not_found", f"项目根不存在：{root_id}", 404)
            session_row = conn.execute(
                "SELECT COUNT(*) AS count FROM sessions WHERE project_workspace_id=?",
                (root_id,),
            ).fetchone()
            worktree_row = conn.execute(
                "SELECT COUNT(*) AS count FROM workspace_worktrees "
                "WHERE project_root_id=? AND status != 'removed'",
                (root_id,),
            ).fetchone()
            if int(session_row["count"] or 0) > 0 or int(worktree_row["count"] or 0) > 0:
                raise WorkspaceError(
                    "root_in_use", "项目根仍被会话或工作树引用，不能删除", 409
                )
            now = utc_now()
            with conn:
                conn.execute("DELETE FROM project_roots WHERE id=?", (root_id,))
                if row["is_primary"]:
                    replacement = conn.execute(
                        "SELECT id FROM project_roots WHERE project_id=? "
                        "ORDER BY created_at ASC, id ASC LIMIT 1",
                        (project_id,),
                    ).fetchone()
                    if replacement is not None:
                        conn.execute(
                            "UPDATE project_roots SET is_primary=1 WHERE id=?",
                            (replacement["id"],),
                        )
                conn.execute(
                    "UPDATE projects SET updated_at=? WHERE id=?", (now, project_id)
                )
            return {"id": root_id, "removed": True}
        finally:
            conn.close()

    def resolve_root(self, project_id: str, root_id: str | None = None) -> dict[str, Any]:
        conn = self._open()
        try:
            self._require_project(conn, project_id)
            if root_id is not None:
                row = conn.execute(
                    "SELECT * FROM project_roots WHERE id=? AND project_id=?",
                    (root_id, project_id),
                ).fetchone()
                if row is None:
                    raise WorkspaceError(
                        "root_not_found", f"项目根不存在或不属于该项目：{root_id}", 404
                    )
                return dict(row)
            row = conn.execute(
                "SELECT * FROM project_roots WHERE project_id=? "
                "ORDER BY is_primary DESC, created_at ASC, id ASC LIMIT 1",
                (project_id,),
            ).fetchone()
            if row is None:
                raise WorkspaceError(
                    "root_not_found", f"项目没有可用的根目录：{project_id}", 404
                )
            return dict(row)
        finally:
            conn.close()

    # -- session binding ---------------------------------------------------
    def bind_session(
        self,
        session_id: str,
        project_id: str,
        root_id: str,
        run_location: str = "current",
    ) -> dict[str, Any]:
        if run_location not in ("current", "worktree"):
            raise WorkspaceError(
                "invalid_location", f"run_location 只能是 current 或 worktree：{run_location}", 400
            )
        conn = self._open()
        try:
            session_row = conn.execute(
                "SELECT * FROM sessions WHERE id=?", (session_id,)
            ).fetchone()
            if session_row is None:
                raise WorkspaceError("session_not_found", f"会话不存在：{session_id}", 404)
            self._require_project(conn, project_id)
            root_row = conn.execute(
                "SELECT * FROM project_roots WHERE id=?", (root_id,)
            ).fetchone()
            if root_row is None:
                raise WorkspaceError("root_not_found", f"项目根不存在：{root_id}", 404)
            root = dict(root_row)
            if root["project_id"] != project_id:
                raise WorkspaceError(
                    "root_mismatch", "项目根不属于指定项目", 400
                )
            workspace = session_row["workspace"]
            if not workspace:
                raise WorkspaceError(
                    "workspace_mismatch", "会话还没有工作目录，不能绑定项目根", 400
                )
            if os.path.realpath(workspace) != os.path.realpath(root["path"]):
                raise WorkspaceError(
                    "workspace_mismatch",
                    f"会话工作目录与项目根不一致：{workspace} != {root['path']}",
                    400,
                )
            if self.store.active_run(session_id) is not None:
                raise WorkspaceError(
                    "session_busy", "会话正在运行，不能绑定工作区", 409
                )
            old_workspace = workspace
            new_workspace = root["path"]
            now = utc_now()
            with conn:
                conn.execute(
                    "UPDATE sessions SET workspace=?, project_id=?, "
                    "project_workspace_id=?, run_location=?, updated_at=? WHERE id=?",
                    (new_workspace, project_id, root_id, run_location, now, session_id),
                )
        finally:
            conn.close()
        self.store.append_event(
            session_id,
            "session.workspace_bound",
            {
                "old_workspace": old_workspace,
                "new_workspace": new_workspace,
                "project_id": project_id,
                "root_id": root_id,
                "run_location": run_location,
                "at": now,
            },
        )
        return self.store.get_session(session_id)  # type: ignore[return-value]

    def rebind_session(self, session_id: str, root_id: str) -> dict[str, Any]:
        conn = self._open()
        try:
            session_row = conn.execute(
                "SELECT * FROM sessions WHERE id=?", (session_id,)
            ).fetchone()
            if session_row is None:
                raise WorkspaceError("session_not_found", f"会话不存在：{session_id}", 404)
            session = dict(session_row)
            project_id = session["project_id"]
            if not project_id:
                raise WorkspaceError(
                    "session_not_bound", "会话尚未绑定项目，不能重绑根目录", 400
                )
            if session["run_location"] != "current":
                raise WorkspaceError(
                    "worktree_session", "worktree 会话不能重绑项目根目录", 409
                )
            root_row = conn.execute(
                "SELECT * FROM project_roots WHERE id=?", (root_id,)
            ).fetchone()
            if root_row is None:
                raise WorkspaceError("root_not_found", f"项目根不存在：{root_id}", 404)
            root = dict(root_row)
            if root["project_id"] != project_id:
                raise WorkspaceError(
                    "root_mismatch", "新根不属于会话当前绑定的项目", 400
                )
            if self.store.active_run(session_id) is not None:
                raise WorkspaceError(
                    "session_busy", "会话正在运行，不能重绑工作区", 409
                )
            children = self.store.list_children(session_id)
            if any(
                child.get("agent_status") in ("running", "idle") for child in children
            ):
                raise WorkspaceError(
                    "session_busy", "会话仍有运行中或空闲中的子代理，不能重绑工作区", 409
                )
            old_workspace = session["workspace"]
            new_workspace = root["path"]
            now = utc_now()
            with conn:
                conn.execute(
                    "UPDATE sessions SET workspace=?, project_workspace_id=?, updated_at=? "
                    "WHERE id=?",
                    (new_workspace, root_id, now, session_id),
                )
        finally:
            conn.close()
        self.store.append_event(
            session_id,
            "session.workspace_rebound",
            {
                "old_workspace": old_workspace,
                "new_workspace": new_workspace,
                "project_id": project_id,
                "root_id": root_id,
                "at": now,
            },
        )
        return self.store.get_session(session_id)  # type: ignore[return-value]

    def validate_session_workspace(self, session_id: str, cwd: str) -> str:
        conn = self._open()
        try:
            session_row = conn.execute(
                "SELECT * FROM sessions WHERE id=?", (session_id,)
            ).fetchone()
            if session_row is None:
                raise WorkspaceError("session_not_found", f"会话不存在：{session_id}", 404)
            session = dict(session_row)

            if session.get("run_location") == "worktree":
                worktree_row = conn.execute(
                    "SELECT * FROM workspace_worktrees WHERE session_id=? AND status='active' "
                    "ORDER BY created_at DESC LIMIT 1",
                    (session_id,),
                ).fetchone()
                if worktree_row is None:
                    raise WorkspaceError(
                        "worktree_missing", "worktree 会话没有活跃的工作树记录", 409
                    )
                worktree = dict(worktree_row)
                worktree_path = worktree["path"]
                if not worktree_path or not os.path.isdir(worktree_path):
                    raise WorkspaceError(
                        "worktree_missing", f"工作树目录已丢失：{worktree_path}", 409
                    )
                if not session.get("workspace") or os.path.realpath(
                    session["workspace"]
                ) != os.path.realpath(worktree_path):
                    raise WorkspaceError(
                        "workspace_mismatch", "会话工作目录与工作树记录不一致", 409
                    )

            expected = session.get("workspace")
            bound = bool(session.get("project_id")) or bool(expected)
            cwd_text = os.fspath(cwd) if isinstance(cwd, os.PathLike) else cwd
            if not isinstance(cwd_text, str) or not cwd_text.strip():
                raise WorkspaceError("workspace_mismatch", "cwd 不能为空", 400)
            cwd_real = os.path.realpath(cwd_text)
            if bound:
                if not expected:
                    raise WorkspaceError(
                        "workspace_mismatch", "会话已绑定项目但没有工作目录", 409
                    )
                expected_real = os.path.realpath(expected)
                if not os.path.isdir(expected_real):
                    raise WorkspaceError(
                        "workspace_mismatch", f"会话工作目录已丢失：{expected_real}", 409
                    )
                if cwd_real != expected_real:
                    raise WorkspaceError(
                        "workspace_mismatch",
                        f"cwd 与绑定的工作目录不一致：{cwd_real} != {expected_real}",
                        409,
                    )
            elif not os.path.isdir(cwd_real):
                raise WorkspaceError(
                    "workspace_mismatch", f"工作目录不存在：{cwd_real}", 409
                )
            return cwd_real
        finally:
            conn.close()

    def reconcile_sessions(self) -> list[str]:
        """Session ids located in a worktree whose worktree is gone/inactive."""

        conn = self._open()
        try:
            rows = conn.execute(
                "SELECT * FROM sessions WHERE run_location='worktree' ORDER BY id ASC"
            ).fetchall()
            missing: list[str] = []
            for row in rows:
                session = dict(row)
                worktree_row = conn.execute(
                    "SELECT * FROM workspace_worktrees WHERE session_id=? "
                    "AND status='active' ORDER BY created_at DESC LIMIT 1",
                    (session["id"],),
                ).fetchone()
                if worktree_row is None:
                    missing.append(session["id"])
                    continue
                path = worktree_row["path"]
                if not path or not os.path.isdir(path):
                    missing.append(session["id"])
                    continue
                if not session.get("workspace") or os.path.realpath(
                    session["workspace"]
                ) != os.path.realpath(path):
                    missing.append(session["id"])
            return missing
        finally:
            conn.close()
