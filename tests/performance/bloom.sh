#!/bin/bash
set -euo pipefail
umask 077
ulimit -c 0
dir="$(mktemp -d "$PWD/tests/performance/test-XXXX")"
echo "$dir"
mkdir -m 700 "$dir/runtime" "$dir/tmp"
exec env -i PATH=/usr/bin:/bin LANG=C.UTF-8 HOME="$dir" XDG_RUNTIME_DIR="$dir/runtime" TMPDIR="$dir/tmp" QT_QPA_PLATFORM=offscreen DBUS_SESSION_BUS_ADDRESS=unix:path=/nonexistent DBUS_SYSTEM_BUS_ADDRESS=unix:path=/nonexistent /usr/bin/python3 -B -u tests/performance/bloom_test.py --test
