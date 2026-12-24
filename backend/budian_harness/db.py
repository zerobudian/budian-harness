from __future__ import annotations

import os
import re
import sqlite3
import threading
from pathlib import Path

SCHEMA_VERSION = 6

SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL DEFAULT '',
    workspace TEXT,
    model TEXT,
    effort TEXT,
    mode TEXT NOT NULL DEFAULT 'approval',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    archived INTEGER NOT NULL DEFAULT 0,
    pinned INTEGER NOT NULL DEFAULT 0,
    parent_session_id TEXT,
    agent_name TEXT,
    agent_permission TEXT,
    agent_status TEXT,
    project_id TEXT,
    project_workspace_id TEXT,
    run_location TEXT NOT NULL DEFAULT 'current'
);

CREATE TABLE IF NOT EXISTS events (
    session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    seq INTEGER NOT NULL,
    id TEXT NOT NULL UNIQUE,
    type TEXT NOT NULL,
    data TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (session_id, seq)
);

CREATE INDEX IF NOT EXISTS idx_events_session_type
    ON events(session_id, type);
CREATE INDEX IF NOT EXISTS idx_events_session_seq
    ON events(session_id, seq);

CREATE TABLE IF NOT EXISTS runs (
    id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    status TEXT NOT NULL,
    model TEXT,
    effort TEXT,
    error TEXT,
    usage TEXT,
    created_at TEXT NOT NULL,
    started_at TEXT,
    ended_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_runs_session_status
    ON runs(session_id, status);

CREATE TABLE IF NOT EXISTS queue_messages (
    ordinal INTEGER PRIMARY KEY AUTOINCREMENT,
    id TEXT NOT NULL UNIQUE,
    session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    text TEXT NOT NULL,
    model TEXT,
    effort TEXT,
    mode TEXT,
    images TEXT NOT NULL,
    language TEXT,
    status TEXT NOT NULL,
    created_at TEXT NOT NULL,
    error TEXT,
    dedup_key TEXT,
    UNIQUE(session_id, dedup_key)
);
CREATE INDEX IF NOT EXISTS idx_queue_session_order
    ON queue_messages(session_id, ordinal);

CREATE TABLE IF NOT EXISTS schedules (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    prompt TEXT NOT NULL,
    kind TEXT NOT NULL,
    interval_seconds INTEGER,
    interval_hours INTEGER,
    at_time TEXT,
    at_minute INTEGER,
    days TEXT NOT NULL DEFAULT '',
    session_id TEXT,
    workspace TEXT,
    model TEXT,
    effort TEXT,
    enabled INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    next_run_at TEXT NOT NULL,
    last_run_at TEXT,
    last_event_seq INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_schedules_due
    ON schedules(enabled, next_run_at);

CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS auto_approvals (
    session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    tool TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (session_id, tool)
);

CREATE TABLE IF NOT EXISTS projects (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    archived INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS project_roots (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    label TEXT NOT NULL DEFAULT '',
    path TEXT NOT NULL,
    is_primary INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    UNIQUE(project_id, path)
);
CREATE INDEX IF NOT EXISTS idx_project_roots_project
    ON project_roots(project_id);

CREATE TABLE IF NOT EXISTS workspace_worktrees (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    project_root_id TEXT NOT NULL REFERENCES project_roots(id) ON DELETE CASCADE,
    session_id TEXT,
    parent_session_id TEXT,
    repo_root TEXT NOT NULL,
    path TEXT NOT NULL,
    branch TEXT NOT NULL,
    base_commit TEXT NOT NULL,
    base_tree TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'creating',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    removed_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_worktrees_session
    ON workspace_worktrees(session_id);
CREATE INDEX IF NOT EXISTS idx_worktrees_parent
    ON workspace_worktrees(parent_session_id);
CREATE UNIQUE INDEX IF NOT EXISTS idx_worktrees_path_active
    ON workspace_worktrees(path) WHERE status != 'removed';

CREATE TABLE IF NOT EXISTS assignments (
    id TEXT PRIMARY KEY,
    parent_session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    child_session_id TEXT NOT NULL UNIQUE REFERENCES sessions(id) ON DELETE CASCADE,
    project_id TEXT,
    project_root_id TEXT,
    objective TEXT NOT NULL,
    done_when TEXT NOT NULL DEFAULT '[]',
    workspace_mode TEXT NOT NULL DEFAULT 'shared',
    worktree_id TEXT,
    state TEXT NOT NULL DEFAULT 'queued',
    result TEXT,
    evidence TEXT NOT NULL DEFAULT '[]',
    deliverables TEXT NOT NULL DEFAULT '[]',
    depth INTEGER NOT NULL DEFAULT 1,
    round INTEGER NOT NULL DEFAULT 0,
    review TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    merged_at TEXT,
    merge_result TEXT
);
CREATE INDEX IF NOT EXISTS idx_assignments_parent
    ON assignments(parent_session_id, state);
CREATE INDEX IF NOT EXISTS idx_assignments_child
    ON assignments(child_session_id);

CREATE TABLE IF NOT EXISTS turn_checkpoints (
    run_id TEXT PRIMARY KEY REFERENCES runs(id) ON DELETE CASCADE,
    session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    phase TEXT NOT NULL,
    last_event_seq INTEGER NOT NULL DEFAULT 0,
    open_call_ids TEXT NOT NULL DEFAULT '[]',
    resume_count INTEGER NOT NULL DEFAULT 0,
    plan_mode INTEGER NOT NULL DEFAULT 0,
    mode TEXT NOT NULL DEFAULT 'approval',
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_checkpoints_session
    ON turn_checkpoints(session_id, updated_at);

CREATE TABLE IF NOT EXISTS permission_rules (
    id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    tool TEXT NOT NULL,
    scope_type TEXT NOT NULL,
    scope TEXT NOT NULL,
    effect TEXT NOT NULL DEFAULT 'allow',
    created_at TEXT NOT NULL,
    last_used_at TEXT,
    UNIQUE(session_id, tool, scope_type, scope, effect)
);
CREATE INDEX IF NOT EXISTS idx_permission_rules_session
    ON permission_rules(session_id, tool);

CREATE TABLE IF NOT EXISTS resume_policies (
    session_id TEXT PRIMARY KEY REFERENCES sessions(id) ON DELETE CASCADE,
    policy TEXT NOT NULL DEFAULT 'ask',
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS goal_continuations (
    session_id TEXT PRIMARY KEY REFERENCES sessions(id) ON DELETE CASCADE,
    goal_id TEXT NOT NULL,
    revision INTEGER NOT NULL DEFAULT 1,
    armed INTEGER NOT NULL DEFAULT 0,
    rounds INTEGER NOT NULL DEFAULT 0,
    budget INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL
);
"""


class _PooledConnection:
    """A sqlite connection that returns to a per-thread pool on close().

    Opening a connection on this device costs ~31ms (storage + WAL setup), and a
    single request used to open three. The proxy keeps every existing call site
    working unchanged: ``with connect(...) as conn`` still behaves atomically,
    and ``conn.close()`` hands the socket back instead of destroying it.
    """

    __slots__ = ("_conn", "_key", "_pool", "_closed")

    def __init__(self, conn: sqlite3.Connection, key: str, pool: dict):
        self._conn = conn
        self._key = key
        self._pool = pool
        self._closed = False

    def __getattr__(self, name):
        return getattr(self._conn, name)

    def __enter__(self):
        self._conn.__enter__()
        return self

    def __exit__(self, exc_type, exc, tb):
        return self._conn.__exit__(exc_type, exc, tb)

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            self._conn.rollback()
        except sqlite3.Error:
            pass
        self._pool[self._key] = self._conn

    # Iteration helpers that sqlite3 exposes on the connection itself.
    def execute(self, *args, **kwargs):
        return self._conn.execute(*args, **kwargs)

    def executemany(self, *args, **kwargs):
        return self._conn.executemany(*args, **kwargs)

    def executescript(self, *args, **kwargs):
        return self._conn.executescript(*args, **kwargs)

    def commit(self):
        return self._conn.commit()

    def rollback(self):
        return self._conn.rollback()

    def cursor(self, *args, **kwargs):
        return self._conn.cursor()


_local = threading.local()


def _pool() -> dict:
    pool = getattr(_local, "connections", None)
    if pool is None:
        pool = {}
        _local.connections = pool
    return pool


def _open(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(db_path.parent, 0o700)
    except OSError:
        pass
    conn = sqlite3.connect(db_path, timeout=30)
    conn.row_factory = sqlite3.Row
    _tighten_db_permissions(db_path)
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=30000")
    # 默认 FULL（每次提交落盘）。BUDIAN_SQLITE_SYNC=normal 可把每次提交从 ~1.9ms
    # 降到 ~0.2ms；代价是机器断电可能丢最近若干次提交（进程崩溃不会）。
    mode = os.environ.get("BUDIAN_SQLITE_SYNC", "").strip().lower()
    if mode in {"normal", "off"}:
        conn.execute(f"PRAGMA synchronous={mode.upper()}")
    return conn


def _tighten_db_permissions(db_path: Path) -> None:
    """Keep the SQLite database, WAL, SHM and rollback journal user-only (0600)."""

    for candidate in (
        db_path,
        Path(f"{db_path}-wal"),
        Path(f"{db_path}-shm"),
        Path(f"{db_path}-journal"),
    ):
        try:
            if candidate.exists():
                os.chmod(candidate, 0o600)
        except OSError:
            pass


def connect(db_path: Path) -> sqlite3.Connection:
    pool = _pool()
    key = str(db_path)
    conn = pool.pop(key, None)
    if conn is not None:
        try:
            conn.execute("SELECT 1")
        except sqlite3.Error:
            try:
                conn.close()
            except sqlite3.Error:
                pass
            conn = None
    if conn is None:
        conn = _open(db_path)
    return _PooledConnection(conn, key, pool)  # type: ignore[return-value]


def close_pool() -> None:
    """Close every pooled connection for the current thread (tests/shutdown)."""
    pool = _pool()
    for conn in pool.values():
        try:
            conn.close()
        except sqlite3.Error:
            pass
    pool.clear()


def init_db(db_path: Path) -> None:
    conn = connect(db_path)
    try:
        _tighten_db_permissions(db_path)
        conn.execute("PRAGMA journal_mode=WAL")
        _tighten_db_permissions(db_path)
        prior_version = _read_schema_version(conn)
        _backup_before_migration(conn, db_path)
        conn.executescript(SCHEMA)
        existing = {row["name"] for row in conn.execute("PRAGMA table_info(sessions)")}
        for column, ddl in (
            ("parent_session_id", "TEXT"),
            ("agent_name", "TEXT"),
            ("agent_permission", "TEXT"),
            ("agent_status", "TEXT"),
            ("project_id", "TEXT"),
            ("project_workspace_id", "TEXT"),
            ("run_location", "TEXT NOT NULL DEFAULT 'current'"),
        ):
            if column not in existing:
                conn.execute(f"ALTER TABLE sessions ADD COLUMN {column} {ddl}")
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_sessions_project ON sessions(project_id)"
        )
        schedule_columns = {row["name"] for row in conn.execute("PRAGMA table_info(schedules)")}
        for column, ddl in (("interval_hours", "INTEGER"), ("at_minute", "INTEGER")):
            if column not in schedule_columns:
                conn.execute(f"ALTER TABLE schedules ADD COLUMN {column} {ddl}")
        if prior_version is None or prior_version < SCHEMA_VERSION:
            _migrate_worktrees_path_unique(conn)
        meta_version = SCHEMA_VERSION
        if prior_version is not None and prior_version > SCHEMA_VERSION:
            # An older app opening a newer database must not downgrade the
            # recorded schema version; keep the newer marker intact.
            meta_version = prior_version
        conn.execute(
            "INSERT INTO meta(key, value) VALUES('schema_version', ?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (str(meta_version),),
        )
        conn.commit()
        _tighten_db_permissions(db_path)
    finally:
        conn.close()


def _read_schema_version(conn: sqlite3.Connection) -> int | None:
    try:
        row = conn.execute(
            "SELECT value FROM meta WHERE key='schema_version'"
        ).fetchone()
    except sqlite3.Error:
        return None
    if row is None:
        return None
    try:
        return int(row[0])
    except (TypeError, ValueError):
        return None


def _migrate_worktrees_path_unique(conn: sqlite3.Connection) -> None:
    """Replace the legacy inline ``UNIQUE(path)`` with a partial unique index.

    Removed worktrees are retained for audit, but their deterministic path must
    be reusable by a new row once the old worktree has been removed.
    """

    row = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name='workspace_worktrees'"
    ).fetchone()
    if row is None:
        return
    ddl = row["sql"] or ""
    legacy_unique = bool(
        re.search(r"\bpath\s+TEXT\s+NOT\s+NULL\s+UNIQUE\b", ddl, re.IGNORECASE)
        or re.search(r"UNIQUE\s*\(\s*path\s*\)", ddl, re.IGNORECASE)
    )
    if not legacy_unique:
        return
    columns = (
        "id, project_id, project_root_id, session_id, parent_session_id, "
        "repo_root, path, branch, base_commit, base_tree, status, "
        "created_at, updated_at, removed_at"
    )
    if conn.in_transaction:
        conn.commit()
    conn.execute("BEGIN IMMEDIATE")
    try:
        conn.execute(
            "CREATE TABLE workspace_worktrees__v6 ("
            "id TEXT PRIMARY KEY, "
            "project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE, "
            "project_root_id TEXT NOT NULL REFERENCES project_roots(id) ON DELETE CASCADE, "
            "session_id TEXT, "
            "parent_session_id TEXT, "
            "repo_root TEXT NOT NULL, "
            "path TEXT NOT NULL, "
            "branch TEXT NOT NULL, "
            "base_commit TEXT NOT NULL, "
            "base_tree TEXT NOT NULL, "
            "status TEXT NOT NULL DEFAULT 'creating', "
            "created_at TEXT NOT NULL, "
            "updated_at TEXT NOT NULL, "
            "removed_at TEXT)"
        )
        conn.execute(
            f"INSERT INTO workspace_worktrees__v6 ({columns}) "
            f"SELECT {columns} FROM workspace_worktrees"
        )
        conn.execute("DROP TABLE workspace_worktrees")
        conn.execute(
            "ALTER TABLE workspace_worktrees__v6 RENAME TO workspace_worktrees"
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_worktrees_session "
            "ON workspace_worktrees(session_id)"
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_worktrees_parent "
            "ON workspace_worktrees(parent_session_id)"
        )
        conn.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_worktrees_path_active "
            "ON workspace_worktrees(path) WHERE status != 'removed'"
        )
    except BaseException:
        conn.rollback()
        raise
    else:
        conn.commit()


def _backup_before_migration(conn: sqlite3.Connection, db_path: Path) -> None:
    """Best-effort snapshot of an existing database before a schema upgrade.

    The app runs on phones where an upgrade can happen after months of local
    history.  We keep one copy per source schema version.  The copy is created
    with the sqlite backup API so committed WAL frames are included.
    """

    try:
        row = conn.execute(
            "SELECT value FROM meta WHERE key='schema_version'"
        ).fetchone()
    except sqlite3.Error:
        return
    if row is None:
        return
    try:
        current = int(row[0])
    except (TypeError, ValueError):
        return
    if current >= SCHEMA_VERSION:
        return
    backup_path = db_path.with_name(f"{db_path.name}.v{current}.bak")
    if backup_path.exists():
        return
    try:
        target = sqlite3.connect(backup_path)
        try:
            with target:
                conn.backup(target)
        finally:
            target.close()
        try:
            os.chmod(backup_path, 0o600)
        except OSError:
            pass
    except (OSError, sqlite3.Error):
        # A backup failure must not make the app unusable.  The migration itself
        # is additive and idempotent; users can still retry on the next start.
        try:
            backup_path.unlink(missing_ok=True)
        except OSError:
            pass
