#!/usr/bin/env python3
"""Convert a kern.sweet_fb_shot dump ('SHOT' BGRA32) into a standard RGB PNG."""
import os
import struct
import sys
import zlib


def _png_chunk(tag, payload):
    body = tag + payload
    return struct.pack(">I", len(payload)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)


def shot_to_png(src_path, dst_path):
    raw = open(src_path, "rb").read()
    if len(raw) < 16:
        raise SystemExit(f"{src_path}: truncated header ({len(raw)} bytes)")
    magic, w, h, bpr = struct.unpack_from("<4sIII", raw, 0)
    if magic != b"SHOT":
        raise SystemExit(f"{src_path}: unexpected magic {magic!r}, expected b'SHOT'")
    pix = memoryview(raw)[16:]
    if len(pix) < h * bpr:
        raise SystemExit(f"{src_path}: truncated pixel data ({len(pix)} < {h * bpr})")

    scanlines = bytearray()
    nonzero = 0
    min_x, min_y = w, h
    max_x, max_y = -1, -1

    for y in range(h):
        row = pix[y * bpr:y * bpr + w * 4]
        scanlines.append(0)  # PNG filter type 0 (None)
        rgb = bytearray(w * 3)
        rgb[0::3] = row[2::4]  # R
        rgb[1::3] = row[1::4]  # G
        rgb[2::3] = row[0::4]  # B
        scanlines.extend(rgb)
        for x in range(w):
            i = x * 4
            if row[i] | row[i + 1] | row[i + 2]:
                nonzero += 1
                if x < min_x:
                    min_x = x
                if x > max_x:
                    max_x = x
                if y < min_y:
                    min_y = y
                if y > max_y:
                    max_y = y

    ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)  # 8-bit RGB
    idat = zlib.compress(bytes(scanlines), level=6)
    png = b"\x89PNG\r\n\x1a\n" + _png_chunk(b"IHDR", ihdr) + _png_chunk(b"IDAT", idat) + _png_chunk(b"IEND", b"")

    with open(dst_path, "wb") as f:
        f.write(png)

    total = w * h
    pct = 100.0 * nonzero / total if total else 0.0
    bbox = f"({min_x},{min_y})..({max_x},{max_y})" if nonzero else "none"
    print(f"{dst_path}: {w}x{h} (bpr={bpr}) nonzero_rgb={nonzero}/{total} ({pct:.2f}%) bbox={bbox}")


def main():
    if len(sys.argv) != 3:
        raise SystemExit(f"usage: {sys.argv[0]} INPUT.raw OUTPUT.png")
    shot_to_png(sys.argv[1], sys.argv[2])


if __name__ == "__main__":
    main()
