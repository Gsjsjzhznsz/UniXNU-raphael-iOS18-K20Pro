#!/usr/bin/env python3
"""Mainland-China (CN) address ranges -> the C table of the kernel geoblock (xnu/patches-11215/sweet_geoblock.c).

  mk_geoblock_cn.py --fetch --out FILE.h         download APNIC's delegated-apnic-latest over HTTPS, check it against
                                                 the .md5 APNIC publishes next to it, write the header
  mk_geoblock_cn.py --input FILE --out FILE.h    the same from a local copy of a delegated-apnic file (offline)

Source: the APNIC delegated statistics. APNIC is the regional registry that allocates China's address space; the file
lists every IPv4/IPv6 block with the country it was delegated to. Only records with country code CN (mainland China;
HK, MO and TW have their own codes and are NOT included) and status allocated/assigned are taken.

The ranges are merged (adjacent and overlapping blocks become one) and sorted, so the kernel can binary-search them.
Sanity limits make a truncated or wrong download fail the build instead of producing a near-empty table: a kernel
without the filter must not be shipped silently. --no-sanity turns them off (tests with small samples only).

Python standard library only (macOS runner, Linux, WSL).
"""
import argparse
import hashlib
import ipaddress
import re
import sys
import urllib.request

URL = 'https://ftp.apnic.net/stats/apnic/delegated-apnic-latest'
MD5_URL = URL + '.md5'
UA = 'geoblock-table-builder'
TIMEOUT = 120

# Mainland China holds roughly 340 million IPv4 addresses in several thousand blocks; these bounds only catch a
# broken input (truncated download, wrong file, format change), not normal growth.
MIN_V4_ADDRESSES = 200_000_000
MAX_V4_ADDRESSES = 700_000_000
MIN_V4_RANGES = 1000
MIN_V6_RANGES = 100


class TableError(Exception):
    pass


def fetch(url):
    req = urllib.request.Request(url, headers={'User-Agent': UA})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
        return r.read()


def fetch_verified():
    """delegated-apnic-latest, checked against the MD5 APNIC publishes (catches truncation; the transport is HTTPS)."""
    body = fetch(URL)
    md5_text = fetch(MD5_URL).decode('ascii', 'replace')
    m = re.search(r'\b([0-9a-fA-F]{32})\b', md5_text)
    if not m:
        raise TableError('no MD5 in %s: %r' % (MD5_URL, md5_text[:200]))
    got = hashlib.md5(body).hexdigest()
    if got.lower() != m.group(1).lower():
        raise TableError('MD5 mismatch for %s: got %s, APNIC says %s' % (URL, got, m.group(1)))
    return body


def merge(ranges):
    """Sorted, merged inclusive (lo, hi) ranges: overlapping and adjacent ranges become one."""
    out = []
    for lo, hi in sorted(ranges):
        if out and lo <= out[-1][1] + 1:
            if hi > out[-1][1]:
                out[-1] = (out[-1][0], hi)
        else:
            out.append((lo, hi))
    return out


def parse(text):
    """(serial, v4 ranges, v6 ranges) of the CN records of a delegated-apnic file (standard or extended format).

    Lines: a version line `2|apnic|<serial YYYYMMDD>|<records>|...`, summary lines `apnic|*|ipv4|*|<n>|summary`, and
    records `apnic|<cc>|<type>|<start>|<value>|<date>|<status>[|<opaque-id>|...]`. For ipv4 the value is a number of
    addresses (not always a power of two); for ipv6 it is a prefix length."""
    serial = None
    v4, v6 = [], []
    for n, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith('#'):
            continue
        f = line.split('|')
        if serial is None and f[0][:1].isdigit():
            if len(f) < 3 or not re.fullmatch(r'\d{8}', f[2]):
                raise TableError('line %d: unexpected version line %r' % (n, line))
            serial = f[2]
            continue
        if len(f) < 7:
            if len(f) >= 6 and f[5] == 'summary':
                continue
            raise TableError('line %d: unexpected record %r' % (n, line))
        cc, kind, start, value, status = f[1], f[2], f[3], f[4], f[6]
        if cc != 'CN' or status not in ('allocated', 'assigned'):
            continue
        if kind == 'ipv4':
            first = int(ipaddress.IPv4Address(start))
            count = int(value)
            if count <= 0 or first + count - 1 > 0xFFFFFFFF:
                raise TableError('line %d: bad ipv4 block %r' % (n, line))
            v4.append((first, first + count - 1))
        elif kind == 'ipv6':
            net = ipaddress.IPv6Network('%s/%s' % (start, value), strict=True)
            v6.append((int(net.network_address), int(net.broadcast_address)))
    if serial is None:
        raise TableError('no version line: not a delegated-apnic file')
    return serial, merge(v4), merge(v6)


def check(v4, v6):
    total = sum(hi - lo + 1 for lo, hi in v4)
    problems = []
    if not MIN_V4_ADDRESSES <= total <= MAX_V4_ADDRESSES:
        problems.append('%d IPv4 addresses (expected %d..%d)' % (total, MIN_V4_ADDRESSES, MAX_V4_ADDRESSES))
    if len(v4) < MIN_V4_RANGES:
        problems.append('%d IPv4 ranges (expected >= %d)' % (len(v4), MIN_V4_RANGES))
    if len(v6) < MIN_V6_RANGES:
        problems.append('%d IPv6 ranges (expected >= %d)' % (len(v6), MIN_V6_RANGES))
    if problems:
        raise TableError('sanity check failed: ' + '; '.join(problems))


def header(serial, sha256, v4, v6):
    total = sum(hi - lo + 1 for lo, hi in v4)
    src = 'apnic %s sha256:%s cn v4 %d ranges %d addresses, v6 %d ranges' % (serial, sha256[:16], len(v4), total, len(v6))
    out = ['/*',
           ' * Generated by tools/geoblock/mk_geoblock_cn.py; do not edit.',
           ' * Source: APNIC delegated statistics, serial %s, sha256 %s.' % (serial, sha256),
           ' * Country code CN (mainland China), status allocated/assigned; merged and sorted, bounds inclusive.',
           ' * Needs sweet_geoblock_match.h first (the range types).',
           ' */',
           '#ifndef SWEET_GEOBLOCK_CN_H',
           '#define SWEET_GEOBLOCK_CN_H',
           '',
           '#define GEOBLOCK_CN_SOURCE "%s"' % src,
           '',
           'static const struct geoblock_v4_range geoblock_cn_v4[] = {']
    out += ['\t{ 0x%08xu, 0x%08xu },' % (lo, hi) for lo, hi in v4]
    out += ['};', '', 'static const struct geoblock_v6_range geoblock_cn_v6[] = {']
    for lo, hi in v6:
        out.append('\t{ 0x%016xull, 0x%016xull, 0x%016xull, 0x%016xull },'
                   % (lo >> 64, lo & 0xFFFFFFFFFFFFFFFF, hi >> 64, hi & 0xFFFFFFFFFFFFFFFF))
    out += ['};', '', '#endif /* SWEET_GEOBLOCK_CN_H */', '']
    return '\n'.join(out), src


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument('--fetch', action='store_true', help='download delegated-apnic-latest from APNIC (HTTPS + MD5)')
    src.add_argument('--input', help='a local delegated-apnic file')
    ap.add_argument('--out', required=True, help='the C header to write')
    ap.add_argument('--no-sanity', action='store_true', help='skip the size checks (small test samples only)')
    a = ap.parse_args(argv)
    try:
        body = fetch_verified() if a.fetch else open(a.input, 'rb').read()
        serial, v4, v6 = parse(body.decode('ascii'))
        if not a.no_sanity:
            check(v4, v6)
    except (TableError, OSError, ValueError, UnicodeDecodeError) as e:
        sys.exit('mk_geoblock_cn: %s' % e)
    text, summary = header(serial, hashlib.sha256(body).hexdigest(), v4, v6)
    with open(a.out, 'w', newline='\n') as f:
        f.write(text)
    print('mk_geoblock_cn: %s -> %s' % (summary, a.out))


if __name__ == '__main__':
    main()
