"""上传附件回收。

审计实测：`data_dir/uploads` 里的文件以前永不删除，每次选择/拖拽上传都会留一个
（单个上限 10MB，无配额），长时间使用会把磁盘吃满。

策略（保守）：
* 只删除 mtime 早于 `upload_retention_days` 的文件；
* 会话历史和排队消息明确引用的图片、文件必须保留；
* 仅清理不再被这些消息引用且超过保留期的上传文件。
"""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from .db import connect


def _is_upload_path(path: str) -> bool:
    """Recognize uploads below either POSIX or Windows separators."""

    normalized = path.replace("\\", "/")
    return "/uploads/" in normalized or normalized.startswith("uploads/")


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
    for row in rows:
        try:
            images = json.loads(row["images"] or "[]")
        except (TypeError, ValueError):
            images = []
        for path in images if isinstance(images, list) else []:
            if isinstance(path, str) and _is_upload_path(path):
                referenced.add(str(Path(path).expanduser().resolve()))
        referenced.update(_file_references(row["text"] or ""))
    return referenced


def _file_references(text: str) -> set[str]:
    paths: set[str] = set()
    for line in text.splitlines():
        if not line.startswith("[File reference] "):
            continue
        try:
            item = json.loads(line[len("[File reference] "):])
            path = item.get("path") if isinstance(item, dict) else None
            if isinstance(path, str) and path:
                paths.add(str(Path(path).expanduser().resolve()))
        except (ValueError, OSError, RuntimeError):
            continue
    return paths


def historical_upload_paths(db_path: Path) -> set[str]:
    """Keep exact file and image references while their session history exists."""
    referenced: set[str] = set()
    if not Path(db_path).is_file():
        return referenced
    conn = connect(db_path)
    try:
        rows = conn.execute(
            "SELECT type, data FROM events "
            "WHERE type IN ('user.message', 'tool.result')"
        ).fetchall()
    finally:
        conn.close()

    def add_path(value: Any) -> None:
        if not isinstance(value, str) or not value:
            return
        try:
            referenced.add(str(Path(value).expanduser().resolve()))
        except (ValueError, OSError, RuntimeError):
            pass

    for row in rows:
        try:
            data = json.loads(row["data"])
        except (TypeError, ValueError):
            continue
        if not isinstance(data, dict):
            continue
        images = data.get("images")
        if isinstance(images, list):
            for path in images:
                add_path(path)
        if row["type"] != "user.message":
            continue
        text = data.get("text")
        if isinstance(text, str):
            referenced.update(_file_references(text))
        mentions = data.get("mentions")
        if isinstance(mentions, list):
            for mention in mentions:
                if isinstance(mention, dict):
                    add_path(mention.get("path"))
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
    db_path = Path(getattr(store, "db_path", settings.data_dir / "harness.sqlite3"))
    keep = queued_upload_paths(db_path) | historical_upload_paths(db_path)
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


def gc_tool_outputs(store: Any, settings: Any) -> dict[str, int]:
    """回收 `<data_dir>/tool-outputs` 里的外置工具输出。

    审计（2026-12-14）：外置文件只写不删（uploads 有保留期，这里没有），长期使用
    磁盘只增不减。这些文件是「完整输出」的副本；事件本身（头+回执+尾）仍在库里，
    `read_history` 读的是事件，所以过了保留期删掉文件不影响可回读性。
    默认 30 天，<=0 表示不清理。
    """

    days = float(getattr(settings, "tool_output_retention_days", 30) or 0)
    if days <= 0:
        return {"deleted": 0, "freed_bytes": 0}
    directory = (Path(settings.data_dir) / "tool-outputs").resolve()
    if not directory.is_dir():
        return {"deleted": 0, "freed_bytes": 0}
    cutoff = time.time() - days * 86400
    deleted = 0
    freed = 0
    for entry in directory.iterdir():
        try:
            if not entry.is_file():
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


__all__ = ["gc_uploads", "gc_tool_outputs", "queued_upload_paths"]
