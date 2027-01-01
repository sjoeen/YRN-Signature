"""Exercise saved layouts and Undo on a disposable, offscreen desktop."""
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase, main
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'desktop'))
import browser_tabs
from common import Api, STYLE, backend
from desktop import Desktop
from quick_switch import snapshot
from PyQt6 import sip
from PyQt6.QtCore import QEvent, Qt
from PyQt6.QtGui import QKeySequence
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QLineEdit, QWidget

app = QApplication(['Workspace'])
assert backend.DEV and app.platformName() == 'offscreen'
app.setStyle('Fusion')
app.setStyleSheet(STYLE)


def flush():
    app.processEvents()
    app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    app.processEvents()


def click(button):
    assert button.isVisible() and button.isEnabled(), button.accessibleName()
    QTest.mouseClick(button, Qt.MouseButton.LeftButton)
    flush()


class LayoutSessions(TestCase):
    def setUp(self):
        self.api = Api(Path(self.enterContext(TemporaryDirectory())))
        self.api.rpc = Mock()
        self.api.direct = Mock()
        self.six = ['Today'] + [f'Today#{i}' for i in range(2, 7)]
        overlap = {k: [.1, .1, .6, .6] for k in ('Today', 'Focus')}
        self.api.data.update(board=[], pins=['Today'], motion=False, layouts=[
            dict(name='Solo', board=['Today'], free=True),
            dict(name='Pair', board=['Today', 'Focus'], free=True, bounds=overlap),
            dict(name='Timer', board=['Focus']),
            dict(name='Full', board=self.six),
            dict(name='Web', board=['Browser']),
        ])
        self.desk = Desktop(self.api)
        self.desk.resize(1280, 800)
        self.desk.show()
        self.desk.activateWindow()
        flush()

    def tearDown(self):
        self.desk.close()
        self.desk.deleteLater()
        self.api.deleteLater()
        flush()

    def apply(self, name):
        self.desk.layouts()
        flush()
        click(next(c for c in self.desk.panel.cards if c.text() == name))
        self.assertIsNone(self.desk.panel)

    def sidebar(self, name):
        click(next(b for b in self.desk.buttons if b.name == name and b.isVisible()))

    def test_switch_save_and_restore_running_timer(self):
        self.apply('Pair')
        desk = self.desk
        focus = desk.tiles['Focus'].body
        click(focus.action)
        deadline = focus.deadline
        self.apply('Solo')
        self.assertFalse(focus.isVisible())
        self.assertEqual(desk.layout_board, ['Today'])
        self.assertEqual(snapshot(desk)['board'], ['Today'])
        self.assertNotIn('Focus', snapshot(desk)['bounds'])
        self.assertEqual(self.api.get('board'), ['Today'])
        desk.layouts()
        flush()
        self.assertEqual([c.text() for c in desk.panel.cards if c.active], ['Solo'])
        click(desk.panel.add)
        name = desk.panel.findChild(QLineEdit)
        name.setText('Copy')
        QTest.keyClick(name, Qt.Key.Key_Return)
        flush()
        saved = self.api.get('layouts')[-1]
        self.assertEqual((saved['name'], saved['board']), ('Copy', ['Today']))
        desk.close_panel()
        self.sidebar('Focus')
        self.assertIs(desk.tiles['Focus'].body, focus)
        self.assertTrue(focus.isVisible() and focus.timer.isActive())
        self.assertEqual(focus.deadline, deadline)
        self.assertIn('Focus', snapshot(desk)['board'])

    def test_undo_six_visible_widgets_preserves_new_job(self):
        self.apply('Full')
        self.apply('Timer')
        desk = self.desk
        focus = desk.tiles['Focus'].body
        click(focus.action)
        deadline = focus.deadline
        click(desk.layoutFeedback.undo)
        self.assertEqual(desk.layout_board, self.six)
        self.assertTrue(all(desk.tiles[key].isVisible() for key in self.six))
        self.assertEqual(self.api.get('board'), self.six)
        self.assertFalse(focus.isVisible())
        self.apply('Timer')
        self.assertIs(desk.tiles['Focus'].body, focus)
        self.assertTrue(focus.timer.isActive() and focus.isVisible())
        self.assertEqual(focus.deadline, deadline)

    def test_full_board_failed_restore_keeps_undo_clickable(self):
        self.apply('Timer')
        desk = self.desk
        focus = desk.tiles['Focus'].body
        click(focus.action)
        self.apply('Full')
        self.sidebar('Focus')
        self.assertEqual(desk.layout_board, self.six)
        self.assertTrue(focus.timer.isActive() and not focus.isVisible())
        self.assertIsNotNone(desk.layoutFeedback)
        undo = desk.layoutFeedback.undo
        self.assertTrue(desk.status.isVisible())
        desk.resize(1280, 730)
        flush()
        self.assertFalse(desk.status.geometry().intersects(desk.layoutFeedback.geometry()))
        self.assertIs(desk.childAt(undo.mapTo(desk, undo.rect().center())), undo)
        click(undo)
        self.assertEqual(desk.layout_board, ['Focus'])
        self.assertTrue(focus.isVisible() and focus.timer.isActive())

    def test_undo_stays_reachable_on_display_resize(self):
        title = 'Layout with long name for window resize'
        self.api.set('layouts', [dict(name=title, board=['Today'])])
        self.api.set('motion', True)
        self.apply(title)
        desk = self.desk
        feedback = desk.layoutFeedback
        original = feedback.message.text()
        undo = feedback.undo
        for width, height in ((640, 480), (352, 800), (1280, 800)):
            desk.resize(width, height)
            if width == 640:
                QTest.qWait(170)  # The entrance animation must not move it back.
            flush()
            self.assertTrue(desk.rect().contains(feedback.geometry()))
            self.assertIs(desk.childAt(undo.mapTo(desk, undo.rect().center())), undo)
        self.assertEqual(feedback.message.text(), original)
        click(undo)
        self.assertEqual(desk.board, [])

    def test_undo_preserves_previous_parked_bounds(self):
        self.apply('Pair')
        desk = self.desk
        timer = desk.tiles['Focus']
        desk.bounds['Focus'] = [.5, .5, .35, .3]
        desk.arrange()
        click(timer.body.action)
        click(timer.body.action)
        self.assertEqual(timer.body.state, 'Paused')
        previous = timer.geometry()
        self.apply('Solo')
        self.apply('Pair')
        self.assertNotEqual(timer.geometry(), previous)
        click(desk.layoutFeedback.undo)
        self.assertFalse(timer.isVisible())
        self.sidebar('Focus')
        self.assertEqual(timer.geometry(), previous)
        self.assertEqual(timer.body.state, 'Paused')

    def test_undo_restores_floating_order_and_editor_focus(self):
        self.apply('Pair')
        desk = self.desk
        desk.switch_to('Today')
        flush()
        today = desk.tiles['Today']
        field = today.body.input
        self.assertIs(app.focusWidget(), field)
        self.apply('Solo')
        click(desk.layoutFeedback.undo)
        self.assertEqual(desk.current, 'Today')
        self.assertEqual(today.geometry(), desk.tiles['Focus'].geometry())
        self.assertTrue(today.isAncestorOf(desk.area.childAt(today.geometry().center())))
        self.assertIs(app.focusWidget(), field)
        QTest.keyClicks(app.focusWidget(), 'write here')
        self.assertEqual(field.text(), 'write here')

    def test_undo_reopens_empty_editor_ready_to_type(self):
        self.apply('Solo')
        desk = self.desk
        field = desk.tiles['Today'].body.input
        click(field)
        QTest.keySequence(field, QKeySequence('Ctrl+Alt+L'))
        flush()
        click(next(c for c in desk.panel.cards if c.text() == 'Timer'))
        click(desk.layoutFeedback.undo)
        restored = desk.tiles['Today'].body.input
        self.assertIs(app.focusWidget(), restored)
        QTest.keyClicks(app.focusWidget(), 'new task')
        self.assertEqual(restored.text(), 'new task')

    def test_undo_reopens_the_copy_reached_by_tab(self):
        desk = self.desk
        desk.open('Today', True)
        desk.duplicate('Today')
        desk.set_free(False)
        flush()
        first = desk.tiles['Today'].body.input
        second = desk.tiles['Today#2'].body.input
        click(first)
        QTest.keyClicks(first, 'Keep this')
        for _ in range(100):
            if second.hasFocus():
                break
            QTest.keyClick(desk.windowHandle(), Qt.Key.Key_Tab)
        self.assertIs(app.focusWidget(), second)
        self.assertEqual(desk.current, 'Today')
        QTest.keySequence(desk.windowHandle(), QKeySequence('Ctrl+Alt+L'))
        flush()
        click(next(c for c in desk.panel.cards if c.text() == 'Timer'))
        self.assertTrue(sip.isdeleted(second))
        click(desk.layoutFeedback.undo)
        restored = desk.tiles['Today#2'].body.input
        self.assertIs(app.focusWidget(), restored)
        QTest.keyClicks(app.focusWidget(), 'New draft')
        self.assertEqual(restored.text(), 'New draft')
        self.assertEqual(first.text(), 'Keep this')

    def open_browser(self, available=True):
        self.api.set('Browser', {'browser': 'Built-in tabs'})
        self.enterContext(patch.object(browser_tabs, 'engine_available', return_value=available))
        self.apply('Web')
        return self.desk.tiles['Browser'].body

    def check_draft(self, field):
        field.setText('unsubmitted draft')
        self.apply('Solo')
        click(self.desk.layoutFeedback.undo)
        self.assertFalse(sip.isdeleted(field))
        self.assertTrue(field.isVisible())
        self.assertEqual(field.text(), 'unsubmitted draft')
        self.assertNotIn('unsubmitted draft', str(self.api.data))

    def test_single_tab_address_draft(self):
        self.check_draft(self.open_browser().address)

    def test_single_tab_search_draft(self):
        self.check_draft(self.open_browser().stack.currentWidget().q)

    def test_fallback_browser_draft(self):
        self.check_draft(self.open_browser(available=False).q)

    def test_last_tab_closes_to_a_disposable_start_page(self):
        class View(QWidget):
            def setUrl(self, url):
                self.address = url.toString()

        tabs = self.open_browser()
        with patch.object(browser_tabs, 'load_engine', return_value=(Mock(), View)), \
                patch.object(tabs, 'web_view', side_effect=View):
            tabs.navigate('example.org')
        page = tabs.stack.currentWidget()
        self.assertEqual(page.address, 'https://example.org')
        self.apply('Solo')
        click(self.desk.layoutFeedback.undo)
        self.assertIs(tabs.stack.currentWidget(), page)
        tabs.tabs.tabCloseRequested.emit(0)
        flush()
        self.assertTrue(sip.isdeleted(page))
        self.assertEqual(tabs.tabs.count(), 1)
        self.assertFalse(tabs.is_web_view(tabs.stack.currentWidget()))
        self.apply('Solo')
        self.assertTrue(sip.isdeleted(tabs))


if __name__ == '__main__':
    sys.argv.remove('--test')
    main(verbosity=2)
