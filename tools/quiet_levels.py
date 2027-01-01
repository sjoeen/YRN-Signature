#!/usr/bin/python3
"""Opt in to quiet output-volume and display-brightness steps on Plasma 6.

Only apply and restore make changes. Run as the signed-in desktop user.
"""
import argparse
import fcntl
import json
import os
import re
import stat
import subprocess
import tempfile
import time
import xml.etree.ElementTree as ET
from pathlib import Path

import dbus
from PyQt6.QtGui import QKeySequence


POWER = 'org_kde_powerdevil'
SERVICE = 'org.kde.ScreenBrightness'
OBJECT = '/org/kde/ScreenBrightness'
APP = 'yrn-display-steps.desktop'
CONFIG = Path(os.getenv('XDG_CONFIG_HOME') or Path.home()/'.config')
DATA = Path(os.getenv('XDG_DATA_HOME') or Path.home()/'.local/share')
STATE = Path(os.getenv('XDG_STATE_HOME') or Path.home()/'.local/state')/'yrn-display-steps'
ENTRY = DATA/'applications'/APP
BACKUP = STATE/'before.json'
AUDIO_VALUES = ('absent', 'true', 'false')
STEPS = (
    ('Increase Screen Brightness', 'Up', 'Monitor Brightness Up'),
    ('Decrease Screen Brightness', 'Down', 'Monitor Brightness Down'),
    ('Increase Screen Brightness Small', 'UpSmall', 'Shift+Monitor Brightness Up'),
    ('Decrease Screen Brightness Small', 'DownSmall', 'Shift+Monitor Brightness Down'),
)
HEADER = """[Desktop Entry]
Type=Application
Name=Display brightness
Icon=display-brightness
NoDisplay=true
StartupNotify=false
Exec=/usr/bin/systemsettings kcm_kscreen
OnlyShowIn=KDE;
Actions=Up;Down;UpSmall;DownSmall;
"""


def launcher(wait):
    body = HEADER
    for step, (name, target, key) in enumerate(STEPS):
        command = (f'/usr/bin/gdbus call --session --dest {SERVICE} --object-path {OBJECT} '
                   f'--method {SERVICE}.AdjustBrightnessStep {step} 1')
        if wait:
            # Plasma can deliver shortcuts before PowerDevil owns this name.
            # Wait only at the start. Retrying a sent call could step twice.
            # All shell arguments here are fixed constants, never user input.
            command = f'/bin/sh -c "/usr/bin/gdbus wait --session --timeout=2 {SERVICE} && exec {command}"'
        body += f"""
[Desktop Action {target}]
Name={name}
Exec={command}
X-KDE-Shortcuts={key}
"""
    return body


LEGACY_BODY = launcher(False)
BODY = launcher(True)


def get_api():
    bus = dbus.SessionBus()
    return dbus.Interface(bus.get_object('org.kde.kglobalaccel','/kglobalaccel'),
                          'org.kde.KGlobalAccel')


def verify_service():
    bus = dbus.SessionBus()
    if not bus.name_has_owner(SERVICE):
        raise RuntimeError('PowerDevil is unavailable.')
    xml = ET.fromstring(bus.get_object(SERVICE, OBJECT, introspect=False).Introspect(
        dbus_interface='org.freedesktop.DBus.Introspectable'))
    args = xml.findall(f"interface[@name='{SERVICE}']/method[@name='AdjustBrightnessStep']/arg")
    if [a.get('type') for a in args if a.get('direction', 'in') == 'in'] != ['u', 'u']:
        raise RuntimeError('Missing compatible display brightness API.')
    if not os.access('/usr/bin/gdbus', os.X_OK):
        raise RuntimeError('Install gdbus first.')


def audio_args(local):
    # A basename includes vendor defaults. Deleting through it can write a
    # VolumeOsd[$d] mask instead of removing just the local override.
    name = str(CONFIG/'plasmaparc') if local else 'plasmaparc'
    return ['--file', name, '--group', 'General', '--key', 'VolumeOsd']


def check_local_audio():
    """A boolean backup cannot represent masked, translated or expanded keys."""
    path = CONFIG/'plasmaparc'
    if not path.exists():
        return
    general = False
    for line in path.read_text().splitlines():
        name = re.sub(r'\\x([0-9a-fA-F]{2})', lambda m: chr(int(m[1], 16)),
                      line.strip().partition('=')[0])
        if name.startswith('['):
            if name.startswith(('[$', '[General][$')):
                raise RuntimeError('Unsupported VolumeOsd group flags. Leaving them alone.')
            general = name.startswith('[General]') and not name.startswith('[General][')
        elif general and '[' in name and name.partition('[')[0].strip() == 'VolumeOsd':
            raise RuntimeError('Unsupported VolumeOsd flags or translation. Leaving it alone.')


def get_audio(*, local=False, editing=False):
    # Legacy backups contain only the effective boolean. An expanded local
    # override can resolve to the same value without being ours to replace.
    # Plain status reads must still work after a legacy delete writes a mask.
    if local or editing:
        check_local_audio()
    value = subprocess.check_output(['/usr/bin/kreadconfig6', *audio_args(local), '--default', 'absent'],
                                    text=True, timeout=5).strip()
    if value not in AUDIO_VALUES:
        raise RuntimeError('Unrecognized output-volume setting.')
    return value


def set_audio(value, *, local=False):
    if get_audio(local=local, editing=True) != value:
        args = ['--delete', ''] if value == 'absent' else ['--type', 'bool', value]
        subprocess.run(['/usr/bin/kwriteconfig6', *audio_args(local), '--notify', *args], check=True, timeout=5)
        if get_audio(local=local) != value:
            raise RuntimeError('Plasma refused the output-volume change.')


def refresh():
    subprocess.run(['/usr/bin/kbuildsycoca6', '--noincremental'], check=True, timeout=25,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def keys(api, app, name):
    return [[int(k) for k in seq[0] if k] for seq in api.shortcutKeys([app, name, '', '']) if any(seq[0])]


def code(label):
    return QKeySequence(label)[0].toCombined()


def owners(api, key):
    return {(str(row[2]), str(row[0])) for row in api.getGlobalShortcutsByKey(code(key))}


def assign(api, name, new):
    api.setForeignShortcut([POWER, name, '', ''], dbus.Array(new, signature='i'))
    if keys(api, POWER, name) != [[n] for n in new]:
        raise RuntimeError(f'KDE refused {name}.')


def matches(api, applied):
    for name, target, key in STEPS:
        expected = [[code(key)]]
        if keys(api, POWER, name) != ([] if applied else expected):
            return False
        if keys(api, APP, target) != (expected if applied else []):
            return False
        if owners(api, key) != ({(APP, target)} if applied else {(POWER, name)}):
            return False
    return True


def saved(applied):
    filename = CONFIG/'kglobalshortcutsrc'
    if not filename.is_file():
        return False
    lines = filename.read_text().partition(f'[{POWER}]\n')[2].split('\n[', 1)[0].splitlines()
    return all(any(line.startswith(name+'='+('none' if applied else key)+',') for line in lines)
               for name, _, key in STEPS)


def wait_for(api, applied):
    for _ in range(80):
        if matches(api, applied) and saved(applied):
            return
        time.sleep(0.1)
    raise RuntimeError('KDE did not save all four brightness shortcuts.')


def guard():
    if any(not path.is_absolute() or path.is_symlink() for path in (
            STATE, BACKUP, ENTRY, ENTRY.parent, CONFIG/'plasmaparc', CONFIG/'kglobalshortcutsrc')):
        raise RuntimeError('Check configuration, application and backup paths.')
    if not ENTRY.parent.is_dir():
        raise RuntimeError('Missing KDE applications directory.')
    if ENTRY.exists() and (not ENTRY.is_file() or ENTRY.read_bytes() not in (BODY.encode(), LEGACY_BODY.encode())):
        raise RuntimeError('An unrelated or edited launcher occupies the target location.')
    pending_refresh()


def read_backup(raw=None):
    data = json.loads(BACKUP.read_bytes() if raw is None else raw)
    if (not isinstance(data, dict) or data.get('steps') != [list(row) for row in STEPS]
            or data.get('volume') not in AUDIO_VALUES):
        raise RuntimeError('Invalid shortcut backup.')
    if 'local_volume' in data or 'config' in data:
        if data.get('local_volume') not in AUDIO_VALUES or data.get('config') != str(CONFIG/'plasmaparc'):
            raise RuntimeError('Invalid volume backup or different configuration path.')
    return data


def restore_snapshot(path):
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return None
    with os.fdopen(fd, 'rb') as stream:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_nlink != 1:
            raise RuntimeError(f'Expected a private regular file at {path}')
        return stream.read(), info


def check_snapshot(path, expected):
    from managed_update import matches as file_matches
    unchanged = not os.path.lexists(path) if expected is None else file_matches(path, *expected)
    if not unchanged:
        raise RuntimeError(f'{path} changed during restore. Keeping your changes.')


def remove_checked(path, expected, other, other_expected):
    # An editor may save while we query KDE or between a check and the rename.
    # Validate the displaced inode too, including for an identical replacement.
    check_snapshot(other, other_expected)
    check_snapshot(path, expected)
    if expected is None:
        return
    folder = Path(tempfile.mkdtemp(dir=path.parent, prefix='.yrn-'))
    moved = folder/path.name
    try:
        path.rename(moved)
        check_snapshot(other, other_expected)
        check_snapshot(path, None)
        check_snapshot(moved, expected)
        moved.unlink()
    except BaseException:
        if os.path.lexists(moved):
            try:
                # Never overwrite a second save while recovering the first.
                os.link(moved, path, follow_symlinks=False)
                moved.unlink()
            except OSError as exc:
                raise RuntimeError(f'Could not put {path} back. Displaced file saved at {moved}') from exc
        raise
    finally:
        if not os.path.lexists(moved):
            folder.rmdir()
        sync_directory(path.parent)


def check_bindings(api):
    for name, target, key in STEPS:
        if (owners(api, key) - {(POWER, name), (APP, target)}
                or any(keys(api, app, action) not in ([], [[code(key)]])
                       for app, action in ((POWER, name), (APP, target)))):
            raise RuntimeError('Brightness bindings changed after setup. Leaving them alone.')
    if keys(api, APP, '_launch'):
        raise RuntimeError('The display launcher was customized.')


def restore(api, *, restore_audio=True):
    guard()
    launcher = restore_snapshot(ENTRY)
    backup = restore_snapshot(BACKUP)
    if launcher and launcher[0] not in (BODY.encode(), LEGACY_BODY.encode()):
        raise RuntimeError('The display launcher was customized.')
    if backup is None:
        if launcher is None and matches(api, False):
            return
        raise RuntimeError('Missing shortcut backup.')
    record = read_backup(backup[0])
    # Older installations recorded only the effective value. Never guess
    # whether that was inherited or explicitly selected by the user.
    local = 'local_volume' in record
    audio = record.get('local_volume', record['volume'])
    installed = audio if record['volume'] == 'false' else 'false'

    def check_audio():
        if restore_audio and get_audio(local=local, editing=True) not in (audio, installed):
            raise RuntimeError('Volume settings changed during restore. Leaving them alone.')

    check_bindings(api)
    check_audio()
    remove_checked(ENTRY, launcher, BACKUP, backup)
    try:
        refresh()
    finally:
        check_bindings(api)
        check_audio()
        check_snapshot(BACKUP, backup)
        check_snapshot(ENTRY, None)
        for name, target, key in STEPS:
            # unregister removes the entire action, including any newly assigned keys.
            current = keys(api, APP, target)
            if current:
                if current != [[code(key)]]:
                    raise RuntimeError('Brightness bindings changed during restore. Leaving them alone.')
                api.unregister(APP, target)
            if not keys(api, POWER, name):
                assign(api, name, [code(key)])
        if restore_audio:
            check_audio()
            set_audio(audio, local=local)
    wait_for(api, False)
    finish_refresh()
    remove_checked(BACKUP, backup, ENTRY, None)


def validate_launcher():
    with tempfile.NamedTemporaryFile(mode='w', dir=STATE, suffix='.desktop') as draft:
        draft.write(BODY)
        draft.flush()
        subprocess.run(['/usr/bin/desktop-file-validate', draft.name], check=True, timeout=5)


def sync_directory(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def pending_refresh():
    # A second name for the known backup survives a stop between the atomic
    # launcher swap and the cache rebuild. The shortcuts themselves don't
    # change, so checking their owners cannot detect stale action commands.
    marker = STATE/'.refresh-pending'
    previous = STATE/'before-wait.desktop'
    if not marker.exists() and not marker.is_symlink():
        return None
    if (marker.is_symlink() or previous.is_symlink() or not previous.is_file()
            or not marker.samefile(previous) or previous.read_bytes() != LEGACY_BODY.encode()):
        raise RuntimeError('Unexpected pending brightness refresh. Leaving it alone.')
    return marker


def finish_refresh():
    marker = pending_refresh()
    if marker:
        marker.unlink()
        sync_directory(STATE)


def replace_launcher(expected, replacement, installed):
    from managed_update import replace_checked
    with tempfile.TemporaryDirectory(dir=ENTRY.parent) as temp:
        draft = Path(temp)/'launcher'
        with draft.open('xb') as f:
            f.write(replacement.encode())
            f.flush()
            if os.fstat(f.fileno()).st_gid != installed.st_gid:
                os.fchown(f.fileno(), -1, installed.st_gid)
            os.fchmod(f.fileno(), installed.st_mode & 0o777)
            os.fsync(f.fileno())
            prepared = os.fstat(f.fileno())
        guard()
        # Check the displaced file too. An editor may save between guard() and the swap.
        replace_checked(draft, ENTRY, expected.encode(), replacement.encode(), installed)
        return prepared


def upgrade(api):
    """Change only the four managed action commands, leaving the original restore data intact."""
    installed = ENTRY.lstat()
    if keys(api, APP, '_launch'):
        raise RuntimeError('The display launcher was customized.')
    validate_launcher()
    previous = STATE/'before-wait.desktop'
    if previous.exists() or previous.is_symlink():
        if previous.is_symlink() or not previous.is_file() or previous.read_bytes() != LEGACY_BODY.encode():
            raise RuntimeError('Unexpected brightness launcher backup. Leaving it alone.')
    else:
        with tempfile.NamedTemporaryFile(dir=STATE) as draft:
            draft.write(LEGACY_BODY.encode())
            draft.flush()
            os.fsync(draft.fileno())
            os.link(draft.name, previous)
    if not pending_refresh():
        os.link(previous, STATE/'.refresh-pending')
    sync_directory(STATE)
    updated = replace_launcher(LEGACY_BODY, BODY, installed)
    try:
        sync_directory(ENTRY.parent)
        refresh()
        wait_for(api, True)
    except BaseException:
        # Roll back only our exact file, even if another save has identical contents.
        replace_launcher(BODY, LEGACY_BODY, updated)
        sync_directory(ENTRY.parent)
        refresh()
        finish_refresh()
        raise
    finish_refresh()


def apply(api):
    guard()
    verify_service()
    audio = get_audio(editing=True)
    if BACKUP.exists():
        read_backup()
        if ENTRY.exists() and matches(api, True) and saved(True) and audio == 'false':
            if ENTRY.read_bytes() == LEGACY_BODY.encode():
                upgrade(api)
            elif pending_refresh():
                sync_directory(ENTRY.parent)
                refresh()
                wait_for(api, True)
                finish_refresh()
            return
        raise RuntimeError('Existing backup detected. Run restore first.')
    if ENTRY.exists() or api.allActionsForComponent([APP,'','','']) or not matches(api, False):
        raise RuntimeError('Only standard brightness shortcuts are supported. No changes made.')
    local_audio = get_audio(local=True)
    validate_launcher()
    with tempfile.NamedTemporaryFile(mode='w', dir=STATE) as draft:
        json.dump({'steps': STEPS, 'volume': audio, 'local_volume': local_audio,
                   'config': str(CONFIG/'plasmaparc')}, draft)
        draft.flush()
        os.fsync(draft.fileno())
        os.link(draft.name, BACKUP)
    audio_started = False
    try:
        with tempfile.NamedTemporaryFile(mode='w', dir=ENTRY.parent) as draft:
            draft.write(BODY)
            draft.flush()
            os.fsync(draft.fileno())
            for name, _, _ in STEPS:
                assign(api, name, [])
            os.link(draft.name, ENTRY)
        refresh()
        wait_for(api, True)
        if get_audio(local=True) != local_audio or get_audio() != audio:
            raise RuntimeError('Volume settings changed during setup. Leaving them alone.')
        audio_started = True
        set_audio('false')
    except BaseException:
        restore(api, restore_audio=audio_started)
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', default='status', nargs='?', choices=['status','apply','restore'])
    mode = parser.parse_args().mode
    if os.geteuid() == 0:
        parser.error('Use your desktop account.')
    api = get_api()
    if mode != 'status':
        os.umask(0o077)
        guard()
        STATE.mkdir(parents=True, exist_ok=True, mode=0o700)
        lock = os.open(STATE, os.O_DIRECTORY|os.O_RDONLY|os.O_NOFOLLOW)
        try:
            fcntl.flock(lock, fcntl.LOCK_EX|fcntl.LOCK_NB)
            (apply if mode == 'apply' else restore)(api)
        finally:
            os.close(lock)
    print('VolumeOsd', get_audio())
    for _, _, key in STEPS:
        print(key, sorted(owners(api, key)))


if __name__ == '__main__':
    main()
