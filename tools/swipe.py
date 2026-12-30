#!/usr/bin/python3 -B
"""Manage only the three-finger KWin script owned by this installation."""
import argparse
import dbus
from pathlib import Path
import os
import shutil
import subprocess
import tempfile
import time

ID = 'yrn-window-swipe'
SOURCE = Path(__file__).resolve().parent / ID
DATA = Path(os.environ.get('XDG_DATA_HOME') or Path.home() / '.local/share')
TARGET = DATA / 'kwin/scripts' / ID
MAIN = 'contents/ui/main.qml'
KEY = ('--file','kwinrc','--group','Plugins','--key', ID + 'Enabled')
MANIFEST = {Path('metadata.json'), Path(MAIN), Path('contents'), Path('contents/ui')}
MARKER = '.yrn-managed'


def get_key():
    return subprocess.check_output(['kreadconfig6', *KEY, '--default', 'absent'],
                                   text=True).strip()


def set_key(enabled):
    args = ['--type','bool','true'] if enabled else ['--delete']
    subprocess.run(['kwriteconfig6', *KEY, *args], check=True)
    if get_key() != ('true' if enabled else 'absent'):
        raise RuntimeError('KWin script setting could not be saved.')


def same_package():
    if TARGET.is_symlink() or not TARGET.is_dir():
        return False
    paths = list(TARGET.rglob('*'))
    if any(p.is_symlink() for p in paths):
        return False
    if {p.relative_to(TARGET) for p in paths} != MANIFEST | {Path(MARKER)}:
        return False
    if (TARGET / MARKER).read_bytes() != ID.encode():
        return False
    return all((TARGET / n).read_bytes()==(SOURCE / n).read_bytes()
               for n in ('metadata.json', MAIN))


def wait_loaded(manager, expected):
    for _ in range(40):
        if manager.isScriptLoaded(ID) == expected:
            return
        time.sleep(.05)
    raise RuntimeError('KWin did not confirm the script change.')


def load(bus, manager):
    if not manager.isScriptLoaded(ID):
        # KWin keeps QML components cached by URL across script unloads.
        # A unique URL loads this exact version on a live upgrade. The next
        # login still uses the managed package's standard contents/ui path.
        with tempfile.TemporaryDirectory(dir=TARGET.parent) as tmp:
            entry = Path(tmp) / 'main.qml'
            entry.write_bytes((TARGET / MAIN).read_bytes())
            handle = manager.loadDeclarativeScript(str(entry), ID, signature='ss')
            if handle < 0:
                raise RuntimeError('KWin rejected the script.')
            script = bus.get_object('org.kde.KWin', '/Scripting/Script' + str(handle))
            script.run(dbus_interface='org.kde.kwin.Script')
    wait_loaded(manager, True)


def unload(manager):
    if manager.isScriptLoaded(ID):
        manager.unloadScript(ID)
    wait_loaded(manager, False)


def apply(bus, manager):
    if not DATA.is_absolute() or not DATA.resolve().is_relative_to(Path.home().resolve()):
        raise RuntimeError('Use a per-user KDE data directory inside your home.')
    if same_package() and get_key()=='true':
        load(bus, manager)
        return
    if TARGET.exists() or TARGET.is_symlink() or get_key()!='absent' or manager.isScriptLoaded(ID):
        raise RuntimeError('Existing or changed script detected. No changes made.')
    if not TARGET.parent.resolve().is_relative_to(DATA.resolve()):
        raise RuntimeError('Unrecognized KWin script path.')
    TARGET.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=TARGET.parent) as stage:
        staged = Path(stage) / ID
        (staged / MAIN).parent.mkdir(parents=True, mode=0o700)
        for key in ('metadata.json', MAIN):
            shutil.copyfile(SOURCE / key, staged / key)
        (staged / MARKER).write_bytes(ID.encode())
        staged.rename(TARGET)
        try:
            set_key(True)
            load(bus, manager)
        except BaseException:
            if get_key()=='true':
                set_key(False)
            unload(manager)
            if same_package():
                TARGET.rename(staged)
            raise


def restore(bus, manager):
    if not TARGET.exists() and not TARGET.is_symlink() and get_key()=='absent':
        return
    if not same_package() or get_key()!='true':
        raise RuntimeError('An existing script or setting differs. Nothing removed.')
    with tempfile.TemporaryDirectory(dir=TARGET.parent) as stage:
        try:
            set_key(False)
            unload(manager)
            TARGET.rename(Path(stage)/ID)
        except BaseException:
            set_key(True)
            load(bus, manager)
            raise


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=('apply','restore','status'))
    action=parser.parse_args().action
    if os.geteuid()==0:
        raise SystemExit('Run as the signed-in desktop user.')
    os.umask(0o077)
    bus = dbus.SessionBus(private=True)
    try:
        manager = dbus.Interface(bus.get_object('org.kde.KWin','/Scripting',introspect=False),'org.kde.kwin.Scripting')
        if action=='apply':
            apply(bus, manager)
        elif action=='restore':
            restore(bus, manager)
        print('Three-finger window switch · enabled', get_key(), '· active', bool(manager.isScriptLoaded(ID)), '· verified', same_package())
    finally:
        bus.close()


if __name__=='__main__':
    main()
