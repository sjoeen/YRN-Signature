"""Start the user's Spotify Flatpak with a version-matched local Orbit palette.

--prepare builds a private application copy, --verify fully checks that copy.
Neither management command starts Spotify. A normal launch falls back to the
unmodified installation if its current release cannot safely be styled.
"""
from contextlib import contextmanager
import fcntl
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
FLATPAK = '/usr/bin/flatpak'
APP = 'com.spotify.Client'
FLAGS = ('--user', '--branch=stable', '--arch=x86_64')
URI = re.compile(r'spotify:(?:[a-zA-Z0-9_-]|//[a-zA-Z0-9_-])[^\s\x00-\x1f\x7f]*')


def release():
    text = subprocess.check_output(
        [FLATPAK, 'info', '--user', '--show-location', APP],
        text=True, timeout=8, stderr=subprocess.DEVNULL).strip()
    path = Path(text)
    if not path.is_absolute() or '\n' in text:
        raise ValueError('No absolute deployment path')
    path = path.resolve(strict=True)
    if path.parts[-4:-1] != (APP, 'x86_64', 'stable'):
        raise ValueError('Unexpected deployment branch')
    return (path / 'files').resolve(strict=True)


def version(source):
    stamp = sha256(b'yrn-spotify-v1\0' + bytes(source))
    for name in ('spotify_theme.py', 'orbit-spotify.css'):
        stamp.update(sha256((HERE / name).read_bytes()).digest())
    return stamp.hexdigest()


def private(path):
    meta = path.lstat()
    if (not stat.S_ISDIR(meta.st_mode) or meta.st_uid != os.getuid()
            or meta.st_mode & 0o077):
        raise ValueError('Expected a private directory')


@contextmanager
def lock_cache(create):
    parent = Path(os.getenv('XDG_CACHE_HOME') or Path.home() / '.cache')
    if not parent.is_absolute():
        raise ValueError('Expected an absolute cache path')
    cache = parent / 'yrn-spotify'
    if create:
        cache.mkdir(mode=0o700, parents=True, exist_ok=True)
    private(cache)
    fd = os.open(cache, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield cache
    finally:
        os.close(fd)


def inventory(files, deep):
    """Check every path and metadata on launch. Hash all bytes on verification."""
    private(files)
    rows = {}
    for obj in files.rglob('*'):
        meta = obj.lstat()
        row = [meta.st_mode, meta.st_size, meta.st_mtime_ns]
        if meta.st_uid != os.getuid():
            raise ValueError('Unexpected owner')
        if stat.S_ISLNK(meta.st_mode):
            link = os.readlink(obj)
            if os.path.isabs(link) or not obj.resolve().is_relative_to(files.resolve()):
                raise ValueError('Unexpected link outside private deployment')
            row.append(link)
        elif stat.S_ISREG(meta.st_mode):
            if deep:
                check = sha256()
                with obj.open('rb') as fh:
                    for chunk in iter(lambda: fh.read(1024 * 1024), b''):
                        check.update(chunk)
                row.append(check.hexdigest())
        elif not stat.S_ISDIR(meta.st_mode):
            raise ValueError('Unexpected special file')
        rows[str(obj.relative_to(files))] = row
    for binary in ('bin/spotify', 'extra/share/spotify/spotify'):
        if not (files / binary).is_file() or not os.access(files / binary, os.X_OK):
            raise ValueError('Missing Spotify executable')
    return rows


def validate(folder, stamp, deep):
    private(folder)
    metadata = folder / 'inventory.json'
    if metadata.is_symlink() or not metadata.is_file():
        raise ValueError('Missing cache manifest')
    info = json.loads(metadata.read_text())
    if info['stamp'] != stamp:
        raise ValueError('Stale cached theme')
    fresh = inventory(folder / 'files', deep)
    entries = info['entries']
    if fresh.keys() != entries.keys() or any(
            row != (entries[name] if deep else entries[name][:len(row)])
            for name, row in fresh.items()):
        raise ValueError('Unexpected changes to themed application files')
    return folder / 'files'


def themed(*, create=True, deep=False):
    with lock_cache(create) as cache:
        src = release()
        stamp = version(src)
        folder = cache / stamp
        if create and not os.path.lexists(folder):
            import spotify_theme
            with tempfile.TemporaryDirectory(dir=cache, prefix='.prepare-') as staging:
                stage = Path(staging) / 'app'
                stage.mkdir(mode=0o700)
                files = stage / 'files'
                spotify_theme.build(src, files)
                data = {'stamp': stamp, 'entries': inventory(files, True)}
                (stage / 'inventory.json').write_text(json.dumps(data, sort_keys=True))
                if release() != src or version(src) != stamp:
                    raise RuntimeError('Spotify updated while preparing its appearance')
                if os.path.lexists(folder):
                    raise FileExistsError('Theme already exists')
                stage.rename(folder)
        return validate(folder, stamp, deep)


def command(uris, app_path):
    argv = [FLATPAK, 'run', *FLAGS]
    if app_path is not None:
        argv.append('--app-path=' + str(app_path))
    argv.extend(('--command=spotify', '--file-forwarding', APP, '@@u', *uris, '@@'))
    return argv


def main(args):
    os.umask(0o077)
    if os.geteuid() == 0:
        raise SystemExit('Run Spotify as the desktop user.')
    if args in (['--prepare'], ['--verify']):
        target = themed(create=args[0] == '--prepare', deep=True)
        print('Verified Spotify Orbit', target)
        return
    if any(not URI.fullmatch(arg) for arg in args):
        raise SystemExit('Expected zero or more Spotify links.')
    try:
        target = themed()
    except Exception as exc:
        # Never print URI arguments or profile information into the journal.
        print('Opening the original Spotify client. Orbit unavailable.',
              type(exc).__name__, file=sys.stderr)
        target = None
    os.execv(FLATPAK, command(args, target))


if __name__ == '__main__':
    main(sys.argv[1:])
