#!/usr/bin/env python3
"""Generate crisp dark-minimalist PNG and SVG PWA icons using pure Python stdlib."""

from __future__ import annotations

import pathlib
import struct
import zlib

ROOT_DIR = pathlib.Path(__file__).resolve().parent.parent
ICON_DIR = ROOT_DIR / "docs" / "icons"

SVG_CONTENT = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 512 512" fill="none">
  <rect width="512" height="512" rx="112" fill="#0B0D10"/>
  <rect x="44" y="44" width="424" height="424" rx="84" stroke="#222731" stroke-width="6"/>
  <circle cx="256" cy="256" r="128" stroke="#E6EDF3" stroke-width="14"/>
  <ellipse cx="256" cy="256" rx="58" ry="128" stroke="#8B949E" stroke-width="10"/>
  <line x1="128" y1="256" x2="384" y2="256" stroke="#8B949E" stroke-width="10"/>
  <circle cx="348" cy="164" r="24" fill="#38BDF8"/>
</svg>
"""


def _png_chunk(chunk_type: bytes, data: bytes) -> bytes:
    chunk = chunk_type + data
    return struct.pack(">I", len(data)) + chunk + struct.pack(">I", zlib.crc32(chunk) & 0xFFFFFFFF)


def render_icon_png(size: int) -> bytes:
    """Render minimalist dark globe + pulse dot icon into RGBA PNG bytes."""
    bg = (11, 13, 16, 255)
    border = (34, 39, 49, 255)
    fg = (230, 237, 243, 255)
    mid = (139, 148, 158, 255)
    accent = (56, 189, 248, 255)

    cx = size / 2.0
    cy = size / 2.0
    r_outer = size * 0.25
    ring_w = max(2.0, size * 0.028)
    thin_w = max(1.5, size * 0.019)
    dot_x = size * 0.68
    dot_y = size * 0.32
    dot_r = size * 0.048

    pad = size * 0.086
    b_w = max(1.5, size * 0.012)

    rows = bytearray()
    for y in range(size):
        rows.append(0)  # PNG filter type 0
        for x in range(size):
            px, py = x + 0.5, y + 0.5
            color = bg

            # Subtle inner frame
            if (
                (pad <= px <= size - pad and (abs(py - pad) <= b_w or abs(py - (size - pad)) <= b_w))
                or (pad <= py <= size - pad and (abs(px - pad) <= b_w or abs(px - (size - pad)) <= b_w))
            ):
                color = border

            dx = px - cx
            dy = py - cy
            dist = (dx * dx + dy * dy) ** 0.5

            # Horizontal equator line inside circle
            if dist <= r_outer and abs(dy) <= thin_w / 2.0:
                color = mid

            # Vertical meridian ellipse inside circle
            rx = r_outer * 0.45
            ry = r_outer
            ell = ((dx / rx) ** 2 + (dy / ry) ** 2) ** 0.5
            if abs(ell - 1.0) * rx <= thin_w / 1.8:
                color = mid

            # Outer globe wireframe circle
            if abs(dist - r_outer) <= ring_w / 2.0:
                color = fg

            # Accent signal dot
            dd = ((px - dot_x) ** 2 + (py - dot_y) ** 2) ** 0.5
            if dd <= dot_r:
                color = accent

            rows.extend(color)

    ihdr = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)
    idat = zlib.compress(bytes(rows), level=9)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _png_chunk(b"IHDR", ihdr)
        + _png_chunk(b"IDAT", idat)
        + _png_chunk(b"IEND", b"")
    )


def main() -> None:
    ICON_DIR.mkdir(parents=True, exist_ok=True)
    (ICON_DIR / "icon.svg").write_text(SVG_CONTENT, encoding="utf-8")
    (ICON_DIR / "icon-192.png").write_bytes(render_icon_png(192))
    (ICON_DIR / "icon-512.png").write_bytes(render_icon_png(512))
    print("Generated SVG and 192/512 PNG icons in docs/icons/")


if __name__ == "__main__":
    main()
