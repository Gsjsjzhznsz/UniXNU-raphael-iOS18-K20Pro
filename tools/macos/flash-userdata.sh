#!/bin/bash
# Stream a raw HFS root image into the phone's userdata partition from TWRP (no fastboot cycle).
#
#   flash-userdata.sh IMAGE.img [ADB]
#
# The Heartwood kernel's `rd=ufsroot0` root device is the *userdata* partition (sda30), not
# `iosroot`: mounting userdata with an f2fs superblock produced
# "hfs_ValidateHFSPlusVolumeHeader: unknown Volume Signature : 1020" (0x1020 = the first two bytes
# of f2fs's magic) on every mount attempt. Everything after that — EBADARCH, the launchd SIGILL —
# only shows up once the image is on userdata.
#
# Over adb (adb exec-in) the 6 GiB image takes a few minutes; the partition is unmounted first so
# TWRP is not writing to it.
set -euo pipefail
IMG=${1:?usage: flash-userdata.sh IMAGE.img [ADB]}
if [ -n "${2:-}" ]; then
    ADB=$2
elif [ -x /tmp/pt/platform-tools/adb ]; then
    ADB=/tmp/pt/platform-tools/adb
else
    ADB=$(command -v adb)
fi
export HOME=${HOME:-/tmp/android-home}
export ANDROID_USER_HOME=${ANDROID_USER_HOME:-/tmp/android-home/.android}
ADB_ARGS=()
if [ -n "${ANDROID_SERIAL:-}" ]; then
    ADB_ARGS=(-s "$ANDROID_SERIAL")
fi

"$ADB" "${ADB_ARGS[@]}" shell 'umount /sdcard 2>/dev/null; umount /data 2>/dev/null; true'
DEV=$("$ADB" "${ADB_ARGS[@]}" shell 'readlink -f /dev/block/bootdevice/by-name/userdata' | tr -d '\r')
echo "image: $IMG ($(stat -c %s "$IMG") bytes) -> $DEV"
"$ADB" "${ADB_ARGS[@]}" exec-in "dd of=$DEV bs=4M conv=fsync 2>/dev/null" < "$IMG"
# read back the first 64 MiB and compare
"$ADB" "${ADB_ARGS[@]}" exec-out "dd if=$DEV bs=1M count=64 2>/dev/null" | sha256sum | awk '{print "device:", $1}'
head -c 67108864 "$IMG" | sha256sum | awk '{print "image :", $1}'
