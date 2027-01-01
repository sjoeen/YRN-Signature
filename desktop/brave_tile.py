"""Fit a newly requested native Brave window inside its Horizon tile on KWin."""
from PyQt6 import sip
from PyQt6.QtCore import QObject, Qt, QTimer
from PyQt6.QtWidgets import QFrame, QVBoxLayout

from common import simple
from personal import Browser
from window_links import is_brave


class _BraveLaunch(QObject):
    """Keep a launch reserved even if the initiating tile disappears."""

    def __init__(self, links, before):
        super().__init__(links)
        self.links, self.before = links, before
        self.joined = set()
        self.timeout = QTimer(self, singleShot=True, interval=7000)
        self.timeout.timeout.connect(self.release)

    def wait_for_window(self):
        self.timeout.start()
        self.links.changed.connect(self.observe)
        self.observe()

    def observe(self):
        if any(w['id'] not in self.before and is_brave(w) and w.get('normal', True)
               for w in self.links.windows):
            self.release()

    def release(self):
        if self.links._brave_launch is self:
            self.links._brave_launch = None
        self.timeout.stop()
        self.deleteLater()


class BraveTile(Browser):
    """Horizon is the start page. Brave owns all tabs, sign-in and playback."""

    native_min_width = 536

    def __init__(self, api):
        super().__init__(api)
        self.links = api.host.links
        self.pending = QTimer(self, singleShot=True, interval=7000)
        self.pending.timeout.connect(self._missed)
        self.settle = QTimer(self, singleShot=True, interval=180)
        self.settle.timeout.connect(self._attach)
        self.ticket = None
        self.window_id = None
        self.cover = QFrame(self)
        self.cover.setObjectName('braveHost')
        self.cover.setStyleSheet('QFrame#braveHost {background: #211c30;}')
        box = QVBoxLayout(self.cover)
        box.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.restore_button = simple('Return to Brave', self.focus_browser, primary=True)
        box.addWidget(self.restore_button)
        box.addWidget(simple('Detach window', self.detach))
        self.cover.hide()
        self.links.changed.connect(self._windows)

    def visit(self, url):
        if not self.isVisible() or self.pending.isActive():
            return
        if self.window_id:
            self.focus_browser()
            return
        if '://' not in url:
            url = 'https://' + url
        if not self.valid(url):
            self.api.toast('Choose an HTTP or HTTPS website.')
            return
        # A browser may share one process across all its windows. Never guess
        # between two simultaneous YRN launches, or move a pre-existing window.
        launch = getattr(self.links, '_brave_launch', None)
        if launch is not None and launch.before is not None:
            self.api.toast('Wait for your other Brave window to open.')
            return
        before = self.links.snapshot_ids() if launch is None else None
        if before is None:
            # Without a baseline even the first KWin report may predate this
            # window. Keep opening links separately for the launch interval
            # so another tile cannot claim a late window from this request.
            if launch is None:
                launch = self.links._brave_launch = _BraveLaunch(self.links, None)
            launch.timeout.start()
            self.api.rpc('web', {'url': url, 'app': 'Brave'})
            self.api.toast('Brave will open separately. Use Fit to widget in the sidebar.')
            return
        ticket = self.ticket = self.links._brave_launch = _BraveLaunch(self.links, before)
        self.candidates = set()
        self.started = False
        self.pending.start()

        def done(result, error):
            if sip.isdeleted(self) or self.ticket is not ticket:
                # A failed request cannot produce a late window. Other tiles
                # can retry immediately, even when this tile was closed.
                if (error or not result) and not sip.isdeleted(ticket):
                    ticket.release()
                return
            if error or not result:
                self._cancel()
                self.api.toast(error or 'Brave could not open the link.')
                return
            self.started = True
            self.api.set('horizon.visits', [url] + [u for u in self.visits if u != url][:17])
            self._windows()

        self.api.rpc('web', {'url': url, 'app': 'Brave', 'new_window': True}, done)

    def _cancel(self, *, outstanding=False):
        self.pending.stop()
        self.settle.stop()
        if self.ticket is not None and getattr(self.links, '_brave_launch', None) is self.ticket:
            if outstanding and not self.candidates:
                # Keep the launch serialized until the window has mapped. A
                # second tile must never be able to close the first one's app.
                self.ticket.wait_for_window()
            else:
                self.ticket.release()
        self.ticket = None

    def _missed(self):
        self._cancel(outstanding=True)
        self.api.toast('Could not identify one new Brave window. Use Fit to widget in the sidebar.')

    def _windows(self):
        if self.window_id and self.links.bound_id(self) != self.window_id:
            self.detach()
        if self.window_id and not self.isVisible():
            # Switching away from Home can restore a client after its tile
            # was minimized. An explicit activation restores the tile instead.
            if any(w['id'] == self.window_id and not w['active'] and not w['minimized']
                   for w in self.links.windows):
                self.links.park(self.window_id, background=True)
            return
        if not self.ticket or not self.isVisible():
            return
        self.candidates.update(w['id'] for w in self.links.windows
                               if w['id'] not in self.ticket.before and is_brave(w) and w.get('normal', True))
        if len(self.candidates) > 1:
            self._missed()
        elif self.started and self.candidates and not self.settle.isActive():
            self.settle.start()

    def _attach(self):
        # A second candidate can arrive inside KWin's 50 ms event batch while
        # the settle timer fires. Flushing it can cancel the pending ticket.
        if self.links.snapshot_ids() is None:
            self._cancel(outstanding=True)
            return
        if not self.ticket or not self.started or not self.isVisible() or len(self.candidates) != 1:
            return
        wid = next(iter(self.candidates))
        if wid in self.ticket.joined:
            # The user chose a destination already. Leave it alone, including
            # a detached or inactive tab, without prompting them to fit again.
            self._cancel()
            return
        candidate = next((w for w in self.links.windows if w['id'] == wid), None)
        if (not candidate or not candidate['active'] or candidate['minimized']
                or not is_brave(candidate) or not candidate.get('normal', True)):
            return
        host = self.api.host
        if (wid in self.links._bound.values() or
                any(wid in host.tiles[key].body.members for key in getattr(host, 'linked', ()))
                or not self.links.bind(self, wid)):
            self._missed()
            return
        self._cancel()
        self.window_id = wid
        self.q.suggestions.dismiss()
        self.center.hide()
        self.recent.hide()
        self.dl.hide()
        self.cover.setGeometry(self.rect())
        self.cover.show()
        self.cover.raise_()
        self._refresh_sidebar()

    def _refresh_sidebar(self):
        host = self.api.host
        if hasattr(host, 'window_list'):
            host.window_list()
        if hasattr(host, 'shelf'):
            host.shelf.dismiss()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.cover.setGeometry(self.rect())

    def focus_browser(self):
        return bool(self.window_id and self.links.bound_id(self) == self.window_id and self.links.fit(self))

    def hideEvent(self, event):
        self._cancel(outstanding=True)
        if not event.spontaneous() and self.window_id and self.links.bound_id(self) == self.window_id:
            self.links.park(self.window_id)
        super().hideEvent(event)

    def showEvent(self, event):
        super().showEvent(event)
        if self.window_id and self.links.bound_id(self) == self.window_id:
            self.links.release_parked([self.window_id])

    def detach(self):
        self._cancel(outstanding=True)
        if not self.window_id:
            return
        if self.window_id and self.links.bound_id(self) == self.window_id:
            self.links.unbind(self)
            self.links.release_parked([self.window_id])
        self.window_id = None
        self.cover.hide()
        self.center.show()
        self.recent.show()
        self.dl.show()
        self._refresh_sidebar()

    def close_browser(self):
        # Only the widget's explicit close button asks the client to close.
        # A workspace shutdown or layout change must leave the session alive.
        wid = self.links.bound_id(self)
        self.detach()
        if wid:
            self.links.request_close(wid)
