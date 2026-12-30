#!/bin/bash
set -eu
tests="$(dirname "$0")"
export PYTHONDONTWRITEBYTECODE=1
/usr/bin/python3 -B "$tests/test_apps.py" "$1"
/usr/bin/python3 -B "$tests/test_spotify_launch.py" "$1/spotify"
/usr/bin/python3 -B "$tests/test_firefox.py" "$1/firefox"
