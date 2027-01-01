#!/usr/bin/python3 -B
"""Manage only the three-finger KWin script owned by this installation."""
import argparse
import dbus
import fcntl
import hashlib
from pathlib import Path
import os
import shutil
import stat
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
# The previously shipped package has a marker but no record of the QML hash.
PREVIOUS_MAIN = '7860f4f20143efb02432332b0f666be95a314447623837c6213e76b49e4495ac'
# Refresh after testing a new gesture implementation in KWin.
RELEASE_MAIN = '45bfbe225e2628b70f6548df62810f7b67ef039f584d4d378fb5ee431a9709f9'


def get_key():
    return subprocess.check_output(['kreadconfig6', *KEY, '--default', 'absent'],
                                   text=True).strip()


def set_key(enabled):
    args = ['--type','bool','true'] if enabled else ['--delete']
    subprocess.run(['kwriteconfig6', *KEY, *args], check=True)
    if get_key() != ('true' if enabled else 'absent'):
        raise RuntimeError('KWin script setting could not be saved.')


def same_package(*, previous=False):
    if TARGET.is_symlink() or not TARGET.is_dir():
        return False
    paths = list(TARGET.rglob('*'))
    if any(p.is_symlink() for p in paths):
        return False
    if {p.relative_to(TARGET) for p in paths} != MANIFEST | {Path(MARKER)}:
        return False
    if not all((TARGET / name).is_file() for name in (MARKER, 'metadata.json', MAIN)):
        return False
    if (TARGET / MARKER).read_bytes() != ID.encode():
        return False
    if (TARGET / 'metadata.json').read_bytes() != (SOURCE / 'metadata.json').read_bytes():
        return False
    data = (TARGET / MAIN).read_bytes()
    return hashlib.sha256(data).hexdigest() == PREVIOUS_MAIN if previous else data == (SOURCE / MAIN).read_bytes()


def sync_dir(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def update():
    """Stage the managed gesture update without unloading any running scripts."""
    from managed_update import replace_checked
    state = Path(os.getenv('XDG_STATE_HOME') or Path.home() / '.local/state') / ID
    path = TARGET / MAIN
    if state.is_relative_to(TARGET):
        raise RuntimeError('The gesture backup cannot be inside the installed package.')
    for p in (state, path):
        if (not p.is_absolute() or not p.is_relative_to(Path.home()) or '..' in p.parts
                or any(d.is_symlink() for d in (p, *p.parents))):
            raise RuntimeError('Expected local, unlinked KDE files in this home.')
    fd = os.open(TARGET, os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if get_key() != 'true':
            raise RuntimeError('Expected an enabled swipe installation.')
        data = (SOURCE / MAIN).read_bytes()
        if hashlib.sha256(data).hexdigest() != RELEASE_MAIN:
            raise RuntimeError('Gesture source does not match this release.')
        if same_package():
            return
        info = path.lstat()
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_nlink != 1
                or not same_package(previous=True)):
            raise RuntimeError('Unrecognized swipe installation. No changes made.')
        state.mkdir(parents=True, exist_ok=True, mode=0o700)
        if state.stat().st_uid != os.getuid() or state.stat().st_mode & 0o077:
            raise RuntimeError('Expected a private swipe backup directory.')
        original = path.read_bytes()
        if hashlib.sha256(original).hexdigest() != PREVIOUS_MAIN:
            raise RuntimeError('Gesture file changed before backup.')
        with tempfile.NamedTemporaryFile(dir=state, prefix='.partial-') as backup:
            backup.write(original)
            backup.flush()
            os.fchmod(backup.fileno(), 0o400)
            os.fsync(backup.fileno())
            saved = state / ('before-' + Path(backup.name).name.removeprefix('.partial-') + '.qml')
            os.link(backup.name, saved)
        sync_dir(state)
        print('Gesture backup', saved, flush=True)
        # Stage outside the package so its exact manifest can be checked again.
        with tempfile.TemporaryDirectory(dir=TARGET.parent) as tmp:
            draft = Path(tmp) / 'main.qml'
            with draft.open('xb') as dest:
                dest.write(data)
                dest.flush()
                os.fchmod(dest.fileno(), info.st_mode & 0o777)
                os.fsync(dest.fileno())
            if get_key() != 'true' or not same_package(previous=True):
                raise RuntimeError('Swipe installation changed during update.')
            current, archived = path.lstat(), saved.lstat()
            if (not os.path.samestat(info, current) or info.st_ctime_ns != current.st_ctime_ns
                    or current.st_nlink != 1 or current.st_mode != info.st_mode
                    or archived.st_mode != stat.S_IFREG | 0o400 or archived.st_uid != os.getuid()
                    or archived.st_nlink != 1 or saved.read_bytes() != original):
                raise RuntimeError('Gesture installation or backup changed during update.')
            replace_checked(draft, path, original, data, info)
            try:
                sync_dir(path.parent)
            except OSError as exc:
                raise RuntimeError(f'Gesture update installed but could not be synced. Backup: {saved}') from exc
    finally:
        os.close(fd)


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
    parser.add_argument('action',choices=('apply','restore','status','update'))
    action=parser.parse_args().action
    if os.geteuid()==0:
        raise SystemExit('Run as the signed-in desktop user.')
    os.umask(0o077)
    if action == 'update':
        update()
        print('Gesture script ready for the next sign-in.')
        return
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
