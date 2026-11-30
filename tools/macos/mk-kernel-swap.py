#!/usr/bin/env python3
"""Replace the XNU kernel inside a raphael UniXNU boot image's FAT ramdisk.

  mk-kernel-swap.py BASE.img KERNEL.macho OUT.img

The boot header's kernel field is the Aloha UEFI firmware; the XNU Mach-O lives in the 64 MiB
FAT32 ramdisk as EFI/UniXNU/Payloads/kernel.macho next to kernel.macho.adt, and unixnu.toml
points at it. This tool swaps only that file (mtools), so a kernel rebuilt by .github/workflows/
xnu.yml can be booted without rebuilding the firmware or the root image.
"""
import os
import struct
import subprocess
import sys
import tempfile

MAGIC = b'ANDROID!'


def main():
    if len(sys.argv) != 4:
        sys.exit(__doc__)
    base, kernel, out = sys.argv[1], sys.argv[2], sys.argv[3]
    buf = bytearray(open(base, 'rb').read())
    assert bytes(buf[:8]) == MAGIC, 'not an Android boot image'
    ksize, _kaddr, rsize = struct.unpack('<7I', buf[8:36])[:3]
    page = struct.unpack('<I', buf[36:40])[0]
    ram_off = page + ((ksize + page - 1) // page) * page
    ram = bytes(buf[ram_off:ram_off + rsize])

    with tempfile.TemporaryDirectory() as td:
        fat = os.path.join(td, 'ramdisk.bin')
        open(fat, 'wb').write(ram)
        subprocess.run(['mcopy', '-o', '-i', fat, kernel, '::/EFI/UniXNU/Payloads/kernel.macho'], check=True)
        newram = open(fat, 'rb').read()
    assert len(newram) == rsize, f'ramdisk size changed {len(newram)} != {rsize}'
    buf[ram_off:ram_off + rsize] = newram
    open(out, 'wb').write(buf)
    print(f'{out}: {len(buf)} bytes, kernel {os.path.getsize(kernel)} bytes')


if __name__ == '__main__':
    main()
