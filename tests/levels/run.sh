#!/bin/bash
set -euo pipefail
base="$(dirname "$0")"
for script in test_wheel test_video test_level_sync test_profile_sync test_red_readback test_stop test_device test_sources test_widget test_math; do
 /usr/bin/python3 -B "$base/$script.py" "$1"
done
/usr/bin/python3 -B "$base/test_indicator_events.py" "$1" "$2"
QT_QPA_PLATFORM=offscreen /usr/bin/python3 -B "$base/test_levels.py" "$2"
/usr/bin/python3 -B "$2/gtk/test.py"
/usr/bin/python3 -B "$2/packages/test_packages.py"
