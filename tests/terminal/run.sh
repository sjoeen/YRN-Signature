#!/bin/bash
set -euo pipefail
ulimit -c 0
wd=$PWD/tests/terminal
temp=$(mktemp -d "$wd/home-XXXXXX")
mkdir -m 700 "$temp/run"
exec env -i HOME="$temp" TMPDIR="$temp" QT_QPA_PLATFORM=offscreen PATH=/usr/bin:/bin LANG=C.UTF-8 DBUS_SESSION_BUS_ADDRESS="unix:path=$temp/nobus" DBUS_SYSTEM_BUS_ADDRESS="unix:path=$temp/nobus" XDG_RUNTIME_DIR="$temp/run" /usr/bin/python3 -B -u -X faulthandler "$wd/${1:-session_test.py}" "${@:2}"
