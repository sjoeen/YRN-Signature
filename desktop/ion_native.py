"""Native Qt/KDE desktop with optional embedded Ion tabs."""
import sys,os
from pathlib import Path

def attach(surface,layer=1,keyboard=2):
    import ctypes
    from PyQt6 import sip
    # KDE LayerShellQt 6 on Wayland. These are the public Window API signatures
    # exported by Kubuntu's library, for which PyQt supplies no Python wrapper.
    lib=ctypes.CDLL('libLayerShellQtInterface.so.6')
    ptr=ctypes.c_void_p
    def method(name,result,*args):
        f=getattr(lib,'_ZN12LayerShellQt6Window'+name)
        f.restype=result;f.argtypes=list(args)
        return f
    obtain=method('3getEP7QWindow',ptr,ptr)
    settings=[(method(symbol,None,ptr,ctypes.c_int),value) for symbol,value in [
        ('8setLayerENS0_5LayerE',layer),('10setAnchorsE6QFlagsINS0_6AnchorEE',15),
        ('16setExclusiveZoneEi',0),('24setKeyboardInteractivityENS0_21KeyboardInteractivityE',keyboard)]]
    surface.winId()
    native=obtain(sip.unwrapinstance(surface.windowHandle()))
    if not native:raise RuntimeError('KDE desktop layer unavailable')
    for fn,value in settings:fn(native,value)
    surface._layer=lib

def handle_stop(app,surface):
    # A service stop must not be mistaken for Alt+F4 on the desktop layer.
    import signal
    from PyQt6 import sip
    from PyQt6.QtCore import QTimer
    def stop():
        if not sip.isdeleted(surface):
            surface._service_stop=True
            surface.close()
        app.exit(0)
    def schedule(*_):
        QTimer.singleShot(0,stop)
    signal.signal(signal.SIGINT,schedule)
    signal.signal(signal.SIGTERM,schedule)

def _managed_autostart():
    # Both installed launchers use --desktop. A later Plasma autostart must
    # leave an already running workspace alone. Check the direct service PID
    # as a terminal inside YRN can inherit both the environment and cgroup.
    pid=str(os.getpid())
    if os.getenv('SYSTEMD_EXEC_PID')!=pid:return False
    unit=r'app-ion\x2dworkspace@autostart.service'
    try:groups=Path('/proc/self/cgroup').read_bytes().splitlines()
    except OSError:pass
    else:
        if any(unit.encode() in row.split(b'/') for row in groups):return True
        scope=f'app-ion-workspace-{pid}.scope'.encode()
        if not any(scope in row.split(b'/') for row in groups):return False
    # Plasma can move the workspace into a separate application scope.
    # Confirm ownership in that case without delaying normal launches.
    import subprocess
    try:
        owner=subprocess.check_output(['/usr/bin/systemctl','--user','show',unit,'-p','MainPID','--value'],
                                      stderr=subprocess.DEVNULL,timeout=.3)
    except (OSError,subprocess.SubprocessError):return False
    return owner.strip()==pid.encode()

def claim_instance(state,lock,controls,live):
    """Start a fresh request queue or notify the owner of native.lock."""
    import fcntl
    # Keep the existing filenames for a running pre-update desktop. Serialize
    # only this handoff so a new owner's cleanup cannot erase a concurrent
    # launch. Release the directory lock before importing Qt.
    gate=os.open(state,os.O_DIRECTORY|os.O_RDONLY)
    try:
        fcntl.flock(gate,fcntl.LOCK_EX)
        try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:
            if live and not controls and _managed_autostart():return False
            (state/('controls' if controls else 'reveal')).touch()
            return False
        # A request left over after shutdown or a crash belongs to the old
        # instance. In particular, never reveal Home on its behalf at login.
        for name in ('controls','reveal'):
            path=state/name
            if path.is_file():path.unlink(missing_ok=True)
        return True
    finally:
        os.close(gate)

def watch_requests(app,surface,state,open_controls):
    """Handle requests sent while this instance was starting and future launches."""
    from PyQt6.QtCore import QTimer,QFileSystemWatcher,Qt
    controls=state/'controls'
    reveal=state/'reveal'
    def process():
        nonlocal open_controls
        pending=controls.is_file()
        requested=reveal.is_file()
        if not (open_controls or pending or requested):return
        if pending:controls.unlink(missing_ok=True)
        if requested:reveal.unlink(missing_ok=True)
        # Consume a launch during a lock without changing the desktop that
        # will appear on unlock. KWin also checks again before taking focus.
        if surface.links.live and surface.links._screen_locked():
            open_controls=False
            return
        # show() alone leaves an ordinary window minimized. Preserve its
        # previous maximized/fullscreen state and leave layer surfaces alone.
        restored=not hasattr(surface,'_layer') and surface.isMinimized()
        if restored:
            surface.setWindowState(surface.windowState() & ~Qt.WindowState.WindowMinimized)
            surface.show()
        if open_controls or (pending and restored):
            open_controls=False
            surface.center.open_page()
        elif pending:surface.center.toggle()
        if requested:
            surface.clean=False
            surface.arrange()
            if not restored:surface.show()
            # Until the next live start, installed previews still import the
            # previous WindowLinks, which only supports the local reveal above.
            reveal_home=getattr(surface.links,'reveal_home',None)
            if not callable(reveal_home) or not reveal_home():
                surface.toast('Workspace is on your desktop. Minimize other apps to see it.')
    watcher=QFileSystemWatcher(app)
    watcher.directoryChanged.connect(process)
    if not watcher.addPath(str(state)):
        timer=QTimer(app)
        timer.timeout.connect(process)
        timer.start(250)
    QTimer.singleShot(0,process)

def include_flatpak_apps(home):
    # Gio caches the search path. The first installation can create this
    # directory after the desktop has started.
    dirs=(os.environ.get('XDG_DATA_DIRS') or '/usr/local/share:/usr/share').split(os.pathsep)
    exports=str(home/'.local/share/flatpak/exports/share')
    if exports not in dirs:
        os.environ['XDG_DATA_DIRS']=os.pathsep.join([*dirs,exports])

def activate_update(current):
    """Publish under the instance lock, returning a previous startup function on rollback."""
    if not any(current.glob('.ion-entry-*')):return
    import fcntl
    fd=os.open(current.parent,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:
        fcntl.flock(fd,fcntl.LOCK_EX)
        return _activate_update(current)
    finally:os.close(fd)

def _previous_desktop(entry,source):
    """Load a known launcher without claiming the instance a second time."""
    lines=source.splitlines()
    if b'def run_desktop(home,state,live,controls):' not in lines:return
    if not (b'def claim_instance(state,lock,controls):' in lines or
            b'def claim_instance(state,lock,controls,live):' in lines):return
    try:
        import runpy
        runner=runpy.run_path(str(entry)).get('run_desktop')
        if callable(runner):return runner
    except (Exception,SystemExit) as exc:
        print('Restarting previous YRN launcher:',exc,file=sys.stderr)

def _activate_update(current):
    import ctypes
    import hashlib
    import json
    import re
    saved=list(current.glob('.ion-entry-*'))
    if not saved:return
    # The update changes only ion_native.py in a running install. All lazy
    # imports of the previous instance keep using that instance's modules.
    if len(saved)!=1 or not re.fullmatch(r'\.ion-entry-[0-9]{8}-[0-9]{6}',saved[0].name):
        raise SystemExit('Unexpected YRN update marker.')
    original=saved[0]
    other=current.parent/('previous-'+original.name.removeprefix('.ion-entry-'))
    entry=current/'ion_native.py'
    if original.is_symlink() or original.stat().st_uid!=os.getuid():
        raise SystemExit('Unexpected YRN backup launcher.')
    if original.samefile(entry):
        original.unlink()
        return
    try:
        for item in (other, other/'.ion-managed', other/'ion_native.py'):
            if item.is_symlink() or item.stat().st_uid!=os.getuid():
                raise OSError('Unexpected YRN update path')
        if not (other/'.ion-managed').is_file() or entry.read_bytes()!=(other/'ion_native.py').read_bytes():
            raise OSError('The staged YRN launcher changed')
        expected=json.loads((other/'.ion-managed').read_bytes())
        files={}
        for path in other.rglob('*'):
            if path.is_symlink():raise OSError('Linked file in the staged YRN package')
            if path!=other/'.ion-managed' and path.is_file():
                files[str(path.relative_to(other))]=hashlib.sha256(path.read_bytes()).hexdigest()
        if files!=expected:raise OSError('The staged YRN package changed')
        rename=ctypes.CDLL(None,use_errno=True).renameat2
        rename.argtypes=[ctypes.c_int,ctypes.c_char_p,ctypes.c_int,ctypes.c_char_p,ctypes.c_uint]
        rename.restype=ctypes.c_int
        if rename(-100,os.fsencode(other),-100,os.fsencode(current),2):  # RENAME_EXCHANGE
            raise OSError(ctypes.get_errno(),os.strerror(ctypes.get_errno()))
    except (OSError,ValueError,RecursionError) as exc:
        # An absent or unreadable staged release must not leave a blank desktop.
        # Reclaiming the lock would discard requests received during verification.
        try:
            prior=original.read_bytes()
            same_launcher=prior==entry.read_bytes()
        except OSError:
            prior=b''
            same_launcher=False
        original.replace(entry)
        print('Keeping previous YRN release:',exc,file=sys.stderr)
        if same_launcher:return
        # Load the restored code before another installer can replace it.
        # Only enter its event loop after activate_update releases the folder.
        runner=_previous_desktop(entry,prior)
        if runner is not None:return runner
        os.execv(sys.executable,[sys.executable,'-B',str(entry),*sys.argv[1:]])
    # At this point the active directory is a complete package. A failure to
    # tidy the rollback copy must not prevent sign-in.
    try:(other/original.name).replace(other/'ion_native.py')
    except OSError as exc:print('Previous launcher retained at',other/original.name,exc,file=sys.stderr)

def main():
    live='--desktop' in sys.argv and '--test' not in sys.argv
    if sys.platform!='linux' or os.geteuid()==0:
        raise SystemExit('Open the workspace from your regular Kubuntu desktop account.')
    os.umask(0o077)
    home=Path.home()
    state=home/'.local/state'/('ion' if live else 'ion-dev')
    state.mkdir(parents=True,exist_ok=True,mode=0o700)
    controls='--controls' in sys.argv
    with (state/'native.lock').open('a+b') as lock:
        if not claim_instance(state,lock,controls,live):return 0
        fallback=activate_update(Path(__file__).resolve().parent) if live else None
        return (fallback or run_desktop)(home,state,live,controls)

def run_desktop(home,state,live,controls):
    if live:
        os.environ['ION_LIVE']='1'
        include_flatpak_apps(home)
    else:
        os.environ.pop('ION_LIVE',None)
        if '--window' not in sys.argv:sys.argv.append('--window')
    from PyQt6 import sip
    from PyQt6.QtCore import Qt
    from PyQt6.QtWidgets import QApplication
    from common import Api,backend,STYLE
    from desktop import Desktop
    QApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts)
    app=QApplication(sys.argv)
    app.setApplicationName('Workspace');app.setDesktopFileName('ion-workspace')
    app.setApplicationDisplayName('Workspace')
    app.setStyle('Fusion');app.setStyleSheet(STYLE)
    api=Api(state)
    app.setWindowIcon(api.icon('workspace'))
    surface=Desktop(api)
    surface.setGeometry(app.primaryScreen().availableGeometry())
    if app.platformName().startswith('wayland') and '--window' not in sys.argv:
        try:attach(surface)
        except (OSError,RuntimeError,AttributeError) as exc:print(str(exc),file=sys.stderr)
    if '--window' in sys.argv:
        surface.setWindowFlags(Qt.WindowType.Window)
        surface.showMaximized()
    else:surface.show()
    if live and hasattr(surface,'_layer'):
        from controls import register_shortcut
        try:
            surface.center.make_layer(attach)
            print('Desktop controls ready. Meta+Space registered:',register_shortcut(surface),flush=True)
        except (OSError,RuntimeError,AttributeError) as exc:
            surface.center.setParent(surface)
            print('Using desktop controls:',exc,file=sys.stderr)
    app.aboutToQuit.connect(api.save)
    backend.listen_alerts()
    watch_requests(app,surface,state,controls)
    handle_stop(app,surface)
    result=app.exec()
    # Destroy Qt objects and any embedded KParts while the application and
    # Python bindings are still available, including the independent layer.
    app.removeEventFilter(surface)
    if surface.center.shell and not sip.isdeleted(surface.center):
        sip.delete(surface.center)
    sip.delete(surface)
    Path(backend.notify_socket()).unlink(missing_ok=True)
    return result

if __name__=='__main__':sys.exit(main())

