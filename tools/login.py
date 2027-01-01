#!/usr/bin/python3
"""Install or restore the YRN sign-in themes without touching the running session."""
import argparse
import base64
import configparser
import ctypes
from dataclasses import dataclass
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import struct
import subprocess
import tempfile
import zlib


SOURCE = Path(__file__).absolute().with_suffix('')
GREETER = 'yrn-escapement'
SPLASH = 'org.yrn.signature.login'
ENGINE = 'KSplashQML'
SELECTOR = f'[Theme]\nCurrent={GREETER}\n'.encode()


@dataclass(frozen=True)
class Paths:
    theme: Path
    config: Path
    backup: Path
    system: Path | None = None

    @classmethod
    def greeter(cls, root=Path('/')):
        return cls(root/'usr/share/sddm/themes'/GREETER, root/'etc/sddm.conf.d/90-yrn.conf',
                   root/'var/lib/yrn-login/before.json', root)

    @classmethod
    def splash(cls):
        home = Path.home()
        return cls(Path(os.getenv('XDG_DATA_HOME') or home/'.local/share')/'plasma/look-and-feel'/SPLASH,
                   Path(os.getenv('XDG_CONFIG_HOME') or home/'.config')/'ksplashrc',
                   Path(os.getenv('XDG_STATE_HOME') or home/'.local/state')/'yrn-login/before.json')


def check_path(path):
    if (not path.is_absolute() or '..' in path.parts
            or any(p.is_symlink() for p in (*reversed(path.parents), path))):
        raise RuntimeError(f'Unsafe or linked path {path}')


def check_dir(path, mode=None, *, system=False):
    check_path(path)
    st = path.lstat()
    # Kubuntu uses 0775 with a private primary group for some XDG directories.
    unsafe = 0o022 if system or st.st_gid != os.getegid() else 0o002
    if (not stat.S_ISDIR(st.st_mode) or st.st_uid != os.geteuid() or st.st_mode & unsafe
            or (mode is not None and stat.S_IMODE(st.st_mode) != mode)):
        raise RuntimeError(f'Unexpected directory owner or permissions on {path}')


def read_file(path, *, managed=False, mode=None):
    check_path(path)
    st = path.lstat()
    if (not stat.S_ISREG(st.st_mode) or st.st_nlink != 1
            or (managed and (st.st_uid != os.geteuid() or st.st_mode & 0o7022))
            or (mode is not None and stat.S_IMODE(st.st_mode) != mode)):
        raise RuntimeError(f'Unexpected file type, owner or permissions on {path}')
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), 'rb') as f:
        if not os.path.samestat(st, os.fstat(f.fileno())):
            raise RuntimeError(f'File changed while opening {path}')
        return f.read(), st


def digest(data):
    return hashlib.sha256(data).hexdigest()


def checksum(record):
    return digest(json.dumps(record, sort_keys=True).encode())


def image(data, mode, owner=None):
    return dict(content=base64.b64encode(data).decode(), sha256=digest(data), mode=mode,
                uid=owner.st_uid if owner else os.geteuid(), gid=owner.st_gid if owner else os.getegid())


def updated(entry, data):
    return dict(entry, content=base64.b64encode(data).decode(), sha256=digest(data))


def snapshot(path, *, managed=True):
    try:
        data, st = read_file(path, managed=managed)
    except FileNotFoundError:
        return None
    return image(data, stat.S_IMODE(st.st_mode), st)


def content(entry):
    if entry is None:
        return b''
    data = base64.b64decode(entry['content'], validate=True)
    if digest(data) != entry['sha256']:
        raise RuntimeError('Damaged settings backup.')
    return data


def sync_dir(path):
    fd = os.open(path, os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def save(path, data, mode, gid=None):
    with path.open('xb') as f:
        f.write(data)
        f.flush()
        if gid is not None and os.fstat(f.fileno()).st_gid != gid:
            os.fchown(f.fileno(), -1, gid)
        os.fchmod(f.fileno(), mode)
        os.fsync(f.fileno())


def rename(source, dest, *, exchange=False):
    """Linux renameat2. Never silently replace a file that appeared while staging."""
    move = ctypes.CDLL(None, use_errno=True).renameat2
    at_fdcwd, noreplace, swap = -100, 1, 2
    if move(at_fdcwd, os.fsencode(source), at_fdcwd, os.fsencode(dest), swap if exchange else noreplace):
        err = ctypes.get_errno()
        raise OSError(err, os.strerror(err), str(dest))


class SettingsConflict(RuntimeError):
    """A displaced file needs manual recovery. Leave the backup and theme intact."""


def matches_file(path, expected, data):
    try:
        return expected is not None and os.path.samestat(path.lstat(), expected) and snapshot(path) == data
    except (OSError, RuntimeError):
        return False


def replace(path, before, after, *, inode=None, prepared=None):
    """Publish all settings together. A racing writer's displaced file must match too."""
    check_dir(path.parent)
    stage = Path(tempfile.mkdtemp(dir=path.parent, prefix='.yrn-'))
    draft = stage/'settings'
    discard = None
    try:
        if prepared is not None:
            rename(prepared, draft)
        elif after is not None:
            save(draft, content(after), after['mode'], after['gid'])
        original = path.lstat() if before is not None else None
        if snapshot(path) != before:
            raise RuntimeError(f'Settings changed while staging {path}')
        if before is None:
            rename(draft, path)
        else:
            # A signal can interrupt renameat2 after the kernel has moved the
            # files. Only the verified draft is disposable until we commit.
            discard = (draft.lstat() if after is not None else None, after)
            try:
                rename(path, draft, exchange=after is not None)
                if not matches_file(draft, original, before) or (inode is not None and original.st_ino != inode):
                    raise RuntimeError(f'Settings changed while publishing {path}')
            except BaseException:
                if (os.path.lexists(draft) and not matches_file(draft, *discard)
                        and (after is None or matches_file(path, *discard))):
                    rename(draft, path, exchange=after is not None)
                    sync_dir(path.parent)
                raise
            discard = (original, before)
        sync_dir(path.parent)
    finally:
        # A second writer may also have raced the compensating exchange.
        if discard and os.path.lexists(draft) and not matches_file(draft, *discard):
            raise SettingsConflict(f'Concurrent change to {path}. Displaced file saved at {draft}. '
                                   'Review both paths before retrying.')
        draft.unlink(missing_ok=True)
        stage.rmdir()


def valid_png(data):
    """Validate our noninterlaced 8-bit artwork without running Qt in the installer."""
    if not data.startswith(b'\x89PNG\r\n\x1a\n\0\0\0\rIHDR') or len(data) < 45:
        return False
    width, height, depth, color, compression, method, interlace = struct.unpack('>IIBBBBB', data[16:29])
    channels = {0: 1, 2: 3, 4: 2, 6: 4}.get(color)
    if (depth != 8 or not channels or compression or method or interlace
            or not 0 < width * height <= 16_777_216):
        return False
    pos = 8
    compressed = bytearray()
    while pos + 12 <= len(data):
        size, kind = struct.unpack_from('>I4s', data, pos)
        end = pos + 8 + size
        if end + 4 > len(data) or zlib.crc32(data[pos+4:end]) != int.from_bytes(data[end:end+4]):
            return False
        if kind == b'IDAT':
            compressed.extend(data[pos+8:end])
        elif kind == b'IEND':
            if size or end + 4 != len(data):
                return False
            break
        elif pos != 8 and not kind[0] & 32:
            return False
        pos = end + 4
    else:
        return False
    stride = width * channels + 1
    stream = zlib.decompressobj()
    try:
        rows = stream.decompress(compressed, height * stride + 1)
    except zlib.error:
        return False
    return (stream.eof and not stream.unused_data and len(rows) == height * stride
            and all(f < 5 for f in rows[::stride]))


def package(system, source):
    """Only ship runtime files. No mock models or repository helpers in either theme."""
    prefix = '' if system else 'contents/splash/'
    metadata = 'metadata.desktop' if system else 'metadata.json'
    entry = 'Main.qml' if system else 'Splash.qml'
    files = {metadata: read_file(source/metadata)[0]}
    for name in (entry, 'Dial.qml'):
        files[prefix+name] = read_file(source/name)[0]
    check_path(source/'assets')
    for path in sorted((source/'assets').glob('*.png')):
        data = read_file(path)[0]
        if not valid_png(data):
            raise RuntimeError(f'Invalid PNG {path}')
        files[prefix+'assets/'+path.name] = data
    if len(files) == 3 or not all(data.strip() for data in files.values()):
        raise RuntimeError('Incomplete theme source.')
    for qml in (files[prefix+entry], files[prefix+'Dial.qml']):
        for name in re.findall(r'assets/[\w.-]+\.png', qml.decode()):
            if prefix+name not in files:
                raise RuntimeError(f'Missing artwork {name}')
    if system:
        info = configparser.ConfigParser(interpolation=None)
        info.read_string(files[metadata].decode())
        group = info['SddmGreeterTheme']
        if (group['QtVersion'], group['Theme-API'], group['MainScript']) != ('6', '2.0', entry):
            raise RuntimeError('Invalid Qt 6 SDDM metadata.')
    else:
        info = json.loads(files[metadata])
        if info['KPackageStructure'] != 'Plasma/LookAndFeel' or info['KPlugin']['Id'] != SPLASH:
            raise RuntimeError('Invalid splash metadata.')
    return files


def manifest(folder, system, prefix=''):
    result = {}
    check_dir(folder, 0o755 if system else 0o700)
    for file in folder.iterdir():
        check_path(file)
        if file.is_dir():
            result.update(manifest(file, system, prefix+file.name+'/'))
        else:
            data, _ = read_file(file, managed=True, mode=0o644 if system else 0o600)
            result[prefix+file.name] = digest(data)
    if not result:
        raise RuntimeError(f'Unexpected empty directory {folder}')
    return result


def check_theme(folder, system, record):
    # Never adopt a replacement tree just because its bytes happen to match.
    if folder.lstat().st_ino != record['inode'] or manifest(folder, system) != record['files']:
        raise RuntimeError('Installed theme changed. Keeping the theme and backup.')


def sddm_defaults(paths, *, restoring=False):
    """Check drop-ins in SDDM order. /etc/sddm.conf is read last."""
    etc = paths.system/'etc/sddm.conf'
    originals = {}
    for directory in (paths.system/'usr/lib/sddm/sddm.conf.d', paths.config.parent):
        check_path(directory)
        if directory.exists():
            check_dir(directory, system=True)
            for path in sorted(directory.iterdir(), key=lambda p: p.name.casefold()):
                if path != paths.config and path.name.casefold().endswith('.conf'):
                    originals[str(path)] = snapshot(path)
    originals[str(etc)] = snapshot(etc)
    for name, old in originals.items():
        settings = configparser.ConfigParser(interpolation=None, strict=False,
                                             inline_comment_prefixes=('#', ';'))
        settings.read_string('\n'.join(line.strip() for line in content(old).decode('utf-8-sig').splitlines()))
        for section in settings.sections():
            if section.strip().casefold() != 'theme':
                continue
            theme = settings[section]
            path = Path(name)
            later = path == etc or (path.parent == paths.config.parent
                                    and path.name.casefold() >= paths.config.name)
            if theme.get('current') == GREETER:
                raise RuntimeError(f'Theme already selected by {path}')
            if not restoring and ((later and 'current' in theme)
                                  or theme.get('themedir', '/usr/share/sddm/themes').rstrip('/')
                                  != '/usr/share/sddm/themes'):
                raise RuntimeError(f'Conflicting SDDM theme setting in {path}')
    return originals


def splash_lines(data, updates=None):
    """Edit only plain KSplash keys. Keep comments, ordering and unrelated bytes intact."""
    lines = data.decode().splitlines(keepends=True)
    keys = {}
    group = None
    active = False
    for i, line in enumerate(lines):
        raw = line.strip().partition('=')[0].strip()
        name = re.sub(r'\\x([0-9a-fA-F]{2})', lambda m: chr(int(m[1], 16)), raw)
        if name.startswith('['):
            active = name.startswith('[KSplash]')
            if name.startswith('[$') or (active and (raw != '[KSplash]' or group is not None)):
                raise RuntimeError('Unsupported KSplash group flags or duplicate section.')
            if active:
                group = i
        elif active and name.partition('[')[0].strip() in ('Engine', 'Theme'):
            if raw not in ('Engine', 'Theme') or raw in keys or '=' not in line:
                raise RuntimeError('Unsupported KSplash flags, translation or duplicate key.')
            keys[raw] = i
    if updates is None:
        return {key: lines[i] for key, i in keys.items()}
    missing = []
    for key, value in updates.items():
        if key in keys:
            if value and not value.endswith('\n') and keys[key]+1 < len(lines):
                value += '\n'
            lines[keys[key]] = value or ''
        elif value is not None:
            missing.append(value)
    if missing:
        if group is None:
            if lines and not lines[-1].endswith('\n'):
                lines.append('\n')
            group = len(lines)
            lines.append('[KSplash]\n')
        if not lines[group].endswith('\n'):
            lines[group] += '\n'
        lines[group+1:group+1] = missing
    return ''.join(lines).encode()


def effective(key):
    return subprocess.check_output(['/usr/bin/kreadconfig6', '--file', 'ksplashrc', '--group',
                                    'KSplash', '--key', key], text=True, timeout=5).removesuffix('\n')


def proposal(paths):
    before = snapshot(paths.config)
    if paths.system:
        if before is not None:
            raise RuntimeError(f'Unmanaged selector already exists at {paths.config}')
        return dict(before=None, after=image(SELECTOR, 0o644), defaults=sddm_defaults(paths))
    for folder in (os.getenv('XDG_CONFIG_DIRS') or '/etc/xdg').split(os.pathsep):
        if os.path.isabs(folder):
            splash_lines(content(snapshot(Path(folder)/'ksplashrc', managed=False)))
    defaults = {k: effective(k) for k in ('Theme', 'Engine')}
    if defaults['Theme'] == SPLASH:
        raise RuntimeError('YRN splash selected without a backup.')
    updates = {'Theme': f'Theme={SPLASH}\n'}
    if defaults['Engine'] != ENGINE:
        updates['Engine'] = f'Engine={ENGINE}\n'
    data = splash_lines(content(before), updates)
    after = updated(before, data) if before else image(data, 0o600)
    return dict(before=before, after=after, defaults=defaults, keys=list(updates))


def verify(paths, record):
    current = snapshot(paths.config)
    if current == record['after'] and paths.config.lstat().st_ino != record['selector_inode']:
        raise RuntimeError('The installed selector was replaced.')
    if paths.system:
        if current != record['after']:
            raise RuntimeError('SDDM selector changed.')
        sddm_defaults(paths)
    else:
        live, expected = splash_lines(content(current)), splash_lines(content(record['after']))
        if (any(live.get(k) != expected[k] for k in record['keys'])
                or effective('Theme') != SPLASH or effective('Engine') != ENGINE):
            raise RuntimeError('KSplash settings changed.')
    check_theme(paths.theme, paths.system, record)


def check_deselected(paths):
    if paths.system:
        sddm_defaults(paths, restoring=True)
        # The drop-in scan skips our selector. A simultaneous editor save can
        # recreate it even after the original file was successfully removed.
        if snapshot(paths.config) is not None:
            raise RuntimeError('SDDM selector reappeared. Keeping the selector, theme and backup.')
    elif effective('Theme') == SPLASH:
        raise RuntimeError('Splash still selected. Keeping the theme and backup.')


def restore(paths, record, backup):
    """Deselect first. Leave conflicting edits and the backup for manual recovery."""
    before, after = record['before'], record['after']
    current = snapshot(paths.config)
    if current != before:
        if current == after:
            if paths.config.lstat().st_ino != record['selector_inode']:
                raise RuntimeError('The installed selector was replaced. Keeping the selector and backup.')
            replace(paths.config, current, before, inode=record['selector_inode'])
        elif paths.system:
            raise RuntimeError('SDDM selector changed. Keeping the selector and backup.')
        else:
            old, installed, live = (splash_lines(content(x)) for x in (before, after, current))
            if any(live.get(k) not in (old.get(k), installed.get(k)) for k in record['keys']):
                raise RuntimeError('KSplash settings changed. Keeping the settings and backup.')
            updates = {k: old.get(k) for k in record['keys'] if live.get(k) != old.get(k)}
            if updates:
                if live.get('Theme') != installed['Theme']:
                    raise RuntimeError('KSplash selection changed. Keeping the settings and backup.')
                data = splash_lines(content(current), updates)
                replace(paths.config, current, updated(current, data))
    check_deselected(paths)
    check_path(paths.theme)
    if paths.theme.exists():
        check_theme(paths.theme, paths.system, record)
        stage = Path(tempfile.mkdtemp(dir=paths.theme.parent, prefix='.yrn-'))
        removed = stage/'theme'
        try:
            try:
                rename(paths.theme, removed)
                check_theme(removed, paths.system, record)
                check_deselected(paths)
            except BaseException:
                if os.path.lexists(removed):
                    rename(removed, paths.theme)
                raise
        finally:
            if not os.path.lexists(removed):
                stage.rmdir()
        shutil.rmtree(stage)
        sync_dir(paths.theme.parent)
    replace(paths.backup, backup, None)


def publish(paths, files, record, stage):
    for name, contents in files.items():
        dest = stage/name
        dest.parent.mkdir(parents=True, exist_ok=True)
        save(dest, contents, 0o644 if paths.system else 0o600)
    for directory, _, _ in stage.walk(top_down=False):
        directory.chmod(0o755 if paths.system else 0o700)
        sync_dir(directory)
    check_theme(stage, paths.system, record)
    rename(stage, paths.theme)


def install(paths, files, record):
    if paths.theme.exists():
        raise RuntimeError(f'Unmanaged theme already exists at {paths.theme}')
    settings = proposal(paths)
    with (tempfile.TemporaryDirectory(dir=paths.theme.parent, prefix='.yrn-') as tmp,
          tempfile.TemporaryDirectory(dir=paths.config.parent, prefix='.yrn-') as config_tmp):
        stage = Path(tmp)/'theme'
        stage.mkdir(mode=0o700)
        record.update(settings, inode=stage.stat().st_ino)
        selector = Path(config_tmp)/'selector'
        save(selector, content(settings['after']), settings['after']['mode'], settings['after']['gid'])
        record['selector_inode'] = selector.stat().st_ino
        payload = dict(record, checksum=checksum(record))
        backup = image(json.dumps(payload, sort_keys=True, indent=2).encode(), 0o400)
        replace(paths.backup, None, backup)
        print('Backup', paths.backup, flush=True)
        try:
            publish(paths, files, record, stage)
        except BaseException:
            if stage.exists():
                replace(paths.backup, backup, None)
            raise
        try:
            sync_dir(paths.theme.parent)
            if proposal(paths) != settings:
                raise RuntimeError('Settings changed during installation.')
            replace(paths.config, settings['before'], settings['after'], prepared=selector)
            verify(paths, record)
        except SettingsConflict:
            raise
        except BaseException:
            # A failed exchange or NOREPLACE may mean another writer won.
            # Never undo their edits, even if their selected values match ours.
            current = snapshot(paths.config)
            if (current != settings['before'] and
                    (current is None or paths.config.lstat().st_ino != record['selector_inode'])):
                raise RuntimeError('Concurrent settings change. Keeping the settings and backup.')
            restore(paths, record, backup)
            raise


def check_absent(paths):
    if paths.theme.exists() or (paths.config.exists() if paths.system else effective('Theme') == SPLASH):
        raise RuntimeError(f'Missing backup {paths.backup}. Nothing restored.')


def run(paths, action, source=SOURCE):
    for path in (paths.theme, paths.backup, paths.config):
        check_path(path)
        if paths.system:
            for parent in path.parents:
                if parent == paths.system:
                    break
                if parent.exists():
                    check_dir(parent, system=True)
                    if path == paths.theme and parent.stat().st_mode & 0o005 != 0o005:
                        raise RuntimeError(f'SDDM cannot read {parent}')
    state = paths.backup.parent
    if action == 'apply':
        if paths.system and not paths.config.parent.is_dir():
            raise RuntimeError(f'The system SDDM configuration directory must exist at {paths.config.parent}')
        state.mkdir(mode=0o700, parents=not paths.system, exist_ok=True)
        if not paths.system:
            for path in (paths.config.parent, paths.theme.parent):
                path.mkdir(mode=0o700, parents=True, exist_ok=True)
    if action == 'restore' and not state.exists():
        return check_absent(paths)
    check_dir(state, 0o700)
    fd = os.open(state, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        ident = dict(theme=str(paths.theme), config=str(paths.config), version=1)
        backup = snapshot(paths.backup)
        if backup is None and action == 'restore':
            return check_absent(paths)
        for parent in (paths.theme.parent, paths.config.parent):
            if action != 'restore' or parent.exists():
                check_dir(parent)
        if action == 'apply':
            files = package(paths.system, source)
            expected = {k: digest(v) for k, v in files.items()}
            if not backup:
                return install(paths, files, dict(ident, files=expected))
        if not backup or backup['mode'] != 0o400:
            raise RuntimeError('Missing or insecure theme backup.')
        record = json.loads(content(backup))
        if not isinstance(record, dict) or record.pop('checksum', None) != checksum(record):
            raise RuntimeError('Damaged theme backup.')
        if any(record.get(k) != v for k, v in ident.items()):
            raise RuntimeError('Backup belongs to another installation.')
        if action == 'restore':
            return restore(paths, record, backup)
        verify(paths, record)
        if action == 'apply' and record['files'] != expected:
            raise RuntimeError('Restore the existing theme before upgrading.')
    finally:
        os.close(fd)


def main():
    parser = argparse.ArgumentParser(description=__doc__, epilog=(
        'Greeter installation requires existing /etc/sddm.conf.d and /usr/share/sddm/themes directories.'))
    parser.add_argument('mode', choices=[f'{action}-{kind}' for action in ('apply', 'verify', 'restore')
                                        for kind in ('splash', 'greeter')])
    mode = parser.parse_args().mode
    action, kind = mode.split('-')
    if (kind == 'greeter') != (os.geteuid() == 0):
        parser.error('Run greeter commands as root and splash commands as the regular desktop user.')
    os.umask(0o077)
    try:
        run(Paths.greeter() if kind == 'greeter' else Paths.splash(), action)
    except (OSError, RuntimeError, ValueError, KeyError, configparser.Error, subprocess.SubprocessError) as exc:
        parser.exit(1, f'{mode} failed: {exc}\n')
    print(mode, 'OK')


if __name__ == '__main__':
    main()
