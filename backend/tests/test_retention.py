"""上传附件回收：磁盘不能无限增长，但排队中的附件必须保留。"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

from budian_harness.config import Settings
from budian_harness.retention import gc_uploads, queued_upload_paths
from budian_harness.store import EventStore


def _settings(tmp_path, days=7.0):
    settings = Settings(data_dir=tmp_path / "data", provider="mock", serve_ui=False,
                        upload_retention_days=days)
    (settings.data_dir / "uploads").mkdir(parents=True, exist_ok=True)
    return settings


def _old_file(path: Path, age_days: float, payload: bytes = b"x") -> None:
    path.write_bytes(payload)
    stamp = time.time() - age_days * 86400
    os.utime(path, (stamp, stamp))


def test_old_unreferenced_uploads_are_deleted(tmp_path):
    settings = _settings(tmp_path)
    store = EventStore(settings.db_path)
    uploads = settings.data_dir / "uploads"
    old = uploads / "old.bin"
    fresh = uploads / "fresh.bin"
    _old_file(old, 30)
    _old_file(fresh, 0)
    result = gc_uploads(store, settings)
    assert result["deleted"] == 1 and result["freed_bytes"] == 1
    assert not old.exists() and fresh.exists()


def test_uploads_referenced_by_queued_messages_survive(tmp_path):
    settings = _settings(tmp_path)
    store = EventStore(settings.db_path)
    sid = store.create_session(title="q")["id"]
    uploads = settings.data_dir / "uploads"
    kept = uploads / "queued.bin"
    _old_file(kept, 30)
    store.append_event(sid, "user.message", {"message_id": "m", "text": "hi"})
    # 直接写队列行，模拟"排队中且引用该附件"
    from budian_harness.db import connect
    conn = connect(settings.db_path)
    with conn:
        conn.execute(
            "INSERT INTO queue_messages (id, session_id, text, images, status, created_at) "
            "VALUES (?,?,?,?,?,?)",
            ("msg_q", sid, "queued", json.dumps([str(kept)]), "queued", "2026-01-01T00:00:00Z"),
        )
    conn.close()
    assert str(kept.resolve()) in queued_upload_paths(settings.db_path)
    result = gc_uploads(store, settings)
    assert result["deleted"] == 0 and kept.exists()


def test_queued_uploads_recognize_windows_separators(tmp_path):
    settings = _settings(tmp_path)
    store = EventStore(settings.db_path)
    sid = store.create_session(title="windows-queue")["id"]
    windows_path = r"C:\Users\demo\AppData\Local\budian\uploads\photo.png"
    from budian_harness.db import connect
    conn = connect(settings.db_path)
    with conn:
        conn.execute(
            "INSERT INTO queue_messages (id, session_id, text, images, status, created_at) "
            "VALUES (?,?,?,?,?,?)",
            (
                "msg_win",
                sid,
                "queued",
                json.dumps([windows_path]),
                "queued",
                "2026-01-01T00:00:00Z",
            ),
        )
    conn.close()

    paths = queued_upload_paths(settings.db_path)
    assert str(Path(windows_path).expanduser().resolve()) in paths


def test_session_and_queued_file_references_survive_gc(tmp_path):
    settings = _settings(tmp_path)
    store = EventStore(settings.db_path)
    sid = store.create_session(title="refs")["id"]
    uploads = settings.data_dir / "uploads"
    historical = uploads / "history.bin"
    image = uploads / "history.png"
    queued = uploads / "queued.bin"
    for path in (historical, image, queued):
        _old_file(path, 30)
    marker = lambda p: '[File reference] ' + json.dumps({"path": str(p), "name": "file"})
    store.append_event(sid, "user.message", {"text": marker(historical), "images": [str(image)]})
    from budian_harness.db import connect
    conn = connect(settings.db_path)
    with conn:
        conn.execute(
            "INSERT INTO queue_messages (id, session_id, text, images, status, created_at) VALUES (?,?,?,?,?,?)",
            ("msg_refs", sid, marker(queued), "[]", "queued", "2026-01-01T00:00:00Z"),
        )
    conn.close()
    assert gc_uploads(store, settings)["deleted"] == 0
    assert all(path.exists() for path in (historical, image, queued))


def test_retention_disabled_keeps_everything(tmp_path):
    settings = _settings(tmp_path, days=0)
    store = EventStore(settings.db_path)
    old = settings.data_dir / "uploads" / "old.bin"
    _old_file(old, 365)
    assert gc_uploads(store, settings)["deleted"] == 0 and old.exists()
