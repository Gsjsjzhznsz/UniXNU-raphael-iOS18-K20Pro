#!/usr/bin/env bash
# Stage the mainland-China IP filter; patch 0302-sweet-geoblock-files registers it and calls sweet_geoblock_init()
# from bsd_init. sweet_geoblock_cn.h is generated in CI by tools/geoblock/mk_geoblock_cn.py (xnu.yml); without it the
# build stops here rather than produce a kernel without the filter.
set -euo pipefail
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
test -f bsd/conf/files
test -d bsd/dev
test -d bsd/sys
if [ ! -s "$here/sweet_geoblock_cn.h" ]; then
	echo "sweet_geoblock_cn.h is missing: run tools/geoblock/mk_geoblock_cn.py --fetch first" >&2
	exit 1
fi
install -m 0644 \
	"$here/sweet_geoblock.c" \
	"$here/sweet_geoblock_match.h" \
	"$here/sweet_geoblock_cn.h" \
	bsd/dev/
install -m 0644 "$here/sweet_geoblock.h" bsd/sys/sweet_geoblock.h
