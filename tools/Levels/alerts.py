#!/usr/bin/python3
"""Add or remove Orbit's shared Plasma popup frame on the signed-in account."""
import fcntl
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

HOME = Path.home()
DATA = Path(os.getenv("XDG_DATA_HOME") or HOME/".local/share")
CONFIG = Path(os.getenv("XDG_CONFIG_HOME") or HOME/".config")
STATE = Path(os.getenv("XDG_STATE_HOME") or HOME/".local/state")/"yrn-appearance"
NAME = "yrn-orbit"
THEME = DATA/"plasma/desktoptheme"/NAME
FRAME = THEME/"dialogs/background.svg"
SOURCE = Path(__file__).resolve().with_name("background.svg")
DIGEST = "86580d6282eef5915b05bdf54f3bc417c6f58cda0a345619d664b4ded472648a"
RECORD = STATE/"popup-frame.json"


def safe(path):
    if not path.is_absolute() or ".." in path.parts or any(p.is_symlink() for p in (path, *path.parents)):
        raise RuntimeError("Expected an absolute path with no links for " + str(path))
    return path


def digest(path):
    if not safe(path).is_file():
        raise RuntimeError("Expected a regular file at " + str(path))
    return sha256(path.read_bytes()).hexdigest()


def command(*args):
    return subprocess.check_output(args, timeout=12, text=True).strip()


def current():
    safe(CONFIG/"plasmarc")
    return command("kreadconfig6", "--file", "plasmarc", "--group", "Theme", "--key", "name")


def reload_style():
    # Plasma caches SVG lookups. Selecting the current style again is a no-op.
    if current() != NAME:
        raise RuntimeError("Orbit is no longer selected. Kept the new selection.")
    try:
        command("plasma-apply-desktoptheme", "default")
        time.sleep(.55)
    finally:
        if current() in ("default", "", "kubuntu"):
            command("plasma-apply-desktoptheme", NAME)
            time.sleep(.55)
    if current() != NAME:
        raise RuntimeError("Could not reselect Orbit. Check Plasma Style in System Settings.")


def preflight():
    if current() != NAME:
        raise RuntimeError("Apply the Orbit appearance before its popup frame.")
    if json.loads(safe(THEME/"metadata.json").read_text())["KPlugin"]["Id"] != NAME:
        raise RuntimeError("Unexpected Plasma style.")
    if "ColorScheme=YRNOrbit" not in safe(THEME/"colors").read_text().splitlines():
        raise RuntimeError("Expected the Orbit palette.")
    for subdir in ("", "opaque", "solid", "translucent"):
        for ext in ("svg", "svgz"):
            path = safe(THEME/subdir/"dialogs"/("background."+ext))
            if path != FRAME and path.exists():
                raise RuntimeError("Conflicting style asset " + str(path))
    if digest(SOURCE) != DIGEST:
        raise RuntimeError("Unexpected popup frame source.")


def record():
    data = json.loads(safe(RECORD).read_text())
    if (data.get("sha256") != DIGEST or data.get("file") != str(FRAME) or
            type(data.get("new_dir")) is not bool):
        raise RuntimeError("Unrecognized popup frame record.")
    return data


def verify():
    preflight()
    record()
    if digest(FRAME) != DIGEST:
        raise RuntimeError("The installed popup frame was edited.")
    print("Verified Orbit popup SVG and the active Plasma style.")


def restore():
    if not safe(RECORD).exists():
        return
    old = record()
    if safe(FRAME).exists():
        if digest(FRAME) != DIGEST:
            raise RuntimeError("Preserving a later edit to " + str(FRAME))
        FRAME.unlink()
    if old["new_dir"] and FRAME.parent.is_dir() and not any(FRAME.parent.iterdir()):
        FRAME.parent.rmdir()
    if current() == NAME and safe(THEME/"metadata.json").is_file():
        reload_style()
    RECORD.unlink()
    print("Removed the Orbit popup frame.")


def apply():
    if safe(RECORD).exists():
        verify()
        return
    preflight()
    if safe(FRAME).exists():
        raise RuntimeError("Preserving an existing popup frame.")
    created = not FRAME.parent.exists()
    data = {"sha256": DIGEST, "file": str(FRAME), "new_dir": created}
    with tempfile.NamedTemporaryFile(dir=STATE, mode="w", delete=False) as f:
        json.dump(data, f)
        f.flush()
        os.fsync(f.fileno())
    os.replace(f.name, RECORD)
    try:
        FRAME.parent.mkdir(exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=FRAME.parent, delete=False) as f:
            f.write(SOURCE.read_bytes())
            f.flush()
            os.fsync(f.fileno())
        try:
            if digest(Path(f.name)) != DIGEST:
                raise RuntimeError("Popup frame changed during staging.")
            os.link(f.name, FRAME)
        finally:
            Path(f.name).unlink()
    except BaseException:
        if created and FRAME.parent.is_dir() and not any(FRAME.parent.iterdir()):
            FRAME.parent.rmdir()
        RECORD.unlink()
        raise
    try:
        reload_style()
        verify()
    except BaseException:
        restore()
        raise


if __name__ == "__main__":
    if os.geteuid() == 0:
        raise SystemExit("Run as the signed-in Plasma user.")
    if len(sys.argv) != 2 or sys.argv[1] not in ("apply", "verify", "restore", "status"):
        raise SystemExit("Use apply, verify, restore or status.")
    if sys.argv[1] == "status":
        print(json.dumps({"theme": current(), "managed": safe(RECORD).is_file(),
                          "matches": safe(FRAME).is_file() and digest(FRAME) == DIGEST}))
        raise SystemExit()
    os.umask(0o077)
    safe(STATE).mkdir(mode=0o700, parents=True, exist_ok=True)
    with safe(STATE/"lock").open("a+") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        {"apply": apply, "verify": verify, "restore": restore}[sys.argv[1]]()
