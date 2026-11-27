"""Generate simple PWA icons (solid rounded square with 'OA' block letters).

Pure stdlib (zlib/struct) — no Pillow needed. Run once: python scripts/generate_icons.py
"""

import struct
import zlib
from pathlib import Path

SIZE = None  # set per call
BLUE = (37, 99, 235)
WHITE = (255, 255, 255)


def _chunk(tag: bytes, data: bytes) -> bytes:
    return struct.pack('>I', len(data)) + tag + data + struct.pack('>I', zlib.crc32(tag + data))


def make_png(size: int, path: Path):
    # Pixel grid
    pixels = []
    # Letter strokes for "OA": simple bitmap glyphs scaled to size
    glyph = [
        # O (rows 0-6), A (rows 0-6) on a 12x7 grid
        "011111111110",
        "110000000011",
        "110000000011",
        "110000000011",
        "110000000011",
        "110000000011",
        "011111111110",
        "",  # gap row between O and A handled below
        "001111111100",
        "011000000110",
        "110000000011",
        "110000000011",
        "111111111111",
        "110000000011",
        "110000000011",
    ]
    # Merge O and A side by side: build per-row combined
    o_rows = glyph[:7]
    a_rows = glyph[8:]
    margin = max(1, size // 16)
    inner = size - 2 * margin
    row_h = inner // 7
    col_w = inner // 12

    for y in range(size):
        for x in range(size):
            color = BLUE
            # rounded corners
            r = size // 8
            cx = x if x >= r else r
            cy = y if y >= r else r
            if x < r and y < r and (x - r) ** 2 + (y - r) ** 2 > r * r:
                color = WHITE
            if x >= size - r and y < r and (x - (size - r - 1)) ** 2 + (y - r) ** 2 > r * r:
                color = WHITE
            if x < r and y >= size - r and (x - r) ** 2 + (y - (size - r - 1)) ** 2 > r * r:
                color = WHITE
            if x >= size - r and y >= size - r and (x - (size - r - 1)) ** 2 + (y - (size - r - 1)) ** 2 > r * r:
                color = WHITE
            else:
                if margin <= x < size - margin and margin <= y < size - margin:
                    gx = (x - margin) // col_w
                    gy = (y - margin) // row_h
                    row = ''
                    if 0 <= gy < 7:
                        # columns 0-5: O glyph; columns 6-11: A glyph
                        if gx < 6:
                            row = o_rows[gy][gx] if gx < len(o_rows[gy]) else '0'
                        elif gx < 12:
                            row = a_rows[gy][gx - 6] if (gx - 6) < len(a_rows[gy]) else '0'
                        else:
                            row = '0'
                    if row == '1':
                        color = WHITE
            pixels.extend(color)

    raw = b''.join(b'\x00' + bytes(pixels[i:i + size * 3]) for i in range(0, len(pixels), size * 3))
    png = (b'\x89PNG\r\n\x1a\n'
           + _chunk(b'IHDR', struct.pack('>IIBBBBB', size, size, 8, 2, 0, 0, 0))
           + _chunk(b'IDAT', zlib.compress(raw))
           + _chunk(b'IEND', b''))
    path.write_bytes(png)
    print(f'wrote {path} ({len(png)} bytes)')


if __name__ == '__main__':
    base = Path(__file__).resolve().parent.parent / 'static' / 'icons'
    base.mkdir(parents=True, exist_ok=True)
    make_png(192, base / 'icon-192.png')
    make_png(512, base / 'icon-512.png')
