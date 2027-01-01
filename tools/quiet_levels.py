#!/usr/bin/python3
"""Opt in to quiet output-volume and display-brightness steps on Plasma 6.

Only apply and restore make changes. Run as the signed-in desktop user.
"""
import argparse
import fcntl
import json
import os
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
AUDIO = ['--file', 'plasmaparc', '--group', 'General', '--key', 'VolumeOsd']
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


def get_audio():
    value = subprocess.check_output(['/usr/bin/kreadconfig6', *AUDIO, '--default', 'absent'],
                                    text=True, timeout=5).strip()
    if value not in ('absent', 'true', 'false'):
        raise RuntimeError('Unrecognized output-volume setting.')
    return value


def set_audio(value):
    if get_audio() != value:
        args = ['--delete', ''] if value == 'absent' else ['--type', 'bool', value]
        subprocess.run(['/usr/bin/kwriteconfig6', *AUDIO, '--notify', *args], check=True, timeout=5)
        if get_audio() != value:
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


def read_backup():
    data = json.loads(BACKUP.read_text())
    if (not isinstance(data, dict) or data.get('steps') != [list(row) for row in STEPS]
            or data.get('volume') not in ('absent', 'true', 'false')):
        raise RuntimeError('Invalid shortcut backup.')
    return data['volume']


def restore(api):
    guard()
    if not BACKUP.exists():
        if not ENTRY.exists() and matches(api, False):
            return
        raise RuntimeError('Missing shortcut backup.')
    audio = read_backup()
    if get_audio() not in (audio, 'false'):
        raise RuntimeError('Volume settings changed after setup. Leaving them alone.')
    for name, target, key in STEPS:
        if (owners(api, key) - {(POWER, name), (APP, target)}
                or any(keys(api, app, action) not in ([], [[code(key)]])
                       for app, action in ((POWER, name), (APP, target)))):
            raise RuntimeError('Brightness bindings changed after setup. Leaving them alone.')
    if keys(api, APP, '_launch'):
        raise RuntimeError('The display launcher was customized.')
    if ENTRY.exists():
        ENTRY.unlink()
    try:
        refresh()
    finally:
        for name, target, key in STEPS:
            if keys(api, APP, target):
                api.unregister(APP, target)
            if not keys(api, POWER, name):
                assign(api, name, [code(key)])
        set_audio(audio)
    wait_for(api, False)
    BACKUP.unlink()


def validate_launcher():
    with tempfile.NamedTemporaryFile(mode='w', dir=STATE, suffix='.desktop') as draft:
        draft.write(BODY)
        draft.flush()
        subprocess.run(['/usr/bin/desktop-file-validate', draft.name], check=True, timeout=5)


def replace_launcher(expected, replacement):
    with tempfile.TemporaryDirectory(dir=ENTRY.parent) as temp:
        draft = Path(temp)/'launcher'
        with draft.open('xb') as f:
            f.write(replacement.encode())
            f.flush()
            os.fsync(f.fileno())
        guard()
        if ENTRY.read_bytes() != expected.encode():
            raise RuntimeError('Brightness launcher changed during update. Leaving it alone.')
        draft.replace(ENTRY)


def upgrade(api):
    """Change only the four managed action commands, leaving the original restore data intact."""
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
    replace_launcher(LEGACY_BODY, BODY)
    try:
        refresh()
        wait_for(api, True)
    except BaseException:
        replace_launcher(BODY, LEGACY_BODY)
        refresh()
        raise


def apply(api):
    guard()
    verify_service()
    audio = get_audio()
    if BACKUP.exists():
        read_backup()
        if ENTRY.exists() and matches(api, True) and saved(True) and audio == 'false':
            if ENTRY.read_bytes() == LEGACY_BODY.encode():
                upgrade(api)
            return
        raise RuntimeError('Existing backup detected. Run restore first.')
    if ENTRY.exists() or api.allActionsForComponent([APP,'','','']) or not matches(api, False):
        raise RuntimeError('Only standard brightness shortcuts are supported. No changes made.')
    validate_launcher()
    with tempfile.NamedTemporaryFile(mode='w', dir=STATE) as draft:
        json.dump({'steps': STEPS, 'volume': audio}, draft)
        draft.flush()
        os.fsync(draft.fileno())
        os.link(draft.name, BACKUP)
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
        set_audio('false')
    except BaseException:
        restore(api)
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
