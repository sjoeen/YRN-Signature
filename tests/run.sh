#!/bin/bash
# Run a disposable copy with no connection to the active session.
set -euo pipefail
ulimit -c 0
umask 077
root="$(cd -- "$(dirname -- "$0")/.." && pwd)"
temp="$(mktemp -d)"
temp="$(realpath -- "$temp")"
trap 'rm -rf -- "$temp"' EXIT
cd "$temp"
# Keep private deployment archives out of the disposable test workspace.
tar -C "$root" --exclude='tools/backups' --exclude='*/__pycache__' -cf - desktop tests tools | tar -xf -
mkdir -p work/home work/runtime work/tmp
run_isolated_test() {
    local profile="$1"
    shift
    env -i PATH=/usr/bin:/bin LANG=C.UTF-8 HOME="$profile" \
        TMPDIR="$temp/work/tmp" XDG_RUNTIME_DIR="$temp/work/runtime" \
        QT_QPA_PLATFORM=offscreen DBUS_SESSION_BUS_ADDRESS=unix:path=/nonexistent \
        DBUS_SYSTEM_BUS_ADDRESS=unix:path=/nonexistent "$@"
}
for name in system links tabs freehand desktop launcher minimize layout_sessions session_drafts startup deploy brightness_startup lockscreen today focus ui alerts alerts_embed groups keyboard metrics canvas swipe swipe_update managed_update home appearance spotify_links login login_theme search_suggest browser_suggestions brave linked_fullscreen brave_tile brave_rail brave_geometry; do
    printf '\nRunning %s\n' "$name"
    args=(--test)
    case "$name" in system|links|tabs|deploy|brightness_startup|lockscreen|swipe|swipe_update|managed_update|home|appearance|spotify_links|login|login_theme|brave|linked_fullscreen) args=();; esac
    run_isolated_test "$temp/work/home" /usr/bin/python3 -B "tests/test_$name.py" "${args[@]}"
done
for script in terminal/run center/ui performance/bloom light/ui settings/run; do
    bash "tests/$script.sh"
done
bash tests/terminal/run.sh widget_test.py
run_isolated_test "$temp/work/home" bash tests/clients/run.sh tools/Clients
# The package checks read resources from the signed-in user's Flatpak installation.
run_isolated_test "$HOME" bash tests/levels/run.sh desktop tools/Levels
echo 'All checks passed.'
