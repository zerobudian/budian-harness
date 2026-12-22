from __future__ import annotations

import asyncio
import io
import random
import struct
import threading
import zlib
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image

from budian_harness import media
from budian_harness.media import (
    MediaError,
    encode_image_data_url,
    inspect_image_file,
    normalize_image,
    sniff_image_mime,
)
from budian_harness.tools.base import ToolContext
from budian_harness.tools import image as image_tool_mod
from budian_harness.tools.image import ReadImageTool

PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
_EXT_MIME = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
}
_MIME_SUFFIX = {
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/gif": ".gif",
    "image/webp": ".webp",
}


def _ctx(workspace: Path, data_dir: Path | None = None) -> ToolContext:
    return ToolContext(
        session_id="ses",
        run_id="run",
        workspace=workspace,
        store=None,
        data_dir=data_dir or workspace.parent / "data",
    )


def _image_bytes(
    fmt: str,
    size: tuple[int, int] = (8, 8),
    color: tuple[int, ...] = (40, 120, 200),
    mode: str = "RGB",
) -> bytes:
    if mode == "RGBA":
        color = (*color[:3], 180)
    elif mode == "P":
        color = color[0]
    elif mode == "L":
        color = sum(color[:3]) % 256
    buffer = io.BytesIO()
    Image.new(mode, size, color).save(buffer, format=fmt)
    return buffer.getvalue()


def _huge_png(width: int, height: int) -> bytes:
    """A structurally valid PNG header claiming huge dimensions, tiny payload."""

    def chunk(tag: bytes, payload: bytes) -> bytes:
        return (
            struct.pack(">I", len(payload))
            + tag
            + payload
            + struct.pack(">I", zlib.crc32(tag + payload) & 0xFFFFFFFF)
        )

    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (
        PNG_MAGIC
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(b""))
        + chunk(b"IEND", b"")
    )


def _animated_gif(frames: list[Image.Image], *, duration: int = 80) -> bytes:
    buffer = io.BytesIO()
    frames[0].save(
        buffer,
        format="GIF",
        save_all=True,
        append_images=frames[1:],
        duration=duration,
        loop=0,
    )
    return buffer.getvalue()


def _run_read_image(path: Path, workspace: Path):
    return asyncio.run(
        ReadImageTool().run({"path": str(path.relative_to(workspace))}, _ctx(workspace))
    )


# --- deterministic regressions: read_image must not trust magic bytes alone ---


def test_read_image_accepts_valid_image_and_reports_real_format(tmp_path: Path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    path = workspace / "pixel.png"
    data = _image_bytes("PNG", (7, 5))
    path.write_bytes(data)

    result = _run_read_image(path, workspace)

    assert not result.is_error, result.content
    assert result.data["image_path"] == str(path)
    assert result.data["mime"] == "image/png"
    assert result.data["bytes"] == len(data)


@pytest.mark.parametrize(
    ("name", "payload"),
    [
        ("broken.png", PNG_MAGIC + b"garbage-not-a-png"),
        ("broken.jpg", b"\xff\xd8\xff\xe0\x00\x10JFIF\x00" + b"\x00" * 8),
        ("broken.gif", b"GIF89a" + b"\x00" * 6),
        ("broken.webp", b"RIFF\x20\x00\x00\x00WEBPVP8 " + b"\x00" * 8),
    ],
)
def test_read_image_rejects_corrupt_payload_with_valid_magic(
    tmp_path: Path, name: str, payload: bytes
):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    path = workspace / name
    path.write_bytes(payload)

    result = _run_read_image(path, workspace)

    assert result.is_error, result.content
    assert "image_path" not in result.data


@pytest.mark.parametrize(("width", "height"), [(5000, 9000), (100_000, 100_000)])
def test_read_image_rejects_decompression_bomb_header(
    tmp_path: Path, width: int, height: int
):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    path = workspace / "bomb.png"
    path.write_bytes(_huge_png(width, height))

    result = _run_read_image(path, workspace)

    assert result.is_error, result.content
    assert "像素" in result.content
    assert "image_path" not in result.data


def test_read_image_rejects_extension_header_mismatch(tmp_path: Path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    path = workspace / "actually_png.jpg"
    path.write_bytes(_image_bytes("PNG"))

    result = _run_read_image(path, workspace)

    assert result.is_error
    assert "不一致" in result.content


def test_read_image_accepts_multi_frame_mpo_as_jpeg(tmp_path: Path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    path = workspace / "panorama.jpg"
    frames = [Image.new("RGB", (8, 6), (index * 80, 20, 40)) for index in range(2)]
    buffer = io.BytesIO()
    frames[0].save(buffer, format="MPO", save_all=True, append_images=frames[1:])
    data = buffer.getvalue()
    path.write_bytes(data)

    info = inspect_image_file(path)
    assert (info.mime, info.size, info.width, info.height) == (
        "image/jpeg",
        len(data),
        8,
        6,
    )
    result = _run_read_image(path, workspace)
    assert not result.is_error, result.content
    assert result.data["mime"] == "image/jpeg"
    assert result.data["bytes"] == len(data)


def test_read_image_rejects_mpo_payload_with_non_jpeg_extension(tmp_path: Path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    path = workspace / "panorama.png"
    frames = [Image.new("RGB", (8, 6), (index * 80, 20, 40)) for index in range(2)]
    buffer = io.BytesIO()
    frames[0].save(buffer, format="MPO", save_all=True, append_images=frames[1:])
    path.write_bytes(buffer.getvalue())

    result = _run_read_image(path, workspace)
    assert result.is_error
    assert "不一致" in result.content


def test_read_image_inspection_runs_off_event_loop(
    tmp_path: Path, monkeypatch
):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    path = workspace / "pixel.png"
    path.write_bytes(_image_bytes("PNG"))
    real_inspect = media.inspect_image_file
    started = threading.Event()
    release = threading.Event()

    def slow_inspect(*args, **kwargs):
        started.set()
        if not release.wait(timeout=10):
            raise AssertionError("timed out waiting for release")
        return real_inspect(*args, **kwargs)

    monkeypatch.setattr(image_tool_mod, "inspect_image_file", slow_inspect)

    async def scenario():
        task = asyncio.create_task(
            ReadImageTool().run({"path": "pixel.png"}, _ctx(workspace))
        )
        try:
            while not started.is_set():
                await asyncio.sleep(0.005)
            # Reaching here while slow_inspect is still blocked proves the
            # sync inspection did not block the event loop.
            assert not task.done()
        finally:
            release.set()
        return await asyncio.wait_for(task, timeout=10)

    result = asyncio.run(asyncio.wait_for(scenario(), timeout=10))
    assert not result.is_error, result.content
    assert result.data["mime"] == "image/png"


def test_read_image_rejects_animated_gif_over_frame_limit(tmp_path: Path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    frames = [
        Image.new("RGB", (1, 1), ((i * 7) % 256, (i * 13) % 256, (i * 29) % 256))
        for i in range(121)
    ]
    path = workspace / "anim.gif"
    path.write_bytes(_animated_gif(frames))

    result = _run_read_image(path, workspace)

    assert result.is_error, result.content
    assert "帧数" in result.content


def test_inspect_image_file_reports_dimensions_and_enforces_limits(tmp_path: Path):
    png = tmp_path / "ok.png"
    png.write_bytes(_image_bytes("PNG", (7, 5)))
    info = inspect_image_file(png)
    assert (info.mime, info.size, info.width, info.height) == (
        "image/png",
        png.stat().st_size,
        7,
        5,
    )

    gif = tmp_path / "anim.gif"
    gif.write_bytes(
        _animated_gif([Image.new("RGB", (4, 4), (i * 60, 0, 0)) for i in range(3)])
    )
    with pytest.raises(MediaError, match="帧数"):
        inspect_image_file(gif, max_frames=2)
    with pytest.raises(MediaError, match="累计像素"):
        inspect_image_file(gif, max_animation_pixels=32)
    with pytest.raises(MediaError, match="总时长"):
        inspect_image_file(gif, max_duration_ms=100)


def test_inspect_image_file_bounds_read_and_rejects_bad_files(tmp_path: Path):
    missing = tmp_path / "missing.png"
    with pytest.raises(MediaError, match="无法读取"):
        inspect_image_file(missing)

    empty = tmp_path / "empty.png"
    empty.write_bytes(b"")
    with pytest.raises(MediaError, match="为空"):
        inspect_image_file(empty)

    oversized = tmp_path / "big.png"
    oversized.write_bytes(PNG_MAGIC + b"\x00" * 64)
    with pytest.raises(MediaError, match="过大"):
        inspect_image_file(oversized, max_bytes=32)

    unsupported = tmp_path / "pic.bmp"
    unsupported.write_bytes(_image_bytes("PNG"))
    with pytest.raises(MediaError, match="扩展名"):
        inspect_image_file(unsupported)


# --- encode_image_data_url: size bound + non-regular files ---


def test_encode_image_data_url_bounds_read_when_file_grows(
    tmp_path: Path, monkeypatch
):
    path = tmp_path / "race.png"
    path.write_bytes(PNG_MAGIC + b"x" * 200)
    real_stat = Path.stat

    def fake_stat(self: Path):
        if self == path:
            real = real_stat(self)
            return SimpleNamespace(st_mode=real.st_mode, st_size=1)
        return real_stat(self)

    monkeypatch.setattr(Path, "stat", fake_stat)
    with pytest.raises(MediaError, match="过大"):
        encode_image_data_url(path, max_bytes=32)


def test_encode_image_data_url_rejects_non_regular_file(tmp_path: Path):
    directory = tmp_path / "folder.png"
    directory.mkdir()
    with pytest.raises(MediaError, match="无法读取"):
        encode_image_data_url(directory)


# --- file-system invariants: symlink targets and partial writes ---


def test_normalize_replaces_symlink_without_touching_outside_target(tmp_path: Path):
    outside = tmp_path / "outside.txt"
    outside.write_bytes(b"keep me")
    uploads = tmp_path / "uploads"
    uploads.mkdir()
    link = uploads / "same.png"
    link.symlink_to(outside)

    result = normalize_image(
        _image_bytes("PNG"), directory=uploads, declared_name="same.png", stem="same"
    )

    assert not link.is_symlink()
    assert result.path == uploads.resolve() / "same.png"
    assert result.path.read_bytes().startswith(PNG_MAGIC)
    assert outside.read_bytes() == b"keep me"
    assert not any(item.name.endswith(".tmp") for item in uploads.iterdir())


def test_normalize_failed_replace_keeps_old_file_and_no_temp(
    tmp_path: Path, monkeypatch
):
    uploads = tmp_path / "uploads"
    uploads.mkdir()
    old = _image_bytes("PNG", color=(1, 2, 3))
    target = uploads / "same.png"
    target.write_bytes(old)

    def fail_replace(src, dst):
        raise OSError("disk full")

    monkeypatch.setattr(media.os, "replace", fail_replace)
    with pytest.raises(MediaError, match="无法保存图片"):
        normalize_image(
            _image_bytes("PNG", color=(9, 9, 9)),
            directory=uploads,
            declared_name="same.png",
            stem="same",
        )

    assert target.read_bytes() == old
    assert sorted(item.name for item in uploads.iterdir()) == ["same.png"]


# --- randomized / property tests ---


def test_normalize_random_images_respects_mime_and_space_invariants(tmp_path: Path):
    rng = random.Random(20261222)
    formats = {
        "PNG": (".png", ["RGB", "RGBA", "L", "P"]),
        "JPEG": (".jpg", ["RGB", "L"]),
        "GIF": (".gif", ["RGB"]),
        "WEBP": (".webp", ["RGB", "RGBA"]),
    }
    declared_names = [
        "x.png",
        "x.jpg",
        "x.JPEG",
        "x.gif",
        "x.webp",
        None,
        "no-extension",
    ]
    for index in range(24):
        fmt = rng.choice(list(formats))
        _suffix, modes = formats[fmt]
        mode = rng.choice(modes)
        size = (rng.randint(1, 24), rng.randint(1, 24))
        color = tuple(rng.randrange(256) for _ in range(3))
        try:
            data = _image_bytes(fmt, size, color, mode)
        except OSError:
            data = _image_bytes(fmt, size, color)
        declared = rng.choice(declared_names)
        directory = tmp_path / f"uploads-{index % 3}"

        result = normalize_image(
            data,
            directory=directory,
            declared_name=declared,
            stem=f"img{index}",
        )

        payload = result.path.read_bytes()
        assert result.path.parent == directory.resolve()
        assert result.path.suffix == _MIME_SUFFIX[result.mime]
        assert sniff_image_mime(payload[:16]) == result.mime
        assert result.size == len(payload)
        declared_mime = _EXT_MIME.get(
            Path(declared).suffix.lower() if declared else ""
        )
        assert result.reencoded is (declared_mime != result.mime)
        if not result.reencoded:
            assert payload == data
        with Image.open(io.BytesIO(payload)) as decoded:
            decoded.load()
        assert not any(item.name.endswith(".tmp") for item in directory.iterdir())


def test_random_corrupt_payloads_never_crash_normalize_or_escape_mimedir(tmp_path: Path):
    rng = random.Random(20261223)
    seeds = [
        (".png", _image_bytes("PNG")),
        (".jpg", _image_bytes("JPEG")),
        (".gif", _image_bytes("GIF")),
        (".webp", _image_bytes("WEBP")),
    ]
    directory = tmp_path / "uploads"
    for index in range(40):
        suffix, original = rng.choice(seeds)
        mutated = bytearray(original)
        if rng.random() < 0.5:
            mutated = mutated[: rng.randrange(len(mutated))]
        else:
            for _ in range(rng.randint(1, 4)):
                if mutated:
                    mutated[rng.randrange(len(mutated))] = rng.randrange(256)
        try:
            result = normalize_image(
                bytes(mutated),
                directory=directory,
                declared_name=f"mut{index}{suffix}",
                stem=f"mut{index}",
            )
        except MediaError:
            assert not list(directory.glob(f"mut{index}.*")) if directory.exists() else True
            continue
        payload = result.path.read_bytes()
        assert sniff_image_mime(payload[:16]) == result.mime
        with Image.open(io.BytesIO(payload)) as decoded:
            decoded.load()
    if directory.exists():
        assert not any(item.name.endswith(".tmp") for item in directory.iterdir())


def test_random_magic_prefixed_bytes_never_break_read_image_property(tmp_path: Path):
    rng = random.Random(20261224)
    workspace = tmp_path / "ws"
    workspace.mkdir()
    magics = [
        (".png", PNG_MAGIC),
        (".jpg", b"\xff\xd8\xff"),
        (".gif", b"GIF89a"),
        (".webp", b"RIFF\x00\x00\x00\x00WEBP"),
    ]
    for index in range(24):
        suffix, magic = rng.choice(magics)
        noise = bytes(rng.randrange(256) for _ in range(rng.randint(0, 48)))
        path = workspace / f"file{index}{suffix}"
        path.write_bytes(magic + noise)

        result = _run_read_image(path, workspace)

        if not result.is_error:
            # Success is only valid when the payload really decodes.
            with Image.open(path) as image:
                image.load()
            assert result.data["mime"] == sniff_image_mime(path.read_bytes()[:16])
        else:
            assert "image_path" not in result.data
