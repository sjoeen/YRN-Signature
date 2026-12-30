#!/usr/bin/python3
"""Install, verify or remove Orbit appearance defaults for fresh Flatpak profiles."""
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile

SOURCE = Path(__file__).resolve().parent
HOME = Path.home()
CODE = 'com.visualstudio.code'
TEAMS = 'com.github.IsmaelMartinez.teams_for_linux'
OBSIDIAN = 'md.obsidian.Obsidian'
STATE = HOME / '.local/state/yrn-orbit-packages/installed.json'


def require(condition, message):
    if not condition:
        raise ValueError(message)


def encode(obj):
    return (json.dumps(obj, indent=2) + '\n').encode()


def parse(data):
    def distinct(pairs):
        result = dict(pairs)
        require(len(result) == len(pairs), 'Duplicate JSON key. File left in place.')
        return result
    def invalid(value):
        raise ValueError('Unexpected JSON constant. File left in place.')
    obj = json.loads(data, object_pairs_hook=distinct, parse_constant=invalid)
    require(isinstance(obj, dict), 'Expected a settings object.')
    return obj


def assets():
    """Use only the app's user settings and documented local theme folder."""
    base = HOME / '.var/app'
    teams = base / TEAMS / 'config/teams-for-linux'
    theme = teams / 'themes/yrn-orbit'
    settings = parse((SOURCE / 'vscode.json').read_bytes())
    require(set(settings) == {'window.titleBarStyle', 'workbench.colorTheme', 'workbench.colorCustomizations'}
            and settings['window.titleBarStyle'] == 'native'
            and settings['workbench.colorTheme'] == 'Dark 2026', 'Unexpected Code preferences.')
    custom = settings['workbench.colorCustomizations']
    require(set(custom) == {'[Dark 2026]'} and
            all(re.fullmatch(r'#[a-f0-9]{6}(?:[a-f0-9]{2})?', value)
                for value in custom['[Dark 2026]'].values()), 'Invalid Code palette.')
    css = (SOURCE / 'teams.css').read_bytes()
    require(not re.search(rb'url\s*\(|@import|javascript:|https?:|data:', css, re.I),
            'Expected a local Teams palette.')
    return {
        base / CODE / 'config/Code/User/settings.json': encode(settings),
        theme / 'theme.css': css,
        theme / 'theme.json': encode({'id': 'yrn-orbit', 'name': 'YRN Orbit', 'css': 'theme.css'}),
        teams / 'config.json': encode({'appearance': {'cssName': 'custom:yrn-orbit'},
                                       'window': {'frame': True, 'titleBar': 'system'}}),
        base / OBSIDIAN / 'config/obsidian/obsidian.json': encode({'frame': 'native'}),
    }


def safe(path):
    require(path.is_relative_to(HOME) and '..' not in path.parts, 'Unexpected path.')
    for item in (path, *path.parents):
        if item == HOME:
            break
        require(not item.is_symlink(), 'Refusing a linked path.')
        if item.exists():
            info = item.stat()
            require(info.st_uid == os.getuid(), 'Unexpected owner.')
            if item == path:
                require(item.is_file() and info.st_nlink == 1 and info.st_size <= 4194304,
                        'Unexpected file type or size.')
            else:
                require(item.is_dir(), 'Expected a directory.')


def put(path, data, before=None):
    """Atomic creation with no clobber, or guarded replacement on restoration."""
    safe(path)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as file:
        temp = Path(file.name)
        try:
            file.write(data)
            file.flush()
            os.fsync(file.fileno())
            safe(path)
            if before is None:
                os.link(temp, path)
            else:
                require(path.read_bytes() == before, 'Settings changed. Quit the app and retry.')
                temp.chmod(path.stat().st_mode & 0o777)
                os.replace(temp, path)
        finally:
            temp.unlink(missing_ok=True)


def manifest(rows):
    return {str(path.relative_to(HOME)): hashlib.sha256(data).hexdigest()
            for path, data in rows.items()}


def fresh(rows):
    for app in (CODE, TEAMS, OBSIDIAN):
        app_dir = HOME / '.local/share/flatpak/app' / app / 'current/active/files'
        require(app_dir.is_dir(), 'Missing user Flatpak ' + app)
    for path in rows:
        safe(path)
        require(not path.exists(), 'Existing profile or theme. Left untouched at ' + str(path))
    print('Ready for fresh Code, Teams and Obsidian settings.')


def contains(current, wanted):
    if isinstance(wanted, dict):
        return isinstance(current, dict) and all(
            key in current and contains(current[key], value) for key, value in wanted.items())
    return type(current) is type(wanted) and current == wanted


def subtract(current, installed):
    """Remove only unchanged settings we created. Keep later user preferences."""
    for key, value in installed.items():
        if key not in current:
            continue
        if contains(current[key], value) and current[key] == value:
            del current[key]
        elif isinstance(value, dict) and isinstance(current[key], dict):
            subtract(current[key], value)


def original(rows):
    safe(STATE)
    require(STATE.is_file() and parse(STATE.read_bytes()) == manifest(rows),
            'Missing install record or different version. Use the original installer.')
    for path in rows:
        safe(path)


def verify(rows):
    original(rows)
    for path, target in rows.items():
        require(path.is_file(), 'Missing ' + path.name)
        current = path.read_bytes()
        if path.name in ('theme.json', 'theme.css'):
            ok = current == target
        else:
            ok = contains(parse(current), parse(target))
        require(ok, 'Changed appearance settings in ' + path.name)
    print('Verified Code colors and native frame, Teams theme and system frame, Obsidian native frame.')


def restore(rows):
    safe(STATE)
    if not STATE.exists():
        return
    original(rows)
    pending = []
    for path, data in reversed(rows.items()):
        if not path.exists():
            continue
        before = path.read_bytes()
        if before == data:
            after = None
        else:
            require(path.name not in ('theme.json', 'theme.css'),
                    'Modified Teams theme. Keep a copy of your changes before restoring.')
            obj = parse(before)
            subtract(obj, parse(data))
            if obj == parse(before):
                continue
            after = encode(obj) if obj else None
        pending.append((path, before, after))
    for path, before, after in pending:
        if after is None:
            safe(path)
            require(path.read_bytes() == before, 'Settings changed. Quit the app and retry.')
            path.unlink()
        else:
            put(path, after, before)
    STATE.unlink()
    print('Removed managed appearance defaults and kept other settings.')


def apply(rows):
    safe(STATE)
    if STATE.exists():
        return verify(rows)
    fresh(rows)
    put(STATE, encode(manifest(rows)))
    made = []
    try:
        for path, data in rows.items():
            put(path, data)
            made.append(path)
        verify(rows)
    except BaseException:
        for path in reversed(made):
            safe(path)
            require(path.read_bytes() == rows[path], 'Settings changed during rollback.')
            path.unlink()
        STATE.unlink()
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('check', 'apply', 'verify', 'restore'))
    args = parser.parse_args()
    require(os.geteuid() != 0, 'Run as your normal desktop user.')
    os.umask(0o077)
    rows = assets()
    safe(STATE)
    if args.action == 'check':
        return verify(rows) if STATE.exists() else fresh(rows)
    if args.action == 'restore' and not STATE.exists():
        return
    if args.action == 'apply':
        STATE.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with_lock = os.open(STATE.parent, os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY)
    try:
        fcntl.flock(with_lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        {'verify': verify, 'apply': apply, 'restore': restore}[args.action](rows)
    finally:
        os.close(with_lock)


if __name__ == '__main__':
    try:
        main()
    except json.JSONDecodeError:
        raise SystemExit('Settings use comments or invalid JSON. No automatic rewrite attempted.')
    except (ValueError, OSError) as error:
        raise SystemExit(str(error))
