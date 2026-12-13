#!/usr/bin/env python3
"""Re-platform prebuilt Chlorophyll dylibs (iOS 18 arm64e -> macOS 15.3 arm64e) and patch bgmtl-inject.dylib.

Transforms bgmtl-inject.dylib, libbgair.dylib, and libdrm.2.dylib so they load natively on
macOS 15.3 and allow any process with BGMTL_BB=1 (e.g., WindowServer) plus RWA_SOFTWARE=1
(softpipe) to register BGMTLDevice without crashing or tripping iOS-only path checks.
"""
import argparse
import os
import plistlib
import shutil
import struct
import subprocess
import sys

MH_MAGIC_64 = 0xFEEDFACF
LC_SEGMENT_64 = 0x19
LC_LOAD_DYLIB = 0x0C
LC_BUILD_VERSION = 0x32
LC_RPATH = 0x8000001C

PLATFORM_MACOS = 1
MACOS_15_0 = 0x000F0000

DYLIB_REWRITES = {
    "/System/Library/Frameworks/Foundation.framework/Foundation":
        "/System/Library/Frameworks/Foundation.framework/Versions/C/Foundation",
    "/System/Library/Frameworks/Metal.framework/Metal":
        "/System/Library/Frameworks/Metal.framework/Versions/A/Metal",
    "/System/Library/Frameworks/IOSurface.framework/IOSurface":
        "/System/Library/Frameworks/IOSurface.framework/Versions/A/IOSurface",
    "/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation":
        "/System/Library/Frameworks/CoreFoundation.framework/Versions/A/CoreFoundation",
}

TARGETS = ("bgmtl-inject.dylib", "libbgair.dylib", "libdrm.2.dylib")

PATCHES = {
    "bgmtl-inject.dylib": (
        # -[BGMTLDevice featureProfile]: movz w0, #0x1 -> movz w0, #0x2711 (Mac2)
        (0x4688, 0x52800020, 0x5284E220),
        # cbz w0, #0xe974 (strcmp(getprogname(), "backboardd")) -> b #0xe974
        (0xE8FC, 0x340003C0, 0x1400001E),
        # b.ne #0xede8 (gpu_state_check != 1) -> nop (allows RWA_SOFTWARE=1 before create_device)
        (0xEA7C, 0x54001B61, 0xD503201F),
    ),
}


def align8(n):
    return (n + 7) & ~7


def transform_macho(src_path, dst_path, name):
    buf = bytearray(open(src_path, "rb").read())
    magic, cputype, cpusub, ftype, ncmds, sizeofcmds, flags, res = struct.unpack_from("<IIIIIIII", buf, 0)
    if magic != MH_MAGIC_64:
        raise ValueError(f"{src_path}: expected MH_MAGIC_64 (0x{MH_MAGIC_64:x}), got 0x{magic:x}")

    off = 32
    min_section_fileoff = None
    rebuilt = []

    for _ in range(ncmds):
        cmd, cmdsize = struct.unpack_from("<II", buf, off)
        lc = bytes(buf[off:off + cmdsize])

        if cmd == LC_SEGMENT_64:
            nsects = struct.unpack_from("<I", lc, 64)[0]
            for s in range(nsects):
                foff = struct.unpack_from("<I", lc, 72 + s * 80 + 48)[0]
                if foff > 0 and (min_section_fileoff is None or foff < min_section_fileoff):
                    min_section_fileoff = foff
            rebuilt.append(lc)

        elif cmd == LC_BUILD_VERSION:
            if cmdsize < 24:
                raise ValueError(f"{name}: truncated LC_BUILD_VERSION ({cmdsize} B)")
            _, _, plat, minos, sdk, ntools = struct.unpack_from("<IIIIII", lc, 0)
            rebuilt.append(
                struct.pack("<IIIIII", cmd, cmdsize, PLATFORM_MACOS, MACOS_15_0, MACOS_15_0, ntools)
                + lc[24:]
            )

        elif cmd == LC_LOAD_DYLIB:
            str_off = struct.unpack_from("<I", lc, 8)[0]
            old_path = lc[str_off:].split(b"\x00", 1)[0].decode("ascii")
            new_path = DYLIB_REWRITES.get(old_path)
            if new_path is not None:
                timestamp, cur_ver, compat_ver = struct.unpack_from("<III", lc, 12)
                raw = new_path.encode("ascii") + b"\x00"
                new_size = align8(24 + len(raw))
                hdr = struct.pack("<IIIIII", cmd, new_size, 24, timestamp, cur_ver, compat_ver)
                rebuilt.append((hdr + raw).ljust(new_size, b"\x00"))
            else:
                rebuilt.append(lc)

        elif cmd == LC_RPATH and name == "libbgair.dylib":
            str_off = struct.unpack_from("<I", lc, 8)[0]
            old_rpath = lc[str_off:].split(b"\x00", 1)[0].decode("ascii")
            if old_rpath.startswith("/private/tmp/"):
                raw = b"@loader_path\x00"
                new_size = align8(12 + len(raw))
                hdr = struct.pack("<III", cmd, new_size, 12)
                rebuilt.append((hdr + raw).ljust(new_size, b"\x00"))
            else:
                rebuilt.append(lc)

        else:
            rebuilt.append(lc)

        off += cmdsize

    if off != 32 + sizeofcmds:
        raise ValueError(f"{name}: load commands end mismatch ({off} != {32 + sizeofcmds})")
    if min_section_fileoff is None:
        raise ValueError(f"{name}: no non-zero section fileoff found")

    new_cmds = b"".join(rebuilt)
    if 32 + len(new_cmds) > min_section_fileoff:
        raise ValueError(
            f"{name}: rebuilt load commands overflow header ({32 + len(new_cmds)} > {min_section_fileoff})"
        )

    buf[32:min_section_fileoff] = new_cmds.ljust(min_section_fileoff - 32, b"\x00")
    struct.pack_into("<I", buf, 20, len(new_cmds))

    for fileoff, expected, replacement in PATCHES.get(name, ()):
        cur = struct.unpack_from("<I", buf, fileoff)[0]
        if cur != expected:
            raise ValueError(
                f"{name}: unexpected word at 0x{fileoff:x}: 0x{cur:08x} != 0x{expected:08x}"
            )
        struct.pack_into("<I", buf, fileoff, replacement)

    if name == "bgmtl-inject.dylib":
        init_off = struct.unpack_from("<I", buf, 0x11840)[0]
        if init_off != 0xE8A0:
            raise ValueError(f"{name}: unexpected __init_offsets value 0x{init_off:x} != 0xe8a0")
        if not all(b == 0 for b in buf[0x16C00:0x16C80]):
            raise ValueError(f"{name}: slack region 0x16c00..0x16c80 is not zero")
        tramp_words = (
            0xA9BE4FF4,  # stp  x20, x19, [sp, #-0x20]!
            0xA9017BFD,  # stp  x29, x30, [sp, #0x10]
            0x910043FD,  # add  x29, sp, #0x10
            0x100002A0,  # adr  x0, #0x16c60  ("BGMTL_EUID88")
            0x97FFE47B,  # bl   #0xfdfc       (_getenv)
            0xAA0003F3,  # mov  x19, x0
            0xB40000F3,  # cbz  x19, #0x16c34
            0x52800B00,  # movz w0, #0x58     (88 = _windowserver)
            0xD28016D0,  # movz x16, #0xb6    (SYS_setegid)
            0xD4001001,  # svc  #0x80
            0x52800B00,  # movz w0, #0x58     (88 = _windowserver)
            0xD28016F0,  # movz x16, #0xb7    (SYS_seteuid)
            0xD4001001,  # svc  #0x80
            0x97FFDF1B,  # bl   #0xe8a0       (bgmtl_inject_init)
            0xB40000F3,  # cbz  x19, #0x16c54
            0x52800000,  # movz w0, #0
            0xD28016F0,  # movz x16, #0xb7    (SYS_seteuid(0))
            0xD4001001,  # svc  #0x80
            0x52800000,  # movz w0, #0
            0xD28016D0,  # movz x16, #0xb6    (SYS_setegid(0))
            0xD4001001,  # svc  #0x80
            0xA9417BFD,  # ldp  x29, x30, [sp, #0x10]
            0xA8C24FF4,  # ldp  x20, x19, [sp], #0x20
            0xD65F03C0,  # ret
        )
        struct.pack_into(f"<{len(tramp_words)}I", buf, 0x16C00, *tramp_words)
        env_key = b"BGMTL_EUID88\x00"
        buf[0x16C60:0x16C60 + len(env_key)] = env_key
        struct.pack_into("<I", buf, 0x11840, 0x00016C00)

    with open(dst_path, "wb") as f:
        f.write(buf)
    os.chmod(dst_path, 0o755)


def _enc_adr(rd, pc, target):
    imm = target - pc
    if not (-(1 << 20) <= imm < (1 << 20)):
        raise ValueError(f"ADR out of range: pc=0x{pc:x} target=0x{target:x}")
    immlo = imm & 0x3
    immhi = (imm >> 2) & 0x7FFFF
    return 0x10000000 | (immlo << 29) | (immhi << 5) | (rd & 0x1F)


def _enc_adrp(rd, pc, target_page):
    imm = (target_page - (pc & ~0xFFF)) >> 12
    if not (-(1 << 20) <= imm < (1 << 20)):
        raise ValueError(f"ADRP out of range: pc=0x{pc:x} page=0x{target_page:x}")
    immlo = imm & 0x3
    immhi = (imm >> 2) & 0x7FFFF
    return 0x90000000 | (immlo << 29) | (immhi << 5) | (rd & 0x1F)


def _enc_add_imm(rd, rn, imm12):
    if not (0 <= imm12 < (1 << 12)):
        raise ValueError(f"ADD imm12 out of range: 0x{imm12:x}")
    return 0x91000000 | (imm12 << 10) | ((rn & 0x1F) << 5) | (rd & 0x1F)


def _enc_bl(pc, target):
    diff = target - pc
    if diff & 3 or not (-(1 << 27) <= diff < (1 << 27)):
        raise ValueError(f"BL out of range: pc=0x{pc:x} target=0x{target:x}")
    return 0x94000000 | ((diff >> 2) & 0x3FFFFFF)


def _patch_bundle_chlorophyll(dst_bin):
    """Replace the dlopen constructor in Chlorophyll.bundle with ObjC selector registration."""
    sel_get_uid = 0x1034C
    class_add_method = 0x0FC6C
    bgmtl_device_cls = 0x1E718
    code_base = 0x16C00
    noop_ret = 0x16C80
    str_base = 0x16C90

    with open(dst_bin, "r+b") as f:
        buf = bytearray(f.read())
        init_off = struct.unpack_from("<I", buf, 0x11840)[0]
        if init_off != code_base:
            raise ValueError(f"{dst_bin}: expected __init_offsets 0x{code_base:x}, got 0x{init_off:x}")

        buf[code_base:0x17000] = b"\x00" * (0x17000 - code_base)

        specs = (
            ("_setAcceleratorService:", "v24@0:8@16"),
            ("_removeRequested", "v16@0:8"),
            ("_wasRemoved", "v16@0:8"),
        )
        str_addrs = {}
        cur_str = str_base
        for sel_s, type_s in specs:
            for s in (sel_s, type_s):
                if s not in str_addrs:
                    raw = s.encode("ascii") + b"\x00"
                    buf[cur_str:cur_str + len(raw)] = raw
                    str_addrs[s] = cur_str
                    cur_str += len(raw)
        if cur_str > 0x17000:
            raise ValueError(f"string table overflow: 0x{cur_str:x}")

        words = [
            0xA9BE4FF4,  # stp x20, x19, [sp, #-0x20]!
            0xA9017BFD,  # stp x29, x30, [sp, #0x10]
            0x910043FD,  # add x29, sp, #0x10
        ]
        pc = code_base + len(words) * 4
        words.append(_enc_adrp(19, pc, bgmtl_device_cls & ~0xFFF))
        pc += 4
        words.append(_enc_add_imm(19, 19, bgmtl_device_cls & 0xFFF))
        pc += 4
        words.append(_enc_adr(20, pc, noop_ret))
        pc += 4

        for sel_s, type_s in specs:
            words.append(_enc_adr(0, pc, str_addrs[sel_s]))
            pc += 4
            words.append(_enc_bl(pc, sel_get_uid))
            pc += 4
            words.extend((
                0xAA0003E1,  # mov x1, x0
                0xAA1303E0,  # mov x0, x19 (BGMTLDevice)
                0xAA1403E2,  # mov x2, x20 (noop_ret)
            ))
            pc += 12
            words.append(_enc_adr(3, pc, str_addrs[type_s]))
            pc += 4
            words.append(_enc_bl(pc, class_add_method))
            pc += 4

        words.extend((
            0xA9417BFD,  # ldp x29, x30, [sp, #0x10]
            0xA8C24FF4,  # ldp x20, x19, [sp], #0x20
            0xD65F03C0,  # ret
        ))
        end_pc = code_base + len(words) * 4
        if end_pc > noop_ret:
            raise ValueError(f"bundle ctor overflowed noop_ret: 0x{end_pc:x} > 0x{noop_ret:x}")

        struct.pack_into(f"<{len(words)}I", buf, code_base, *words)
        struct.pack_into("<I", buf, noop_ret, 0xD65F03C0)  # ret

        f.seek(0)
        f.write(buf)
        f.truncate()


def main():
    script_dir = os.path.dirname(os.path.abspath(__file__))
    repo_root = os.path.abspath(os.path.join(script_dir, "..", ".."))
    default_src = os.path.join(repo_root, "tools", "raphael", "chlorophyll", "prebuilt")
    pacstrip = os.path.join(repo_root, "tools", "renegade", "pacstrip.py")

    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--src", default=default_src, help="directory containing prebuilt Chlorophyll dylibs")
    ap.add_argument("--dst", default="/tmp/boot/bgmtl-macos", help="output directory for macOS-ready dylibs")
    ap.add_argument("--bundle", default=None, help="optional path to build Chlorophyll.bundle Metal plugin")
    args = ap.parse_args()

    os.makedirs(args.dst, exist_ok=True)

    for name in TARGETS:
        src_path = os.path.join(args.src, name)
        dst_path = os.path.join(args.dst, name)
        if not os.path.isfile(src_path):
            raise SystemExit(f"missing source dylib: {src_path}")
        transform_macho(src_path, dst_path, name)
        subprocess.run([sys.executable, pacstrip, "--sign", dst_path], check=True)
        print(f"ok: {dst_path}")

    if args.bundle:
        bundle_dir = os.path.abspath(args.bundle)
        contents_dir = os.path.join(bundle_dir, "Contents")
        macos_dir = os.path.join(contents_dir, "MacOS")
        os.makedirs(macos_dir, exist_ok=True)

        info = {
            "CFBundleDevelopmentRegion": "en",
            "CFBundleExecutable": "Chlorophyll",
            "CFBundleIdentifier": "com.unixnu.Chlorophyll",
            "CFBundleInfoDictionaryVersion": "6.0",
            "CFBundleName": "Chlorophyll",
            "CFBundlePackageType": "BNDL",
            "CFBundleShortVersionString": "1.0",
            "CFBundleVersion": "1.0",
            "NSPrincipalClass": "BGMTLDevice",
        }
        plist_path = os.path.join(contents_dir, "Info.plist")
        with open(plist_path, "wb") as f:
            plistlib.dump(info, f)
        os.chmod(plist_path, 0o644)

        bundle_bins = {
            "bgmtl-inject.dylib": "Chlorophyll",
            "libbgair.dylib": "libbgair.dylib",
            "libdrm.2.dylib": "libdrm.2.dylib",
        }
        for src_name, dst_name in bundle_bins.items():
            src_bin = os.path.join(args.dst, src_name)
            dst_bin = os.path.join(macos_dir, dst_name)
            shutil.copy2(src_bin, dst_bin)
            if src_name == "bgmtl-inject.dylib":
                _patch_bundle_chlorophyll(dst_bin)
            os.chmod(dst_bin, 0o755)
            subprocess.run([sys.executable, pacstrip, "--sign", dst_bin], check=True)
        print(f"ok: {bundle_dir}")


if __name__ == "__main__":
    main()
