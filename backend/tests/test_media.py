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
