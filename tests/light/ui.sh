set -eu
ulimit -c 0
dir="$PWD/tests/light"
home="$(mktemp -d "$dir/test-XXXX")"
mkdir -m700 "$home/run"
env -i HOME="$home" XDG_RUNTIME_DIR="$home/run" TMPDIR="$home" PATH=/usr/bin:/bin LANG=C.UTF-8 QT_QPA_PLATFORM=offscreen DBUS_SESSION_BUS_ADDRESS=unix:path=/nonexistent DBUS_SYSTEM_BUS_ADDRESS=unix:path=/nonexistent /usr/bin/python3 -B -u "$dir/ui.py" --test
