#!/bin/sh
set -eu
cd "$(dirname "$0")"
/usr/bin/python3 -B ./screenshots.py restore
./restore-panel.sh
./deploy.py --restore
./scroll.py restore
./prism.py restore
