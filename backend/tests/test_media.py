from __future__ import annotations

import base64

import pytest

from budian_harness.media import (
    SUPPORTED_IMAGE_MIME,
    MediaError,
    build_content,
    encode_image_data_url,
    guess_mime,
    image_part,
    validate_image_count,
)

# 1x1 transparent PNG.
PNG_1X1 = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)
JPEG_HEADER = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00"
GIF_HEADER = b"GIF89a\x01\x00\x01\x00\x00\x00\x00"
WEBP_HEADER = b"RIFF\x0c\x00\x00\x00WEBPVP8 "


def _write(tmp_path, name: str, data: bytes):
    path = tmp_path / name
    path.write_bytes(data)
    return path


def test_supported_mime_set():
    assert SUPPORTED_IMAGE_MIME == {"image/png", "image/jpeg", "image/webp", "image/gif"}


def test_guess_mime_png_and_jpeg(tmp_path):
    png = _write(tmp_path, "image.png", PNG_1X1)
    assert guess_mime(png) == "image/png"

    jpg = _write(tmp_path, "photo.jpg", JPEG_HEADER)
    assert guess_mime(jpg) == "image/jpeg"

    jpeg = _write(tmp_path, "photo.JPEG", JPEG_HEADER)
    assert guess_mime(jpeg) == "image/jpeg"


def test_guess_mime_gif_and_webp(tmp_path):
    gif = _write(tmp_path, "anim.gif", GIF_HEADER)
    assert guess_mime(gif) == "image/gif"

    webp = _write(tmp_path, "image.webp", WEBP_HEADER)
    assert guess_mime(webp) == "image/webp"


def test_guess_mime_extension_mismatch(tmp_path):
    png_named_jpg = _write(tmp_path, "wrong.jpg", PNG_1X1)
    with pytest.raises(MediaError, match="不一致"):
        guess_mime(png_named_jpg)

    jpeg_named_png = _write(tmp_path, "wrong.png", JPEG_HEADER)
    with pytest.raises(MediaError, match="不一致"):
        guess_mime(jpeg_named_png)


def test_guess_mime_unknown_extension_or_header(tmp_path):
    bitmap = _write(tmp_path, "image.bmp", PNG_1X1)
    with pytest.raises(MediaError, match="扩展名"):
        guess_mime(bitmap)

    garbage = _write(tmp_path, "image.png", b"not an image")
    with pytest.raises(MediaError, match="文件头"):
        guess_mime(garbage)

    no_suffix = tmp_path / "image"
    no_suffix.write_bytes(PNG_1X1)
    with pytest.raises(MediaError):
        guess_mime(no_suffix)


def test_guess_mime_missing_or_empty_file(tmp_path):
    with pytest.raises(MediaError):
        guess_mime(tmp_path / "missing.png")

    empty = _write(tmp_path, "empty.png", b"")
    with pytest.raises(MediaError):
        guess_mime(empty)


def test_encode_image_data_url(tmp_path):
    path = _write(tmp_path, "image.png", PNG_1X1)
    data_url = encode_image_data_url(path)

    prefix = "data:image/png;base64,"
    assert data_url.startswith(prefix)
    assert base64.b64decode(data_url[len(prefix):]) == PNG_1X1


def test_encode_image_data_url_respects_max_bytes(tmp_path):
    path = _write(tmp_path, "image.png", PNG_1X1)
    with pytest.raises(MediaError, match="过大"):
        encode_image_data_url(path, max_bytes=len(PNG_1X1) - 1)

    assert encode_image_data_url(path, max_bytes=len(PNG_1X1)).startswith("data:image/png;base64,")


def test_encode_image_data_url_rejects_empty_file(tmp_path):
    path = _write(tmp_path, "empty.png", b"")
    with pytest.raises(MediaError, match="为空"):
        encode_image_data_url(path)


def test_image_part_matches_openai_chat_format(tmp_path):
    path = _write(tmp_path, "image.png", PNG_1X1)
    part = image_part(path)

    assert part["type"] == "image_url"
    assert part["image_url"]["url"].startswith("data:image/png;base64,")
    assert set(part) == {"type", "image_url"}


def test_build_content_without_images_returns_text():
    assert build_content("hello", []) == "hello"


def test_build_content_with_multiple_images(tmp_path):
    png = _write(tmp_path, "one.png", PNG_1X1)
    jpeg = _write(tmp_path, "two.jpg", JPEG_HEADER)

    content = build_content("look", [png, jpeg])

    assert isinstance(content, list)
    assert content[0] == {"type": "text", "text": "look"}
    assert [part["type"] for part in content] == ["text", "image_url", "image_url"]
    assert content[1]["image_url"]["url"].startswith("data:image/png;base64,")
    assert content[2]["image_url"]["url"].startswith("data:image/jpeg;base64,")


def test_validate_image_count_limit(tmp_path):
    validate_image_count(0)
    validate_image_count(8)

    with pytest.raises(MediaError, match="上限"):
        validate_image_count(9)

    png = _write(tmp_path, "one.png", PNG_1X1)
    with pytest.raises(MediaError, match="上限"):
        build_content("too many", [png] * 9)


# --- sniff + normalize: uploads re-encode mismatched names instead of failing ---

import io
import struct
import zlib
from pathlib import Path

from fastapi.testclient import TestClient
from PIL import Image

from budian_harness.app import create_app
from budian_harness.config import Settings
from budian_harness.media import MAX_IMAGE_PIXELS, normalize_image, sniff_image_mime
from budian_harness.providers import MockProvider

PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


def _image_bytes(fmt: str, size: tuple[int, int] = (8, 8), color=(40, 120, 200)) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", size, color).save(buffer, format=fmt)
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


@pytest.fixture()
def upload_api(tmp_path):
    settings = Settings(data_dir=tmp_path / "data", provider="mock", serve_ui=False)
    app = create_app(settings, provider=MockProvider())
    with TestClient(app) as client:
        yield client


@pytest.mark.parametrize(
    ("fmt", "mime"),
    [("PNG", "image/png"), ("JPEG", "image/jpeg"), ("GIF", "image/gif"), ("WEBP", "image/webp")],
)
def test_sniff_image_mime_reads_magic_bytes(fmt, mime):
    assert sniff_image_mime(_image_bytes(fmt)[:16]) == mime


def test_normalize_png_bytes_with_jpg_name_writes_canonical_png(tmp_path):
    data = _image_bytes("PNG")
    uploads = tmp_path / "uploads"
    result = normalize_image(
        data, directory=uploads, declared_name="网页保存的图片.jpg", stem="capture"
    )

    assert result.mime == "image/png"
    assert result.reencoded is True
    assert result.path == uploads.resolve() / "capture.png"
    assert result.path.read_bytes().startswith(PNG_MAGIC)
    with Image.open(result.path) as image:
        assert image.format == "PNG"


def test_normalize_clean_png_keeps_original_bytes(tmp_path):
    data = _image_bytes("PNG")
    result = normalize_image(data, directory=tmp_path, declared_name="ok.png", stem="same")

    assert result.mime == "image/png"
    assert result.reencoded is False
    assert result.path.read_bytes() == data


def test_normalize_accepts_uppercase_extension(tmp_path):
    data = _image_bytes("JPEG")
    result = normalize_image(data, directory=tmp_path, declared_name="PHOTO.JPG", stem="upper")

    assert result.mime == "image/jpeg"
    assert result.path.suffix == ".jpg"
    assert result.path.read_bytes() == data


def test_normalize_webp_named_png_and_jpeg_named_png(tmp_path):
    webp = normalize_image(
        _image_bytes("WEBP"), directory=tmp_path, declared_name="picture.png", stem="webp"
    )
    assert webp.mime == "image/webp"
    assert webp.path.suffix == ".webp"
    with Image.open(webp.path) as image:
        assert image.format == "WEBP"

    jpeg = normalize_image(
        _image_bytes("JPEG"), directory=tmp_path, declared_name="picture.png", stem="jpeg"
    )
    assert jpeg.mime == "image/jpeg"
    assert jpeg.path.suffix == ".jpg"
    with Image.open(jpeg.path) as image:
        assert image.format == "JPEG"


def test_normalize_keeps_animated_gif_frames(tmp_path):
    frames = [Image.new("RGB", (4, 4), (index * 60, 0, 0)) for index in range(3)]
    buffer = io.BytesIO()
    frames[0].save(
        buffer, format="GIF", save_all=True, append_images=frames[1:], duration=80, loop=0
    )

    result = normalize_image(
        buffer.getvalue(), directory=tmp_path, declared_name="anim.png", stem="anim"
    )

    assert result.mime == "image/gif"
    assert result.path.suffix == ".gif"
    with Image.open(result.path) as image:
        assert image.format == "GIF"
        assert image.n_frames == 3


def test_normalize_rejects_path_escape_and_empty_data(tmp_path):
    with pytest.raises(MediaError, match="不合法"):
        normalize_image(
            _image_bytes("PNG"), directory=tmp_path, declared_name="x.png", stem="../escape"
        )
    with pytest.raises(MediaError, match="为空"):
        normalize_image(b"", directory=tmp_path, declared_name="x.png", stem="empty")
    assert not (tmp_path.parent / "escape.png").exists()


def test_normalize_rejects_oversized_payload_before_decode(tmp_path):
    with pytest.raises(MediaError, match="过大"):
        normalize_image(
            b"\x89PNG\r\n\x1a\n" + b"\x00" * 64,
            directory=tmp_path,
            declared_name="big.png",
            max_bytes=32,
        )


def test_normalize_pixel_bound_is_around_40_megapixels():
    # 与下方 decompression-bomb 用例必须一致：45MP 必须超限，40MP 是明确契约。
    assert MAX_IMAGE_PIXELS == 40_000_000
    assert 5000 * 9000 > MAX_IMAGE_PIXELS


def test_upload_accepts_png_bytes_named_jpg(upload_api):
    response = upload_api.post(
        "/api/uploads",
        files={"file": ("截图.jpg", _image_bytes("PNG"), "image/jpeg")},
    )
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["mime"] == "image/png"
    assert payload["path"].endswith(".png")
    assert Path(payload["path"]).read_bytes().startswith(PNG_MAGIC)

    served = upload_api.get("/api/files", params={"path": payload["path"]})
    assert served.status_code == 200
    assert served.headers["content-type"].startswith("image/png")


def test_upload_accepts_uppercase_jpg(upload_api):
    response = upload_api.post(
        "/api/uploads",
        files={"file": ("PHOTO.JPG", _image_bytes("JPEG"), "image/jpeg")},
    )
    assert response.status_code == 200, response.text
    assert response.json()["mime"] == "image/jpeg"
    assert response.json()["path"].endswith(".jpg")


def test_upload_normalizes_webp_named_png(upload_api):
    response = upload_api.post(
        "/api/uploads",
        files={"file": ("animation.png", _image_bytes("WEBP"), "image/png")},
    )
    assert response.status_code == 200, response.text
    assert response.json()["mime"] == "image/webp"
    assert response.json()["path"].endswith(".webp")


def test_upload_accepts_heic_name_holding_png_bytes(upload_api):
    response = upload_api.post(
        "/api/uploads",
        files={"file": ("IMG_0001.heic", _image_bytes("PNG"), "image/heic")},
    )
    assert response.status_code == 200, response.text
    assert response.json()["mime"] == "image/png"
    assert response.json()["path"].endswith(".png")


def test_upload_accepts_gif(upload_api):
    response = upload_api.post(
        "/api/uploads",
        files={"file": ("sticker.gif", _image_bytes("GIF"), "image/gif")},
    )
    assert response.status_code == 200, response.text
    assert response.json()["mime"] == "image/gif"
    assert response.json()["path"].endswith(".gif")


def test_upload_rejects_corrupt_bytes_without_leaving_file(upload_api, tmp_path):
    data_dir = upload_api.app.state.settings.data_dir
    before = {
        path.relative_to(data_dir)
        for path in data_dir.rglob("*") if path.is_file()
    } if data_dir.exists() else set()
    response = upload_api.post(
        "/api/uploads", files={"file": ("broken.png", b"not an image", "image/png")}
    )
    assert response.status_code == 400
    assert "无法解码" in response.json()["detail"]
    after = {
        path.relative_to(data_dir)
        for path in data_dir.rglob("*") if path.is_file()
    } if data_dir.exists() else set()
    assert after == before, f"失败上传留下文件: {sorted(map(str, after - before))}"


def test_upload_rejects_truly_unsupported_format(upload_api):
    response = upload_api.post(
        "/api/uploads", files={"file": ("bitmap.png", _image_bytes("BMP"), "image/png")}
    )
    assert response.status_code == 400
    assert "BMP" in response.json()["detail"]


def test_upload_rejects_oversized_body(upload_api):
    response = upload_api.post(
        "/api/uploads",
        files={"file": ("huge.png", b"x" * 10_000_001, "image/png")},
    )
    assert response.status_code == 413


@pytest.mark.parametrize(("width", "height"), [(5000, 9000), (100_000, 100_000)])
def test_upload_rejects_decompression_bomb(upload_api, width, height):
    response = upload_api.post(
        "/api/uploads",
        files={"file": ("bomb.png", _huge_png(width, height), "image/png")},
    )
    assert response.status_code == 400
    assert "像素" in response.json()["detail"]


@pytest.mark.parametrize("name", ["photo.jpeg", "photo.JPEG", "no-extension"])
def test_upload_accepts_jpeg_under_odd_names(upload_api, name):
    response = upload_api.post(
        "/api/uploads",
        files={"file": (name, _image_bytes("JPEG"), "application/octet-stream")},
    )
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["mime"] == "image/jpeg"
    assert payload["path"].endswith(".jpg")
