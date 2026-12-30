"""In-process KDE Konsole session for the desktop. Never executes saved commands.

The caller supplies a QWidget parent and mounts the widget returned by open().
Konsole starts the interactive shell when shown, owns the PTY and accepts
keyboard input itself. Closing a session or destroying its parent releases it.
"""
import ctypes
from functools import lru_cache
import os
from pathlib import Path
import sysconfig

from PyQt6 import sip
from PyQt6.QtCore import (QEvent, QMetaObject, QMetaType, QObject, QPluginLoader, QRectF,
                          QThread, Qt, pyqtSignal)
from PyQt6.QtGui import QPainterPath, QRegion
from PyQt6.QtWidgets import QApplication, QWidget

import backend


def _function(library, symbol, result, *arguments):
    function = getattr(library, symbol)
    function.restype = result
    function.argtypes = arguments
    return function


class _KonsoleBridge:
    """The KDE Frameworks 6 factory and part accessors have no PyQt bindings.

    Use the system Qt and KF6 libraries only. Allocate the empty QVariantList
    through Qt's own metatype API instead of assuming a particular memory layout.
    """
    def __init__(self):
        lib = Path('/usr/lib') / sysconfig.get_config_var('MULTIARCH')
        path = lib / 'qt6/plugins/kf6/parts/konsolepart.so'
        if not path.is_file():
            raise OSError('Konsole component missing')
        ptr = ctypes.c_void_p
        qt = ctypes.CDLL(str(lib / 'libQt6Core.so.6'))
        addons = ctypes.CDLL(str(lib / 'libKF6CoreAddons.so.6'))
        parts = ctypes.CDLL(str(lib / 'libKF6Parts.so.6'))
        self.allocate = _function(qt, '_ZNK9QMetaType6createEPKv', ptr, ptr, ptr)
        self.release = _function(qt, '_ZNK9QMetaType7destroyEPv', None, ptr, ptr)
        self.create = _function(addons,
            '_ZN14KPluginFactory6createEPKcP7QWidgetP7QObjectRK5QListI8QVariantE',
            ptr, ptr, ctypes.c_char_p, ptr, ptr, ptr)
        self.widget = _function(parts, '_ZN6KParts4Part6widgetEv', ptr, ptr)
        self.loader = QPluginLoader(str(path))
        self.factory = self.loader.instance()
        if not self.factory or not self.factory.inherits('KPluginFactory'):
            raise OSError('Konsole plugin unavailable')

    def new(self, host, owner):
        meta = QMetaType(QMetaType.Type.QVariantList.value)
        meta_ptr = sip.unwrapinstance(meta)
        args = self.allocate(meta_ptr, None)
        if not args:
            raise RuntimeError('Could not initialize Konsole')
        try:
            handle = self.create(sip.unwrapinstance(self.factory), b'KParts::Part',
                                 sip.unwrapinstance(host), sip.unwrapinstance(owner), args)
        finally:
            self.release(meta_ptr, args)
        if not handle:
            raise RuntimeError('Could not create Konsole')
        part = sip.wrapinstance(handle, QObject)
        try:
            if not part.inherits('KParts::Part'):
                raise RuntimeError('Unexpected Konsole component')
            view_ptr = self.widget(handle)
            if not view_ptr:
                raise RuntimeError('No Konsole display')
            view = sip.wrapinstance(view_ptr, QWidget)
            if view.parentWidget() is None:
                view.setParent(host)
            if not host.isAncestorOf(view):
                raise RuntimeError('Unattached Konsole display')
            return part, view
        except Exception:
            part.deleteLater()
            raise


@lru_cache(maxsize=1)
def _bridge():
    return _KonsoleBridge()


class TerminalSession(QObject):
    """One terminal per widget. Only explicit open() may start a real shell."""
    closed = pyqtSignal()

    def __init__(self, host):
        super().__init__(host)
        self.part = self.view = None
        self.closing = False
        QApplication.instance().aboutToQuit.connect(self.close)

    @property
    def running(self):
        return (not self.closing and self.part is not None and not sip.isdeleted(self.part)
                and self.view is not None and not sip.isdeleted(self.view))

    @staticmethod
    def available():
        return not backend.DEV and os.environ.get('ION_LIVE') == '1' and os.geteuid() != 0

    def open(self):
        if not self.available():
            raise RuntimeError('Interactive sessions are available on the live desktop.')
        if QThread.currentThread() != QApplication.instance().thread():
            raise RuntimeError('Open the terminal from the desktop thread.')
        if self.closing:
            raise RuntimeError('The previous shell is still closing.')
        if self.running:
            return self.view
        try:
            self.part, self.view = _bridge().new(self.parent(), self)
        except (AttributeError, OSError, RuntimeError, TypeError) as exc:
            raise RuntimeError('Konsole integration unavailable. Open the external terminal instead.') from exc
        self.part.destroyed.connect(self._ended)
        self.view.setAccessibleName('Interactive terminal')
        self.view.setMinimumSize(0, 0)
        self.view.installEventFilter(self)
        for display in self.displays():
            display.setAccessibleName('Shell input and output')
            display.setProperty('nativeTerminal', True)
            display.installEventFilter(self)
        return self.view

    def eventFilter(self, obj, event):
        if obj is self.view:
            if event.type() == QEvent.Type.Resize:
                path = QPainterPath()
                path.addRoundedRect(QRectF(obj.rect()), 10, 10)
                obj.setMask(QRegion(path.toFillPolygon().toPolygon()))
            return False
        # An embedded KPart has no Konsole main window to own its shortcuts.
        if (event.type() == QEvent.Type.KeyPress and
                event.modifiers() == (Qt.KeyboardModifier.ControlModifier |
                                      Qt.KeyboardModifier.ShiftModifier)):
            fn = {Qt.Key.Key_C: self.copy, Qt.Key.Key_V: self.paste}.get(event.key())
            if fn:
                if not event.isAutoRepeat():
                    fn()
                return True
        return False

    def displays(self):
        if not self.running:
            return []
        return [w for w in self.view.findChildren(QWidget)
                if w.inherits('Konsole::TerminalDisplay')]

    def active_display(self):
        visible = [w for w in self.displays() if w.isVisibleTo(self.view)]
        return next((w for w in visible if w.hasFocus()), visible[0] if visible else None)

    def focus(self):
        display = self.active_display()
        if display:
            display.setFocus(Qt.FocusReason.OtherFocusReason)

    def copy(self):
        display = self.active_display()
        if display:
            QMetaObject.invokeMethod(display, 'copyToClipboard', Qt.ConnectionType.DirectConnection)

    def paste(self):
        display = self.active_display()
        if display:
            # Konsole handles bracketed paste and its native paste protections.
            QMetaObject.invokeMethod(display, 'pasteFromClipboard', Qt.ConnectionType.DirectConnection)

    def close(self):
        if self.running:
            self.closing = True
            self.view.hide()
            self.part.deleteLater()

    def _ended(self):
        self.part = self.view = None
        self.closing = False
        self.closed.emit()
