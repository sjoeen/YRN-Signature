#!/usr/bin/python3
"""Manage a single default Firefox Snap profile without replacing user customizations."""
import argparse
from configparser import ConfigParser, Error as ConfigError
from contextlib import contextmanager
import fcntl
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import stat
import tempfile


HOME = Path.home()
ROOT = HOME / 'snap/firefox/common/.mozilla/firefox'
PACKAGE = Path(__file__).resolve().parent / 'profile'
STATE = HOME / '.local/state/yrn-firefox'
BACKUP = STATE / 'before.json'
# Install user.js last, once both stylesheets are ready.
FILES = {
    'chrome/userChrome.css': 'cb69ca7bb7f2867a39b4d783911c78bc701221cb905c209bd5523ba8406c10eb',
    'chrome/userContent.css': '1c66131993eeec21eb9c4102fb62abfcc6ae70e35b3af3fb31be501a8b6165e0',
    'user.js': 'b20ff0f66c78bf3217456b0c77a97e7e482f4c8ff294674eb67a21a8a33abc2d',
}
WANT = {
    'browser.tabs.inTitlebar': '0',
    'toolkit.legacyUserProfileCustomizations.stylesheets': 'true',
    'layout.css.prefers-color-scheme.content-override': '0',
}
VALID = {
    'browser.tabs.inTitlebar': ('0', '1', '2'),
    'toolkit.legacyUserProfileCustomizations.stylesheets': ('true', 'false'),
    'layout.css.prefers-color-scheme.content-override': ('0', '1', '2', '3'),
}
PREF = re.compile(rb'^\s*user_pref\s*\(\s*"(' + b'|'.join(re.escape(k.encode()) for k in WANT) + rb')"')
VALUE = re.compile(rb'\s*,\s*(true|false|[0123])\s*\)\s*;\s*(?://[^\r\n]*)?\s*$')


def require(ok, reason):
    if not ok:
        raise RuntimeError(reason)


def check(path, directory=False, optional=False):
    """Reject symlinks, foreign files, hardlinks and non-regular file types."""
    try:
        st = path.lstat()
    except FileNotFoundError:
        if optional:
            return None
        raise
    expected = stat.S_ISDIR(st.st_mode) if directory else (stat.S_ISREG(st.st_mode) and st.st_nlink == 1)
    require(expected and st.st_uid == os.geteuid() and not st.st_mode & stat.S_IWOTH,
            'Unsafe path or owner for ' + path.name)
    return st


def tree(path, create=False, optional=False):
    require(HOME.is_absolute() and os.geteuid() != 0, 'Run as the signed-in Firefox user.')
    here = HOME
    check(here, directory=True)
    for segment in path.relative_to(HOME).parts:
        here = here / segment
        if not check(here, directory=True, optional=True):
            if create:
                here.mkdir(mode=0o700)
            elif optional:
                return False
            else:
                raise RuntimeError('Firefox Snap profile directory unavailable.')
    return True


def profile():
    tree(ROOT)
    ini = ROOT / 'profiles.ini'
    check(ini)
    cfg = ConfigParser(interpolation=None)
    cfg.read_string(ini.read_text(encoding='utf-8-sig'))
    choices = [cfg[s] for s in cfg if re.fullmatch(r'Profile\d+',s)]
    require(len(choices) == 1 and choices[0].get('Default') == '1'
            and choices[0].get('IsRelative') == '1' and cfg.get('General','StartWithLastProfile',fallback='1') == '1',
            'Expected one unambiguous default Snap profile.')
    name = choices[0].get('Path','')
    require(re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9._ -]*',name), 'Unsafe Firefox profile path.')
    require(all(cfg[s].get('Default') == name for s in cfg if s.startswith('Install')),
            'Firefox installation points at a different profile.')
    installs = ROOT / 'installs.ini'
    if check(installs, optional=True):
        secondary = ConfigParser(interpolation=None)
        secondary.read_string(installs.read_text(encoding='utf-8-sig'))
        require(all(secondary[s].get('Default') == name for s in secondary.sections()),
                'Firefox installations disagree on the default profile.')
    path = ROOT / name
    check(path, directory=True)
    check(path / 'prefs.js')
    check(path / 'chrome', directory=True, optional=True)
    return path


@contextmanager
def exclusive(path):
    """Hold Firefox's actual Unix profile lock throughout changes. Never remove its lock symlink."""
    lockfile = path / '.parentlock'
    st = check(lockfile, optional=True)
    flags = os.O_RDWR | os.O_CLOEXEC | os.O_NOFOLLOW | os.O_NONBLOCK
    fd = os.open(lockfile, flags if st else flags | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        try:
            fcntl.lockf(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except (BlockingIOError, PermissionError) as exc:
            raise RuntimeError('Exit Firefox completely before changing its profile.') from exc
        require(os.path.samestat(os.fstat(fd), check(lockfile)) and path == profile(),
                'Firefox profile changed during setup.')
        yield
    finally:
        try:
            if st is None and os.path.samestat(os.fstat(fd), lockfile.lstat()) and not os.fstat(fd).st_size:
                lockfile.unlink()
        finally:
            os.close(fd)


def save(path, content, prior=None):
    """Create exclusively, or atomically change only the audited version of prefs.js."""
    fd, filename = tempfile.mkstemp(dir=path.parent)
    staging = Path(filename)
    try:
        with os.fdopen(fd,'wb') as out:
            if prior is not None:
                os.fchmod(out.fileno(), stat.S_IMODE(check(path).st_mode) & 0o777)
            out.write(content)
            out.flush()
            os.fsync(out.fileno())
        if prior is None:
            os.link(staging,path)
        else:
            check(path)
            require(path.read_bytes() == prior, 'Firefox preferences changed during restoration.')
            os.replace(staging,path)
    finally:
        staging.unlink(missing_ok=True)


def prefs(raw):
    values = dict.fromkeys(WANT)
    spans = {}
    offset = 0
    for line in raw.splitlines(keepends=True):
        start = PREF.match(line)
        if start:
            name = start.group(1).decode()
            token = VALUE.fullmatch(line,start.end())
            require(token and name not in spans and token.group(1).decode() in VALID[name],
                    'Unsupported or duplicate Firefox preference ' + name)
            values[name] = token.group(1).decode()
            spans[name] = (offset,offset+len(line),offset+token.start(1),offset+token.end(1))
        offset += len(line)
    return values,spans


def identity(path):
    return {'version': 1,'profile': path.name,'inode': check(path,directory=True).st_ino,'created': FILES}


def existing(path, optional=False):
    if not tree(STATE,optional=True) or not check(BACKUP,optional=True):
        require(optional,'No managed Firefox backup found.')
        return None
    require(not STATE.stat().st_mode & 0o077 and not BACKUP.stat().st_mode & 0o077,
            'Firefox backup permissions are not private.')
    record = json.loads(BACKUP.read_bytes())
    require(isinstance(record,dict) and all(record.get(k)==v for k,v in identity(path).items()),
            'Backup belongs to a different Firefox profile or release.')
    old = record.get('original')
    require(type(record.get('made_chrome')) is bool and isinstance(old,dict) and set(old)==set(WANT)
            and all(v is None or v in VALID[k] for k,v in old.items()), 'Invalid Firefox backup.')
    return record


def unchanged(path, missing_ok=False):
    for name,digest in FILES.items():
        dest = path / name
        if check(dest,optional=missing_ok):
            require(sha256(dest.read_bytes()).hexdigest()==digest, 'Preserving edited Firefox file ' + name)


def inspect_prefs(path, record):
    raw = (path / 'prefs.js').read_bytes()
    now,spans = prefs(raw)
    require(all(now[k] in (record['original'][k],WANT[k]) for k in WANT),
            'Preserving a later Firefox preference change.')
    return raw,now,spans


def verify():
    path = profile()
    record = existing(path)
    unchanged(path)
    _,now,_ = inspect_prefs(path,record)
    return {'installed': True, 'preferences_saved': now==WANT}


def apply():
    path = profile()
    with exclusive(path):
        if existing(path,optional=True):
            return verify()
        for name in FILES:
            require(not check(path/name,optional=True),'Preserving existing Firefox customization ' + name)
        check(PACKAGE,directory=True)
        check(PACKAGE/'chrome',directory=True)
        unchanged(PACKAGE)
        assets = {name:(PACKAGE/name).read_bytes() for name in FILES}
        require(all(sha256(content).hexdigest()==FILES[name] for name,content in assets.items()),
                'Firefox package changed.')
        values,_ = prefs((path/'prefs.js').read_bytes())
        record = dict(identity(path),original=values,made_chrome=not (path/'chrome').exists())
        tree(STATE,create=True)
        require(not STATE.stat().st_mode & 0o077,'Firefox backup directory is not private.')
        save(BACKUP,json.dumps(record,indent=2).encode())
        made = []
        try:
            if record['made_chrome']:
                (path/'chrome').mkdir(mode=0o700)
            for name,content in assets.items():
                save(path/name,content)
                made.append(name)
            return verify()
        except BaseException:
            for name in reversed(made):
                if check(path/name, optional=True) and (path/name).read_bytes()==assets[name]:
                    (path/name).unlink()
            remove_empty_chrome(path,record)
            BACKUP.unlink()
            raise


def remove_empty_chrome(path,record):
    chrome = path/'chrome'
    if record['made_chrome'] and check(chrome,directory=True,optional=True) and not any(chrome.iterdir()):
        chrome.rmdir()


def restore():
    path = profile()
    if existing(path,optional=True) is None:
        return {'installed': False}
    with exclusive(path):
        record = existing(path)
        unchanged(path,missing_ok=True)
        raw,now,spans = inspect_prefs(path,record)
        revised = raw
        for key,(start,end,left,right) in sorted(spans.items(),key=lambda pair:pair[1][0],reverse=True):
            old = record['original'][key]
            if old is None:
                revised = revised[:start]+revised[end:]
            elif now[key]!=old:
                revised = revised[:left]+old.encode()+revised[right:]
        if revised != raw:
            save(path/'prefs.js',revised,prior=raw)
        for name in reversed(FILES):
            if check(path/name,optional=True):
                require(sha256((path/name).read_bytes()).hexdigest()==FILES[name],'Firefox file changed during restore.')
                (path/name).unlink()
        remove_empty_chrome(path,record)
        require(prefs((path/'prefs.js').read_bytes())[0]==record['original'],'Preference restoration incomplete.')
        BACKUP.unlink()
    return {'installed': False}


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('apply','verify','restore'))
    try:
        print(json.dumps({'apply':apply,'verify':verify,'restore':restore}[parser.parse_args().action]()))
    except (OSError,RuntimeError,ValueError,ConfigError) as exc:
        raise SystemExit(str(exc))
