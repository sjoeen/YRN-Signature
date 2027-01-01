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


def _recover_exchange(draft, dest, new, prepared):
    # A signal can arrive between renameat2 and the Python call returning.
    # The original draft is still in place if the exchange never happened.
    # Once unlinked, the caller's backup is the only remaining original.
    if not os.path.lexists(draft) or matches(draft, new, prepared):
        return
    try:
        if not matches(dest, new, prepared):
            raise RuntimeError('Published file changed')
        exchange(draft, dest)
        # A second edit can race the swap back, just as it can the first swap.
        if not matches(draft, new, prepared):
            raise RuntimeError('Published file changed during recovery')
    except BaseException as exc:
        if not matches(draft, new, prepared):
            # The caller removes the temporary staging area on exit.
            folder = Path(tempfile.mkdtemp(dir=dest.parent, prefix='.yrn-conflict-'))
            draft.rename(folder / dest.name)
            raise RuntimeError(f'Concurrent change to {dest}. Displaced file saved in {folder}') from exc
    fd = os.open(dest.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def replace_checked(draft, dest, old, new, expected):
    """Caller supplies a synced draft and syncs the parent after a successful swap."""
    prepared = draft.lstat()
    if (os.path.samestat(prepared, expected) or prepared.st_mode != expected.st_mode
            or not matches(draft, new, prepared)
            or not matches(dest, old, expected)):
        raise RuntimeError(f'File changed before update of {dest}')
    # A final preflight read alone cannot protect a write made just before
    # the rename. Retain the displaced file until we have checked it as well.
    try:
        exchange(draft, dest)
        if not matches(draft, old, expected) or not matches(dest, new, prepared):
            raise RuntimeError(f'File changed during update of {dest}')
        draft.unlink()
    except BaseException:
        _recover_exchange(draft, dest, new, prepared)
        raise
