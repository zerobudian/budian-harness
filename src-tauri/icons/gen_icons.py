#!/usr/bin/env python3
"""One-off icon generator for the budian harness Tauri desktop client.

Regeneration is deterministic; run it only when the design changes:

    backend/.venv/bin/python src-tauri/icons/gen_icons.py

Only needs Pillow (already present in backend/.venv). Produces:
  - 32x32.png / 128x128.png / 128x128@2x.png (PNG set)
  - icon.png  (512x512, general fallback)
  - icon.ico  (Windows, multi-size)
  - icon.icns (macOS, ICNS container with PNG payloads)

The generated files are committed to the repo; CI does not need this script.
"""

from __future__ import annotations

import struct
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageDraw

OUT = Path(__file__).resolve().parent

# Brand: deep navy -> teal gradient with a light terminal-prompt glyph "❯ _"
TOP = (14, 42, 71)      # deep navy
BOTTOM = (17, 122, 139)  # teal
GLYPH = (232, 244, 248)  # near-white
SS = 1024  # supersampled master size


def _master() -> Image.Image:
    """Draw the 1024x1024 master once; everything else is a resize."""
    # vertical gradient via a 1px column, then resize
    col = Image.new("RGB", (1, SS))
    for y in range(SS):
        t = y / (SS - 1)
        col.putpixel(
            (0, y),
            tuple(round(a + (b - a) * t) for a, b in zip(TOP, BOTTOM)),
        )
    img = col.resize((SS, SS))

    d = ImageDraw.Draw(img)
    lw = round(SS * 0.075)
    # chevron "❯" as one jointed line (joint=curve smooths the elbow)
    x0 = SS * 0.28
    d.line(
        [(x0, SS * 0.33), (x0 + SS * 0.18, SS * 0.5), (x0, SS * 0.67)],
        fill=GLYPH,
        width=lw,
        joint="curve",
    )
    # underscore bar "_"
    d.rounded_rectangle(
        [SS * 0.56, SS * 0.595, SS * 0.78, SS * 0.595 + lw],
        radius=lw // 2,
        fill=GLYPH,
    )

    # rounded-corner alpha mask
    mask = Image.new("L", (SS, SS), 0)
    ImageDraw.Draw(mask).rounded_rectangle(
        [0, 0, SS - 1, SS - 1], radius=round(SS * 0.18), fill=255
    )
    base = Image.new("RGBA", (SS, SS), (0, 0, 0, 0))
    base.paste(img, (0, 0), mask)
    return base


_MASTER = _master()


def _png(size: int) -> bytes:
    im = _MASTER if size == SS else _MASTER.resize(
        (size, size), Image.Resampling.LANCZOS
    )
    buf = BytesIO()
    im.save(buf, format="PNG")
    return buf.getvalue()


def _write_icns() -> None:
    """Hand-build a valid ICNS container (chunk = magic + length + PNG)."""
    # ic07 128, ic08 256, ic09 512, ic10 1024(=512@2x),
    # ic11 32, ic12 64, ic13 256@2x, ic14 512@2x
    types = [
        (b"ic07", 128), (b"ic08", 256), (b"ic09", 512), (b"ic10", 1024),
        (b"ic11", 32), (b"ic12", 64), (b"ic13", 512), (b"ic14", 1024),
    ]
    body = b"".join(
        magic + struct.pack(">I", len(png) + 8) + png
        for magic, size in types
        for png in (_png(size),)
    )
    (OUT / "icon.icns").write_bytes(b"icns" + struct.pack(">I", len(body) + 8) + body)


def main() -> None:
    for name, size in [
        ("32x32.png", 32),
        ("128x128.png", 128),
        ("128x128@2x.png", 256),
        ("icon.png", 512),
    ]:
        (OUT / name).write_bytes(_png(size))

    # Windows multi-size ICO (PIL downscales internally from the 256 master)
    _MASTER.resize((256, 256), Image.Resampling.LANCZOS).save(
        OUT / "icon.ico",
        sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
    )

    _write_icns()
    print("icons written to", OUT)


if __name__ == "__main__":
    main()
