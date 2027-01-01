"""Exercise real Qt layouts with Brave's native window service disconnected."""
from itertools import combinations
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

from PyQt6.QtCore import QEvent, QPoint
from PyQt6.QtWidgets import QApplication
from common import Api, STYLE, backend
from desktop import Desktop
import window_links

assert backend.DEV, 'Run with --test to disable live services'
app = QApplication(['Brave geometry'])
app.setStyle('Fusion')
app.setStyleSheet(STYLE)


class BraveGeometry(TestCase):
    def setUp(self):
        self.enterContext(patch('subprocess.Popen', side_effect=AssertionError('Unexpected process')))
        self.script = self.enterContext(patch.object(window_links, '_script'))
        api = Api(Path(self.enterContext(TemporaryDirectory())))
        api.data.update(board=[], pins=['Browser'], motion=False,
                        Browser=dict(browser='Brave', onlineSuggestions=False))
        api.rpc = Mock()
        self.host = Desktop(api)
        self.host.indicator.busy = True
        self.host.poll.stop()
        self.host.resize(1024, 760)
        self.host.show()
        app.processEvents()
        self.assertFalse(self.host.links.live)
        self.host.links._move = Mock()
        self.host.links.live = True  # Select BraveTile without starting a KWin observer.

    def tearDown(self):
        self.host.links.live = False
        self.host.close()
        self.host.api.saver.stop()
        self.host.deleteLater()
        app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        app.processEvents()
        self.script.assert_not_called()
        self.host.links._move.assert_not_called()

    def board(self, keys):
        self.host.board = keys
        self.host.reconcile()
        app.processEvents()
        return self.host.tiles['Browser']

    def check_grid(self):
        boxes = [self.host.tiles[k].geometry() for k in self.host.layout_board]
        for box in boxes:
            self.assertTrue(self.host.area.rect().contains(box), box)
        for a, b in combinations(boxes, 2):
            self.assertFalse(a.intersects(b), (a, b))

    def check_browser(self, tile):
        # Check the actual client rectangle that WindowLinks sends to KWin.
        self.assertGreaterEqual(tile.width(), 544)
        self.assertGreaterEqual(self.host.links._box(tile.body)[2], 536)

    def test_all_slots_including_spanning_columns_and_restored_splits(self):
        host = self.host
        for count in range(2, 7):
            host.resize(1024, 760)
            saved = [.33, .61, .58] if count >= 5 else [.33, .58]
            host.splits[str(count)] = saved.copy()
            tile = self.board(['Browser', 'Focus'] + [f'Focus#{i}' for i in range(2, count)])
            for i in range(count):
                with self.subTest(count=count, slot=i):
                    host.swap('Browser', host.board[i])
                    self.check_grid()
                    self.check_browser(tile)
                    self.assertEqual(host.divisions()[-1], .58)
                    self.assertEqual(host.splits[str(count)], saved)
            host.resize(2371, 760)
            self.assertEqual(host.divisions(), saved)
            self.check_grid()

    def test_duplicate_browsers_share_a_column_or_split_the_available_width(self):
        host = self.host
        first = self.board(['Focus', 'Browser', 'Focus#2', 'Focus#3', 'Browser#2', 'Focus#4'])
        second = host.tiles['Browser#2']
        self.assertEqual(first.x(), second.x())
        self.check_browser(first)
        self.check_browser(second)
        host.resize(1366, 760)
        host.swap('Browser#2', 'Focus#4')
        self.assertNotEqual(first.x(), second.x())
        self.check_browser(first)
        self.check_browser(second)
        for width in (1024, 640, 320):
            host.resize(width, 760)
            self.check_grid()
            self.assertTrue(all(t.width() >= 65 for t in host.tiles.values()))
        host.expand('Browser')
        self.assertEqual(first.geometry(), host.area.rect())
        host.expand('Browser')
        host.minimize('Browser#2')
        host.resize(1024, 760)
        self.check_grid()
        self.check_browser(first)

    def test_dividers_and_free_resize_grips(self):
        host = self.host
        host.resize(1600, 760)
        tile = self.board(['Focus', 'Browser', 'Focus#2', 'Focus#3', 'Focus#4'])
        for grip in host.dividers:
            if grip.edge == 'x':
                grip.begin()
                grip.adjust(QPoint(-2000 if grip.idx else 2000, 0))
                self.check_browser(tile)
                self.check_grid()
        host.set_free(True)
        host.bounds['Browser'] = [.87, .1, .12, .65]
        host.arrange()
        self.check_browser(tile)
        self.assertEqual(tile.geometry().right(), host.area.rect().right())
        self.assertEqual(host.bounds['Browser'], [.87, .1, .12, .65])
        for edge in ('l', 'r', 'rb'):
            host.bounds['Browser'] = [.1, .1, .6, .65]
            host.arrange()
            grip = next(g for g in tile.grips if g.edge == edge)
            grip.begin()
            grip.adjust(QPoint(2000 if edge == 'l' else -2000, 0))
            self.check_browser(tile)
            self.assertLess(tile.width(), 600)
            self.assertTrue(host.area.rect().contains(tile.geometry()))
        host.resize(480, 760)
        grip.begin()
        grip.adjust(QPoint(-100, 0))
        self.assertEqual(tile.width(), host.area.width())

    def test_fallback_browser_keeps_ordinary_limits(self):
        host = self.host
        host.links.live = False
        host.splits['2'] = [.32, .6]
        tile = self.board(['Browser', 'Focus'])
        self.assertEqual(tile.width(), round(.32 * host.area.width()) - 5)
        host.set_free(True)
        host.bounds['Browser'] = [.1, .1, .1, .6]
        host.arrange()
        self.assertEqual(tile.width(), 265)


if __name__ == '__main__':
    sys.argv.remove('--test')
    main(verbosity=2)
