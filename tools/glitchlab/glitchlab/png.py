"""BMP (as written by the CLI: 32-bit, top-down) to PNG, and screenshot strips. Standard library only."""
from __future__ import annotations

import struct
import zlib
from pathlib import Path


def read_bmp(path) -> tuple[int, int, list[bytes]]:
    b = Path(path).read_bytes()
    off = struct.unpack_from('<I', b, 10)[0]
    w, h = struct.unpack_from('<ii', b, 18)
    bpp = struct.unpack_from('<H', b, 28)[0]
    top_down = h < 0
    h = abs(h)
    stride = ((w * bpp // 8) + 3) & ~3
    rows = []
    for y in range(h):
        sy = y if top_down else h - 1 - y
        row = b[off + sy * stride: off + sy * stride + w * bpp // 8]
        if bpp == 32:
            rgb = bytearray(w * 3)
            rgb[0::3] = row[2::4]
            rgb[1::3] = row[1::4]
            rgb[2::3] = row[0::4]
        else:  # 24-bit BGR
            rgb = bytearray(w * 3)
            rgb[0::3] = row[2::3]
            rgb[1::3] = row[1::3]
            rgb[2::3] = row[0::3]
        rows.append(bytes(rgb))
    return w, h, rows


def write_png(path, w: int, h: int, rows: list[bytes]) -> None:
    def chunk(t, data):
        c = struct.pack('>I', len(data)) + t + data
        return c + struct.pack('>I', zlib.crc32(t + data) & 0xFFFFFFFF)
    raw = b''.join(b'\x00' + r for r in rows)
    png = b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', w, h, 8, 2, 0, 0, 0)) + \
        chunk(b'IDAT', zlib.compress(raw, 6)) + chunk(b'IEND', b'')
    Path(path).write_bytes(png)


def bmp_to_png(src, dst) -> None:
    w, h, rows = read_bmp(src)
    write_png(dst, w, h, rows)


def strip(paths: list, dst, gap: int = 2) -> None:
    """Side-by-side contact strip of equally sized BMPs."""
    imgs = [read_bmp(p) for p in paths]
    if not imgs:
        return
    w, h = imgs[0][0], imgs[0][1]
    total = len(imgs) * w + (len(imgs) - 1) * gap
    sep = b'\x30\x30\x30' * gap
    rows = []
    for y in range(h):
        rows.append(sep.join(im[2][y] for im in imgs))
    write_png(dst, total, h, rows)
