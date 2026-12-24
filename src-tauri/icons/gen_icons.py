#!/usr/bin/env python3
"""Icon generator for the budian harness Tauri desktop client.

The app icon is the Xiaolan mascot — same geometry as ``dist/assets/xiaolan.svg``:
a brand-blue (#3479E3) rounded square with two white vertical eyes.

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

# Xiaolan: dist/assets/xiaolan.svg uses viewBox 0 0 190 190.
BLUE = (52, 121, 227)   # #3479E3
EYE = (255, 255, 255)
VIEW = 190.0
SS = 1024  # supersampled master size


def _master() -> Image.Image:
    """Draw the 1024x1024 master once; everything else is a resize."""
    scale = SS / VIEW
    img = Image.new("RGBA", (SS, SS), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    # rounded square: rect 190x190 rx=45.6
    d.rounded_rectangle(
        [0, 0, SS - 1, SS - 1],
        radius=round(45.6 * scale),
        fill=BLUE + (255,),
    )
    # eyes: (x=64, y=47.5) and (x=103, y=47.5), each 23x54 rx=11.5
    for x in (64.0, 103.0):
        d.rounded_rectangle(
            [
                round(x * scale),
                round(47.5 * scale),
                round((x + 23.0) * scale) - 1,
                round((47.5 + 54.0) * scale) - 1,
            ],
            radius=round(11.5 * scale),
            fill=EYE + (255,),
        )
    return img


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
    # ic11 32, ic12 64, ic13 128@2x (=256), ic14 256@2x (=512)
    # Apple's ICNS type table maps each magic to one fixed pixel size; the
    # 2x retinas are ic13=256 and ic14=512 (not 512/1024, which are ic09/ic10).
    types = [
        (b"ic07", 128), (b"ic08", 256), (b"ic09", 512), (b"ic10", 1024),
        (b"ic11", 32), (b"ic12", 64), (b"ic13", 256), (b"ic14", 512),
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
