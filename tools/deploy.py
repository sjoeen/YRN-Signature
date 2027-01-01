#!/usr/bin/python3
"""Install a private copy without modifying /opt. Run as the logged-in desktop user."""
import os,sys,shutil,subprocess,time,tarfile
from pathlib import Path

root=Path(__file__).resolve().parent
home=Path.home()
unit=r'app-ion\x2dworkspace@autostart.service'
folder=home/'.local/share/ion-workspace'
target=folder/'current'
managed='# Ion native controls deployment'
entries=[(home/'.config/autostart/ion-workspace.desktop',Path('/etc/xdg/autostart/ion-workspace.desktop')),
         (home/'.local/share/applications/ion-workspace.desktop',Path('/usr/share/applications/ion-workspace.desktop'))]
# Originals used by the desktop, Apps grid, window headers and Horizon. The
# smaller workspace icon is generated from the original later in build().
startup_assets=(
    'assets/workspace.png','assets/media-can.png','browser_horizon.svg',
    'konsole/YRNGlass.profile','konsole/YRNGlass.colorscheme',
    *('assets/'+name+'.svg' for name in (
        'Apps','search','back','more','tile','desk','switcher','alerts','Network & internet',
        'duplicate','settings','minimize','expand','close','mic','lock','sleep','power')),
)
stamp=time.strftime('%Y%m%d-%H%M%S')
def ctl(*args):
    return subprocess.check_output(['systemctl','--user',*args],text=True).strip()

def ion_child(pid,main):
    """Allow only Qt browser helper descendants and Ion's own notification relay."""
    seen=set()
    browser=Path('/usr/lib/qt6/libexec/QtWebEngineProcess').resolve()
    while pid!=main:
        if not pid.isdigit() or pid in seen or pid in ('1','0'):return False
        seen.add(pid)
        proc=Path('/proc')/pid
        try:
            exe=(proc/'exe').resolve(strict=True)
            if exe!=browser:
                argv=(proc/'cmdline').read_bytes().split(b'\0')
                if exe!=Path('/usr/bin/python3').resolve() or argv[1:4]!=[b'-I',b'-B',str(target/'plasma_teams.py').encode()]:
                    return False
            pid=next(line.split()[1] for line in (proc/'status').read_text().splitlines() if line.startswith('PPid:'))
        except (OSError,StopIteration):return False
    return True

def check_service():
    status=ctl('show',unit,'-p','MainPID','--value')
    if status!='0':
        exe=Path('/proc/'+status+'/cmdline').read_bytes().split(b'\0')
        if not any(str(x/'ion_native.py').encode() in exe for x in (Path('/opt/ion-workspace'),target)):
            raise SystemExit('Unexpected Ion service. No changes made.')
        cg=ctl('show',unit,'-p','ControlGroup','--value')
        procs=(Path('/sys/fs/cgroup')/cg.lstrip('/')/'cgroup.procs').read_text().split()
        if status not in procs or not all(ion_child(pid,status) for pid in procs):
            raise SystemExit('Additional processes are running in the Ion service. Close apps launched from Ion first.')

def backup():
    (root/'backups').mkdir(mode=0o700,exist_ok=True)
    if (root/'backups').is_symlink() or (root/'backups').stat().st_uid!=os.getuid():
        raise SystemExit('The backup directory must belong to this user and not be a link.')
    path=root/'backups'/('before-deploy-'+stamp+'.tar.gz')
    with tarfile.open(path,'x:gz') as tar:
        for src in (home/'.config/plasma-org.kde.plasma.desktop-appletsrc',home/'.config/plasmashellrc',
                    home/'.config/kglobalshortcutsrc',home/'.config/kcminputrc',
                    home/'.config/gtkrc',home/'.config/gtkrc-2.0',home/'.local/state/ion/state.json',
                    *[p for p,_ in entries],target):
            if src.is_file() or src.is_dir():tar.add(src,arcname=str(src.relative_to(home)))
    path.chmod(0o400)
    print('Backup',path,flush=True)

def check_build(stage,legacy):
    """Check deferred imports and bundled artwork before replacing the desktop."""
    import ast,json
    required={'ion_native','desktop','common','backend'}
    if not legacy:required.update(('controls','launcher','snip','plasma_teams'))
    empty=set()
    for file in stage.glob('*.py'):
        tree=ast.parse(file.read_bytes(),filename=str(file))
        # Python compiles a truncated module containing only a header or docstring.
        if all(isinstance(n,ast.Pass) or (isinstance(n,ast.Expr) and isinstance(n.value,ast.Constant))
               for n in tree.body):
            empty.add(file.name)
        for node in ast.walk(tree):
            if isinstance(node,ast.Import):required.update(alias.name.split('.')[0] for alias in node.names)
            elif isinstance(node,ast.ImportFrom) and node.module:required.add(node.module.split('.')[0])
    required.difference_update(sys.stdlib_module_names,{'PyQt6','dbus','gi'})
    for name in ['registry.json',*(m+'.py' for m in sorted(required))]:
        if not (stage/name).is_file():raise SystemExit('Missing desktop file: '+name)
        if name in empty:raise SystemExit('Empty desktop file: '+name)
    try:registry=json.loads((stage/'registry.json').read_text(encoding='utf-8'))
    except ValueError as exc:raise SystemExit('Invalid app registry. Nothing changed.') from exc
    apps=registry.get('apps') if isinstance(registry,dict) else None
    if not isinstance(apps,dict) or not apps or any(not name.strip() or not isinstance(entry,dict)
                                                    for name,entry in apps.items()):
        raise SystemExit('Invalid app registry. Nothing changed.')
    if legacy:return
    # common and preferences read these fields on startup or on first opening Settings.
    for entry in apps.values():
        if (not isinstance(entry.get('direct',False),bool) or
                any(not isinstance(entry.get(k,''),str) for k in ('file','design','url'))):
            raise SystemExit('Invalid app registry. Nothing changed.')
    settings=registry.get('settings')
    if (not isinstance(settings,dict) or not settings or
            any(not isinstance(topics,list) or not all(isinstance(t,str) for t in topics)
                for topics in settings.values())):
        raise SystemExit('Invalid settings registry. Nothing changed.')
    for name in startup_assets:
        path=stage/name
        if not path.is_file() or not path.stat().st_size:
            raise SystemExit('Missing or empty desktop asset: '+name)
    # AppLauncher displays every registry entry using common.Api.icon().
    icons={p.name for p in (stage/'assets').iterdir() if p.is_file() and p.stat().st_size}
    for app in apps:
        icon='media-reactor.png' if app=='J.A.R.V.I.S' else app+'.svg'
        if icon not in icons:raise SystemExit('Missing or empty desktop asset: assets/'+icon)

def build(source,stage,*,legacy=False):
    """Keep this laptop's private Qt bindings when updating from a clean checkout."""
    import py_compile
    bindings=target/'qt-bindings'
    ignore=['__pycache__','*.pyc','workspace-128.png']
    if bindings.is_symlink():
        raise SystemExit('Unexpected link to Qt bindings. Nothing changed.')
    if bindings.exists():ignore.append('qt-bindings')
    stage.mkdir(mode=0o700)
    try:
        shutil.copytree(source,stage,dirs_exist_ok=True,symlinks=True,ignore=shutil.ignore_patterns(*ignore))
        stage.chmod(0o700)
        if bindings.exists():shutil.copytree(bindings,stage/'qt-bindings',symlinks=True)
        if any(p.is_symlink() for p in stage.rglob('*')):
            raise SystemExit('Unexpected link in the desktop build. Nothing changed.')
        # The managed launcher uses -B. It can read prebuilt caches, but won't
        # write them. Check source hashes even when size and timestamps coincide.
        for file in stage.rglob('*.py'):
            py_compile.compile(str(file),dfile=str(target/file.relative_to(stage)),doraise=True,
                               invalidation_mode=py_compile.PycInvalidationMode.CHECKED_HASH)
        check_build(stage,legacy)
        icon=stage/'assets/workspace.png'
        if icon.is_file():
            from PyQt6.QtCore import Qt
            from PyQt6.QtGui import QImage
            small=QImage(str(icon)).scaled(128,128,Qt.AspectRatioMode.KeepAspectRatio,
                                           Qt.TransformationMode.SmoothTransformation)
            if small.isNull() or not small.save(str(icon.with_name('workspace-128.png'))):
                raise RuntimeError('Could not prepare the workspace icon.')
        (stage/'.ion-managed').touch()
    except BaseException:
        shutil.rmtree(stage)
        raise

def check_installed():
    """A deferred update must be usable with both launchers exactly as installed."""
    from configparser import ConfigParser
    for d in (folder,target):
        if d.is_symlink() or not d.is_dir() or d.stat().st_uid!=os.getuid():
            raise SystemExit('Expected a private workspace installation. Nothing changed.')
    for path in (target/'.ion-managed',target/'ion_native.py',*(p for p,_ in entries)):
        if path.is_symlink() or not path.is_file() or path.stat().st_uid!=os.getuid():
            raise SystemExit('Expected managed launchers and installation. Nothing changed.')
    for path,_ in entries:
        text=path.read_text()
        config=ConfigParser(interpolation=None)
        config.optionxform=str
        config.read_string(text)
        expected=f'/usr/bin/python3 -B {target}/ion_native.py --desktop'
        if (managed not in text.splitlines() or config.get('Desktop Entry','Type',fallback='')!='Application'
                or config.get('Desktop Entry','Exec',fallback='')!=expected
                or config.getboolean('Desktop Entry','Hidden',fallback=False)):
            raise SystemExit('Unexpected workspace launcher. Nothing changed.')

def exchange(first,second):
    """Atomically swap two directories on Linux, leaving both intact on failure."""
    import ctypes
    rename=ctypes.CDLL(None,use_errno=True).renameat2
    rename.argtypes=[ctypes.c_int,ctypes.c_char_p,ctypes.c_int,ctypes.c_char_p,ctypes.c_uint]
    rename.restype=ctypes.c_int
    AT_FDCWD,RENAME_EXCHANGE=-100,2
    if rename(AT_FDCWD,os.fsencode(first),AT_FDCWD,os.fsencode(second),RENAME_EXCHANGE):
        error=ctypes.get_errno()
        raise OSError(error,os.strerror(error))

def next_login(source):
    # No systemd calls here. The invoking terminal may itself be a YRN widget.
    check_installed()
    original=target.stat()
    previous=folder/('previous-'+stamp)
    build(source,previous)
    staged=previous.stat()
    try:
        backup()
        check_installed()
        if not os.path.samestat(original,target.stat()):
            raise SystemExit('Workspace changed while staging. Try again.')
        exchange(previous,target)
    except BaseException:
        # Even an interruption immediately after the exchange must keep the old version.
        if os.path.samestat(staged,previous.stat()):shutil.rmtree(previous)
        raise
    print('Installed for next sign-in. Running workspace left open. Previous version:',previous)

def launch(path):
    ctl('daemon-reload')
    actual=ctl('show',unit,'-p','ExecStart','--value')
    if str(path/'ion_native.py') not in actual:raise RuntimeError('Generated launch path is incorrect')
    ctl('start',unit)
    time.sleep(3)
    pid=ctl('show',unit,'-p','MainPID','--value')
    if pid=='0' or str(path/'ion_native.py').encode() not in Path('/proc/'+pid+'/cmdline').read_bytes().split(b'\0'):
        raise RuntimeError('Ion did not start')
    print('Active workspace PID',pid,'at',path)

def deploy(restore,source=None,*,defer=False):
    os.umask(0o077)
    if os.getuid()==0:raise SystemExit('Use your ordinary Kubuntu session.')
    if defer:
        if restore:raise SystemExit('Cannot combine --next-login and --restore.')
        return next_login(source or root.parent/'desktop')
    old={}
    for p,_ in entries:
        if p.is_symlink() or (p.exists() and managed not in p.read_text()):
            raise SystemExit('Existing user launcher detected. Nothing changed.')
        old[p]=p.read_text() if p.exists() else None
    if target.is_symlink() or (target.exists() and not (target/'.ion-managed').is_file()):
        raise SystemExit('Existing unmanaged install. Nothing changed.')
    if restore and not any(old.values()):return
    if restore or not ((source or root.parent/'desktop')/'snip.py').is_file():
        # A direct rollback must never remove the executable under active keys.
        data=Path(os.environ.get('XDG_DATA_HOME') or home/'.local/share')
        snip=data/'applications/ion-region-snip.desktop'
        if snip.is_file() and bytes(target/'snip.py') in snip.read_bytes():
            raise SystemExit('Switch to region capture first with python3 -B screenshots.py region, or use rollback.sh for a full restore.')
    check_service()
    backup()
    folder.mkdir(parents=True,exist_ok=True)
    stage=folder/('build-'+stamp)
    prev=folder/('previous-'+stamp)
    if not restore:
        # restore-look.py can supply an older release predating the snipping tool.
        build(source or root.parent/'desktop',stage,legacy=source is not None)
    check_service()
    try:
        ctl('stop',unit)
        if target.exists():target.rename(prev)
        if not restore:stage.rename(target)
        for p,src in entries:
            if restore:
                p.unlink(missing_ok=True)
                continue
            p.parent.mkdir(parents=True,exist_ok=True)
            text=src.read_text().replace('/opt/ion-workspace',str(target)).replace('ion_native.py\n','ion_native.py --desktop\n')
            if not (target/'assets/ion.svg').exists():
                icon='workspace.png' if (target/'assets/workspace.png').is_file() else 'desk.svg'
                text=text.replace('Name=Ion Workspace','Name=Workspace').replace('/assets/ion.svg','/assets/'+icon)
            p.write_text(text+'\n'+managed+'\n')
            subprocess.run(['desktop-file-validate',str(p)],check=True)
        launch(Path('/opt/ion-workspace') if restore else target)
    except BaseException:
        ctl('stop',unit)
        if target.exists() and not stage.exists() and not restore:target.rename(stage)
        if prev.exists():prev.rename(target)
        for p,text in old.items():
            if text is not None:p.write_text(text)
            elif p.exists() and managed in p.read_text():p.unlink()
        ctl('daemon-reload');ctl('start',unit)
        raise
    if restore:
        import dbus
        obj=dbus.SessionBus().get_object('org.kde.kglobalaccel','/kglobalaccel')
        obj.unregister('ion-workspace','ion-controls',dbus_interface='org.kde.KGlobalAccel')
    subprocess.run(['kbuildsycoca6','--noincremental'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)

if __name__=='__main__':
    if sys.argv[1:] not in ([],['--restore'],['--next-login']):
        raise SystemExit('Usage: deploy.py [--restore | --next-login]')
    deploy('--restore' in sys.argv,defer='--next-login' in sys.argv)
