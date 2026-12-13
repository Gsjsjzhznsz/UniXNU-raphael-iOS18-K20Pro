#!/usr/bin/env python3
"""Patch the on-device MobileGestalt cache (CacheExtra overrides).

MobileGestalt caches its answers in
  /private/var/containers/Shared/SystemGroup/systemgroup.com.apple.mobilegestaltcache/
    Library/Caches/com.apple.MobileGestalt.plist
and a key placed in `CacheExtra` wins over the computed answer. The keys there are OBFUSCATED:
base64(md5("MGCopyAnswer" + name)) without the "==" padding, e.g. ProductType -> h9jDsbgj7xIVeIQ8S3/X3Q and
ArtworkTraits -> oPeik/9e8lQWMszEjbPzng. This tool takes the plain names and writes the obfuscated keys (--raw writes
KEY as given). Delete the plist and MobileGestalt regenerates the stock answers.

usage:
  mg-patch.py IN.plist OUT.plist SPEC [SPEC ...]
  mg-patch.py --show IN.plist [NAME ...]
  mg-patch.py --key NAME [NAME ...]          print the obfuscated key of each name

SPEC is NAME=VALUE or NAME.SUBKEY=VALUE (a key inside a dictionary answer, e.g.
ArtworkTraits.ArtworkDeviceSubType=int:2796). VALUE: 1/0/true/false -> boolean, int:N -> integer, str:TEXT -> string,
anything else -> string. Everything else in the plist (CacheData, CacheVersion, other CacheExtra keys) is preserved.
"""
import base64
import hashlib
import plistlib
import re
import sys

CACHE_EXTRA = 'CacheExtra'
RAW = '--raw' in sys.argv
if RAW:
    sys.argv.remove('--raw')


def obfuscate(name):
    """The CacheExtra key MobileGestalt uses for the answer NAME (a name that already is a 22-char key is kept)."""
    if RAW or re.fullmatch(r'[A-Za-z0-9+/]{22}', name):
        return name
    return base64.b64encode(hashlib.md5(('MGCopyAnswer' + name).encode()).digest()).decode().rstrip('=')


def load(path):
    with open(path, 'rb') as f:
        return plistlib.load(f)


def save(path, plist):
    with open(path, 'wb') as f:
        plistlib.dump(plist, f, fmt=plistlib.FMT_BINARY, sort_keys=False)


def parse_value(text):
    if text in ('1', 'true', 'True', 'yes'):
        return True
    if text in ('0', 'false', 'False', 'no'):
        return False
    if text.startswith('int:'):
        return int(text[4:], 0)
    if text.startswith('str:'):
        return text[4:]
    return text


def show(path, names):
    plist = load(path)
    extra = plist.get(CACHE_EXTRA, {})
    names = names or ['ProductType', 'HWModelStr', 'marketing-name', 'ArtworkDeviceProductDescription',
                      'ArtworkTraits', 'DeviceSupportsDynamicIsland']
    print('cache keys: %s' % ', '.join(sorted(plist)))
    print('CacheExtra keys: %d' % len(extra))
    for n in names:
        k = obfuscate(n)
        print('  %-34s %-24s %r' % (n, k, extra.get(k, '<unset>')))


def main():
    if len(sys.argv) >= 3 and sys.argv[1] == '--key':
        for n in sys.argv[2:]:
            print('%-34s %s' % (n, obfuscate(n)))
        return
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    if sys.argv[1] == '--show':
        show(sys.argv[2], sys.argv[3:])
        return
    src, dst = sys.argv[1], sys.argv[2]
    plist = load(src)
    extra = plist.setdefault(CACHE_EXTRA, {})
    if not isinstance(extra, dict):
        sys.exit('%s is not a dictionary in %s' % (CACHE_EXTRA, src))
    changed = []
    for spec in sys.argv[3:]:
        if '=' not in spec:
            sys.exit('expected NAME=VALUE, got %r' % spec)
        name, _, text = spec.partition('=')
        value = parse_value(text)
        top, _, sub = name.partition('.')
        key = obfuscate(top)
        if sub:
            d = extra.get(key)
            if d is None:
                d = extra[key] = {}
            if not isinstance(d, dict):
                sys.exit('%s (%s) is not a dictionary answer' % (top, key))
            old = d.get(sub, '<unset>')
            if old != value:
                d[sub] = value
                changed.append('%s.%s [%s]: %r -> %r' % (top, sub, key, old, value))
        else:
            old = extra.get(key, '<unset>')
            if old != value:
                extra[key] = value
                changed.append('%s [%s]: %r -> %r' % (name, key, old, value))
    if not changed:
        print('nothing to change (already set)')
    for line in changed:
        print('changed ' + line)
    if dst != '-':
        save(dst, plist)
        print('wrote %s (%d CacheExtra keys)' % (dst, len(extra)))


if __name__ == '__main__':
    main()
