#!/bin/sh
# iPhone 14 Pro Max look on raphael: MobileGestalt answers the 14 Pro Max identity and its artwork subtype (2796),
# so SpringBoard draws the Dynamic Island status bar and Settings > About shows "iPhone 14 Pro Max".
# Reversible, no boot image or root image change.
#
#   mg-identity.sh show             print the overridden answers
#   mg-identity.sh iphone14promax   back up the cache once, apply the overrides, restart cfprefsd/SpringBoard
#   mg-identity.sh restore          put the backup taken before the first apply back
#   mg-identity.sh revert           delete the cache (MobileGestalt regenerates the stock answers on next start)
#
# Needs the USB link with SSH (tools/raphael/usblink.sh ssh; the root must have been built with YOUR ssh_pubkey)
# and python3 on the host.
#
# What stays as it was: the kernel still presents the iPhone X logical display (1125 x 2436 @3x, patch 0061) scaled
# to the 1080 x 2340 panel, so the island is drawn for a 2796-subtype layout on that frame; the full 14 Pro Max
# geometry (1290 x 2796) needs the kernel change described in docs/IPHONE14PROMAX.md.
set -eu
die() { echo "mg-identity: $*" >&2; exit 1; }
HERE=$(cd "$(dirname "$0")" && pwd)
U=$HERE/usblink.sh
CACHE=/private/var/containers/Shared/SystemGroup/systemgroup.com.apple.mobilegestaltcache/Library/Caches/com.apple.MobileGestalt.plist
BACKUP=$CACHE.before-mg-identity
TMP=${TMPDIR:-/tmp}/mg-identity.$$
NAMES="ProductType HWModelStr marketing-name ArtworkDeviceProductDescription ArtworkTraits DeviceSupportsDynamicIsland"

fetch() {
	sh "$U" ssh "cat '$CACHE'" > "$TMP.in" 2>/dev/null || true
	[ -s "$TMP.in" ] || die "no MobileGestalt cache at $CACHE (boot the device once, then retry)"
}

restart() {
	# cfprefsd caches the file; SpringBoard re-reads MobileGestalt when it restarts
	sh "$U" ssh 'killall -9 cfprefsd 2>/dev/null; for p in $(/bin/ps -A -o pid= -o comm= | grep /System/Library/CoreServices/SpringBoard.app/SpringBoard | grep -v grep); do kill -9 $p 2>/dev/null; done; echo restarted'
}

case ${1:-} in
show)
	fetch
	# shellcheck disable=SC2086
	python3 "$HERE/mg-patch.py" --show "$TMP.in" $NAMES
	;;
iphone14promax)
	fetch
	sh "$U" ssh "[ -e '$BACKUP' ] && echo 'backup kept: $BACKUP' || { cp -p '$CACHE' '$BACKUP' && echo 'backup: $BACKUP'; }"
	python3 "$HERE/mg-patch.py" "$TMP.in" "$TMP.out" \
		"ProductType=str:iPhone15,3" \
		"HWModelStr=str:D74AP" \
		"marketing-name=str:iPhone 14 Pro Max" \
		"ArtworkDeviceProductDescription=str:iPhone 14 Pro Max" \
		"ArtworkTraits.ArtworkDeviceSubType=int:2796" \
		"ArtworkTraits.ArtworkDeviceProductDescription=str:iPhone 14 Pro Max" \
		"DeviceSupportsDynamicIsland=1"
	sh "$U" ssh "cat > '$CACHE.tmp' && chmod 644 '$CACHE.tmp' && mv '$CACHE.tmp' '$CACHE' && ls -l '$CACHE'" < "$TMP.out"
	restart
	;;
restore)
	sh "$U" ssh "[ -e '$BACKUP' ] || exit 3; cp -p '$BACKUP' '$CACHE' && echo restored" || die "no backup at $BACKUP"
	restart
	;;
revert)
	sh "$U" ssh "rm -f '$CACHE'; echo removed; killall -9 cfprefsd 2>/dev/null; echo 'stock answers on next SpringBoard start'"
	;;
*) sed -n '2,19p' "$0"; exit 2 ;;
esac
rm -f "$TMP.in" "$TMP.out"
