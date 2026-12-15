#!/usr/bin/env bash
# Stage the USB phone control (reboot / bootloader / recovery / power off over the USB link, and power off on halt);
# patch 0303-sweet-usbctl-files registers it and calls sweet_usbctl_init() from bsd_init.
set -euo pipefail
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
test -f bsd/conf/files
test -d bsd/dev
test -d bsd/sys
install -m 0644 "$here/sweet_usbctl.c" bsd/dev/
install -m 0644 "$here/sweet_usbctl.h" bsd/sys/sweet_usbctl.h
