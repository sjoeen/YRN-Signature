#!/usr/bin/env python3
"""Add, check or remove the managed Orbit and Glass section in both GTK files."""
from pathlib import Path
import argparse
import hashlib
import os
import stat
import tempfile

HERE = Path(__file__).resolve().parent
START = b'/* YRN Orbit + Glass begin '
END = b'/* YRN Orbit + Glass end */'


def section(version):
    css = (HERE / f'gtk-{version}.css').read_bytes() + (HERE / 'common.css').read_bytes()
    checksum = hashlib.sha256(css).hexdigest().encode('ascii')
    return b'\n' + START + checksum + b' */\n' + css + END + b'\n'


def extract(path, data):
    if START not in data and END not in data:
        return b''
    if data.count(START) == data.count(END) == 1:
        offset = data.index(START)
        after = data.index(END) + len(END) + 1
        block = data[offset - 1:after]
        _, _, css = block.partition(b' */\n')
        checksum = hashlib.sha256(css[:-(len(END) + 1)]).hexdigest().encode('ascii')
        if block.startswith(b'\n' + START + checksum + b' */\n') and block.endswith(END + b'\n'):
            return block
    raise ValueError(f'Edited or incomplete managed section in {path}. No changes made.')


def replace(path, old, new):
    if path.is_symlink() or path.read_bytes() != old:
        raise ValueError(f'File changed while preparing update at {path}')
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temp = Path(stream.name)
        try:
            stream.write(new)
            stream.flush()
            os.fchmod(stream.fileno(), stat.S_IMODE(path.stat().st_mode))
            os.fsync(stream.fileno())
            os.replace(temp, path)
        finally:
            temp.unlink(missing_ok=True)


def run(command):
    root = Path(os.environ.get('XDG_CONFIG_HOME') or Path.home() / '.config')
    if not root.is_absolute():
        raise ValueError('XDG_CONFIG_HOME must be an absolute path')
    pending = []
    for version in (3, 4):
        path = root / f'gtk-{version}.0' / 'gtk.css'
        if path.is_symlink() or not path.is_file():
            raise ValueError(f'Expected an existing regular GTK file at {path}')
        data = path.read_bytes()
        old = extract(path, data)
        new = b'' if command == 'remove' else section(version)
        if old != new:
            pending.append((path, data, data.replace(old, new, 1) if old else data + new))
    if command == 'check':
        for path, _, _ in pending:
            print(f'Absent or out of date in {path}')
        if not pending:
            print('GTK 3 and 4 Orbit and Glass sections verified')
        return int(bool(pending))
    written = []
    try:
        for path, data, updated in pending:
            replace(path, data, updated)
            written.append((path, updated, data))
    except Exception:
        for item in reversed(written):
            replace(*item)
        raise
    print(f'{len(written)} GTK files changed')
    return 0


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('apply', 'check', 'remove'))
    try:
        raise SystemExit(run(parser.parse_args().action))
    except (OSError, ValueError) as error:
        parser.exit(2, f'{error}\n')
