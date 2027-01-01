#!/bin/sh
set -eu
cd "$(dirname "$0")"
/usr/bin/python3 -B ./Levels/packages/packages.py restore
/usr/bin/python3 -B ./Levels/gtk/install.py remove
/usr/bin/python3 -B ./Levels/manage.py restore
/usr/bin/python3 -B ./Levels/alerts.py restore
/usr/bin/python3 -B ./quiet_levels.py restore
/usr/bin/python3 -B ./swipe.py restore
/usr/bin/python3 -B ./appearance.py restore
/usr/bin/python3 -B ./screenshots.py restore
./restore-panel.sh
./deploy.py --restore
./scroll.py restore
./prism.py restore
/usr/bin/python3 -I -B ./login.py restore-splash
# Report wallpaper conflicts only after the unrelated restores have completed.
/usr/bin/python3 -B ./lockscreen.py restore
