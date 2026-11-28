from __future__ import annotations

import base64
from pathlib import Path
from typing import Any

SUPPORTED_IMAGE_MIME = {
    "image/png",
    "image/jpeg",
    "image/webp",
    "image/gif",
}

DEFAULT_MAX_IMAGE_BYTES = 10_000_000
DEFAULT_MAX_IMAGES = 8

_EXTENSION_MIME = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".gif": "image/gif",
}

_HEADER_SIZE = 16


class MediaError(Exception):
    """Raised when an image cannot be validated or encoded."""


def _read_header(path: Path) -> bytes:
    try:
        with path.open("rb") as handle:
            return handle.read(_HEADER_SIZE)
    except OSError as exc:
        raise MediaError(f"无法读取图片文件: {path}") from exc


def _header_mime(header: bytes) -> str | None:
    if header.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if header.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if header.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    if len(header) >= 12 and header[:4] == b"RIFF" and header[8:12] == b"WEBP":
        return "image/webp"
    return None


def guess_mime(path: Path) -> str:
    """Return the image MIME type, requiring extension and header to agree."""
    path = Path(path)
    expected = _EXTENSION_MIME.get(path.suffix.lower())
    if expected is None:
        suffix = path.suffix or "(无扩展名)"
        raise MediaError(f"不支持的图片扩展名: {suffix}")

    actual = _header_mime(_read_header(path))
    if actual is None:
        raise MediaError(f"无法识别的图片文件头: {path.name}")
    if actual != expected:
        raise MediaError(
            f"图片扩展名与文件头不一致: {path.name} 扩展名为 {expected}，文件头为 {actual}"
        )
    return actual


def encode_image_data_url(path: Path, *, max_bytes: int = DEFAULT_MAX_IMAGE_BYTES) -> str:
    """Encode an image file as a base64 data URL."""
    path = Path(path)
    try:
        size = path.stat().st_size
    except OSError as exc:
        raise MediaError(f"无法读取图片文件: {path}") from exc

    if size == 0:
        raise MediaError(f"图片文件为空: {path}")
    if size > max_bytes:
        raise MediaError(f"图片文件过大: {size} 字节，上限为 {max_bytes} 字节")

    mime = guess_mime(path)

    try:
        data = path.read_bytes()
    except OSError as exc:
        raise MediaError(f"无法读取图片文件: {path}") from exc

    if not data:
        raise MediaError(f"图片文件为空: {path}")
    if len(data) > max_bytes:
        raise MediaError(f"图片文件过大: {len(data)} 字节，上限为 {max_bytes} 字节")

    encoded = base64.b64encode(data).decode("ascii")
    return f"data:{mime};base64,{encoded}"


def image_part(path: Path, max_bytes: int = DEFAULT_MAX_IMAGE_BYTES) -> dict[str, Any]:
    """Build an OpenAI Chat Completions image content part."""
    return {
        "type": "image_url",
        "image_url": {"url": encode_image_data_url(path, max_bytes=max_bytes)},
    }


def validate_image_count(count: int, max_images: int = DEFAULT_MAX_IMAGES) -> None:
    if count < 0:
        raise MediaError("图片数量不能为负数")
    if max_images < 0:
        raise MediaError("图片数量上限不能为负数")
    if count > max_images:
        raise MediaError(f"图片数量超过上限: {count} > {max_images}")


def build_content(text: str, paths: list[Path]) -> str | list[dict[str, Any]]:
    """Return plain text without images, or OpenAI multimodal content blocks."""
    validate_image_count(len(paths))
    if not paths:
        return text

    content: list[dict[str, Any]] = [{"type": "text", "text": text}]
    content.extend(image_part(path) for path in paths)
    return content
