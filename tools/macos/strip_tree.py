#!/usr/bin/env python3
"""Strip every arm64e Mach-O under a mounted root for a CPU without pointer authentication.

  strip_tree.py ROOT

Walks ROOT, keeps hard links unique (dev/ino), skips symlinks and the APFS volume stubs, and hands each
Mach-O to pacstrip.sign() in this one process: the rewrite is 4 bytes for 4 bytes and the ad-hoc re-sign
keeps the identifier, entitlements and CS options (ldid on Linux, pinned + SHA-256 checked by
jailbreak.host_ldid on first use). Prints `stripped=N failed=M`; exit code 1 if any file failed.

Used by .github/workflows/macos15-root.yml for the macOS 15.3 recovery root.
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', 'renegade'))
import pacstrip  # noqa: E402

MAGICS = {b'\xcf\xfa\xed\xfe', b'\xce\xfa\xed\xfe', b'\xca\xfe\xba\xbe', b'\xca\xfe\xba\xbf'}


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    root = sys.argv[1]
    seen = set()
    n = fail = 0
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
                pacstrip.sign(path)
                n += 1
            except SystemExit as e:          # identity change / lost CS flags: pacstrip refuses
                fail += 1
                print('FAIL', path, e)
            except Exception as e:           # ldid missing, unreadable slice, ...
                fail += 1
                print('ERR ', path, e)
    print(f'stripped={n} failed={fail}')
    return 1 if fail else 0


if __name__ == '__main__':
    sys.exit(main())
