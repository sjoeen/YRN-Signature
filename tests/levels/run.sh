#!/bin/bash
set -euo pipefail
base="$(dirname "$0")"
for script in test_stop test_device test_sources test_widget test_math; do
 /usr/bin/python3 -B "$base/$script.py" "$1"
done
QT_QPA_PLATFORM=offscreen /usr/bin/python3 -B "$base/test_levels.py" "$2"
/usr/bin/python3 -B "$2/gtk/test.py"
/usr/bin/python3 -B "$2/packages/test_packages.py"
