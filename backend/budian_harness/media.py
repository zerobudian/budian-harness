from __future__ import annotations

import base64
import io
import os
import stat
import warnings
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from uuid import uuid4

from PIL import Image, ImageOps, UnidentifiedImageError

SUPPORTED_IMAGE_MIME = {
    "image/png",
    "image/jpeg",
    "image/webp",
    "image/gif",
}

DEFAULT_MAX_IMAGE_BYTES = 10_000_000
DEFAULT_MAX_IMAGES = 8

# Hard bound on decoded pixels (~40M). Pillow's own decompression-bomb guard is
# pinned to the same value so that absurd headers are refused before any pixel
# buffer is allocated.
MAX_IMAGE_PIXELS = 40_000_000
Image.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS

# Animated images can hide many frames in a tiny compressed file; decoding each
# frame into an RGBA canvas is what grows memory, not the compressed size.
# Bound frame count, cumulative decoded pixels, per-frame dimensions and total
# playback duration so a small GIF/WebP cannot allocate an unbounded buffer.
MAX_ANIMATION_FRAMES = 120
MAX_ANIMATION_PIXELS = 10_000_000
MAX_ANIMATION_DURATION_MS = 120_000
MAX_ANIMATION_DIMENSION = 8192

_EXTENSION_MIME = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".gif": "image/gif",
}

_CANONICAL_SUFFIX = {
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/gif": ".gif",
    "image/webp": ".webp",
}

_PIL_FORMAT_MIME = {
    "PNG": "image/png",
    "JPEG": "image/jpeg",
    # Pillow reports multi-frame JPEG/MPO files as "MPO"; the on-disk payload
    # is still JPEG (FF D8 FF magic), which the pre-decode sniff already maps
    # to image/jpeg.  Without this alias valid JPEGs containing an MPO index
    # were rejected after decoding.
    "MPO": "image/jpeg",
    "GIF": "image/gif",
    "WEBP": "image/webp",
}

_HEADER_SIZE = 16


class MediaError(Exception):
    """Raised when an image cannot be validated or encoded."""


@dataclass(frozen=True)
class NormalizedImage:
    """A file written to disk whose bytes match its suffix and MIME type."""

    path: Path
    mime: str
    size: int
    reencoded: bool


@dataclass(frozen=True)
class ImageInfo:
    """A validated image file; its bytes are not retained by the caller."""

    path: Path
    mime: str
    size: int
    width: int
    height: int


def _read_header(path: Path) -> bytes:
    try:
        with path.open("rb") as handle:
            return handle.read(_HEADER_SIZE)
    except OSError as exc:
        raise MediaError(f"无法读取图片文件: {path}") from exc


def sniff_image_mime(header: bytes) -> str | None:
    """Detect the real image format from its magic bytes."""
    if header.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if header.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if header.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    if len(header) >= 12 and header[:4] == b"RIFF" and header[8:12] == b"WEBP":
        return "image/webp"
    return None


def _unsupported_format_hint(data: bytes) -> str | None:
    """Name a format that Pillow may not be able to decode, for honest errors."""
    head = data[:32]
    if head.startswith(b"BM"):
        return "BMP"
    if head.startswith((b"II*\x00", b"MM\x00*")):
        return "TIFF"
    if len(head) >= 12 and head[4:8] == b"ftyp":
        brand = head[8:12].lower()
        if brand in {b"heic", b"heix", b"heim", b"heis", b"hevc", b"mif1", b"msf1"}:
            return "HEIC/HEIF"
        if brand in {b"avif", b"avis"}:
            return "AVIF"
        return "HEIF 容器"
    if head.startswith(b"\x00\x00\x01\x00"):
        return "ICO"
    return None


def _declared_mime(name: str | None) -> str | None:
    if not name:
        return None
    return _EXTENSION_MIME.get(Path(name).suffix.lower())


def guess_mime(path: Path) -> str:
    """Return the image MIME type, requiring extension and header to agree.

    Workspace paths (e.g. the read_image tool) stay strict; uploads go through
    :func:`normalize_image`, which rewrites a mismatched file instead.
    """
    path = Path(path)
    expected = _EXTENSION_MIME.get(path.suffix.lower())
    if expected is None:
        suffix = path.suffix or "(无扩展名)"
        raise MediaError(f"不支持的图片扩展名: {suffix}")

    actual = sniff_image_mime(_read_header(path))
    if actual is None:
        raise MediaError(f"无法识别的图片文件头: {path.name}")
    if actual != expected:
        raise MediaError(
            f"图片扩展名与文件头不一致: {path.name} 扩展名为 {expected}，文件头为 {actual}"
        )
    return actual


def _frame_duration_ms(image: Image.Image) -> int:
    try:
        duration = int(image.info.get("duration", 0) or 0)
    except (TypeError, ValueError):
        return 0
    return max(0, duration)


def _check_animation_limits(
    image: Image.Image,
    *,
    max_pixels: int,
    max_frames: int,
    max_animation_pixels: int,
    max_duration_ms: int,
    max_dimension: int,
) -> None:
    """Walk every frame without retaining decoded frames, enforcing bounds."""
    try:
        n_frames = int(getattr(image, "n_frames", 1) or 1)
    except (OSError, ValueError, SyntaxError, EOFError) as exc:
        raise MediaError("图片数据损坏，无法读取动画帧") from exc
    if n_frames <= 1:
        return
    if n_frames > max_frames:
        raise MediaError(f"动画帧数超过上限: {n_frames}，最多 {max_frames} 帧")
    total_pixels = 0
    total_duration = 0
    try:
        for index in range(n_frames):
            image.seek(index)
            width, height = image.size
            if width <= 0 or height <= 0:
                raise MediaError("图片尺寸无效")
            if width > max_dimension or height > max_dimension:
                raise MediaError(
                    f"动画单帧尺寸超过上限: {width}x{height}，单边最多 {max_dimension} 像素"
                )
            pixels = width * height
            if pixels > max_pixels:
                raise MediaError(
                    f"图片像素数超过上限: {width}x{height}，最多 {max_pixels} 像素"
                )
            total_pixels += pixels
            if total_pixels > max_animation_pixels:
                raise MediaError(
                    f"动画累计像素超过上限: 超过 {max_animation_pixels} 像素"
                    f"（当前第 {index + 1} 帧），已拒绝"
                )
            total_duration += _frame_duration_ms(image)
            if total_duration > max_duration_ms:
                raise MediaError(
                    f"动画总时长超过上限: 超过 {max_duration_ms} 毫秒"
                    f"（当前第 {index + 1} 帧），已拒绝"
                )
        image.seek(0)
    except MediaError:
        raise
    except (OSError, ValueError, SyntaxError, EOFError) as exc:
        raise MediaError("图片数据损坏，无法解码动画帧") from exc


def _decode_image(
    data: bytes,
    *,
    max_pixels: int,
    max_frames: int = MAX_ANIMATION_FRAMES,
    max_animation_pixels: int = MAX_ANIMATION_PIXELS,
    max_duration_ms: int = MAX_ANIMATION_DURATION_MS,
    max_dimension: int = MAX_ANIMATION_DIMENSION,
) -> tuple[Image.Image, str]:
    """Decode ``data`` with Pillow, guarding against bombs and corrupt input."""
    try:
        with warnings.catch_warnings():
            # Pillow warns just above MAX_IMAGE_PIXELS; the explicit bound below
            # turns that into a hard error using our own limit.
            warnings.simplefilter("ignore", Image.DecompressionBombWarning)
            image = Image.open(io.BytesIO(data))
    except Image.DecompressionBombError as exc:
        raise MediaError(
            f"图片像素数超过上限（最多 {max_pixels} 像素），疑似解压炸弹，已拒绝"
        ) from exc
    except (UnidentifiedImageError, OSError, ValueError, SyntaxError) as exc:
        raise MediaError(
            "无法解码图片：文件已损坏或不是受支持的图片（PNG/JPEG/GIF/WebP）"
        ) from exc

    mime = _PIL_FORMAT_MIME.get((image.format or "").upper())
    if mime is None:
        detected = image.format or "未知"
        image.close()
        raise MediaError(f"不支持的图片格式: {detected}，仅支持 PNG/JPEG/GIF/WebP")

    width, height = image.size
    if width <= 0 or height <= 0:
        image.close()
        raise MediaError("图片尺寸无效")
    if width * height > max_pixels:
        image.close()
        raise MediaError(f"图片像素数超过上限: {width}x{height}，最多 {max_pixels} 像素")

    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", Image.DecompressionBombWarning)
            image.load()
    except Image.DecompressionBombError as exc:
        image.close()
        raise MediaError(
            f"图片像素数超过上限（最多 {max_pixels} 像素），疑似解压炸弹，已拒绝"
        ) from exc
    except (OSError, ValueError, SyntaxError) as exc:
        image.close()
        raise MediaError("图片数据损坏，无法解码") from exc
    try:
        _check_animation_limits(
            image,
            max_pixels=max_pixels,
            max_frames=max_frames,
            max_animation_pixels=max_animation_pixels,
            max_duration_ms=max_duration_ms,
            max_dimension=max_dimension,
        )
    except MediaError:
        image.close()
        raise
    return image, mime


def inspect_image_file(
    path: Path,
    *,
    max_bytes: int = DEFAULT_MAX_IMAGE_BYTES,
    max_pixels: int = MAX_IMAGE_PIXELS,
    max_frames: int = MAX_ANIMATION_FRAMES,
    max_animation_pixels: int = MAX_ANIMATION_PIXELS,
    max_duration_ms: int = MAX_ANIMATION_DURATION_MS,
    max_dimension: int = MAX_ANIMATION_DIMENSION,
) -> ImageInfo:
    """Validate an existing image file strictly and report its real format.

    Extension and magic bytes must agree (matching :func:`guess_mime`), and
    the payload is decoded under the same pixel, frame, duration and dimension
    bounds as uploads.  Magic-byte-only checks let truncated/corrupt files and
    decompression bombs reach the model via ``read_image``; this closes that
    gap without changing the data-URL path used for stored synthetic headers.
    """
    path = Path(path)
    expected = _EXTENSION_MIME.get(path.suffix.lower())
    if expected is None:
        suffix = path.suffix or "(无扩展名)"
        raise MediaError(f"不支持的图片扩展名: {suffix}")

    try:
        with path.open("rb") as handle:
            data = handle.read(max_bytes + 1)
    except OSError as exc:
        raise MediaError(f"无法读取图片文件: {path}") from exc
    if not data:
        raise MediaError(f"图片文件为空: {path}")
    if len(data) > max_bytes:
        raise MediaError(f"图片文件过大: 超过 {max_bytes} 字节上限")

    sniffed = sniff_image_mime(data[:_HEADER_SIZE])
    if sniffed is None:
        hint = _unsupported_format_hint(data)
        if hint is not None:
            raise MediaError(f"不支持的图片格式: {hint}，仅支持 PNG/JPEG/GIF/WebP")
        raise MediaError(f"无法识别的图片文件头: {path.name}")
    if sniffed != expected:
        raise MediaError(
            f"图片扩展名与文件头不一致: {path.name} 扩展名为 {expected}，文件头为 {sniffed}"
        )

    image, mime = _decode_image(
        data,
        max_pixels=max_pixels,
        max_frames=max_frames,
        max_animation_pixels=max_animation_pixels,
        max_duration_ms=max_duration_ms,
        max_dimension=max_dimension,
    )
    try:
        if sniffed != mime:
            raise MediaError(
                f"图片文件头（{sniffed}）与解码结果（{mime}）不一致，已拒绝"
            )
        width, height = image.size
    finally:
        image.close()
    return ImageInfo(
        path=path, mime=mime, size=len(data), width=width, height=height
    )


def _transpose(image: Image.Image) -> Image.Image:
    """Apply EXIF orientation so a re-encoded file displays correctly anywhere."""
    try:
        oriented = ImageOps.exif_transpose(image)
    except (OSError, ValueError):
        return image
    return oriented if oriented is not None else image


def _encode_animated(
    image: Image.Image,
    mime: str,
    *,
    max_pixels: int = MAX_IMAGE_PIXELS,
    max_frames: int = MAX_ANIMATION_FRAMES,
    max_animation_pixels: int = MAX_ANIMATION_PIXELS,
    max_duration_ms: int = MAX_ANIMATION_DURATION_MS,
    max_dimension: int = MAX_ANIMATION_DIMENSION,
) -> bytes:
    frames: list[Image.Image] = []
    durations: list[int] = []
    n_frames = int(getattr(image, "n_frames", 1) or 1)
    if n_frames > max_frames:
        raise MediaError(f"动画帧数超过上限: {n_frames}，最多 {max_frames} 帧")
    total_pixels = 0
    total_duration = 0
    try:
        for index in range(n_frames):
            image.seek(index)
            width, height = image.size
            if width <= 0 or height <= 0:
                raise MediaError("图片尺寸无效")
            if width > max_dimension or height > max_dimension:
                raise MediaError(
                    f"动画单帧尺寸超过上限: {width}x{height}，单边最多 {max_dimension} 像素"
                )
            pixels = width * height
            if pixels > max_pixels:
                raise MediaError(
                    f"图片像素数超过上限: {width}x{height}，最多 {max_pixels} 像素"
                )
            total_pixels += pixels
            if total_pixels > max_animation_pixels:
                raise MediaError(
                    f"动画累计像素超过上限: 超过 {max_animation_pixels} 像素"
                    f"（当前第 {index + 1} 帧），已拒绝"
                )
            duration = _frame_duration_ms(image)
            total_duration += duration
            if total_duration > max_duration_ms:
                raise MediaError(
                    f"动画总时长超过上限: 超过 {max_duration_ms} 毫秒"
                    f"（当前第 {index + 1} 帧），已拒绝"
                )
            durations.append(duration or 100)
            frames.append(image.convert("RGBA"))
        if not frames:
            raise MediaError("动画没有可编码的帧")
        image.seek(0)
        buffer = io.BytesIO()
        frames[0].save(
            buffer,
            format="GIF" if mime == "image/gif" else "WEBP",
            save_all=True,
            append_images=frames[1:],
            duration=durations,
            loop=int(image.info.get("loop", 0) or 0),
        )
        return buffer.getvalue()
    finally:
        for frame in frames:
            frame.close()


def _encode_image(
    image: Image.Image,
    mime: str,
    *,
    max_pixels: int = MAX_IMAGE_PIXELS,
    max_frames: int = MAX_ANIMATION_FRAMES,
    max_animation_pixels: int = MAX_ANIMATION_PIXELS,
    max_duration_ms: int = MAX_ANIMATION_DURATION_MS,
    max_dimension: int = MAX_ANIMATION_DIMENSION,
) -> bytes:
    """Re-encode a decoded image into its true, canonical format."""
    if mime in {"image/gif", "image/webp"} and getattr(image, "is_animated", False):
        return _encode_animated(
            image,
            mime,
            max_pixels=max_pixels,
            max_frames=max_frames,
            max_animation_pixels=max_animation_pixels,
            max_duration_ms=max_duration_ms,
            max_dimension=max_dimension,
        )

    frame = _transpose(image)
    buffer = io.BytesIO()
    if mime == "image/jpeg":
        if frame.mode not in {"RGB", "L"}:
            frame = frame.convert("RGB")
        frame.save(buffer, format="JPEG", quality=95)
    elif mime == "image/png":
        if frame.mode not in {"1", "L", "LA", "P", "RGB", "RGBA", "I", "I;16"}:
            frame = frame.convert("RGBA")
        frame.save(buffer, format="PNG")
    elif mime == "image/gif":
        frame.save(buffer, format="GIF")
    else:
        if frame.mode not in {"RGB", "RGBA"}:
            frame = frame.convert("RGBA")
        frame.save(buffer, format="WEBP", quality=95)
    return buffer.getvalue()


def normalize_image(
    data: bytes,
    *,
    directory: Path,
    declared_name: str | None = None,
    stem: str | None = None,
    max_bytes: int = DEFAULT_MAX_IMAGE_BYTES,
    max_pixels: int = MAX_IMAGE_PIXELS,
    max_frames: int = MAX_ANIMATION_FRAMES,
    max_animation_pixels: int = MAX_ANIMATION_PIXELS,
    max_duration_ms: int = MAX_ANIMATION_DURATION_MS,
    max_dimension: int = MAX_ANIMATION_DIMENSION,
) -> NormalizedImage:
    """Validate image bytes and store them with a suffix that matches the bytes.

    The real format is sniffed from magic bytes and confirmed by decoding with
    Pillow. If the declared extension/MIME disagrees with the bytes, the image is
    re-encoded into its true format instead of being rejected.
    """
    if not data:
        raise MediaError("图片文件为空")
    if len(data) > max_bytes:
        raise MediaError(f"图片文件过大: {len(data)} 字节，上限为 {max_bytes} 字节")

    sniffed = sniff_image_mime(data[:_HEADER_SIZE])
    if sniffed is None:
        hint = _unsupported_format_hint(data)
        if hint is not None:
            raise MediaError(f"不支持的图片格式: {hint}，仅支持 PNG/JPEG/GIF/WebP")

    image, mime = _decode_image(
        data,
        max_pixels=max_pixels,
        max_frames=max_frames,
        max_animation_pixels=max_animation_pixels,
        max_duration_ms=max_duration_ms,
        max_dimension=max_dimension,
    )
    try:
        if sniffed is not None and sniffed != mime:
            raise MediaError(
                f"图片文件头（{sniffed}）与解码结果（{mime}）不一致，已拒绝"
            )
        declared = _declared_mime(declared_name)
        reencoded = declared != mime
        try:
            payload = (
                _encode_image(
                    image,
                    mime,
                    max_pixels=max_pixels,
                    max_frames=max_frames,
                    max_animation_pixels=max_animation_pixels,
                    max_duration_ms=max_duration_ms,
                    max_dimension=max_dimension,
                )
                if reencoded
                else data
            )
        except (OSError, ValueError) as exc:
            raise MediaError(f"图片重新编码失败: {exc}") from exc
    finally:
        image.close()

    if len(payload) > max_bytes:
        raise MediaError(
            f"重新编码后的图片过大: {len(payload)} 字节，上限为 {max_bytes} 字节"
        )

    target_stem = stem or uuid4().hex
    if (
        not target_stem
        or target_stem in {".", ".."}
        or "/" in target_stem
        or "\\" in target_stem
        or Path(target_stem).name != target_stem
    ):
        raise MediaError(f"图片文件名不合法: {target_stem}")

    directory = Path(directory).expanduser().resolve()
    directory.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(directory, 0o700)
    except OSError:
        pass
    target = directory / f"{target_stem}{_CANONICAL_SUFFIX[mime]}"
    if target.parent.resolve() != directory:
        raise MediaError("图片写入路径非法")

    temp = directory / f".{target_stem}.{uuid4().hex}.tmp"
    try:
        flags = (
            os.O_WRONLY
            | os.O_CREAT
            | os.O_EXCL
            | getattr(os, "O_CLOEXEC", 0)
            | getattr(os, "O_NOFOLLOW", 0)
        )
        fd = os.open(temp, flags, 0o600)
        with os.fdopen(fd, "wb") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(temp, 0o600)
        os.replace(temp, target)
    except OSError as exc:
        temp.unlink(missing_ok=True)
        raise MediaError(f"无法保存图片: {exc}") from exc

    return NormalizedImage(path=target, mime=mime, size=len(payload), reencoded=reencoded)


def encode_image_data_url(path: Path, *, max_bytes: int = DEFAULT_MAX_IMAGE_BYTES) -> str:
    """Encode an image file as a base64 data URL."""
    path = Path(path)
    try:
        info = path.stat()
    except OSError as exc:
        raise MediaError(f"无法读取图片文件: {path}") from exc

    if not stat.S_ISREG(info.st_mode):
        raise MediaError(f"无法读取图片文件: {path}（不是常规文件）")
    if info.st_size == 0:
        raise MediaError(f"图片文件为空: {path}")
    if info.st_size > max_bytes:
        raise MediaError(
            f"图片文件过大: {info.st_size} 字节，上限为 {max_bytes} 字节"
        )

    try:
        # Bound the read even if the file grows after stat(): read_bytes() on a
        # concurrently-written file would allocate an unbounded buffer.
        with path.open("rb") as handle:
            data = handle.read(max_bytes + 1)
    except OSError as exc:
        raise MediaError(f"无法读取图片文件: {path}") from exc

    if not data:
        raise MediaError(f"图片文件为空: {path}")
    if len(data) > max_bytes:
        raise MediaError(f"图片文件过大: 超过 {max_bytes} 字节上限")

    expected = _EXTENSION_MIME.get(path.suffix.lower())
    if expected is None:
        raise MediaError(f"不支持的图片扩展名: {path.suffix or '(无扩展名)'}")
    mime = sniff_image_mime(data[:_HEADER_SIZE])
    if mime is None:
        raise MediaError(f"无法识别的图片文件头: {path.name}")
    if mime != expected:
        raise MediaError(f"图片扩展名与文件头不一致: {path.name} 扩展名为 {expected}，文件头为 {mime}")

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


def validate_upload_path(
    raw_path: str, upload_dir: Path, *, label: str = "upload"
) -> Path:
    """Resolve ``raw_path`` and require it to be a regular file directly in uploads."""

    if not isinstance(raw_path, str) or not raw_path.strip():
        raise MediaError(f"invalid {label}")
    try:
        root = Path(upload_dir).expanduser().resolve()
        path = Path(raw_path).expanduser().resolve()
    except (OSError, RuntimeError, ValueError) as exc:
        raise MediaError(f"invalid {label}") from exc
    if path.parent != root:
        raise MediaError(f"invalid {label}")
    try:
        if not path.is_file():
            raise MediaError(f"invalid {label}")
    except OSError as exc:
        raise MediaError(f"invalid {label}") from exc
    return path


def validate_upload_images(images: list[str], upload_dir: Path) -> list[Path]:
    """Validate message ``images`` before any run/queue state is written.

    Every image must resolve to a regular file directly inside the uploads
    directory and have an image extension whose magic bytes match.  Raises
    :class:`MediaError` with a generic message (no local path disclosure).
    """

    validated: list[Path] = []
    for raw in images:
        path = validate_upload_path(raw, upload_dir, label="image")
        expected = _EXTENSION_MIME.get(path.suffix.lower())
        if expected is None:
            raise MediaError("invalid image")
        try:
            with path.open("rb") as handle:
                header = handle.read(_HEADER_SIZE)
        except OSError as exc:
            raise MediaError("invalid image") from exc
        if sniff_image_mime(header) != expected:
            raise MediaError("invalid image")
        validated.append(path)
    return validated


def build_content(text: str, paths: list[Path]) -> str | list[dict[str, Any]]:
    """Return plain text without images, or OpenAI multimodal content blocks."""
    validate_image_count(len(paths))
    if not paths:
        return text

    content: list[dict[str, Any]] = [{"type": "text", "text": text}]
    content.extend(image_part(path) for path in paths)
    return content
