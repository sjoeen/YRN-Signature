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

def claim_instance(state,lock,controls):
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
            if not surface.links.reveal_home():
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
        if not claim_instance(state,lock,controls):return 0
        return run_desktop(home,state,live,controls)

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

