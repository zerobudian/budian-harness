from __future__ import annotations

import sqlite3
import threading
from pathlib import Path

SCHEMA_VERSION = 4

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
    agent_status TEXT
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
    conn = sqlite3.connect(db_path, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=30000")
    # 默认 FULL（每次提交落盘）。BUDIAN_SQLITE_SYNC=normal 可把每次提交从 ~1.9ms
    # 降到 ~0.2ms；代价是机器断电可能丢最近若干次提交（进程崩溃不会）。
    import os

    mode = os.environ.get("BUDIAN_SQLITE_SYNC", "").strip().lower()
    if mode in {"normal", "off"}:
        conn.execute(f"PRAGMA synchronous={mode.upper()}")
    return conn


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
        conn.execute("PRAGMA journal_mode=WAL")
        conn.executescript(SCHEMA)
        existing = {row["name"] for row in conn.execute("PRAGMA table_info(sessions)")}
        for column, ddl in (
            ("parent_session_id", "TEXT"),
            ("agent_name", "TEXT"),
            ("agent_permission", "TEXT"),
            ("agent_status", "TEXT"),
        ):
            if column not in existing:
                conn.execute(f"ALTER TABLE sessions ADD COLUMN {column} {ddl}")
        schedule_columns = {row["name"] for row in conn.execute("PRAGMA table_info(schedules)")}
        for column, ddl in (("interval_hours", "INTEGER"), ("at_minute", "INTEGER")):
            if column not in schedule_columns:
                conn.execute(f"ALTER TABLE schedules ADD COLUMN {column} {ddl}")
        conn.execute(
            "INSERT INTO meta(key, value) VALUES('schema_version', ?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (str(SCHEMA_VERSION),),
        )
        conn.commit()
    finally:
        conn.close()
