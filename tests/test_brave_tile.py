"""Drive the Browser widgets with synthetic KWin updates and no real browser."""
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase, main
from unittest.mock import ANY, Mock, call, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'desktop'))
os.environ.update(QT_QPA_PLATFORM='offscreen', DBUS_SESSION_BUS_ADDRESS='unix:path=/nonexistent',
                  DBUS_SYSTEM_BUS_ADDRESS='unix:path=/nonexistent')
os.environ.pop('ION_LIVE', None)

from PyQt6 import sip
from PyQt6.QtCore import QEvent, Qt
from PyQt6.QtQml import QJSEngine
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QComboBox, QLabel, QPushButton
from common import Api, STYLE, backend
from brave_tile import BraveTile
from desktop import Desktop
from personal import Browser, ENGINES
from preferences import Preferences, Switch
from stories import present, stories
import browser_tabs
import window_links

assert backend.DEV, 'Run with --test to disable live services'
app = QApplication(['Brave tile'])
app.setStyle('Fusion')
app.setStyleSheet(STYLE)
GUIDE = 'https://guide.example.org'
SEARCH = ENGINES['Google'] + 'boat%20trips'


def flush():
    app.processEvents()
    app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    app.processEvents()


def window(number, **changes):
    return dict({'id': f'0_{{00000000-1111-2222-3333-{number:012d}}}', 'title': 'Private page',
                 'desktop': 'brave-browser.desktop', 'wmclass': 'Brave-browser', 'icon': 'brave-browser',
                 'app': 'Brave', 'active': True, 'minimized': False}, **changes)


class BraveTiles(TestCase):
    def setUp(self):
        self.enterContext(patch('subprocess.Popen', side_effect=AssertionError('Unexpected process')))
        self.script = self.enterContext(patch.object(window_links, '_script'))
        self.enterContext(patch.object(window_links, '_catalog', return_value={}))
        self.available = self.enterContext(patch.object(backend, 'browser_available', return_value=True))
        self.enterContext(patch.object(browser_tabs, 'engine_available', return_value=True))
        self.load = self.enterContext(patch.object(browser_tabs, 'load_engine'))
        self.api = Api(Path(self.enterContext(TemporaryDirectory())))
        self.api.data.update(board=[], pins=['Browser'], motion=False,
                             Browser=dict(browser='Brave', engine='Google', onlineSuggestions=False,
                                          sites=[['Guide', GUIDE]]))
        self.api.rpc = Mock()
        self.host = Desktop(self.api)
        self.host.indicator.busy = True
        self.host.poll.stop()
        self.host.toast = Mock()
        self.host.resize(1180, 760)
        self.host.show()
        self.host.activateWindow()
        flush()
        # Keep WindowLinks' real matching, binding, fit and park bookkeeping.
        # It was constructed offline and has no D-Bus connection.
        self.links = self.host.links
        self.assertFalse(self.links.live)
        self.links.live = True
        self.links._watching = True
        self.queue_status()
        self.assertEqual(self.links.snapshot_ids(), set())
        self.links._move = Mock(return_value=True)
        self.links.bind = Mock(wraps=self.links.bind)
        self.links.request_close = Mock(return_value=True)

    def tearDown(self):
        self.links.live = False
        self.host.close()
        self.host.deleteLater()
        flush()
        self.api.saver.stop()
        self.script.assert_not_called()
        self.load.assert_not_called()

    def open_browser(self):
        self.host.open('Browser', True)
        flush()
        return self.host.tiles['Browser'].body

    def search(self, tile):
        tile.q.setFocus()
        tile.q.setText('boat trips')
        QTest.keyClick(tile.q, Qt.Key.Key_Return)
        self.check_request(tile, SEARCH)
        self.assertTrue(tile.pending.isActive())
        return self.api.rpc.call_args.args[2]

    def check_request(self, tile, url):
        ident = tile.ticket.launch_id
        self.assertRegex(ident, r'^[0-9a-f]{32}$')
        self.api.rpc.assert_called_once_with('web', dict(app='Brave', new_window=True, url=url,
                                                        launch_id=ident), ANY)

    def marked(self, tile, record):
        return dict(record, title='YRN-' + tile.ticket.launch_id + ' - Brave')

    def expire(self, timer):
        self.assertTrue(timer.isActive())
        timer.stop()
        timer.timeout.emit()

    def queue_status(self, *windows):
        self.links._receive(json.dumps([
            [w['id'], w['title'], w['desktop'], w['wmclass'], w['active'], w['minimized'],
             w.get('normal', True), w.get('tucked', False)]
            for w in windows]))

    def attach(self, tile, new):
        self.search(tile)(True, '')
        others = [dict(w, active=False) for w in self.links.windows]
        self.links._set(others + [self.marked(tile, new)])
        self.links._set(others + [new])
        self.expire(tile.settle)
        self.assertEqual(self.links.bound_id(tile), new['id'])
        self.assertFalse(tile.pending.isActive())

    def test_explicit_browser_choices_and_offline_fallback(self):
        for live, name, cls in [(True, 'Brave', BraveTile), (False, 'Brave', Browser),
                                (True, 'System default', Browser), (True, 'Firefox', Browser),
                                (True, 'Built-in tabs', browser_tabs.Tabs), (True, 'Ion tabs', browser_tabs.Tabs)]:
            with self.subTest(live=live, browser=name):
                self.links.live = live
                self.api.data['Browser']['browser'] = name
                self.assertIs(type(self.open_browser()), cls)
                self.host.remove('Browser')
                flush()
        self.api.rpc.assert_not_called()
        self.links.bind.assert_not_called()

    def test_external_target_without_window_links_or_webengine(self):
        self.links.live = False
        base = self.api.get('Browser').copy()
        del base['browser']
        for saved, installed, expected in [(None, True, 'Brave'), ('Firefox', True, 'Firefox'),
                                           ('System default', True, 'System default'),
                                           ('Built-in tabs', True, 'System default'),
                                           (None, False, 'System default')]:
            with self.subTest(saved=saved, installed=installed), patch.object(backend, 'DEV', False), \
                    patch.object(browser_tabs, 'engine_available', return_value=False):
                self.host.remove('Browser')
                flush()
                self.api.rpc.reset_mock()
                self.available.return_value = installed
                prefs = dict(base, browser=saved) if saved else base
                self.api.data['Browser'] = prefs.copy()
                tile = self.open_browser()
                self.assertIs(type(tile), Browser)
                self.api.rpc.assert_not_called()
                tile.q.setText('boat trips')
                QTest.keyClick(tile.q, Qt.Key.Key_Return)
                self.api.rpc.assert_called_once_with('web', dict(app=expected, url=SEARCH), ANY)
                self.assertEqual(self.api.get('Browser'), prefs)
        self.links.bind.assert_not_called()

    def test_settings_and_tile_share_the_default_and_preserve_user_choices(self):
        prefs = self.api.data['Browser']
        del prefs['browser']
        for dev, installed, name, cls in [(True, True, 'System default', Browser),
                                          (False, False, 'Built-in tabs', browser_tabs.Tabs),
                                          (False, True, 'Brave', BraveTile)]:
            with self.subTest(dev=dev, installed=installed), patch.object(backend, 'DEV', dev):
                self.available.return_value = installed
                settings = Preferences('Browser', self.api)
                self.addCleanup(sip.delete, settings)
                chooser, = [w for w in settings.findChildren(QComboBox) if w.accessibleName() == 'Browser']
                self.assertEqual(chooser.currentText(), name)
                self.assertEqual(chooser.model().item(chooser.findText('Brave')).isEnabled(), installed)
                self.assertIs(type(self.open_browser()), cls)
                self.assertNotIn('browser', self.api.get('Browser'))
                self.host.remove('Browser')
                flush()
        chooser.setCurrentText('Firefox')
        self.assertEqual(self.api.get('Browser'), dict(prefs, browser='Firefox'))
        self.assertIs(type(self.open_browser()), Browser)
        self.api.rpc.assert_not_called()

    def test_switching_browser_updates_unsaved_defaults_without_replacing_open_tabs(self):
        prefs = dict(self.api.data['Browser'], browser='Ion tabs')
        self.api.data['Browser'] = prefs.copy()
        tabs = self.open_browser()
        tabs.address.setText('draft')
        settings = Preferences('Browser', self.api)
        self.addCleanup(sip.delete, settings)
        combos = {w.accessibleName(): w for w in settings.findChildren(QComboBox)}
        chooser, shape = combos['Browser'], combos['Shortcut shape']
        clock, = [w for w in settings.findChildren(Switch) if w.accessibleName() == 'Clock and date']
        hint, = [w for w in settings.findChildren(QLabel) if 'Files, Notes, Calendar and Focus' in w.text()]
        self.assertEqual(chooser.currentText(), 'Built-in tabs')
        self.assertEqual(self.api.get('Browser'), prefs)
        for name, expected, enabled in [('Brave', 'Rounded', True), ('Built-in tabs', 'Circle', False),
                                        ('Brave', 'Rounded', True)]:
            chooser.setCurrentText(name)
            self.assertEqual(shape.currentText(), expected)
            self.assertEqual(clock.isChecked(), enabled)
            self.assertEqual(hint.isHidden(), name != 'Built-in tabs')
            self.assertEqual(self.api.get('Browser'), dict(prefs, browser=name))
        self.host.duplicate('Browser')
        self.assertIs(type(self.host.tiles['Browser#2'].body), BraveTile)
        self.assertIs(self.host.tiles['Browser'].body, tabs)
        self.assertEqual(tabs.address.text(), 'draft')
        shape.setCurrentText('Square')
        clock.click()
        chooser.setCurrentText('Built-in tabs')
        chooser.setCurrentText('Brave')
        self.assertEqual(shape.currentText(), 'Square')
        self.assertFalse(clock.isChecked())
        self.assertEqual(self.api.get('Browser'), dict(prefs, browser='Brave', shape='Square', clock=False))
        self.api.rpc.assert_not_called()

    def test_existing_external_widget_keeps_its_target_until_reopened(self):
        self.api.data['Browser']['browser'] = 'Firefox'
        tile = self.open_browser()
        self.assertIs(type(tile), Browser)
        settings = Preferences('Browser', self.api)
        self.addCleanup(sip.delete, settings)
        chooser, = [w for w in settings.findChildren(QComboBox) if w.accessibleName() == 'Browser']
        for name in ('Built-in tabs', 'Brave'):
            chooser.setCurrentText(name)
            self.api.rpc.reset_mock()
            QTest.mouseClick(tile.buttons[0][0], Qt.MouseButton.LeftButton)
            self.api.rpc.assert_called_once_with('web', dict(app='Firefox', url=GUIDE), ANY)
        self.host.remove('Browser')
        flush()
        self.assertIs(type(self.open_browser()), BraveTile)

    def test_brave_shortcut_uses_the_outer_address_for_a_redirect(self):
        link = 'example.org/redirect?next=https://example.com'
        self.api.data['Browser']['sites'] = [['Redirect', link]]
        tile = self.open_browser()
        QTest.mouseClick(tile.buttons[0][0], Qt.MouseButton.LeftButton)
        self.check_request(tile, 'https://' + link)

    def test_search_only_fits_a_new_active_brave_window(self):
        previous = window(1)
        other = window(2, desktop='firefox.desktop', wmclass='firefox', app='Brave', title='Brave Search')
        self.links._set([dict(previous, desktop='', wmclass='', app='Loading')])
        tile = self.open_browser()
        self.api.rpc.assert_not_called()
        done = self.search(tile)
        self.assertFalse(self.api.get('horizon.visits'))
        done(True, '')
        marker = self.marked(tile, previous)
        self.links._set([marker])
        self.links._set([dict(previous, active=False), self.marked(tile, other)])
        self.links._set([dict(previous, active=False), self.marked(tile, window(4, normal=False))])
        new = window(3, desktop='com.brave.Browser.desktop', wmclass='chromium', app='Browser')
        self.links._set([previous, self.marked(tile, dict(new, active=False))])
        self.expire(tile.settle)
        self.links._set([dict(previous, active=False), dict(new, minimized=True)])
        self.expire(tile.settle)
        self.links.bind.assert_not_called()
        self.links._set([dict(previous, active=False), new])
        self.links._set([dict(previous, active=False), dict(new, title='Loaded page')])
        QTest.qWait(350)  # Exercise the real settle and initial-fit timers together.
        self.links.bind.assert_called_once_with(tile, new['id'])
        self.assertEqual(self.api.get('horizon.visits'), [SEARCH])
        self.assertEqual(self.host.board, ['Browser'])
        self.links._move.assert_called_once_with({new['id']: self.links._box(tile) + [True]})
        self.api.save()
        saved = self.api.path.read_text()
        for private in (previous['id'], new['id'], new['title'], 'Loaded page', marker['title'].split()[0]):
            self.assertNotIn(private, saved)

    def test_window_arrives_before_launch_reply(self):
        tile = self.open_browser()
        QTest.mouseClick(tile.buttons[0][0], Qt.MouseButton.LeftButton)
        self.check_request(tile, GUIDE)
        self.assertEqual(tile.q.text(), '')
        self.assertIn('Browser', self.host.live_sessions())
        new = window(1, desktop='', wmclass='Brave-Browser-Stable')
        self.links._set([self.marked(tile, new)])
        self.links._set([new])
        self.links.bind.assert_not_called()
        self.api.rpc.call_args.args[2](True, '')
        self.expire(tile.settle)
        self.links.bind.assert_called_once_with(tile, new['id'])
        self.assertEqual(self.api.get('horizon.visits'), [GUIDE])
        self.assertIn('Browser', self.host.live_sessions())

    def test_status_queued_before_search_cannot_supply_a_new_window(self):
        tile = self.open_browser()
        old, new = window(1), window(2)
        # KWin has already reported this window, but the UI coalesces status for 50 ms.
        self.queue_status(old)
        self.search(tile)(True, '')
        self.links._set([self.marked(tile, old)])
        if tile.settle.isActive():
            self.expire(tile.settle)
        self.links.bind.assert_not_called()
        self.links._set([dict(old, active=False), self.marked(tile, new)])
        self.expire(tile.settle)
        self.links.bind.assert_called_once_with(tile, new['id'])

    def test_existing_window_without_a_caption_or_desktop_id_stays_unclaimed(self):
        tile = self.open_browser()
        old, new = window(1), window(2)
        # KWin can report an ID before the client has supplied sidebar metadata.
        self.queue_status(dict(old, title='', desktop=''))
        self.search(tile)(True, '')
        self.queue_status(self.marked(tile, old))
        self.expire(self.links._events)
        if tile.settle.isActive():
            self.expire(tile.settle)
        self.links.bind.assert_not_called()
        self.links._set([dict(old, active=False), self.marked(tile, new)])
        self.expire(tile.settle)
        self.host.remove('Browser')
        self.links.request_close.assert_called_once_with(new['id'])

    def test_existing_window_returning_to_taskbar_is_not_a_new_launch(self):
        tile = self.open_browser()
        old, new = window(1), window(2)
        engine = QJSEngine()

        def observe(code):
            result = engine.evaluate(code + '\nstatus')
            self.assertFalse(result.isError(), result.toString())
            self.links._receive(result.toString())
            return json.loads(result.toString())

        rows = observe("""
            const ION_PID = 100, ION_BUS = 'test', ION_PATH = '/test';
            function signal() {
                const slots = [];
                return {connect: f => slots.push(f), fire: () => slots.forEach(f => f())};
            }
            var old = {internalId: 'OLD_ID', pid: 200, caption: 'Private page',
                       desktopFileName: 'brave-browser', normalWindow: true,
                       skipTaskbar: true, skipTaskbarChanged: signal()};
            const workspace = {windowList: () => [old], windowAdded: signal(),
                               windowRemoved: signal(), windowActivated: signal()};
            var status;
            function callDBus(bus, path, iface, method, payload) {
                if (method === 'Status') status = payload;
            }
        """.replace('OLD_ID', old['id'][2:]) + window_links._OBSERVE)
        self.assertEqual(rows, [[old['id']]])
        self.search(tile)(True, '')
        self.assertEqual(self.links.windows, [])
        self.assertFalse(self.links._known(old['id']))
        observe('old.caption = ' + json.dumps(self.marked(tile, old)['title']) +
                '; old.active = true; old.skipTaskbar = false; old.skipTaskbarChanged.fire();')
        self.expire(self.links._events)
        self.assertTrue(self.links._known(old['id']))
        self.assertFalse(tile.settle.isActive())
        self.links._set([dict(old, active=False), self.marked(tile, new)])
        self.expire(tile.settle)
        self.host.remove('Browser')
        self.links.request_close.assert_called_once_with(new['id'])

    def test_initial_fit_does_not_restore_a_window_just_minimized_in_brave(self):
        tile = self.open_browser()
        new = window(1)
        self.attach(tile, new)
        # The native window can lose focus during the delayed initial fit.
        self.queue_status(dict(new, active=False, minimized=True),
                          window(2, desktop='firefox.desktop', wmclass='firefox'))
        QTest.qWait(130)
        self.assertNotIn(tile, self.links._pending_fit)
        self.links._move.assert_not_called()
        self.assertTrue(tile.focus_browser())
        self.links._move.assert_called_once_with({new['id']: self.links._box(tile) + [True]})

    def test_second_window_queued_during_settle_prevents_binding(self):
        tile = self.open_browser()
        self.search(tile)(True, '')
        self.links._set([self.marked(tile, window(1))])
        self.queue_status(window(1, active=False), self.marked(tile, window(2)))
        self.expire(tile.settle)
        self.links._update()
        self.links.bind.assert_not_called()
        self.links._move.assert_not_called()

    def test_candidate_that_closed_within_a_status_batch_still_counts(self):
        tile = self.open_browser()
        self.search(tile)(True, '')
        self.queue_status(self.marked(tile, window(1, active=False)), self.marked(tile, window(2)))
        self.queue_status(window(2))
        self.links.snapshot_ids()
        if tile.settle.isActive():
            self.expire(tile.settle)
        self.assertFalse(tile.pending.isActive())
        self.links.bind.assert_not_called()
        self.host.remove('Browser')
        self.links.request_close.assert_not_called()

    def test_no_observer_opens_separately_without_delay(self):
        self.links._watching = False
        tile = self.open_browser()
        tile.visit(GUIDE)
        self.api.rpc.assert_called_once_with('web', dict(app='Brave', url=GUIDE))
        self.links._set([window(1)])
        self.assertFalse(tile.pending.isActive() or tile.settle.isActive())
        self.links.bind.assert_not_called()

    def test_observer_can_report_an_empty_baseline_during_startup(self):
        self.links._latest = ''
        tile = self.open_browser()
        tile.visit(GUIDE)
        self.api.rpc.assert_not_called()
        self.queue_status()
        self.expire(tile.pending)
        self.check_request(tile, GUIDE)
        self.api.rpc.call_args.args[2](True, '')
        self.queue_status(self.marked(tile, window(1)))
        self.links.flush_status()
        self.expire(tile.settle)
        self.host.remove('Browser')
        self.links.request_close.assert_called_once_with(window(1)['id'])

    def test_hiding_during_startup_cancels_deferred_request(self):
        self.links._latest = ''
        tile = self.open_browser()
        tile.visit(GUIDE)
        self.assertTrue(tile.pending.isActive())
        self.host.minimize('Browser')
        self.queue_status()
        self.links.flush_status()
        self.assertFalse(tile.pending.isActive())
        self.assertIsNone(self.links._brave_launch)
        self.api.rpc.assert_not_called()

    def test_separate_launch_cannot_be_claimed_after_observer_startup(self):
        first = self.open_browser()
        self.host.duplicate('Browser')
        second = self.host.tiles['Browser#2'].body
        self.links._latest = ''
        first.visit(GUIDE)
        self.expire(first.pending)
        self.api.rpc.assert_called_once_with('web', dict(app='Brave', url=GUIDE))
        self.host.remove('Browser')
        flush()
        # The first launch can surface arbitrarily late. The observer starts
        # before either window maps. Only the second launch has a marker.
        self.queue_status()
        self.links.flush_status()
        self.api.rpc.reset_mock()
        self.search(second)(True, '')
        self.queue_status(window(1))
        self.links.flush_status()
        self.assertFalse(second.settle.isActive())
        self.links.bind.assert_not_called()
        self.queue_status(window(1, active=False), self.marked(second, window(2)))
        self.links.flush_status()
        self.expire(second.settle)
        self.host.remove('Browser#2')
        self.links.request_close.assert_called_once_with(window(2)['id'])

    def test_backend_separate_reply_frees_the_tile_for_manual_fit(self):
        tile = self.open_browser()
        self.search(tile)('separate', '')
        self.assertFalse(tile.pending.isActive())
        self.assertIn('Fit to widget', self.host.toast.call_args.args[0])
        self.assertEqual(self.api.get('horizon.visits'), [SEARCH])
        self.links._set([window(1)])
        self.links.bind.assert_not_called()
        self.host.join_window(window(1))
        self.host.remove('Browser')
        self.assertEqual(self.links.bound_id(self.host.tiles['Window'].body), window(1)['id'])
        self.links.request_close.assert_not_called()

    def test_unmarked_app_launch_cannot_be_claimed_even_when_first_and_active(self):
        tile = self.open_browser()
        self.search(tile)(True, '')
        self.queue_status(window(1))
        QTest.qWait(400)  # Longer than both settle and initial fit.
        self.links.bind.assert_not_called()
        self.links._move.assert_not_called()
        self.queue_status(window(1, active=False), self.marked(tile, window(2)))
        self.queue_status(window(1, active=False), window(2))
        self.links.flush_status()
        self.expire(tile.settle)
        self.host.remove('Browser')
        self.links.request_close.assert_called_once_with(window(2)['id'])

    def test_unmarked_or_partial_title_times_out_without_owning_a_window(self):
        tile = self.open_browser()
        self.search(tile)(True, '')
        marker = 'YRN-' + tile.ticket.launch_id
        for title in ('Brave', marker + '0', 'Page containing ' + marker, marker[:-1]):
            self.queue_status(window(1, title=title))
        self.links.flush_status()
        self.assertFalse(tile.settle.isActive())
        self.expire(tile.pending)
        self.assertIn('Fit to widget', self.host.toast.call_args.args[0])
        self.assertIsNone(self.links._brave_launch)
        self.host.remove('Browser')
        self.links.bind.assert_not_called()
        self.links.request_close.assert_not_called()

    def test_keyboard_suggestion_opens_once_and_hides_the_popup(self):
        tile = self.open_browser()
        tile.q.setFocus()
        QTest.keyClicks(tile.q, 'guid')
        popup = tile.q.suggestions.popup
        self.assertTrue(popup.isVisible())
        QTest.keyClick(tile.q, Qt.Key.Key_Down)
        QTest.keyClick(tile.q, Qt.Key.Key_Return)
        self.check_request(tile, GUIDE)
        self.assertFalse(popup.isVisible())
        self.api.rpc.call_args.args[2](True, '')
        self.links._set([self.marked(tile, window(1))])
        self.assertTrue(tile.settle.isActive())
        self.host.hide_tiles()
        self.host.hide_tiles()
        self.assertFalse(tile.pending.isActive() or tile.settle.isActive())
        self.links.bind.assert_not_called()

    def test_two_windows_with_the_same_marker_stay_unclaimed_even_if_one_closes(self):
        for early_reply in (True, False):
            with self.subTest(early_reply=early_reply):
                self.links._set([])
                self.api.rpc.reset_mock()
                tile = self.open_browser()
                done = self.search(tile)
                if early_reply:
                    done(True, '')
                self.links._set([self.marked(tile, window(1))])
                self.links._set([window(1, active=False), self.marked(tile, window(2))])
                self.links._set([window(2)])
                if not early_reply:
                    done(True, '')
                self.links.bind.assert_not_called()
                self.links._move.assert_not_called()
                self.assertFalse(tile.pending.isActive())
                self.host.remove('Browser')
                self.links.request_close.assert_not_called()

    def test_manual_join_wins_during_the_settle_interval(self):
        tile = self.open_browser()
        self.search(tile)(True, '')
        new = window(1)
        self.links._set([self.marked(tile, new)])
        self.host.join_window(new)
        other = self.host.tiles['Window'].body
        self.expire(tile.settle)
        self.assertIsNone(self.links.bound_id(tile))
        self.assertEqual(self.links.bound_id(other), new['id'])
        self.host.remove('Browser')
        self.links.request_close.assert_not_called()

    def test_detached_manual_join_stays_detached_when_launch_settles(self):
        tile = self.open_browser()
        self.search(tile)(True, '')
        new = window(1)
        self.links._set([self.marked(tile, new)])
        self.host.join_window(new)
        self.host.tiles['Window'].body.detach(new['id'])
        self.assertFalse(self.host.linked)
        self.expire(tile.settle)
        self.assertFalse(tile.pending.isActive())
        self.host.toast.assert_not_called()
        self.assertIsNone(self.links.bound_id(tile))
        self.host.remove('Browser')
        self.links.request_close.assert_not_called()

    def test_detached_saved_group_member_stays_detached_after_launch_reply(self):
        from saved_groups import restore_group
        tile = self.open_browser()
        editor = window(1, desktop='kate.desktop', wmclass='kate', app='Kate', active=False)
        new = window(2)
        self.links._set([editor])
        done = self.search(tile)
        self.links._set([editor, self.marked(tile, new)])
        preset = dict(apps=[editor['desktop'], new['desktop']], active=0)
        self.api.data['windowGroupsV1'] = [preset]
        self.assertEqual(restore_group(self.host, preset, [editor['id'], new['id']]), '')
        group = self.host.tiles['Window'].body
        group.detach(new['id'])
        self.assertEqual(group.members, [editor['id']])
        self.links._set([dict(editor, active=True), dict(new, active=False)])
        done(True, '')
        self.expire(tile.settle)
        self.assertFalse(tile.pending.isActive())
        self.host.toast.assert_not_called()
        self.assertIsNone(self.links.bound_id(tile))
        self.assertEqual(self.links.bound_id(group), editor['id'])
        self.host.remove('Browser')
        self.links.request_close.assert_not_called()

    def test_failed_launch_keeps_history_and_allows_a_retry(self):
        self.api.data['horizon.visits'] = [GUIDE]
        tile = self.open_browser()
        done = self.search(tile)
        self.links._set([self.marked(tile, window(1))])
        done(None, 'Brave is unavailable')
        self.host.toast.assert_called_once_with('Brave is unavailable')
        self.assertEqual(self.api.get('horizon.visits'), [GUIDE])
        self.assertFalse(tile.pending.isActive())
        self.links.bind.assert_not_called()
        self.api.rpc.reset_mock()
        self.attach(tile, window(2))
        self.assertEqual(self.api.get('horizon.visits'), [SEARCH, GUIDE])

    def test_failure_after_the_launching_tile_is_gone_allows_immediate_retry(self):
        first = self.open_browser()
        self.host.duplicate('Browser')
        second = self.host.tiles['Browser#2'].body
        done = self.search(first)
        self.host.remove('Browser')
        flush()
        self.assertTrue(sip.isdeleted(first))
        self.api.rpc.reset_mock()
        self.assertIsNone(self.links._brave_launch)
        done(None, 'Brave is unavailable')
        self.assertFalse(self.api.get('horizon.visits'))
        self.attach(second, window(2))

    def test_late_failure_cannot_release_another_launch(self):
        first = self.open_browser()
        self.host.duplicate('Browser')
        second = self.host.tiles['Browser#2'].body
        done = self.search(first)
        self.host.minimize('Browser')
        self.links._set([window(1)])
        self.host.switch_to('Browser')
        self.api.rpc.reset_mock()
        self.search(second)
        done(None, 'Brave is unavailable')
        first.visit(GUIDE)
        self.api.rpc.assert_called_once()
        self.assertTrue(second.pending.isActive())

    def test_timeout_retires_late_window_and_launch_reply(self):
        tile = self.open_browser()
        done = self.search(tile)
        late = self.marked(tile, window(1))
        self.expire(tile.pending)
        self.assertFalse(tile.pending.isActive())
        self.links._set([late])
        done(True, '')
        self.links.bind.assert_not_called()
        self.api.rpc.reset_mock()
        self.attach(tile, window(2))

    def test_hidden_or_closed_pending_tile_never_claims_a_late_window(self):
        tile = self.open_browser()
        done = self.search(tile)
        late = self.marked(tile, window(1))
        self.host.hide_tiles()
        done(True, '')
        self.links._set([late])
        self.host.hide_tiles()
        self.links._set([window(1, title='Updated')])
        self.links.bind.assert_not_called()
        self.api.rpc.reset_mock()
        done = self.search(tile)
        late = self.marked(tile, window(2))
        self.host.remove('Browser')
        flush()
        self.assertTrue(sip.isdeleted(tile))
        done(True, '')
        self.links._set([late])
        self.links.bind.assert_not_called()
        self.links.request_close.assert_not_called()

    def test_late_marked_launch_after_cancel_or_timeout_cannot_supply_a_second_tile(self):
        for reason in ('minimize', 'close', 'timeout'):
            with self.subTest(reason=reason):
                self.links._set([])
                self.api.rpc.reset_mock()
                first = self.open_browser()
                self.host.duplicate('Browser')
                second = self.host.tiles['Browser#2'].body
                self.search(first)(True, '')
                one = self.marked(first, window(1))
                if reason == 'minimize':
                    self.host.minimize('Browser')
                elif reason == 'close':
                    self.host.remove('Browser')
                    flush()
                else:
                    self.expire(first.pending)
                self.api.rpc.reset_mock()
                self.search(second)(True, '')
                two = self.marked(second, window(2))
                self.assertNotEqual(one['title'], two['title'])
                self.links._set([one])
                self.assertFalse(second.settle.isActive())
                self.assertIsNone(self.links.bound_id(second))
                self.links._set([dict(one, active=False), two])
                self.expire(second.settle)
                self.host.remove('Browser#2')
                self.host.remove('Browser')
                self.links.request_close.assert_called_once_with(two['id'])
                self.links.request_close.reset_mock()
                flush()

    def test_duplicate_tiles_serialize_launches_and_close_only_their_own_window(self):
        first = self.open_browser()
        self.host.duplicate('Browser')
        flush()
        second = self.host.tiles['Browser#2'].body
        done = self.search(first)
        first.visit(GUIDE)
        second.visit(GUIDE)
        self.api.rpc.assert_called_once()
        done(True, '')
        second.visit(GUIDE)
        self.api.rpc.assert_called_once()
        one, two = window(1), window(2)
        self.links._set([self.marked(first, one)])
        self.expire(first.settle)
        self.assertEqual(self.links.bound_id(first), one['id'])
        self.assertIsNone(self.links.bound_id(second))
        self.api.rpc.reset_mock()
        self.attach(second, two)
        self.host.remove('Browser#2')
        flush()
        self.links.request_close.assert_called_once_with(two['id'])
        self.assertEqual(self.links.bound_id(first), one['id'])
        self.assertIsNone(self.links.bound_id(second))
        self.assertEqual(self.host.board, ['Browser'])
        # Brave can reject a close prompt. The surviving window remains detached.
        self.links._set([one, dict(two, active=False)])
        self.host.close()
        self.links.request_close.assert_called_once_with(two['id'])

    def test_return_to_brave_and_detach_without_closing(self):
        tile = self.open_browser()
        new = window(1)
        self.attach(tile, new)
        self.assertFalse(tile.q.isVisible())
        self.assertTrue(tile.restore_button.isVisible())
        QTest.mouseClick(tile.restore_button, Qt.MouseButton.LeftButton)
        self.links._move.assert_called_once_with({new['id']: self.links._box(tile) + [True]})
        detach, = [w for w in tile.findChildren(QPushButton) if w.text() == 'Detach window']
        QTest.mouseClick(detach, Qt.MouseButton.LeftButton)
        self.assertIsNone(self.links.bound_id(tile))
        self.assertTrue(tile.q.isVisible())
        self.host.remove('Browser')
        self.links.request_close.assert_not_called()

    def test_dismiss_all_releases_a_parked_browser_without_closing_it(self):
        tile = self.open_browser()
        new = window(1)
        self.attach(tile, new)
        self.host.minimize('Browser')
        self.host.dismiss_all()
        flush()
        self.assertTrue(sip.isdeleted(tile))
        self.assertIsNone(self.links.bound_id(tile))
        self.assertEqual(self.links._move.call_args_list, [
            call({new['id']: 'minimize'}), call({new['id']: 'restore'})])
        self.links.request_close.assert_not_called()

    def test_external_close_returns_to_search_without_claiming_another_window(self):
        tile = self.open_browser()
        self.attach(tile, window(1))
        self.links._set([window(2)])
        self.assertIsNone(self.links.bound_id(tile))
        self.assertTrue(tile.q.isVisible() and tile.q.isEnabled())
        self.api.rpc.reset_mock()
        self.attach(tile, window(3))
        self.host.remove('Browser')
        self.links.request_close.assert_called_once_with(window(3)['id'])

    def test_minimize_and_hide_restore_only_the_window_parked_by_this_tile(self):
        self.links._set([window(1)])
        tile = self.open_browser()
        new = window(2)
        self.attach(tile, new)
        self.host.minimize('Browser')
        self.assertFalse(tile.isVisible())
        self.host.hide_tiles()
        self.host.hide_tiles()
        self.assertFalse(tile.isVisible())
        items = stories(self.host, 'Browser')
        self.assertEqual([(i.wid, i.key) for i in items], [(window(1)['id'], ''), (new['id'], 'Browser')])
        present(self.host, items[1])
        self.assertTrue(tile.isVisible())
        self.host.hide_tiles()
        self.host.hide_tiles()
        # A minimization initiated in Brave belongs to the user.
        self.links._set([window(1), dict(new, active=False, minimized=True)])
        self.host.hide_tiles()
        self.host.hide_tiles()
        self.assertEqual(self.links.bound_id(tile), new['id'])
        minimize = call({new['id']: 'minimize'})
        restore = call({new['id']: 'restore'})
        focus = call({new['id']: self.links._box(tile) + [True]})
        self.assertEqual(self.links._move.call_args_list, [minimize, restore, focus, minimize, restore])
        self.links.request_close.assert_not_called()

    def test_native_activation_restores_minimized_tile_but_title_change_does_not(self):
        tile = self.open_browser()
        new = window(1)
        self.attach(tile, new)
        button, = [b for b in self.host.buttons if b.name == 'Browser']
        QTest.mouseClick(button, Qt.MouseButton.LeftButton)
        self.assertFalse(tile.isVisible())
        self.links._set([dict(new, title='Loading')])
        self.assertFalse(tile.isVisible())
        self.links._set([dict(new, active=False, minimized=True)])
        self.links._set([new])
        self.assertTrue(tile.isVisible())
        self.assertNotIn('Browser', self.host.minimized)
        self.assertEqual(self.host.current, 'Browser')
        self.api.rpc.assert_called_once()

    def test_leaving_home_for_another_app_keeps_minimized_browser_parked(self):
        tile = self.open_browser()
        new = window(1)
        editor = window(2, desktop='kate.desktop', wmclass='kate', app='Kate')
        self.attach(tile, new)
        # Home tucks the native window before the user minimizes its widget.
        self.links._set([dict(new, active=False, minimized=True), dict(editor, active=False, minimized=True)])
        self.host.minimize('Browser')
        self.links._move.assert_not_called()
        # Leaving Home restores all previously visible clients, including Brave.
        self.links._set([dict(new, active=False), editor])
        self.assertFalse(tile.isVisible())
        self.links._move.assert_called_once_with({new['id']: 'minimize'})
        self.links._set([dict(new, active=False, minimized=True), editor])
        self.links._set([new, dict(editor, active=False)])
        self.assertTrue(tile.isVisible())
        self.assertEqual(self.host.current, 'Browser')

    def test_minimize_while_home_status_is_still_queued(self):
        tile = self.open_browser()
        new = window(1)
        editor = window(2, desktop='kate.desktop', wmclass='kate', app='Kate')
        self.attach(tile, new)
        self.queue_status(dict(new, active=False, minimized=True, tucked=True),
                          dict(editor, active=False, minimized=True, tucked=True))
        self.host.minimize('Browser')
        self.links.snapshot_ids()
        self.links._move.assert_called_once_with({new['id']: 'minimize'})
        self.links._move.reset_mock()
        # The old park request no longer covers a native restore from Home.
        self.links._set([dict(new, active=False), editor])
        self.links._set([dict(new, active=False, title='Updated'), editor])
        self.assertFalse(tile.isVisible())
        self.links._move.assert_called_once_with({new['id']: 'minimize'})
        self.links.request_close.assert_not_called()

    def test_quick_activation_after_minimizing_a_home_tucked_window(self):
        tile = self.open_browser()
        new = window(1)
        self.attach(tile, new)
        self.queue_status(dict(new, active=False, minimized=True, tucked=True))
        self.host.minimize('Browser')
        self.queue_status(dict(new, active=False, minimized=True))
        self.queue_status(new)
        self.links.flush_status()
        self.assertTrue(tile.isVisible())
        self.assertNotIn(new['id'], self.links._parked)
        self.links._move.assert_called_once_with({new['id']: 'minimize'})
        self.links.request_close.assert_not_called()

    def test_queued_activation_cannot_reverse_a_newer_tile_minimize(self):
        tile = self.open_browser()
        new = window(1)
        self.attach(tile, new)
        self.links._set([dict(new, active=False)])
        # A native activation was reported just before the widget's minus click.
        # Processing its pending status from hideEvent must not re-enter arrange.
        self.queue_status(new)
        self.host.minimize('Browser')
        self.links.snapshot_ids()
        flush()
        self.assertFalse(tile.isVisible())
        self.assertEqual(self.host.minimized, {'Browser'})
        self.links._move.assert_called_once_with({new['id']: 'minimize'})
        self.queue_status(dict(new, title='New title'))
        self.links.snapshot_ids()
        self.assertFalse(tile.isVisible())
        self.links.request_close.assert_not_called()

    def attach_copies(self):
        first = self.open_browser()
        self.host.duplicate('Browser')
        second = self.host.tiles['Browser#2'].body
        one, two = window(1), window(2)
        self.attach(first, one)
        self.api.rpc.reset_mock()
        self.attach(second, two)
        QTest.qWait(110)  # Complete the initial focusing fit before either minimize.
        return first, second

    def queue_second_activation(self):
        first, second = self.attach_copies()
        one, two = window(1), window(2)
        self.host.minimize('Browser#2')
        self.queue_status(dict(one, active=False), dict(two, active=False, minimized=True))
        self.links.snapshot_ids()
        self.links._move.reset_mock()
        self.queue_status(dict(one, active=False), two)
        return first, second

    def test_queued_activation_of_a_different_copy_survives_minimize(self):
        # The second window is becoming active just as the first one hides.
        first, second = self.queue_second_activation()
        self.host.minimize('Browser')
        self.links.snapshot_ids()
        flush()
        self.assertFalse(first.isVisible())
        self.assertTrue(second.isVisible())
        self.assertEqual(self.host.minimized, {'Browser'})
        self.assertEqual(self.host.current, 'Browser#2')
        self.assertEqual(self.links._move.call_args_list[0], call({first.window_id: 'minimize'}))
        # Layout settling may also refit the restored copy without taking focus.
        for args, _ in self.links._move.call_args_list[1:]:
            self.assertEqual(args[0], {second.window_id: self.links._box(second) + [False]})
        self.links.request_close.assert_not_called()

    def test_queued_activation_of_a_different_copy_cannot_undo_hide_all(self):
        first, second = self.queue_second_activation()
        self.host.hide_tiles()
        self.links.snapshot_ids()
        flush()
        self.assertTrue(self.host.clean)
        self.assertFalse(first.isVisible() or second.isVisible())
        self.assertEqual(self.host.minimized, {'Browser#2'})
        self.assertEqual(self.links._parked, {first.window_id, second.window_id})
        self.host.hide_tiles()
        self.assertTrue(first.isVisible())
        self.assertFalse(second.isVisible())
        self.assertEqual(self.links._parked, {second.window_id})
        self.links.request_close.assert_not_called()

    def test_hide_all_ignores_temporary_focus_while_parking_two_copies(self):
        first, second = self.queue_second_activation()
        self.host.hide_tiles()
        # Minimizing the active window can move KWin's focus to its peer
        # for a few milliseconds before the peer also finishes minimizing.
        hidden = window(2, active=False, minimized=True)
        self.queue_status(window(1), hidden)
        self.queue_status(window(1, active=False, minimized=True), hidden)
        self.links.snapshot_ids()
        flush()
        self.assertTrue(self.host.clean)
        self.assertFalse(first.isVisible() or second.isVisible())
        self.assertEqual(self.links._parked, {first.window_id, second.window_id})
        self.queue_status(window(1), hidden)
        self.links.snapshot_ids()
        self.assertTrue(first.isVisible())
        self.assertFalse(second.isVisible())
        self.assertEqual(self.links._parked, {second.window_id})
        self.links.request_close.assert_not_called()

    def test_queued_activation_of_an_already_hidden_copy_cannot_change_a_layout(self):
        first, second = self.attach_copies()
        one, two = window(1), window(2)
        self.host.expand('Browser')
        self.queue_status(one, dict(two, active=False, minimized=True))
        self.links.snapshot_ids()
        self.api.set('layouts', [dict(name='Solo', board=['Browser'])])
        self.host.layouts()
        # The maximized tile stays visible and its sibling was already hidden.
        # Neither generates a hideEvent when this preset replaces the board.
        self.queue_status(dict(one, active=False), two)
        self.host.panel.cards[0].click()
        self.links.snapshot_ids()
        flush()
        self.assertEqual(self.host.board, ['Browser'])
        self.assertEqual(self.api.get('board'), ['Browser'])
        self.assertIn('Browser#2', self.host.parked)
        self.assertEqual(self.links._parked, {second.window_id})
        self.assertTrue(self.host.layoutFeedback.isVisible())
        self.host.layoutFeedback.undo.click()
        flush()
        self.assertEqual(self.host.full, 'Browser')
        self.assertTrue(first.isVisible())
        self.assertFalse(second.isVisible())
        self.assertEqual(self.links._parked, {second.window_id})
        # A subsequent native activation is a new decision and still works.
        self.queue_status(one, dict(two, active=False, minimized=True))
        self.queue_status(dict(one, active=False), two)
        self.links.snapshot_ids()
        flush()
        self.assertEqual(self.host.full, 'Browser#2')
        self.assertTrue(second.isVisible())
        self.links.request_close.assert_not_called()

    def test_undo_retains_explicit_minimize_despite_queued_activation(self):
        first, second = self.attach_copies()
        one, two = window(1), window(2)
        self.host.minimize('Browser#2')
        self.queue_status(one, dict(two, active=False, minimized=True))
        self.links.snapshot_ids()
        self.api.set('layouts', [dict(name='Solo', board=['Browser'])])
        self.host.layouts()
        self.host.panel.cards[0].click()
        self.queue_status(dict(one, active=False), two)
        self.host.layoutFeedback.undo.click()
        self.links.snapshot_ids()
        flush()
        self.assertEqual(self.host.board, ['Browser', 'Browser#2'])
        self.assertEqual(self.host.minimized, {'Browser#2'})
        self.assertEqual(self.links._parked, {second.window_id})
        self.assertTrue(first.isVisible())
        self.assertFalse(second.isVisible())
        self.links.request_close.assert_not_called()

    def test_undo_minimizing_two_copies_ignores_temporary_native_focus(self):
        first, second = self.attach_copies()
        one = window(1, active=False, minimized=True)
        two = window(2, active=False, minimized=True)
        self.host.minimize('Browser#2')
        self.queue_status(window(1), two)
        self.links.flush_status()
        self.host.minimize('Browser')
        self.queue_status(one, two)
        self.links.flush_status()
        self.api.set('layouts', [dict(name='Both', board=['Browser', 'Browser#2'])])
        self.host.layouts()
        self.host.panel.cards[0].click()
        self.queue_status(window(1), window(2, active=False))
        self.links.flush_status()
        self.assertTrue(first.isVisible() and second.isVisible())
        self.host.layoutFeedback.undo.click()
        self.queue_status(one, window(2))
        self.queue_status(one, two)
        self.links.flush_status()
        flush()
        self.assertEqual(self.host.minimized, {'Browser', 'Browser#2'})
        self.assertFalse(first.isVisible() or second.isVisible())
        self.queue_status(one, window(2))
        self.links.flush_status()
        self.assertEqual(self.host.minimized, {'Browser'})
        self.assertTrue(second.isVisible())
        self.links.request_close.assert_not_called()

    def test_hide_widgets_when_only_a_non_browser_is_visible(self):
        first, second = self.attach_copies()
        self.host.open('Focus', True)
        self.host.expand('Focus')
        self.queue_status(window(1, active=False, minimized=True), window(2, active=False, minimized=True))
        self.links.snapshot_ids()
        self.queue_status(window(1, active=False, minimized=True), window(2))
        self.host.hide_tiles()
        self.links.snapshot_ids()
        flush()
        self.assertTrue(self.host.clean)
        self.assertEqual(self.host.full, 'Focus')
        self.assertEqual(self.links._parked, {first.window_id, second.window_id})
        self.assertFalse(first.isVisible() or second.isVisible())
        self.links.request_close.assert_not_called()

    def join_editor(self):
        editor = window(2, desktop='kate.desktop', wmclass='kate', app='Kate', active=False)
        brave = window(1, active=False)
        self.links._set([editor, brave])
        self.host.join_window(editor)
        QTest.qWait(110)
        self.links._move.reset_mock()
        return self.host.tiles['Window'].body, editor, brave

    def test_fit_from_stale_menu_leaves_existing_group_intact(self):
        group, editor, brave = self.join_editor()
        self.queue_status(editor)
        self.host.join_window(brave)
        self.assertIn('no longer available', self.host.toast.call_args.args[0])
        self.assertEqual(group.members, [editor['id']])
        self.assertEqual(self.links.bound_id(group), editor['id'])
        self.links._move.assert_not_called()
        self.links.request_close.assert_not_called()

    def test_group_tab_selection_rechecks_a_disappearing_member(self):
        group, editor, brave = self.join_editor()
        self.host.join_window(brave)
        QTest.qWait(110)
        self.queue_status(dict(editor, minimized=True), brave)
        self.links.snapshot_ids()
        self.links._move.reset_mock()
        self.queue_status(dict(brave, title='Refreshed title'))
        self.assertFalse(group.select(editor['id']))
        self.assertEqual(group.members, [brave['id']])
        self.assertEqual(self.links.bound_id(group), brave['id'])
        self.assertIn('Refreshed title', group.tabs.tabToolTip(0))
        self.links._move.assert_not_called()
        group.detach(brave['id'])
        self.assertFalse(self.host.linked)
        self.links._move.assert_not_called()
        self.links.request_close.assert_not_called()

    def test_hide_all_parks_a_group_member_activated_during_the_hide(self):
        group, editor, brave = self.join_editor()
        self.host.join_window(brave)
        QTest.qWait(110)
        self.queue_status(dict(editor, minimized=True), brave)
        self.links.snapshot_ids()
        self.queue_status(dict(editor, active=True), brave)
        self.host.hide_tiles()
        self.links.snapshot_ids()
        flush()
        self.assertFalse(group.isVisible())
        self.assertEqual(self.links._parked, {editor['id'], brave['id']})
        self.host.hide_tiles()
        self.assertTrue(group.isVisible())
        self.assertEqual(self.links.bound_id(group), brave['id'])
        self.assertEqual(self.links._parked, {editor['id']})
        self.links.request_close.assert_not_called()

    def test_saved_group_rechecks_queued_removal_before_placement(self):
        from saved_groups import restore_group
        group, editor, brave = self.join_editor()
        group.detach(editor['id'])
        preset = dict(apps=[editor['desktop'], brave['desktop']], active=0)
        self.api.data['windowGroupsV1'] = [preset]
        self.queue_status(editor)
        self.assertIn('changed', restore_group(self.host, preset, [editor['id'], brave['id']]))
        self.assertFalse(self.host.linked)
        self.links._move.assert_not_called()
        self.links.request_close.assert_not_called()

    def test_native_reactivation_in_same_status_batch_restores_the_tile(self):
        tile = self.open_browser()
        new = window(1)
        self.attach(tile, new)
        self.queue_status(new)
        self.links.snapshot_ids()
        self.host.minimize('Browser')
        self.assertFalse(tile.isVisible())
        # KWin can minimize and reactivate Brave inside one 50 ms batch. The
        # final record can be byte-for-byte identical to the original one.
        self.queue_status(dict(new, active=False, minimized=True))
        self.queue_status(new)
        self.links.snapshot_ids()
        self.assertTrue(tile.isVisible())
        self.assertNotIn('Browser', self.host.minimized)
        self.assertNotIn(new['id'], self.links._parked)
        self.assertEqual(self.host.current, 'Browser')
        self.links._move.assert_called_once_with({new['id']: 'minimize'})
        self.links.request_close.assert_not_called()

    def test_fullscreen_uses_the_bound_widget_and_respects_display_preference(self):
        previous, new = window(1), window(2)
        self.links._set([previous])
        tile = self.open_browser()
        self.attach(tile, new)
        area = self.links._fullscreen_area
        self.assertIsNone(area(previous['id'], True))
        self.assertEqual(area(new['id'], False), self.links._box(tile))
        self.assertEqual(area(new['id'], True), self.links._box(self.host.tiles['Browser']))
        self.assertGreater(area(new['id'], True)[3], area(new['id'], False)[3])
        self.host.hide_tiles()
        self.assertIsNone(area(new['id'], True))
        self.host.hide_tiles()
        settings = Preferences('Browser', self.api)
        self.addCleanup(sip.delete, settings)
        chooser, = [w for w in settings.findChildren(QComboBox) if w.findText('Fill display') >= 0]
        self.assertEqual(chooser.currentText(), 'Fill widget')
        chooser.setCurrentText('Fill display')
        self.assertIsNone(area(new['id'], True))
        self.assertEqual(self.api.get('Browser')['videoFullscreen'], 'Fill display')
        self.assertEqual(self.api.get('Browser')['browser'], 'Brave')


if __name__ == '__main__':
    sys.argv.remove('--test')
    main(verbosity=2)
