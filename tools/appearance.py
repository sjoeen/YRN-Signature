#!/usr/bin/python3
"""Install the Orbit palette and Glass desktop features for the signed-in account."""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

ROOT=Path(__file__).resolve().parent
DESKTOP=ROOT/'ion-dev' if (ROOT/'ion-dev').is_dir() else ROOT.parent/'desktop'
HOME=Path.home()
CONFIG=Path(os.environ.get('XDG_CONFIG_HOME') or HOME/'.config')
DATA=Path(os.environ.get('XDG_DATA_HOME') or HOME/'.local/share')
STATE=Path(os.environ.get('XDG_STATE_HOME') or HOME/'.local/state')/'yrn-appearance'
BACKUP=STATE/'initial.json'
SWITCHER='kwin/tabbox/yrn-glass-home/contents/ui/main.qml'
# Only upgrade an existing switcher with the QML tested for this release.
SWITCHER_DIGEST='6c76516eb22fc297a8f74023b3318fc2dce369a5fc7334f611f1348ebf6294b8'
KEYS={
    'kwinrc/org.kde.kdecoration2/library':'org.kde.kwin.aurorae',
    'kwinrc/org.kde.kdecoration2/theme':'org.yrn.signature.glass',
    'kwinrc/TabBox/DelayTime':'0',
    'kwinrc/TabBox/LayoutName':'yrn-glass-home',
    **{'Workspacerc/Desktop Entry/'+name:'YRNGlass.profile' for name in
        ('DefaultProfile','LightThemeProfile','DarkThemeProfile')},
    **{name+'/settings.ini/Settings/gtk-application-prefer-dark-theme':'true' for name in
        ('gtk-3.0','gtk-4.0')},
}
PALETTE='kdeglobals/General/ColorScheme'
PLASMA='plasmarc/Theme/name'
TARGET={PALETTE:'YRNOrbit',PLASMA:'yrn-orbit',**KEYS,'portal':'prefer-dark'}
GSET=['org.gnome.desktop.interface','color-scheme']
MISSING='__yrn_absent__'


def run(*args):
    return subprocess.check_output(args, text=True, timeout=15).strip()


def spec(key):
    cfg,section,name=key.rsplit('/',2)
    path=CONFIG/cfg
    if path.is_symlink() or path.parent.is_symlink():raise RuntimeError('Linked settings file '+cfg)
    return ['--file',cfg,'--group',section,'--key',name]


def read(key):
    if key=='portal':return run('gsettings','get',*GSET).strip("'")
    return run('kreadconfig6',*spec(key),'--default',MISSING)


def write(key,value):
    if key=='portal':run('gsettings','set',*GSET,value)
    elif key==PALETTE:
        run('plasma-apply-colorscheme',value)
        # Plasma may omit the scheme key when switching to its installation default.
        if read(key)==MISSING:run('kwriteconfig6','--notify',*spec(key),value)
    elif key==PLASMA:run('plasma-apply-desktoptheme',value)
    else:run('kwriteconfig6','--notify',*spec(key),'--delete' if value==MISSING else value)


def reconfigure():
    run('qdbus6','org.kde.KWin','/KWin','org.kde.KWin.reconfigure')


def files():
    result={}
    roots=[(ROOT/'native',Path('.')),(DESKTOP/'konsole',Path('konsole'))]
    for base,rel in roots:
        if base.is_symlink() or not base.is_dir():raise RuntimeError('Missing or linked source '+str(base))
        for src in sorted(base.rglob('*')):
            if src.is_symlink():raise RuntimeError('Unexpected link '+str(src))
            if src.is_file():
                k=str(rel/src.relative_to(base))
                result[k]=src.read_bytes()
    return result


def path_for(name):
    path=DATA/name
    if not path.is_relative_to(DATA) or '..' in Path(name).parts:raise ValueError(name)
    if path.is_symlink() or any(parent.is_symlink() for parent in path.parents if parent!=HOME):
        raise RuntimeError('Refusing linked destination '+name)
    return path


def digest(data):
    return hashlib.sha256(data).hexdigest()


def report():
    return {key:read(key) for key in TARGET}


def check_files(backup,require=True):
    for name,signature in backup['assets'].items():
        path=path_for(name)
        if not require and not path.exists():continue
        if not path.is_file() or digest(path.read_bytes())!=signature:
            raise RuntimeError('Missing or edited appearance asset '+name)


def check_path(path):
    if (not path.is_absolute() or '..' in path.parts or
            any(p.is_symlink() for p in (path,*path.parents)) or
            (path.exists() and (not path.is_file() or path.stat().st_nlink!=1))):
        raise RuntimeError('Refusing linked or invalid file '+str(path))


def save_file(path,data,mode):
    with path.open('xb') as f:
        f.write(data)
        f.flush()
        os.fchmod(f.fileno(),mode)
        os.fsync(f.fileno())


def sync_directory(path):
    fd=os.open(path,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:os.fsync(fd)
    finally:os.close(fd)


def check_copy(path,data,mode,expected=None):
    check_path(path)
    if not path.is_file():raise RuntimeError('Missing during update '+str(path))
    info=path.lstat()
    if (info.st_uid!=os.getuid() or info.st_mode & 0o7777!=mode
            or (expected is not None and not os.path.samestat(expected,info))
            or path.read_bytes()!=data):
        raise RuntimeError('Changed during update '+str(path))


def update_switcher():
    """Refresh only managed Alt+Tab QML, without touching a running KDE session."""
    from managed_update import matches,replace_checked
    check_path(BACKUP)
    if not BACKUP.is_file():raise RuntimeError('No managed appearance installation.')
    original=BACKUP.read_bytes()
    try:record=json.loads(original)
    except ValueError as exc:raise RuntimeError('Invalid managed appearance record.') from exc
    assets=files()
    if (not isinstance(record,dict) or not isinstance(record.get('values'),dict) or
            record['values'].keys()!=TARGET.keys() or
            not all(isinstance(v,str) for v in record['values'].values()) or
            not isinstance(record.get('assets'),dict) or record['assets'].keys()!=assets.keys() or
            not assets.get(SWITCHER,b'').strip()):
        raise RuntimeError('Incomplete managed appearance or switcher source.')
    signatures={name:digest(data) for name,data in assets.items()}
    if signatures[SWITCHER]!=SWITCHER_DIGEST:
        raise RuntimeError('Switcher source does not match this release.')
    if any(record['assets'][n]!=sig for n,sig in signatures.items() if n!=SWITCHER):
        raise RuntimeError('Other appearance assets differ from this release.')
    check_files(record)
    path=path_for(SWITCHER)
    check_path(path)
    if record['assets'][SWITCHER]==signatures[SWITCHER]:
        print('The managed switcher is already current.')
        return
    previous=path.read_bytes()
    if digest(previous)!=record['assets'][SWITCHER]:raise RuntimeError('Switcher changed during update.')
    updated={**record,'assets':signatures}
    metadata=json.dumps(updated,indent=2).encode()
    # Each replacement and its rollback copy must be on the destination filesystem.
    with tempfile.TemporaryDirectory(dir=path.parent) as ui, tempfile.TemporaryDirectory(dir=STATE) as state:
        changes=[(path,previous,assets[SWITCHER],Path(ui)),(BACKUP,original,metadata,Path(state))]
        installed={dest:dest.lstat() for dest,_,_,_ in changes}
        prepared={}
        # Publish a complete backup pair before replacing either installed file.
        pending=Path(state)/'backup'
        pending.mkdir(mode=0o700)
        for dest,before,after,stage in changes:
            mode=installed[dest].st_mode & 0o777
            save_file(pending/dest.name,before,0o400)
            save_file(stage/'old',before,mode)
            save_file(stage/'new',after,mode)
            prepared[dest]=(stage/'new').lstat()
        sync_directory(pending)
        snapshot=pending.rename(STATE/(time.strftime('before-switcher-%Y%m%d-%H%M%S-')+Path(state).name))
        sync_directory(STATE)
        print('Switcher backup',snapshot,flush=True)
        check_files(record)
        def check_snapshot():
            if (snapshot.is_symlink() or not snapshot.is_dir() or snapshot.stat().st_uid!=os.getuid()
                    or snapshot.stat().st_mode & 0o7777!=0o700):
                raise RuntimeError('Invalid switcher backup directory '+str(snapshot))
            for dest,before,_,_ in changes:
                check_copy(snapshot/dest.name,before,0o400)
        try:
            for dest,before,after,stage in changes:
                check_snapshot()
                mode=installed[dest].st_mode & 0o777
                check_copy(stage/'old',before,mode)
                check_copy(stage/'new',after,mode,prepared[dest])
                check_copy(dest,before,mode,installed[dest])
                replace_checked(stage/'new',dest,before,after,installed[dest])
                sync_directory(dest.parent)
            check_files(updated)
            check_snapshot()
            for dest,_,after,_ in changes:
                check_copy(dest,after,installed[dest].st_mode & 0o777,prepared[dest])
        except BaseException as error:
            # An interruption can land just after publication. Only undo our own
            # replacements, and still attempt the other file after a conflict.
            failures=[]
            for dest,before,after,stage in reversed(changes):
                try:
                    draft=stage/'new'
                    if os.path.lexists(draft) and os.path.samestat(draft.lstat(),prepared[dest]):continue
                    mode=installed[dest].st_mode & 0o777
                    original_copy=stage/'old'
                    restored=original_copy.lstat()
                    check_copy(original_copy,before,mode,restored)
                    check_copy(dest,after,mode,prepared[dest])
                    try:
                        replace_checked(original_copy,dest,after,before,prepared[dest])
                    except KeyboardInterrupt:
                        # The helper may have exchanged the files back or
                        # already committed the restore. Retry only our copy.
                        if not matches(dest,before,restored):
                            check_copy(original_copy,before,mode,restored)
                            replace_checked(original_copy,dest,after,before,prepared[dest])
                    sync_directory(dest.parent)
                except BaseException as exc:
                    failures.append(str(dest)+' ('+str(exc)+')')
            if failures:
                raise RuntimeError('Incomplete switcher rollback. Check '+', '.join(failures)
                                   +'. Backup directory '+str(snapshot)) from error
            raise
    print('Updated the Glass switcher for the next sign-in.')


def restore():
    if not BACKUP.exists():return
    old=json.loads(BACKUP.read_text())
    check_files(old,require=False)
    current=report()
    for key,value in current.items():
        if value not in (TARGET[key],old['values'][key]):
            raise RuntimeError('Keep later preference change for '+key+'. Resolve before restoring.')
    for key in TARGET:
        previous=old['values'][key]
        if read(key)!=previous:write(key,previous)
    reconfigure()
    time.sleep(.5)
    if report()!=old['values']:raise RuntimeError('Restoration incomplete. Backup kept. '+str(report()))
    dirs=set()
    for name in old['assets']:
        path=path_for(name)
        if path.exists():
            if digest(path.read_bytes())!=old['assets'][name]:raise RuntimeError('Changed '+name)
            path.unlink()
        dirs.add(path.parent)
    for directory in sorted(dirs,key=lambda d:-len(d.parts)):
        while directory in [DATA/'kwin/decorations/org.yrn.signature.glass',DATA/'kwin/tabbox/yrn-glass-home',
                            DATA/'plasma/desktoptheme/yrn-orbit'] or directory.name in ('ui','contents'):
            try:directory.rmdir()
            except OSError:break
            directory=directory.parent
    BACKUP.unlink()


def verify():
    old=json.loads(BACKUP.read_text())
    check_files(old)
    diff=[key for key,value in report().items() if value!=TARGET[key]]
    if diff:raise RuntimeError('Settings differ for '+', '.join(diff))
    info=run('qdbus6','org.kde.KWin','/KWin','org.kde.KWin.supportInformation')
    if TARGET['kwinrc/org.kde.kdecoration2/theme'] not in info:
        raise RuntimeError('KWin did not load Glass decorations')
    print('Verified Orbit, Glass decorations, switcher setting, Konsole profile and dark-mode keys')


def apply():
    assets=files()
    if BACKUP.exists():
        verify()
        if json.loads(BACKUP.read_text())['assets']!={k:digest(v) for k,v in assets.items()}:
            raise RuntimeError('Restore the older managed theme before upgrading.')
        return
    for name in assets:
        dest=path_for(name)
        if dest.exists():raise RuntimeError('Asset already exists '+str(dest))
    for rel in ('kwin/decorations/org.yrn.signature.glass','kwin/tabbox/yrn-glass-home','plasma/desktoptheme/yrn-orbit'):
        if path_for(rel).exists():raise RuntimeError('Existing package '+rel)
    old=report()
    if MISSING in (old[PALETTE],old[PLASMA]):raise RuntimeError('Unrecognized original Plasma appearance')
    record={'values':old,'assets':{k:digest(v) for k,v in assets.items()}}
    with tempfile.NamedTemporaryFile(dir=STATE,mode='w',delete=False) as f:
        json.dump(record,f,indent=2);f.flush();os.fsync(f.fileno())
    os.replace(f.name,BACKUP)
    try:
        for name,raw in assets.items():
            dest=path_for(name)
            dest.parent.mkdir(parents=True,exist_ok=True)
            with dest.open('xb') as f:f.write(raw)
        for key,value in TARGET.items():
            if read(key)!=value:write(key,value)
        reconfigure()
        time.sleep(1.1)
        verify()
    except BaseException:
        restore()
        raise


if __name__=='__main__':
    if os.geteuid()==0:raise SystemExit('Run from an ordinary KDE session.')
    actions={'apply':apply,'restore':restore,'verify':verify,'update-switcher':update_switcher}
    if len(sys.argv)!=2 or sys.argv[1] not in ('status',*actions):
        raise SystemExit('Use status, apply, restore, verify or update-switcher.')
    if sys.argv[1]=='status':
        print(json.dumps(report(),indent=2));sys.exit()
    os.umask(0o077)
    check_path(BACKUP)
    check_path(STATE/'lock')
    if sys.argv[1]=='update-switcher' and not BACKUP.is_file():raise SystemExit('No managed appearance installation.')
    STATE.mkdir(parents=True,exist_ok=True,mode=0o700)
    with (STATE/'lock').open('a+') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        actions[sys.argv[1]]()
