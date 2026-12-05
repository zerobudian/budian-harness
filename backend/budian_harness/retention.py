"""上传附件回收。

审计实测：`data_dir/uploads` 里的文件以前永不删除，每次选择/拖拽上传都会留一个
（单个上限 10MB，无配额），长时间使用会把磁盘吃满。

策略（保守）：
* 只删除 mtime 早于 `upload_retention_days` 的文件；
* **排队中的消息引用到的路径一律保留**（否则投递时会丢附件）；
* 历史事件里旧图片被清掉是可接受的降级：历史重建会给模型
  `[Historical image unavailable: ...]` 占位，不会静默丢图。
"""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from .db import connect


def queued_upload_paths(db_path: Path) -> set[str]:
    """排队消息（含排队中的图片/附件）引用到的绝对路径集合。"""
    referenced: set[str] = set()
    if not Path(db_path).is_file():
        return referenced
    conn = connect(db_path)
    try:
        rows = conn.execute(
            "SELECT text, images FROM queue_messages WHERE status='queued'"
        ).fetchall()
    finally:
        conn.close()
    uploads_marker = "/uploads/"
    for row in rows:
        try:
            images = json.loads(row["images"] or "[]")
        except (TypeError, ValueError):
            images = []
        for path in images if isinstance(images, list) else []:
            if isinstance(path, str) and uploads_marker in path:
                referenced.add(str(Path(path).expanduser().resolve()))
        text = row["text"] or ""
        # 文本附件是内联进 text 的，但也保留路径标记以便未来迁移；这里只需精确匹配已存在路径，
        # 因此只处理 images 即可，避免用启发式扫描误删。
    return referenced


def gc_uploads(store: Any, settings: Any) -> dict[str, int]:
    """按保留期清理未被排队消息引用的上传文件。返回 {deleted, freed_bytes}。"""
    days = float(getattr(settings, "upload_retention_days", 7) or 0)
    if days <= 0:
        return {"deleted": 0, "freed_bytes": 0}
    uploads_dir = (Path(settings.data_dir) / "uploads").resolve()
    if not uploads_dir.is_dir():
        return {"deleted": 0, "freed_bytes": 0}
    cutoff = time.time() - days * 86400
    keep = queued_upload_paths(Path(getattr(store, "db_path", settings.data_dir / "harness.sqlite3")))
    deleted = 0
    freed = 0
    for entry in uploads_dir.iterdir():
        try:
            if not entry.is_file():
                continue
            resolved = str(entry.resolve())
            if resolved in keep:
                continue
            stat = entry.stat()
        except OSError:
            continue
        if stat.st_mtime > cutoff:
            continue
        try:
            entry.unlink()
        except OSError:
            continue
        deleted += 1
        freed += int(stat.st_size)
    return {"deleted": deleted, "freed_bytes": freed}


__all__ = ["gc_uploads", "queued_upload_paths"]
