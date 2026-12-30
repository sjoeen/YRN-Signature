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
    path=root/'backups'/('before-deploy-'+stamp+'.tar.gz')
    with tarfile.open(path,'x:gz') as tar:
        for src in (home/'.config/plasma-org.kde.plasma.desktop-appletsrc',home/'.config/plasmashellrc',
                    home/'.config/kglobalshortcutsrc',home/'.config/kcminputrc',
                    home/'.config/gtkrc',home/'.config/gtkrc-2.0',home/'.local/state/ion/state.json',
                    *[p for p,_ in entries],target):
            if src.is_file() or src.is_dir():tar.add(src,arcname=str(src.relative_to(home)))
    print('Backup',path.name,flush=True)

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

def deploy(restore,source=None):
    os.umask(0o077)
    if os.getuid()==0:raise SystemExit('Use your ordinary Kubuntu session.')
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
        shutil.copytree(source or root.parent/'desktop',stage,ignore=shutil.ignore_patterns('__pycache__','*.pyc'))
        for file in stage.glob('*.py'):compile(file.read_bytes(),str(file),'exec')
        (stage/'.ion-managed').touch()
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
    if sys.argv[1:] not in ([],['--restore']):raise SystemExit('Usage: deploy.py [--restore]')
    deploy('--restore' in sys.argv)
