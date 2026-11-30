#!/usr/bin/env python3
"""Resolve an address against a dyld shared cache .map file.

  cache-symbolize.py dyld_shared_cache_arm64e.map 0x1a2b3c4d [ADDR ...]

The .map that ships next to the cache lists every image and its segment ranges
("	          __TEXT 0x180018000 -> 0x180069CA4"), which is enough to say which image an
address in a kernel "SWEET SIGILL: pc 0x..." line belongs to and at what segment offset.
"""
import re
import sys

IMAGE = re.compile(r'^(\S+)$')
SEG = re.compile(r'^\s+(__[A-Z_]+)\s+0x([0-9a-fA-F]+)\s+->\s+0x([0-9a-fA-F]+)')


def load(path):
    segs = []
    image = None
    for line in open(path, errors='replace'):
        line = line.rstrip('\n')
        m = SEG.match(line)
        if m and image:
            segs.append((int(m.group(2), 16), int(m.group(3), 16), image, m.group(1)))
            continue
        m = IMAGE.match(line)
        if m and not line.startswith('mapping'):
            image = m.group(1)
    segs.sort()
    return segs


def main():
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    segs = load(sys.argv[1])
    print(f'{len(segs)} segments from {sys.argv[1]}')
    for arg in sys.argv[2:]:
        pc = int(arg, 16)
        hit = None
        for lo, hi, image, seg in segs:
            if lo <= pc < hi:
                hit = (lo, hi, image, seg)
                break
        if hit:
            lo, hi, image, seg = hit
            print(f'{arg}: {image} {seg}+0x{pc - lo:x}  (segment 0x{lo:x}-0x{hi:x})')
        else:
            print(f'{arg}: not in any image segment (cache mapping outside images / island)')


if __name__ == '__main__':
    main()
