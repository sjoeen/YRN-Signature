#!/bin/bash
set -euo pipefail
umask 077
ulimit -c 0
base="$PWD/tests/settings"
temp="$(mktemp -d "$base/home-XXXXXX")"
mkdir -m700 "$temp/run" "$temp/tmp"
isolate() { env -i PATH=/usr/bin:/bin LANG=C.UTF-8 HOME="$temp" TMPDIR="$temp/tmp" USER=tester QT_QPA_PLATFORM=offscreen XDG_CURRENT_DESKTOP=KDE DBUS_SESSION_BUS_ADDRESS=unix:path=/nonexistent DBUS_SYSTEM_BUS_ADDRESS=unix:path=/nonexistent XDG_RUNTIME_DIR="$temp/run" "$@"; }
isolate timeout -k 1 9 /usr/bin/systemsettings --list >"$temp/list" 2>"$temp/errors" || head -6 "$temp/errors"
isolate /usr/bin/python3 -B -u "$base/test.py" --test
