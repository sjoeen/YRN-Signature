#!/usr/bin/python3
"""Install just the wallpaper for Plasma's native lock screen, or restore it."""
import argparse
from contextlib import ExitStack
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
from urllib.parse import unquote_to_bytes, urlsplit
import uuid

HOME = Path.home()
SOURCE = Path(__file__).resolve().with_suffix('.png')
CONFIG = Path(os.getenv('XDG_CONFIG_HOME') or HOME/'.config')/'kscreenlockerrc'
STATE = Path(os.getenv('XDG_STATE_HOME') or HOME/'.local/state')/'yrn-lockscreen'
BACKUP = STATE/'before.json'
IMAGE = Path(os.getenv('XDG_DATA_HOME') or HOME/'.local/share')/'yrn-lockscreen'/'lockscreen.png'
# A static image applies to both color schemes. PreviewImage is a temporary
# KCM value which Plasma resets on load. Leave the clock and Daemon untouched.
TARGET = {'Image': IMAGE.as_uri(), 'FillMode': '2', 'WallpaperPlugin': 'org.kde.image'}
IMAGE_GROUP = ('Greeter', 'Wallpaper', 'org.kde.image', 'General')
GROUPS = {'Image': IMAGE_GROUP, 'FillMode': IMAGE_GROUP, 'WallpaperPlugin': ('Greeter',)}
MISSING = uuid.uuid4().hex


def check_config():
    """A string backup cannot represent KConfig flags or locale-specific values."""
    headers = {key: ''.join(f'[{name}]' for name in names) for key, names in GROUPS.items()}
    roots = (os.getenv('XDG_CONFIG_DIRS') or '/etc/xdg').split(os.pathsep)
    for path in (CONFIG, *(Path(d)/CONFIG.name for d in roots if os.path.isabs(d))):
        if not path.exists():
            continue
        section = ''
        for line in path.read_text(encoding='utf-8').splitlines():
            line = line.strip()
            # KConfig decodes hexadecimal escapes in names and ignores text
            # following the last consecutive group name on a header line.
            name = re.sub(r'\\x([0-9a-fA-F]{2})', lambda m: chr(int(m[1], 16)),
                          line.partition('=')[0])
            if name.startswith('['):
                header = re.match(r'(?:\[[^]]*\])+', name)
                if not header:
                    raise RuntimeError('Malformed lock screen group.')
                # KConfig joins nested groups with byte 0x1d. An escaped
                # separator in a single group name addresses the same keys.
                section, flags, _ = header[0].replace('\x1d', '][').partition('[$')
                # [$i] can lock the whole file, a parent group or the target group.
                if flags and any(header.startswith(section) for header in headers.values()):
                    raise RuntimeError('Unsupported lock screen group flags.')
            else:
                key, suffix, _ = name.partition('[')
                if suffix and headers.get(key.strip()) == section:
                    raise RuntimeError('Unsupported lock screen key flags or translation.')


def config_args(key, *, effective=False):
    groups = []
    for group in GROUPS[key]:
        groups.extend(['--group', group])
    # An absolute path isolates local overrides. A basename includes vendor policy.
    return ['--file', CONFIG.name if effective else str(CONFIG), *groups, '--key', key]


def read(key, *, effective=False):
    value = subprocess.check_output(['/usr/bin/kreadconfig6', *config_args(key, effective=effective),
                                     '--default', MISSING], text=True, timeout=5).removesuffix('\n')
    return None if value == MISSING else value


def write(key, value):
    args = ['--delete', ''] if value is None else ['--', value]
    subprocess.run(['/usr/bin/kwriteconfig6', '--notify', *config_args(key), *args], check=True, timeout=5)
    if read(key) != value:
        raise RuntimeError('Plasma did not save ' + key)


def sync_directory(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def ensure_directory(path):
    if not path.exists():
        ensure_directory(path.parent)
        path.mkdir(mode=0o700, exist_ok=True)
        sync_directory(path.parent)


def create(path, data):
    """Publish a complete file only if nothing already owns the destination."""
    with tempfile.NamedTemporaryFile(dir=path.parent) as draft:
        draft.write(data)
        draft.flush()
        os.fchmod(draft.fileno(), 0o400)
        os.fsync(draft.fileno())
        os.link(draft.name, path)
    sync_directory(path.parent)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def finish_removal(path, staged):
    """Put back a file if we failed before committing its deletion."""
    try:
        if os.path.lexists(staged):
            # Never overwrite a second edit made while checking the first one.
            try:
                os.link(staged, path, follow_symlinks=False)
            except OSError as exc:
                raise RuntimeError(f'Could not put {path} back. Kept it at {staged}.') from exc
            staged.unlink()
    finally:
        if not os.path.lexists(staged):
            staged.parent.rmdir()
        sync_directory(path.parent)


def remove_managed(*files, confirm=None):
    moved = []
    with ExitStack() as stack:
        for path, signature, expected in files:
            staged = Path(tempfile.mkdtemp(dir=path.parent))/path.name
            stack.callback(finish_removal, path, staged)
            path.rename(staged)
            sync_directory(path.parent)
            info = staged.lstat()
            if (not os.path.samestat(info, expected)
                    or staged.is_symlink() or not staged.is_file() or digest(staged.read_bytes()) != signature):
                raise RuntimeError(f'Changed during restoration. Keeping {path} and the backup.')
            moved.append((path, staged, info))
        if confirm:
            confirm()
        for path, staged, info in moved:
            current = staged.lstat()
            if (os.path.lexists(path) or not os.path.samestat(info, current)
                    or info.st_ctime_ns != current.st_ctime_ns):
                raise RuntimeError(f'Changed during restoration. Keeping {path} and the backup.')
        # Commit in the caller's order. A failure deleting the image must
        # leave its backup available, even if the unlink already took effect.
        for _, staged, _ in moved:
            staged.unlink()


def selects_image(value):
    """Plasma can store a local path or a file URL, optionally with a fragment."""
    if not value:
        return False
    if value.lower().startswith('file:'):
        url = urlsplit(value)
        if url.netloc.casefold() not in ('', 'localhost'):
            return False
        value = os.fsdecode(unquote_to_bytes(url.path))
    return os.path.isabs(value) and Path(value).resolve() == IMAGE.resolve()


def referenced():
    return selects_image(read('Image')) or selects_image(read('Image', effective=True))


def original(data):
    record = json.loads(data)
    if record.get('config') != str(CONFIG):
        raise RuntimeError('Lock screen backup does not match this configuration path.')
    old = record['values']
    if (record['image'] != TARGET['Image'] or old.keys() != TARGET.keys()
            or not all(v is None or isinstance(v, str) for v in old.values())):
        raise RuntimeError('Invalid lock screen backup.')
    return old, record['digest']


def verify():
    _, signature = original(BACKUP.read_bytes())
    if not IMAGE.is_file() or digest(IMAGE.read_bytes()) != signature:
        raise RuntimeError('Missing or edited lock screen image.')
    for key, value in TARGET.items():
        if read(key) != value or read(key, effective=True) != value:
            raise RuntimeError('Lock screen setting changed: ' + key)
    return signature


def restore():
    if not BACKUP.exists():
        if IMAGE.exists() or referenced():
            raise RuntimeError('Missing lock screen backup. Nothing restored.')
        return
    backup_stat = BACKUP.lstat()
    backup = BACKUP.read_bytes()
    old, signature = original(backup)
    image_stat = IMAGE.lstat() if IMAGE.exists() else None
    if image_stat and digest(IMAGE.read_bytes()) != signature:
        raise RuntimeError('The installed image was edited. Keeping your changes and backup.')
    if any(read(k) not in (old[k], v) for k, v in TARGET.items()):
        raise RuntimeError('Lock screen settings changed. Keeping your changes and backup.')
    for key in reversed(TARGET):
        if read(key) == TARGET[key] and old[key] != TARGET[key]:
            write(key, old[key])
    def confirm_restored():
        check_config()
        if any(read(k) != v for k, v in old.items()):
            raise RuntimeError('Incomplete restoration. Backup kept.')
        if referenced():
            raise RuntimeError('The wallpaper is still selected. Keeping the image and backup.')
        if not image_stat and os.path.lexists(IMAGE):
            raise RuntimeError('Image appeared during restoration. Keeping the image and backup.')

    confirm_restored()
    if BACKUP.read_bytes() != backup:
        raise RuntimeError('Lock screen files changed during restoration. Keeping the backup.')
    # Persist the restored settings before removing the image, then the backup.
    if CONFIG.exists():
        with CONFIG.open('rb') as f:
            os.fsync(f.fileno())
    if CONFIG.parent.exists():
        sync_directory(CONFIG.parent)
    # A settings editor can select the image again during fsync or either
    # rename. Verify local and inherited settings again while both moves can
    # still be reversed, before deleting either file.
    files = [(IMAGE, signature, image_stat)] if image_stat else []
    files.append((BACKUP, digest(backup), backup_stat))
    remove_managed(*files, confirm=confirm_restored)


def apply():
    from PyQt6.QtGui import QImage
    data = SOURCE.read_bytes()
    if QImage.fromData(data, 'PNG').isNull():
        raise RuntimeError('Invalid lock screen image.')
    if BACKUP.exists():
        if verify() != digest(data):
            raise RuntimeError('Restore the previous wallpaper before installing a different one.')
        return
    if IMAGE.exists():
        raise RuntimeError('An unmanaged image already exists.')
    ensure_directory(IMAGE.parent)
    ensure_directory(CONFIG.parent)
    old = {k: read(k) for k in TARGET}
    if selects_image(old['Image']) or selects_image(read('Image', effective=True)):
        raise RuntimeError('This image is already referenced without a backup.')
    record = {'values': old, 'digest': digest(data), 'image': TARGET['Image'], 'config': str(CONFIG)}
    backup = json.dumps(record).encode()
    create(BACKUP, backup)
    backup_stat = BACKUP.lstat()
    try:
        create(IMAGE, data)
    except BaseException as exc:
        # If publication succeeded but the sync failed, restore still needs the record.
        if isinstance(exc, FileExistsError) or not IMAGE.exists():
            remove_managed((BACKUP, digest(backup), backup_stat))
        raise
    try:
        for key, value in TARGET.items():
            if read(key) != old[key]:
                raise RuntimeError('Lock screen settings changed during installation.')
            if value != old[key]:
                write(key, value)
        verify()
    except BaseException:
        restore()
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=('apply', 'verify', 'restore'))
    mode = parser.parse_args().mode
    if os.geteuid() == 0:
        parser.error('Use your regular desktop account.')
    os.umask(0o077)
    for path in (CONFIG, BACKUP, IMAGE):
        if not path.is_absolute() or any(p.is_symlink() for p in (path, *path.parents)):
            parser.error('Use regular files in local configuration and data directories.')
    ensure_directory(STATE)
    lock = os.open(STATE, os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if mode != 'restore' or BACKUP.exists():
            check_config()
        {'apply': apply, 'verify': verify, 'restore': restore}[mode]()
    finally:
        os.close(lock)
    print('Lock screen wallpaper', mode, 'OK')
    if BACKUP.exists():
        print('Backup', BACKUP)


if __name__ == '__main__':
    main()
