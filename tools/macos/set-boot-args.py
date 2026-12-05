#!/usr/bin/env python3
"""Rewrite the boot arguments of a raphael UniXNU boot image (Android boot header v0).

  set-boot-args.py BASE.img OUT.img 'ARGS ...'

The XNU kernel in this image is not in the boot header's kernel field (that is the Aloha UEFI
firmware): it lives in the 64 MiB FAT32 ramdisk as EFI/UniXNU/Payloads/kernel.macho, and the
boot arguments are the `args = "..."` line of EFI/UniXNU/unixnu.toml. This tool edits that line
with mtools (mcopy) and splices the FAT back into a copy of BASE.img; nothing else changes.

Boot args that must not be dropped on this board:
  sweetarm64e=1  without it every arm64e exec fails with errno 86 (EBADARCH) — launchd included
  rd=ufsroot0    the HFS root lives in userdata
"""
import os
import re
import struct
import subprocess
import sys
import tempfile

MAGIC = b'ANDROID!'


def main():
    if len(sys.argv) != 4:
        sys.exit(__doc__)
    base, out, args = sys.argv[1], sys.argv[2], sys.argv[3]
    buf = bytearray(open(base, 'rb').read())
    assert bytes(buf[:8]) == MAGIC, 'not an Android boot image'
    ksize, kaddr, rsize, raddr, s2size, s2addr, tags = struct.unpack('<7I', buf[8:36])
    page = struct.unpack('<I', buf[36:40])[0]
    assert page and rsize, 'header v0 with a ramdisk is required'
    ram_off = page + ((ksize + page - 1) // page) * page
    ram = bytes(buf[ram_off:ram_off + rsize])
    assert ram[:3] == b'\xeb' or ram[:1] == b'\xeb' or b'FAT' in ram[:0x100], 'ramdisk is not a FAT image'

    with tempfile.TemporaryDirectory() as td:
        fat = os.path.join(td, 'ramdisk.bin')
        toml = os.path.join(td, 'unixnu.toml')
        newtoml = os.path.join(td, 'unixnu.new.toml')
        open(fat, 'wb').write(ram)
        subprocess.run(['mcopy', '-o', '-i', fat, '::/EFI/UniXNU/unixnu.toml', toml], check=True)
        text = open(toml).read()
        patched, n = re.subn(r'args = "[^"]*"', 'args = "%s"' % args, text, count=1)
        if n != 1:
            sys.exit('no args = "..." line in unixnu.toml')
        open(newtoml, 'w').write(patched)
        subprocess.run(['mcopy', '-o', '-i', fat, newtoml, '::/EFI/UniXNU/unixnu.toml'], check=True)
        newram = open(fat, 'rb').read()
    assert len(newram) == rsize, f'ramdisk size changed {len(newram)} != {rsize}'

    buf[ram_off:ram_off + rsize] = newram
    open(out, 'wb').write(buf)
    print(f'{out}: {len(buf)} bytes, args = {args}')


if __name__ == '__main__':
    main()
