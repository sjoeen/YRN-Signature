"""Window-only, user-granted Wayland thumbnails for the visible story card.

The desktop portal owns the picker. Its restricted PipeWire remote is never
replaced with a default connection. Closing a card ends its grant and stream.
"""
import os
import uuid
from contextlib import suppress

from PyQt6 import sip
from PyQt6.QtCore import QObject, QTimer, Qt
from PyQt6.QtGui import QImage, QPixmap
from PyQt6.QtWidgets import QApplication

SERVICE = 'org.freedesktop.portal.Desktop'
ROOT = '/org/freedesktop/portal/desktop'
CAST = 'org.freedesktop.portal.ScreenCast'
SESSION = 'org.freedesktop.portal.Session'
REQUEST = 'org.freedesktop.portal.Request'
WINDOW = 2
WIDTH, HEIGHT = 336, 168


def can_preview(host, wid):
    import backend
    return (bool(wid) and not backend.DEV and os.getenv('ION_LIVE') == '1'
            and QApplication.platformName().startswith('wayland')
            and host.links._known(wid))


def pipeline(gst, fd, node, serial):
    # No files, full-size snapshots, audio sources, recording or networking.
    graph = gst.parse_launch(
        'pipewiresrc name=window always-copy=true ! '
        'queue leaky=downstream max-size-buffers=1 ! '
        'videorate drop-only=true max-rate=10 ! videoconvertscale add-borders=true ! '
        f'video/x-raw,format=RGBx,width={WIDTH},height={HEIGHT},pixel-aspect-ratio=1/1 ! '
        'appsink name=thumb sync=false enable-last-sample=false drop=true max-buffers=1')
    source = graph.get_by_name('window')
    source.set_property('fd', fd)
    if serial:
        source.set_property('target-object', str(serial))
    else:
        source.set_property('path', str(node))
    return graph


class WindowPreview(QObject):
    """One short-lived portal session. No popup or access request on hover."""

    def __init__(self, shelf, wid):
        super().__init__(shelf)
        self.shelf, self.wid = shelf, wid
        self.bus = self.session = self.request = self.match = None
        self.card = self.graph = self.sink = self.fd = None
        self.stopped = False
        self.focus_attempts = 0
        self.deadline = QTimer(self, singleShot=True)
        self.deadline.timeout.connect(self.failed)
        self.frames = QTimer(self, interval=100)
        self.frames.timeout.connect(self.poll)
        self.settle = QTimer(self, singleShot=True, interval=250)
        self.settle.timeout.connect(self.attach)
        shelf.host.links.changed.connect(self.check_target)
        QApplication.instance().applicationStateChanged.connect(self.app_state)
        QApplication.instance().aboutToQuit.connect(self.close)

    def start(self):
        if not can_preview(self.shelf.host, self.wid):
            self.close()
            return
        try:
            import dbus
            from dbus.mainloop.glib import DBusGMainLoop
            import gi
            gi.require_version('Gst', '1.0')
            from gi.repository import Gst
            Gst.init(None)
            self.gst = Gst
            self.bus = dbus.SessionBus(private=True, mainloop=DBusGMainLoop())
            self.owner = self.bus.get_unique_name()[1:].replace('.', '_')
            token = 's' + uuid.uuid4().hex
            self.expected_session = f'{ROOT}/session/{self.owner}/{token}'
            self.deadline.start(90000)
            self.ask('CreateSession', '', [], {'session_handle_token': token}, self.created)
        except Exception:
            self.failed()

    def ask(self, method, signature, args, options, callback):
        # Subscribe before sending the request so a quick answer cannot be lost.
        token = 'r' + uuid.uuid4().hex
        options['handle_token'] = token
        path = f'{ROOT}/request/{self.owner}/{token}'
        self.request = path

        def response(code, results):
            if self.stopped or self.request != path:
                return
            self.request = None
            try:
                self.match.remove()
                self.match = None
                if code == 1:
                    self.close()
                elif code:
                    self.failed()
                else:
                    callback(results)
            except Exception:
                self.failed()

        def check_path(reply):
            if not self.stopped and str(reply) != path:
                self.failed()

        self.match = self.bus.add_signal_receiver(response, 'Response', REQUEST, SERVICE, path)
        self.bus.call_async(SERVICE, ROOT, CAST, method, signature + 'a{sv}',
                            [*args, options], check_path, self.failed, timeout=5)

    def created(self, results):
        import dbus
        if str(results['session_handle']) != self.expected_session:
            self.failed()
            return
        self.session = self.expected_session
        self.bus.add_signal_receiver(self.close, 'Closed', SESSION, SERVICE, self.session)
        self.ask('SelectSources', 'o', [self.session],
                 {'types': dbus.UInt32(WINDOW), 'multiple': False}, self.selected)

    def selected(self, _):
        self.ask('Start', 'os', [self.session, ''], {}, self.started)

    def started(self, results):
        streams = results['streams']
        if len(streams) != 1:
            self.failed()
            return
        node, props = streams[0]
        self.node = int(node)
        self.serial = int(props.get('pipewire-serial', 0))
        # Older portals lack source_type, but we only requested WINDOW.
        if int(props.get('source_type', WINDOW)) != WINDOW or not 0 < self.node < 2**32 - 1:
            self.failed()
            return
        self.bus.call_async(SERVICE, ROOT, CAST, 'OpenPipeWireRemote', 'oa{sv}',
                            [self.session, {}], self.remote, self.failed, timeout=5)

    def remote(self, handle):
        if self.stopped:
            return
        try:
            self.fd = handle.take()
            if self.fd < 0:
                self.failed()
                return
            # The picker window can cause a rail rebuild as it closes.
            self.settle.start()
        except Exception:
            self.failed()

    def attach(self):
        if self.stopped:
            return
        if QApplication.applicationState()!=Qt.ApplicationState.ApplicationActive:
            # KDE can close its picker just before returning keyboard focus.
            # Never start a video stream over an inactive desktop.
            self.focus_attempts+=1
            if self.focus_attempts<6:self.settle.start()
            else:self.close()
            return
        try:
            self.card = self.shelf.return_to_preview(self)
            if not self.card:
                self.close()
                return
            self.graph = pipeline(self.gst, self.fd, self.node, self.serial)
            self.sink = self.graph.get_by_name('thumb')
            if self.graph.set_state(self.gst.State.PLAYING) == self.gst.StateChangeReturn.FAILURE:
                self.failed()
                return
            self.deadline.start(8000)
            self.frames.start()
        except Exception:
            self.failed()

    def check_target(self):
        if not self.shelf.host.links._known(self.wid):
            self.close()

    def app_state(self, state):
        # The portal picker itself takes focus while permission is pending.
        if self.card and state != Qt.ApplicationState.ApplicationActive:
            self.close()

    def poll(self):
        if self.stopped:
            return
        try:
            if (QApplication.applicationState()!=Qt.ApplicationState.ApplicationActive
                    or not self.card or sip.isdeleted(self.card) or not self.card.isVisible()):
                self.close()
                return
            end = self.gst.MessageType.ERROR | self.gst.MessageType.EOS
            if self.graph.get_bus().pop_filtered(end):
                self.failed()
                return
            sample = self.sink.emit('try-pull-sample', 0)
            if not sample:
                return
            buffer = sample.get_buffer()
            if buffer.get_size() != WIDTH * HEIGHT * 4:
                self.failed()
                return
            pixels = buffer.extract_dup(0, buffer.get_size())
            image = QImage(pixels, WIDTH, HEIGHT, WIDTH * 4, QImage.Format.Format_RGBX8888)
            self.card.preview = QPixmap.fromImage(image.copy())
            self.card.update()
            self.deadline.stop()
        except Exception:
            self.failed()

    def failed(self, *_):
        if self.stopped:
            return
        self.close()
        if not sip.isdeleted(self.shelf.host):
            self.shelf.host.toast('Window preview unavailable. Select a window in the KDE picker.')

    def close(self, *_):
        if self.stopped:
            return
        self.stopped = True
        for timer in (self.frames, self.deadline, self.settle):
            timer.stop()
        if self.shelf.pending is self:
            self.shelf.pending = None
        if self.card and not sip.isdeleted(self.card):
            with suppress(RuntimeError):
                self.card.end_preview()
        self.card = None
        if self.graph is not None:
            with suppress(Exception):
                self.graph.set_state(self.gst.State.NULL)
            self.sink = self.graph = None
        if self.fd is not None:
            try:
                os.close(self.fd)
            except OSError:
                pass
            self.fd = None
        if self.bus is not None:
            # This connection belongs only to this grant. Disconnect is also a
            # fail-safe if the service disappeared or a request raced teardown.
            for path, interface in ((self.request, REQUEST), (self.session, SESSION)):
                if path:
                    try:
                        self.bus.call_async(SERVICE, path, interface, 'Close', '', [], None, None)
                    except Exception:
                        pass
            with suppress(Exception):
                self.bus.close()
            self.bus = self.match = None
        self.deleteLater()
