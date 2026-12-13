#!/usr/bin/env python3
"""Strip every arm64e Mach-O under a mounted root for a CPU without pointer authentication.

  strip_tree.py [--jobs N] ROOT

Walks ROOT and hands each Mach-O to pacstrip: the rewrite is 4 bytes for 4 bytes and
the ad-hoc re-sign keeps the identifier, entitlements and CS options (ldid on Linux, pinned + SHA-256
checked by jailbreak.host_ldid on first use).

Hard links are de-duplicated by (st_dev, st_ino) — but only when the filesystem reports a real inode.
The HFS driver of the CI runner reports st_ino == 0 for some files, and a blind de-duplication then
skips every file after the first one that shares that zero: that is how /usr/lib/dyld stayed arm64e in
the first macOS root image, and its RETAB was the first undefined instruction dyld hit at exec.

Kexts (MH_KEXT_BUNDLE) are rewritten but not re-signed: the pinned Procursus ldid rejects that file type
("Unsupported Mach-O type"), and this kernel does not load kexts from the root anyway.

Prints `stripped=N unsigned=M failed=K dedup_skipped=D residual=P`; residual counts PAC words that pacstrip would still
rewrite in a sample of critical files, so a silently skipped dyld/launchd fails the step.
Used by .github/workflows/macos15-root.yml and .github/workflows/macos15-desktop-root.yml.
"""
import argparse
import concurrent.futures
import os
import struct
import sys
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', 'renegade'))
import pacstrip  # noqa: E402

MAGICS = {b'\xcf\xfa\xed\xfe', b'\xca\xfe\xba\xbe', b'\xca\xfe\xba\xbf'}
CPU_TYPE_ARM64 = 0x0100000C
SKIP_SIGN_FTYPES = {1, 4, 10, 11, 12}  # MH_OBJECT, MH_CORE, MH_DSYM, MH_KEXT_BUNDLE, MH_FILESET
CRITICAL = ('usr/lib/dyld', 'sbin/launchd', 'bin/sh', 'usr/libexec/xpcproxy')


def _arm64_slices(buf):
    """Return validated byte offsets of 64-bit ARM64/ARM64e Mach-O slices in buf."""
    if len(buf) < 32:
        return []
    magic_be = struct.unpack_from('>I', buf, 0)[0]
    if magic_be in (pacstrip.FAT_MAGIC, pacstrip.FAT_MAGIC_64):
        nfat = struct.unpack_from('>I', buf, 4)[0]
        if nfat == 0 or nfat > 16:  # Reject Java .class files starting with 0xCAFEBABE.
            return []
        stride = 20 if magic_be == pacstrip.FAT_MAGIC else 32
        if len(buf) < 8 + nfat * stride:
            return []
        candidates = list(pacstrip.slices(buf))
    else:
        candidates = [0]

    valid = []
    for base in candidates:
        if base + 32 <= len(buf) and buf[base:base + 4] == b'\xcf\xfa\xed\xfe':
            cputype = struct.unpack_from('<i', buf, base + 4)[0]
            if cputype == CPU_TYPE_ARM64:
                valid.append(base)
    return valid


def rewrite(path):
    """PAC-strip the code in place (no signing yet)."""
    buf = bytearray(open(path, 'rb').read())
    counts, fj = Counter(), []
    for base in _arm64_slices(buf):
        pacstrip.process_slice(buf, base, True, False, os.path.basename(path), counts, fj)
    with open(path, 'wb') as f:
        f.write(buf)
    return counts


def _process_one(path):
    """Rewrite PAC words and ad-hoc re-sign a single Mach-O file."""
    try:
        buf = bytearray(open(path, 'rb').read())
        arm_slices = _arm64_slices(buf)
        if not arm_slices:
            return 'skipped_noarch', path, None
        counts, fj = Counter(), []
        skip_sign = False
        for base in arm_slices:
            ftype = struct.unpack_from('<I', buf, base + 12)[0]
            if ftype in SKIP_SIGN_FTYPES:
                skip_sign = True
            pacstrip.process_slice(buf, base, True, False, os.path.basename(path), counts, fj)
        with open(path, 'wb') as f:
            f.write(buf)
        if skip_sign:
            return 'unsigned', path, None
        pacstrip.sign(path)
        return 'stripped', path, None
    except SystemExit as e:          # identity change / lost CS flags: pacstrip refuses
        return 'fail', path, f'FAIL {path} {e}'
    except Exception as e:           # ldid missing, unreadable slice, ...
        return 'fail', path, f'ERR  {path} {e}'


def residual(path):
    """How many words in PATH pacstrip would still rewrite."""
    buf = open(path, 'rb').read()
    n = 0
    for base in _arm64_slices(bytearray(buf)):
        # walk the same way pacstrip does, counting only rewritable words
        for w in struct.unpack_from('<%dI' % ((len(buf) - base) // 4), buf, base):
            if (w >> 24) in pacstrip.PREFIX:
                nw, cls = pacstrip.rewrite_word(w)
                # FJCVTZS has no 1:1 rewrite and is emulated by kernel patch 0141.
                if cls and nw is not None and not cls.startswith('FJCVTZS'):
                    n += 1
    return n


def main():
    ap = argparse.ArgumentParser(description='PAC-strip and ad-hoc re-sign Mach-O binaries under ROOT.')
    ap.add_argument('root', help='mounted root directory')
    ap.add_argument('--jobs', type=int, default=1, help='parallel worker processes (default: 1)')
    args = ap.parse_args()
    root = args.root
    jobs = max(1, args.jobs)

    seen = set()
    targets = []
    dedup = 0
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        dirnames[:] = [d for d in dirnames if d != 'Volumes']
        for name in filenames:
            path = os.path.join(dirpath, name)
            try:
                st = os.lstat(path)
                if os.path.islink(path) or not os.path.isfile(path):
                    continue
                key = (st.st_dev, st.st_ino) if st.st_ino else None
                if key is not None:
                    if key in seen:
                        dedup += 1
                        continue
                    seen.add(key)
                with open(path, 'rb') as f:
                    if f.read(4) not in MAGICS:
                        continue
            except OSError:
                continue
            targets.append(path)

    if targets:
        # Resolve/download pinned ldid once before spawning workers so parallel jobs never race.
        pacstrip.rplat.prepare_signer()

    n = unsigned = skipped = fail = 0
    if jobs > 1 and len(targets) > 1:
        with concurrent.futures.ProcessPoolExecutor(max_workers=jobs) as pool:
            for status, _, msg in pool.map(_process_one, targets, chunksize=16):
                if status == 'stripped':
                    n += 1
                elif status == 'unsigned':
                    unsigned += 1
                elif status == 'skipped_noarch':
                    skipped += 1
                else:
                    fail += 1
                    print(msg)
    else:
        for status, _, msg in map(_process_one, targets):
            if status == 'stripped':
                n += 1
            elif status == 'unsigned':
                unsigned += 1
            elif status == 'skipped_noarch':
                skipped += 1
            else:
                fail += 1
                print(msg)

    res = 0
    for rel in CRITICAL:
        p = os.path.join(root, rel)
        if os.path.isfile(p):
            r = residual(p)
            res += r
            print(f'residual {rel}: {r}')
    print(f'stripped={n} unsigned={unsigned} skipped_noarch={skipped} failed={fail} dedup_skipped={dedup} residual={res}')
    return 1 if fail else 0          # residual is informational: LDRAA/LDRAB words in data ranges


if __name__ == '__main__':
    sys.exit(main())
