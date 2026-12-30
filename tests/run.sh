#!/usr/bin/env bash
# Run a disposable copy with no connection to the active session.
set -euo pipefail
ulimit -c 0
umask 077
root="$(cd -- "$(dirname -- "$0")/.." && pwd)"
temp="$(mktemp -d)"
trap 'rm -rf -- "$temp"' EXIT
cd "$temp"
cp -R "$root/desktop" "$root/tests" .
mkdir -p work/home work/runtime work/tmp
for name in system links tabs freehand desktop today focus ui alerts alerts_embed groups keyboard metrics; do
    printf '\nRunning %s\n' "$name"
    args=(--test)
    case "$name" in system|links|tabs) args=();; esac
    env -i PATH=/usr/bin:/bin LANG=C.UTF-8 HOME="$temp/work/home" \
        TMPDIR="$temp/work/tmp" XDG_RUNTIME_DIR="$temp/work/runtime" \
        QT_QPA_PLATFORM=offscreen DBUS_SESSION_BUS_ADDRESS=unix:path=/nonexistent \
        DBUS_SYSTEM_BUS_ADDRESS=unix:path=/nonexistent \
        /usr/bin/python3 -B "tests/test_$name.py" "${args[@]}"
done
echo 'All checks passed.'
