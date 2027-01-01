"""Fit a newly requested native Brave window inside its Horizon tile on KWin."""
from uuid import uuid4

from PyQt6 import sip
from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtWidgets import QFrame, QVBoxLayout

from common import simple
from personal import Browser
from window_links import is_brave


_SEPARATE = 'Brave will open separately. Use Fit to widget in the sidebar.'


class _BraveLaunch:
    """A new native window must first show this request's temporary title."""

    def __init__(self, url, before):
        self.url, self.before = url, before
        self.launch_id = uuid4().hex
        self.joined = set()
        self.candidates = set()
        self.started = False

    def observe(self, windows):
        # The destination soon replaces the temporary title. Retain the KWin
        # ID from that observation, including if it predated the RPC reply.
        marker = 'YRN-' + self.launch_id
        for w in windows:
            if (w['id'] not in self.before and w.get('normal', True) and is_brave(w)
                    and w['title'].partition(' ')[0] == marker):
                self.candidates.add(w['id'])


class BraveTile(Browser):
    """Horizon is the start page. Brave owns all tabs, sign-in and playback."""

    native_min_width = 536

    def __init__(self, api):
        super().__init__(api)
        self.links = api.host.links
        self.pending = QTimer(self, singleShot=True)
        self.pending.timeout.connect(self._timeout)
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
        if getattr(self.links, '_brave_launch', None) is not None:
            self.api.toast('Wait for your other Brave window to open.')
            return
        before = self.links.snapshot_ids()
        if not self.isVisible():
            return
        if before is None and not self.links._watching:
            self._separate(url)
            return
        self.ticket = self.links._brave_launch = _BraveLaunch(url, before)
        if before is None:
            # The observer has just started. Allow a first status, even if it
            # describes an empty desktop and therefore emits no changed signal.
            self.pending.start(250)
        else:
            self._launch(self.ticket)

    def _separate(self, url):
        self.api.rpc('web', {'url': url, 'app': 'Brave'})
        self.api.toast(_SEPARATE)

    def _timeout(self):
        ticket = self.ticket
        if ticket is None:
            return
        if ticket.before is not None:
            self._missed()
            return
        ticket.before = self.links.snapshot_ids()
        if self.ticket is not ticket:
            return  # The pending status hid or closed this tile.
        if ticket.before is None:
            self._cancel()
            self._separate(ticket.url)
        else:
            self._launch(ticket)

    def _launch(self, ticket):
        self.pending.start(7000)
        url = ticket.url

        def done(result, error):
            if sip.isdeleted(self) or self.ticket is not ticket:
                return
            if error or not result:
                self._cancel()
                self.api.toast(error or 'Brave could not open the link.')
                return
            self.api.set('horizon.visits', [url] + [u for u in self.visits if u != url][:17])
            if result == 'separate':
                self._cancel()
                self.api.toast(_SEPARATE)
                return
            ticket.started = True
            self._windows()

        self.api.rpc('web', {'url': url, 'app': 'Brave', 'new_window': True,
                             'launch_id': ticket.launch_id}, done)

    def _cancel(self):
        self.pending.stop()
        self.settle.stop()
        # Each retry has a fresh marker. Even a very late window from a
        # canceled launch can never supply the identity for the next one.
        if self.ticket is not None and getattr(self.links, '_brave_launch', None) is self.ticket:
            self.links._brave_launch = None
        self.ticket = None

    def _missed(self):
        self._cancel()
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
        ticket = self.ticket
        if ticket is None or ticket.before is None or not self.isVisible():
            return
        ticket.observe(self.links.windows)
        if len(ticket.candidates) > 1:
            self._missed()
        elif ticket.started and ticket.candidates and not self.settle.isActive():
            self.settle.start()

    def _attach(self):
        # A second candidate can arrive inside KWin's 50 ms event batch while
        # the settle timer fires. Flushing it can cancel the pending ticket.
        if self.links.snapshot_ids() is None:
            self._missed()
            return
        ticket = self.ticket
        if not ticket or not ticket.started or not self.isVisible() or len(ticket.candidates) != 1:
            return
        wid = next(iter(ticket.candidates))
        if wid in ticket.joined:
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
        self._cancel()
        if not event.spontaneous() and self.window_id and self.links.bound_id(self) == self.window_id:
            self.links.park(self.window_id)
        super().hideEvent(event)

    def showEvent(self, event):
        super().showEvent(event)
        if self.window_id and self.links.bound_id(self) == self.window_id:
            self.links.release_parked([self.window_id])

    def detach(self):
        self._cancel()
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
