#!/usr/bin/python3
"""Route the two default Spectacle launch keys to the desktop snipping toolbar.

Only the explicit 'apply', 'region' and 'restore' modes change the desktop. No mode
invokes a screenshot, reads the clipboard or edits the global shortcuts file.
"""
import argparse
import json
import os
import subprocess
import tempfile
import time
from pathlib import Path

import dbus
from PyQt6.QtGui import QKeySequence


STANDARD = 'org.kde.spectacle.desktop'
SNIP = 'ion-region-snip.desktop'
KEYS = ('Meta+Shift+S', 'Print')
CODES = {QKeySequence(k)[0].toCombined() for k in KEYS}
DATA = Path(os.environ.get('XDG_DATA_HOME') or Path.home()/'.local/share')
CONFIG = Path(os.environ.get('XDG_CONFIG_HOME') or Path.home()/'.config')
ENTRY = DATA/'applications'/SNIP
BACKUPS = Path(__file__).resolve().parent/'backups'
BEFORE = BACKUPS/'spectacle-shortcuts-before.json'
REGION_EXEC = '/usr/bin/spectacle --background --region --copy-image --release-capture'
REGION_BODY = f"""[Desktop Entry]
Type=Application
Name=Region snip
Comment=Select a screen region and copy it to the clipboard
Icon=spectacle
Exec={REGION_EXEC}
StartupNotify=false
Categories=Utility;
OnlyShowIn=KDE;
X-KDE-Shortcuts={','.join(KEYS)}
"""
LEGACY_BODY = REGION_BODY.replace('Name=Region snip\n', 'Name=Ion Snip\n')


TOOL = Path.home()/'.local/share/ion-workspace/current/snip.py'
NAME = 'Snipping toolbar'
EXEC = f'/usr/bin/python3 -B "{TOOL}"'
BODY = (REGION_BODY.replace('Name=Region snip', 'Name='+NAME)
        .replace('Select a screen region and copy it to the clipboard',
                 'Copy a rectangle, freehand selection, window or full screen')
        .replace(REGION_EXEC, EXEC))
KNOWN = (BODY, REGION_BODY, LEGACY_BODY)


def accelerator():
    bus = dbus.SessionBus()
    return dbus.Interface(bus.get_object('org.kde.kglobalaccel', '/kglobalaccel'),
                          'org.kde.KGlobalAccel')


def action(app):
    name = 'Spectacle' if app == STANDARD else NAME
    return [app, '_launch', name, name]


def launch_keys(api, app):
    return set(map(int, api.shortcut(action(app))))


def owners(api):
    return {key: {(str(row[2]), str(row[0])) for row in api.getGlobalShortcutsByKey(key)}
            for key in CODES}


def other_bindings(api):
    return {str(row[1]): sorted(map(int, api.shortcut(row)))
            for row in api.allActionsForComponent(action(STANDARD)) if row[1] != '_launch'}


def managed():
    return not ENTRY.is_symlink() and ENTRY.is_file() and ENTRY.read_bytes() in [body.encode() for body in KNOWN]


def matches(api, app):
    return (launch_keys(api, app) == CODES
            and all(o == {(app, '_launch')} for o in owners(api).values()))


def refresh():
    subprocess.run(['kbuildsycoca6', '--noincremental'], check=True, timeout=25,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def wait_for(check, message):
    for _ in range(60):
        if check():
            return
        time.sleep(0.15)
    raise RuntimeError(message)


def save_before(api):
    # Store only shortcut numbers, not desktop/clipboard history.
    state = {'app': STANDARD, 'action': '_launch', 'codes': sorted(launch_keys(api, STANDARD)),
             'alternates': other_bindings(api)}
    BACKUPS.mkdir(parents=True, exist_ok=True)
    if BEFORE.is_symlink() or BACKUPS.is_symlink():
        raise RuntimeError('Unexpected backup location.')
    if BEFORE.exists():
        if json.loads(BEFORE.read_text()) != state:
            raise RuntimeError('Previous backup belongs to different settings.')
    else:
        with BEFORE.open('x') as stream:
            json.dump(state, stream, indent=2)
            stream.write('\n')
    return state


def set_standard(api, keys):
    api.setForeignShortcut(action(STANDARD), dbus.Array(sorted(keys), signature='i'))
    if launch_keys(api, STANDARD) != set(keys):
        raise RuntimeError('KDE did not accept the launch key change.')


def restore(api):
    if matches(api, STANDARD) and not ENTRY.exists() and not ENTRY.is_symlink():
        wait_for(lambda: not persisted(), 'Check the restored Spectacle launch shortcuts.')
        return
    if BEFORE.is_symlink() or BACKUPS.is_symlink():
        raise RuntimeError('Unexpected backup location.')
    before = json.loads(BEFORE.read_text())
    if (before.get('app'), before.get('action'), before.get('codes')) != (STANDARD, '_launch', sorted(CODES)):
        raise RuntimeError('Invalid shortcut backup.')
    if any(o - {(STANDARD, '_launch'), (SNIP, '_launch')} for o in owners(api).values()):
        raise RuntimeError('Another app now owns a snipping key. Settings left in place.')
    if (launch_keys(api, STANDARD) | launch_keys(api, SNIP)) - CODES:
        raise RuntimeError('The launch bindings were customized. Settings left in place.')
    if ENTRY.exists() or ENTRY.is_symlink():
        if not managed():
            raise RuntimeError('Snip launcher changed. Leaving it alone.')
        ENTRY.unlink()
        try:
            refresh()
        finally:
            # On some builds the registry is refreshed asynchronously.
            try:
                if launch_keys(api, SNIP):
                    api.unregister(SNIP, '_launch')
            finally:
                set_standard(api, before['codes'])
    else:
        set_standard(api, before['codes'])
    wait_for(lambda: matches(api, STANDARD) and not persisted(), 'Check the restored Spectacle launch shortcuts.')


def persisted():
    if not (CONFIG/'kglobalshortcutsrc').exists():return False
    text = (CONFIG/'kglobalshortcutsrc').read_text()
    header = '[services][' + STANDARD + ']\n'
    return header in text and '_launch=none' in text.partition(header)[2].split('\n[', 1)[0].splitlines()


def replace_label(expected, new):
    with tempfile.TemporaryDirectory(prefix='.snip-label-', dir=ENTRY.parent) as folder:
        replacement = Path(folder)/'label.desktop'
        replacement.write_text(new)
        subprocess.run(['desktop-file-validate', str(replacement)], check=True, timeout=5)
        if not managed() or ENTRY.read_bytes()!=expected.encode():
            raise RuntimeError('The snip launcher changed. Leaving it alone.')
        replacement.replace(ENTRY)


def update_label(api, name):
    # Rebuilding the service cache alone leaves old names in KGlobalAccel
    # until the next login. Re-register metadata on the same action ID.
    api.doRegister([SNIP, '_launch', name, name])
    rows=api.allActionsForComponent(action(SNIP))
    if not any(list(row)==[SNIP,'_launch',name,name] for row in rows):
        raise RuntimeError('KDE did not load the updated snip label.')


def apply(api, *, region_only=False):
    target = REGION_BODY if region_only else BODY
    label = 'Region snip' if region_only else NAME
    if not region_only:
        if not TOOL.is_file() or TOOL.is_symlink() or not (TOOL.parent/'ion_native.py').is_file():
            raise RuntimeError('Deploy the desktop build before enabling its screenshot toolbar.')
        if any(c in str(TOOL) for c in ('\n','\r','"','\\','$','`','%')):
            raise RuntimeError('Unsupported desktop launcher path.')
    help_text = subprocess.check_output(['/usr/bin/spectacle', '--help'], timeout=6, text=True,
                                        env={**os.environ, 'LC_ALL':'C.UTF-8', 'QT_QPA_PLATFORM':'offscreen'})
    flags = REGION_EXEC.split()[1:]
    if not region_only:
        flags += ['--new-instance', '--fullscreen', '--scaled', '--output', '--nonotify', '--windowundercursor', '--onclick']
    if not all(arg in help_text for arg in flags):
        raise RuntimeError('Spectacle lacks a required capture option.')
    if not DATA.is_absolute() or not (ENTRY.parent.is_dir() and not ENTRY.parent.is_symlink()):
        raise RuntimeError('Check the KDE application directory.')
    if managed() and matches(api, SNIP) and not launch_keys(api, STANDARD) and persisted():
        if BEFORE.is_symlink() or BACKUPS.is_symlink():
            raise RuntimeError('Unexpected backup location.')
        before = json.loads(BEFORE.read_text())
        if (before.get('app'), before.get('action'), before.get('codes')) != (STANDARD, '_launch', sorted(CODES)):
            raise RuntimeError('Invalid shortcut backup.')
        original = ENTRY.read_text()
        original_name = next(line[5:] for line in original.splitlines() if line.startswith('Name='))
        if original != target:
            other = other_bindings(api)
            replace_label(original, target)
            try:
                refresh()
                update_label(api, label)
                wait_for(lambda: matches(api, SNIP) and persisted(), 'Check the snipping shortcuts.')
                if other_bindings(api)!=other or launch_keys(api, STANDARD):
                    raise RuntimeError('Other shortcuts changed during the launcher update.')
            except BaseException:
                replace_label(target, original)
                refresh()
                update_label(api, original_name)
                raise
        elif not any(list(row)==[SNIP,'_launch',label,label] for row in api.allActionsForComponent(action(SNIP))):
            update_label(api, label)
        return
    if (not matches(api, STANDARD) or ENTRY.exists() or ENTRY.is_symlink()
            or api.allActionsForComponent(action(SNIP))):
        raise RuntimeError('Unexpected shortcut or app ownership. No changes made.')
    before = save_before(api)
    with tempfile.NamedTemporaryFile(mode='w', prefix='spectacle-check-', suffix='.desktop',
                                     dir=BACKUPS) as candidate:
        candidate.write(target)
        candidate.flush()
        subprocess.run(['desktop-file-validate', candidate.name], check=True, timeout=5)
    try:
        with tempfile.NamedTemporaryFile(mode='w',prefix='.snip-',dir=ENTRY.parent) as stream:
            stream.write(target)
            stream.flush()
            os.fsync(stream.fileno())
            set_standard(api, [])
            os.link(stream.name, ENTRY)
        refresh()
        wait_for(lambda: matches(api, SNIP) and persisted(), 'KDE did not register both snipping keys.')
        update_label(api, label)
        if other_bindings(api) != before['alternates'] or launch_keys(api, STANDARD):
            raise RuntimeError('Other Spectacle shortcuts changed during setup.')
    except BaseException:
        restore(api)
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', nargs='?', default='status', choices=['status', 'apply', 'region', 'restore'])
    mode = parser.parse_args().mode
    if os.geteuid() == 0:
        parser.error('Run in the current Kubuntu desktop account.')
    os.umask(0o077)
    api = accelerator()
    if mode in ('apply', 'region'):
        apply(api, region_only=mode=='region')
    elif mode == 'restore':
        restore(api)
    for label in KEYS:
        key = QKeySequence(label)[0].toCombined()
        print(label, sorted(owners(api)[key]))
    if managed() and matches(api, SNIP):
        print('Snipping toolbar' if ENTRY.read_text()==BODY else 'Region snip', 'enabled, saved:', persisted())
    elif matches(api, STANDARD) and not ENTRY.exists():
        print('Spectacle default launcher enabled')
    else:
        raise SystemExit('Check screenshot bindings in System Settings.')


if __name__ == '__main__':
    main()
