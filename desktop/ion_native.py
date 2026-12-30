"""Native Qt/KDE desktop with optional embedded Ion tabs."""
import sys,os,ctypes,signal
from pathlib import Path
from PyQt6 import sip
from PyQt6.QtCore import Qt,QSize,QTimer
from PyQt6.QtGui import QIcon,QFont
from PyQt6.QtWidgets import QApplication

def attach(surface,layer=1,keyboard=2):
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
    def stop():
        if not sip.isdeleted(surface):
            surface._service_stop=True
            surface.close()
        app.exit(0)
    def schedule(*_):
        QTimer.singleShot(0,stop)
    signal.signal(signal.SIGINT,schedule)
    signal.signal(signal.SIGTERM,schedule)

def main():
    live='--desktop' in sys.argv and '--test' not in sys.argv
    if live:
        os.environ['ION_LIVE']='1'
        # Include per-user Flatpak launchers even before the next Plasma login.
        dirs=(os.environ.get('XDG_DATA_DIRS') or '/usr/local/share:/usr/share').split(os.pathsep)
        exports=Path.home()/'.local/share/flatpak/exports/share'
        if exports.is_dir() and str(exports) not in dirs:
            os.environ['XDG_DATA_DIRS']=os.pathsep.join([*dirs,str(exports)])
    else:
        os.environ.pop('ION_LIVE',None)
        if '--window' not in sys.argv:sys.argv.append('--window')
    from common import Api,backend,STYLE
    from desktop import Desktop
    import personal,tools_native,media_native,preferences
    if sys.platform!='linux' or os.geteuid()==0:
        raise SystemExit('Open the workspace from your regular Kubuntu desktop account.')
    os.umask(0o077)
    import fcntl
    home=Path.home()
    state=home/'.local/state'/('ion' if live else 'ion-dev')
    state.mkdir(parents=True,exist_ok=True,mode=0o700)
    lock=(state/'native.lock').open('a+b')
    try:fcntl.flock(lock.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
    except BlockingIOError:
        (state/('controls' if '--controls' in sys.argv else 'reveal')).touch()
        return 0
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
    surface.show()
    if live and hasattr(surface,'_layer'):
        from controls import register_shortcut
        try:
            surface.center.make_layer(attach)
            print('Desktop controls ready. Meta+Space registered:',register_shortcut(surface),flush=True)
        except (OSError,RuntimeError,AttributeError) as exc:
            surface.center.setParent(surface)
            print('Using desktop controls:',exc,file=sys.stderr)
    if '--controls' in sys.argv:QTimer.singleShot(350,surface.center.open_page)
    if '--window' in sys.argv:surface.setWindowFlags(Qt.WindowType.Window);surface.showMaximized()
    app.aboutToQuit.connect(api.save)
    backend.listen_alerts()
    def reveal():
        if (state/'controls').is_file():
            (state/'controls').unlink(missing_ok=True)
            surface.center.toggle()
        if (state/'reveal').is_file():
            (state/'reveal').unlink(missing_ok=True);surface.clean=False;surface.arrange();surface.show()
            surface.toast('Workspace is on your desktop. Minimize other apps to see it.')
    timer=QTimer(app);timer.timeout.connect(reveal);timer.start(1200)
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

