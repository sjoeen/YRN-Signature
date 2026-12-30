"""Build a private, CSS-only app-path from the installed Spotify Flatpak.

No network, login, player, JavaScript or media changes. The installed tree
is read-only input. If a future app changes asset formats, keep using stock.
"""
import copy
import os
from pathlib import Path
import re
import shutil
import tempfile
from zipfile import ZipFile

CSS = Path(__file__).with_name('orbit-spotify.css')
APPS = Path('extra/share/spotify/Apps')
STYLES = {'xpui.spa': ('xpui-snapshot.css', 'pip-mini-player-snapshot.css'),
          'login.spa': ('login.css',)}
MARK = b'/* YRN Orbit'


def _restyle(source, target, names, css):
    """Append the palette to the stock dark theme and preserve every other member."""
    with ZipFile(source) as old:
        entries=old.namelist()
        if len(entries)!=len(set(entries)) or 'index.html' not in entries:
            raise ValueError('Unexpected Spotify asset layout.')
        if not set(names).issubset(entries):
            raise ValueError('Missing Spotify stylesheet.')
        if any(re.search(r'(^|/)(?:signature|integrity|checksum)(?:\.|$)',n,re.I) for n in entries):
            raise ValueError('Unexpected Spotify integrity metadata.')
        index=old.read('index.html')
        if names[0].encode() not in index or re.search(br'\bintegrity\s*=',index,re.I):
            raise ValueError('Unsupported Spotify stylesheet reference.')
        with ZipFile(target,'x') as new:
            new.comment=old.comment
            for member in old.infolist():
                data=old.read(member)
                if member.filename in names:
                    if b'--background-base:' not in data or MARK in data:
                        raise ValueError('Unexpected Spotify color tokens.')
                    data+=b'\n'+css
                new.writestr(copy.copy(member),data)
        with ZipFile(target) as new:
            if entries!=new.namelist():raise RuntimeError('Changed resource list.')
            for name in entries:
                if old.read(name)+(b'\n'+css if name in names else b'')!=new.read(name):
                    raise RuntimeError('Unexpected change in Spotify resources.')


def build(source,destination):
    """Return the private app-path. The target must not already exist."""
    src=Path(source).resolve(strict=True)
    dest=Path(destination).absolute()
    if os.path.lexists(dest):raise FileExistsError(dest)
    if dest.resolve().is_relative_to(src):raise ValueError('Choose a separate destination.')
    if not (src/'bin/spotify').is_file() or not (src/'extra/share/spotify/spotify').is_file():
        raise ValueError('Expected a local Spotify Flatpak files directory.')
    for obj in src.rglob('*'):
        if obj.is_symlink() and (os.path.isabs(os.readlink(obj)) or not obj.resolve().is_relative_to(src)):
            raise ValueError('Unexpected external link in Spotify files.')
    css=CSS.read_bytes()
    if not css.startswith(MARK) or re.search(rb'url\s*\(|@import|javascript:',css,re.I):
        raise ValueError('Expected local palette declarations.')
    dest.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.orbit-spotify-',dir=dest.parent) as staging:
        stage=Path(staging)
        def exclude(folder,names):
            return set(STYLES) if Path(folder)==src/APPS else set()
        tree=stage/'files'
        shutil.copytree(src,tree,symlinks=True,ignore=exclude)
        tree.chmod(0o700)
        assets=tree/APPS
        assets.chmod(0o700)
        for name,styles in STYLES.items():
            original=src/APPS/name
            if original.is_symlink():raise ValueError('Unexpected linked stylesheet archive.')
            _restyle(original,assets/name,styles,css)
        if os.path.lexists(dest):raise FileExistsError(dest)
        tree.rename(dest)
    return dest


if __name__=='__main__':
    import argparse
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('source',type=Path)
    p.add_argument('destination',type=Path)
    args=p.parse_args()
    print(build(args.source,args.destination))
