"""Replace a managed KDE file only if the displaced inode still matches."""
import ctypes
import os
from pathlib import Path
import stat
import tempfile


def exchange(a, b):
    rename = ctypes.CDLL(None, use_errno=True).renameat2
    at_fdcwd, rename_exchange = -100, 2
    if rename(at_fdcwd, os.fsencode(a), at_fdcwd, os.fsencode(b), rename_exchange):
        code = ctypes.get_errno()
        raise OSError(code, os.strerror(code), str(b))


def matches(path, data, expected):
    try:
        info = path.lstat()
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_uid != os.getuid()
                or info.st_uid != expected.st_uid or expected.st_nlink != 1
                or not os.path.samestat(info, expected) or info.st_mode != expected.st_mode
                or info.st_gid != expected.st_gid or info.st_size != len(data)):
            return False
        with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), 'rb') as stream:
            return os.path.samestat(os.fstat(stream.fileno()), expected) and stream.read(len(data)+1) == data
    except OSError:
        return False


def replace_checked(draft, dest, old, new, expected):
    """Caller supplies a synced draft and syncs the parent after a successful swap."""
    prepared = draft.lstat()
    if (os.path.samestat(prepared, expected) or prepared.st_mode != expected.st_mode
            or not matches(draft, new, prepared)
            or not matches(dest, old, expected)):
        raise RuntimeError(f'File changed before update of {dest}')
    # A final preflight read alone cannot protect a write made just before
    # the rename. Retain the displaced file until we have checked it as well.
    exchange(draft, dest)
    old_ok = matches(draft, old, expected)
    new_ok = matches(dest, new, prepared)
    if old_ok and new_ok:
        draft.unlink()
        return
    if matches(draft, new, prepared):
        raise RuntimeError(f'Could not exchange {dest}')
    try:
        if not new_ok:
            raise RuntimeError('Published file changed')
        exchange(draft, dest)
    except BaseException as exc:
        # The caller removes its temporary staging area. Keep the other
        # writer's displaced file outside that area if we cannot swap back.
        folder = Path(tempfile.mkdtemp(dir=dest.parent, prefix='.yrn-conflict-'))
        draft.rename(folder / dest.name)
        raise RuntimeError(f'Concurrent change to {dest}. Displaced file saved in {folder}') from exc
    raise RuntimeError(f'Concurrent change preserved during update of {dest}')
