#!/usr/bin/env bash
set -euo pipefail
ulimit -c 0
umask 077
here="$PWD/tests/center"
testdir="$(mktemp -d "$here/case-XXXXXX")"
echo "$testdir"
mkdir "$testdir/run"
exec env -i PATH=/usr/bin:/bin LANG=C.UTF-8 HOME="$testdir" TMPDIR="$testdir" XDG_RUNTIME_DIR="$testdir/run" QT_QPA_PLATFORM=offscreen DBUS_SESSION_BUS_ADDRESS=unix:path=/nonexistent DBUS_SYSTEM_BUS_ADDRESS=unix:path=/nonexistent /usr/bin/python3 -B -u "$here/ui.py" --test
