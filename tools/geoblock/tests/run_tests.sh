#!/usr/bin/env bash
# Host tests of the mainland-China geoblock: the table generator (tools/geoblock/mk_geoblock_cn.py) and the kernel's
# lookup code (xnu/patches-11215/sweet_geoblock_match.h). Linux/WSL/macOS with python3 and a C compiler.
set -euo pipefail
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
repo=$(cd "$here/../../.." && pwd)
out=$(mktemp -d)
trap 'rm -rf "$out"' EXIT
gen="$repo/tools/geoblock/mk_geoblock_cn.py"
CC=${CC:-cc}

echo "== generator on the sample"
python3 -I "$gen" --input "$here/sample-delegated-apnic.txt" --out "$out/table.h" --no-sanity

echo "== the sanity limits reject a table this small"
if python3 -I "$gen" --input "$here/sample-delegated-apnic.txt" --out "$out/rejected.h" 2>"$out/err"; then
	echo "FAIL: the sample passed the sanity check"; exit 1
fi
grep -q 'sanity check failed' "$out/err" && echo "ok: $(cat "$out/err")"

echo "== malformed input is an error, not an empty table"
printf 'not|a|delegated|file\n' >"$out/bad.txt"
if python3 -I "$gen" --input "$out/bad.txt" --out "$out/bad.h" --no-sanity 2>/dev/null; then
	echo "FAIL: malformed input accepted"; exit 1
fi
echo "ok"

echo "== lookup code"
"$CC" -std=c11 -Wall -Wextra -Werror -Wconversion -Wsign-conversion -Wshadow -pedantic \
	-I "$repo/xnu/patches-11215" -DGEOBLOCK_TABLE="\"$out/table.h\"" \
	-o "$out/test_match" "$here/test_match.c"
"$out/test_match"
