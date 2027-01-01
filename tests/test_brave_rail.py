"""Exercise sidebar and layout actions against private, synthetic KWin records."""
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase, main
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'desktop'))
os.environ.update(QT_QPA_PLATFORM='offscreen', DBUS_SESSION_BUS_ADDRESS='unix:path=/nonexistent',
                  DBUS_SYSTEM_BUS_ADDRESS='unix:path=/nonexistent')
os.environ.pop('ION_LIVE', None)

from PyQt6.QtCore import QEvent, QPoint, Qt
from PyQt6.QtGui import QKeySequence
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QMenu, QToolButton, QWidget
from common import Api, STYLE, backend
from desktop import Desktop
from saved_groups import _available, restore_group
from stories import rail_items, stories
import window_links

assert backend.DEV, 'Run with --test to disable live services'
app = QApplication(['Brave sidebar'])
app.setStyle('Fusion')
app.setStyleSheet(STYLE)


def window(number, **changes):
    return dict({'id': f'0_{{00000000-1111-2222-3333-{number:012d}}}', 'title': f'Page {number}',
                 'desktop': 'brave-browser.desktop', 'wmclass': 'Brave-browser', 'icon': 'brave-browser',
                 'app': 'Brave', 'active': True, 'minimized': False}, **changes)


class BraveRail(TestCase):
    def setUp(self):
        self.enterContext(patch('subprocess.Popen', side_effect=AssertionError('Unexpected process')))
        self.script = self.enterContext(patch.object(window_links, '_script'))
        self.api = Api(Path(self.enterContext(TemporaryDirectory())))
        self.api.data.update(board=[], pins=['Browser'], motion=False,
                             Browser=dict(browser='Brave', onlineSuggestions=False),
                             layouts=[dict(name='Solo', board=['Today']),
                                      dict(name='Full', board=['Today'] + [f'Today#{i}' for i in range(2, 7)])])
        self.api.rpc = Mock()
        self.host = Desktop(self.api)
        self.host.indicator.busy = True
        self.host.poll.stop()
        self.host.toast = Mock()
        self.host.resize(1180, 760)
        self.host.show()
        self.host.activateWindow()
        app.processEvents()
        self.links = self.host.links
        self.assertFalse(self.links.live)
        self.links.live = True
        self.links._watching = True
        self.links._receive('[]')
        self.assertEqual(self.links.snapshot_ids(), set())
        self.links._move = Mock(return_value=True)
        self.host.open('Browser', True)
        app.processEvents()
        self.body = self.host.tiles['Browser'].body
        self.button = next(b for b in self.host.buttons if b.name == 'Browser')
        self.record = window(1)
        self.wid = self.record['id']

    def tearDown(self):
        self.links.live = False
        self.host.close()
        self.host.deleteLater()
        self.api.saver.stop()
        app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        app.processEvents()
        self.script.assert_not_called()

    def launch(self, body):
        body.visit('https://example.org')
        self.assertFalse(body.q.text())
        self.assertTrue(body.pending.isActive())
        return self.api.rpc.call_args.args[2]

    def attach(self, body, record):
        self.launch(body)(True, '')
        others = [dict(w, active=False) for w in self.links.windows]
        marker = 'YRN-' + self.api.rpc.call_args.args[1]['launch_id']
        self.links._set(others + [dict(record, title=marker)])
        self.links._set(others + [record])
        self.assertTrue(body.settle.isActive())
        body.settle.stop()
        body.settle.timeout.emit()
        self.assertEqual(self.links.bound_id(body), record['id'])
        QTest.qWait(110)  # Let the initial fit finish before testing focus changes.
        self.links._move.reset_mock()
        self.api.rpc.reset_mock()

    def layout(self, name):
        self.host.layouts()
        next(card for card in self.host.panel.cards if card.text() == name).click()
        app.processEvents()

    def test_single_preview_badge_menu_and_toggle(self):
        self.attach(self.body, self.record)
        group, keys, owners = rail_items(self.host, 'Browser')
        self.assertEqual((group, keys, owners), ([self.record], [], {self.wid: 'Browser'}))
        item, = stories(self.host, 'Browser')
        self.assertEqual((item.wid, item.key, item.title), (self.wid, 'Browser', 'Page 1'))
        self.assertIsNone(item.page)  # Native previews still require the portal.
        self.button.click()
        self.assertFalse(self.host.shelf.isVisible())
        self.assertFalse(self.body.isVisible())
        self.assertEqual(self.host.minimized, {'Browser'})
        self.assertTrue(stories(self.host, 'Browser')[0].title.startswith('Minimized'))
        menus = []
        with patch.object(QMenu, 'exec', lambda menu, pos: menus.append(menu)):
            self.host.rail_menu('Browser', QPoint())
        actions = {a.text(): a for a in menus[0].actions()}
        self.assertIn('Restore Page 1', actions)
        self.assertNotIn('Restore Browser', actions)
        actions['Fit to widget'].trigger()
        self.assertTrue(self.body.isVisible())
        self.assertEqual(self.host.board, ['Browser'])
        self.host.minimize('Browser')
        self.button.click()
        self.assertTrue(self.body.isVisible())
        self.assertEqual(self.links._move.call_args.args[0], {self.wid: self.links._box(self.body) + [True]})
        self.api.rpc.assert_not_called()

    def test_preview_targets_exact_copy_and_keeps_other_windows(self):
        before = window(2, active=False)
        self.links._set([before])
        self.host.duplicate('Browser')
        other = self.host.tiles['Browser#2'].body
        self.attach(other, self.record)
        self.host.minimize('Browser#2')
        self.button.click()
        cards = self.host.shelf.cards
        self.assertEqual([(c.item.wid, c.item.key) for c in cards],
                         [(before['id'], ''), (self.wid, 'Browser#2'), ('', 'Browser')])
        cards[1].click()
        self.assertTrue(other.isVisible())
        self.assertEqual(self.host.current, 'Browser#2')
        self.assertIsNone(self.links.bound_id(self.body))
        self.api.rpc.assert_not_called()
        other.detach()
        self.assertEqual(len(stories(self.host, 'Browser')), 4)
        self.assertTrue(self.host.present_window(self.wid))
        self.api.rpc.assert_called_once_with('systemAction', dict(action='activate', value=self.wid))

    def test_alt_tab_restores_only_on_activation_without_requesting_focus_back(self):
        self.attach(self.body, self.record)
        self.host.minimize('Browser')
        self.host.window_list()
        self.links._set([dict(self.record, title='Updated')])
        self.assertFalse(self.body.isVisible())
        self.links._set([window(1, active=False, minimized=True), window(2)])
        self.links._set([window(1, active=False), window(2)])
        self.assertFalse(self.body.isVisible())
        self.host.shortcut_panel()
        editor = self.host.panel
        self.links._move.reset_mock()
        with patch.object(self.body, 'focus_browser') as focus:
            self.links._set([self.record, window(2, active=False)])
            self.assertTrue(self.body.isVisible())
            self.assertEqual(self.host.current, 'Browser')
            self.assertFalse(self.host.minimized)
            self.assertIs(self.host.panel, editor)
            self.links._set([dict(self.record, title='Updated again')])
            focus.assert_not_called()
        for args, _ in self.links._move.call_args_list:
            self.assertEqual(args[0], {self.wid: 'restore'})
        self.api.rpc.assert_not_called()

    def check_covered_close(self, *, minimized=False, shortcut=False):
        host = self.host
        host.free = True
        host.open('Focus', True)
        for key in host.board:
            host.bounds[key] = [.1, .1, .6, .65]
        host.arrange()
        host.switch_to('Browser')
        self.attach(self.body, self.record)
        if minimized:
            host.minimize('Browser')
        self.links._set([window(1, active=False, minimized=minimized)])
        host.switch_to('Focus')
        timer = host.tiles['Focus'].body
        timer.action.click()
        close, = [w for w in host.tiles['Focus'].head.findChildren(QToolButton) if w.accessibleName() == 'Close']
        close.setFocus()
        self.assertTrue(close.hasFocus())
        if shortcut:
            QTest.keySequence(host.windowHandle(), QKeySequence('Ctrl+Alt+Right'))
        # While Brave owns keyboard focus, Home retains its last focus widget.
        other = QWidget()
        self.addCleanup(other.close)
        other.show()
        other.activateWindow()
        app.processEvents()
        self.assertIs(app.activeWindow(), other)
        if not shortcut:
            self.links._set([self.record])
        self.assertEqual(host.current, 'Browser')
        self.assertTrue(host._covered_control(close))
        self.assertIsNot(host.focusWidget(), close)
        self.links._set([window(1, active=False)])
        host.activateWindow()
        app.processEvents()
        self.assertFalse(close.hasFocus())
        QTest.keyClick(host.windowHandle(), Qt.Key.Key_Space)
        self.assertIn('Focus', host.board)
        self.assertTrue(timer.timer.isActive())
        self.assertFalse(close.hasFocus())

    def test_native_activation_disarms_covered_close(self):
        self.check_covered_close()

    def test_native_restore_disarms_covered_close(self):
        self.check_covered_close(minimized=True)

    def test_widget_shortcut_to_brave_disarms_covered_close(self):
        self.check_covered_close(shortcut=True)

    def test_unpinned_browser_keeps_one_entry_when_app_metadata_changes(self):
        self.attach(self.body, self.record)
        self.host.pins = ['Files']
        self.host.window_list()
        self.assertIn('Browser', self.host.unpinned)
        for app in ('Loading', 'Dolphin'):
            record = dict(self.record, desktop='', wmclass='', app=app)
            self.links._set([record])
            self.assertEqual(self.host.groups, {'Browser': [record]})
            item, = stories(self.host, 'Browser')
            self.assertEqual((item.wid, item.key), (self.wid, 'Browser'))
        self.body.detach()
        self.assertEqual(self.host.groups, {'Files': [record]})
        self.assertIs(stories(self.host, 'Browser')[0].page, self.body)

    def test_layout_parks_bound_tile_with_empty_search_and_preserves_undo(self):
        self.attach(self.body, self.record)
        self.assertEqual(list(self.host.live_sessions()), ['Browser'])
        self.layout('Full')
        self.assertIn('Browser', self.host.parked)
        self.assertNotIn('Browser', self.api.get('board'))
        self.button.click()
        self.assertFalse(self.body.isVisible())
        self.assertIn('Six widgets', self.host.toast.call_args.args[0])
        self.host.layoutFeedback.undo.click()
        self.assertTrue(self.body.isVisible())
        self.layout('Solo')
        self.links._set([window(1, active=False, minimized=True)])
        self.links._set([self.record])
        self.assertIs(self.host.tiles['Browser'].body, self.body)
        self.assertTrue(self.body.isVisible())
        self.assertEqual(self.host.board, ['Today', 'Browser'])
        self.assertEqual(self.links.bound_id(self.body), self.wid)
        self.api.save()
        for private in (self.wid, self.record['title']):
            self.assertNotIn(private, self.api.path.read_text())

    def test_pending_launch_parks_but_cannot_claim_a_late_window(self):
        done = self.launch(self.body)
        self.assertEqual(list(self.host.live_sessions()), ['Browser'])
        self.layout('Solo')
        self.assertIn('Browser', self.host.parked)
        done(True, '')
        self.links._set([self.record])
        self.host.layoutFeedback.undo.click()
        self.assertIs(self.host.tiles['Browser'].body, self.body)
        self.assertFalse(self.body.pending.isActive())
        self.assertFalse(list(self.host.live_sessions()))
        self.assertFalse(self.host.browser_windows())
        self.links._move.assert_not_called()

    def test_join_and_saved_groups_cannot_claim_an_owned_browser(self):
        other = window(2, active=False)
        self.links._set([other])
        self.attach(self.body, self.record)
        self.assertEqual(_available(self.host), {other['id']: other})
        for index in (0, 1):
            group = dict(apps=[other['desktop'], self.record['desktop']], active=index)
            self.api.data['windowGroupsV1'] = [group]
            self.assertIn('changed', restore_group(self.host, group, [other['id'], self.wid]))
            self.assertFalse(self.host.linked)
        self.links._move.assert_not_called()
        self.host.join_window(other)
        linked = self.host.tiles['Window'].body
        for separate in (False, True):
            self.host.minimize('Browser')
            self.host.join_window(self.record, separate=separate, target='Window')
            self.assertTrue(self.body.isVisible())
            self.assertEqual(self.host.current, 'Browser')
            self.assertEqual(self.links.bound_id(self.body), self.wid)
            self.assertEqual(self.links.bound_id(linked), other['id'])
            self.assertEqual(linked.members, [other['id']])
            self.assertEqual(list(self.host.linked), ['Window'])
        self.body.detach()
        self.assertEqual(_available(self.host), {self.wid: self.record})


if __name__ == '__main__':
    sys.argv.remove('--test')
    main(verbosity=2)
