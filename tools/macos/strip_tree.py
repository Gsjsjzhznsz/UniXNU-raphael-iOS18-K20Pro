#!/usr/bin/env python3
"""Strip every arm64e Mach-O under a mounted root for a CPU without pointer authentication.

  strip_tree.py ROOT

Walks ROOT, keeps hard links unique (dev/ino), skips symlinks, and hands each Mach-O to pacstrip in this
one process: the rewrite is 4 bytes for 4 bytes and the ad-hoc re-sign keeps the identifier, entitlements
and CS options (ldid on Linux, pinned + SHA-256 checked by jailbreak.host_ldid on first use).

Kexts (MH_KEXT_BUNDLE) are rewritten but not re-signed: the pinned Procursus ldid rejects that file type
("Unsupported Mach-O type"), and this kernel does not load kexts from the root anyway.

Prints `stripped=N unsigned=M failed=K`; exit code 1 only if a file could not be processed at all.
Used by .github/workflows/macos15-root.yml for the macOS 15.3 recovery root.
"""
import os
import struct
import sys
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', 'renegade'))
import pacstrip  # noqa: E402

MAGICS = {b'\xcf\xfa\xed\xfe', b'\xce\xfa\xed\xfe', b'\xca\xfe\xba\xbe', b'\xca\xfe\xba\xbf'}
MH_KEXT_BUNDLE = 11


def rewrite_only(path):
    """PAC-strip without re-signing (kexts: ldid refuses MH_KEXT_BUNDLE)."""
    buf = bytearray(open(path, 'rb').read())
    counts, fj = Counter(), []
    for base in pacstrip.slices(buf):
        pacstrip.process_slice(buf, base, True, False, os.path.basename(path), counts, fj)
    with open(path, 'wb') as f:
        f.write(buf)
    return counts


def is_kext(path):
    with open(path, 'rb') as f:
        head = f.read(16)
    if head[:4] != b'\xcf\xfa\xed\xfe':        # fat / 32-bit: sign normally
        return False
    filetype = struct.unpack_from('<I', head, 12)[0]
    return filetype == MH_KEXT_BUNDLE


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    root = sys.argv[1]
    seen = set()
    n = unsigned = fail = 0
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        dirnames[:] = [d for d in dirnames if d != 'Volumes']
        for name in filenames:
            path = os.path.join(dirpath, name)
            try:
                st = os.lstat(path)
                if os.path.islink(path) or not os.path.isfile(path):
                    continue
                key = (st.st_dev, st.st_ino)
                if key in seen:
                    continue
                with open(path, 'rb') as f:
                    if f.read(4) not in MAGICS:
                        continue
            except OSError:
                continue
            seen.add(key)
            try:
                if is_kext(path):
                    rewrite_only(path)
                    unsigned += 1
                else:
                    pacstrip.sign(path)
                    n += 1
            except SystemExit as e:          # identity change / lost CS flags: pacstrip refuses
                fail += 1
                print('FAIL', path, e)
            except Exception as e:           # ldid missing, unreadable slice, ...
                fail += 1
                print('ERR ', path, e)
    print(f'stripped={n} unsigned={unsigned} failed={fail}')
    return 1 if fail else 0


if __name__ == '__main__':
    sys.exit(main())
