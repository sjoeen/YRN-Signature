"""Check session-only edits through the layout picker on an offscreen desktop."""
from datetime import date, timedelta
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase, main
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'desktop'))
from common import Api, STYLE, backend
from desktop import Desktop
from today import CAL, TASKS
from PyQt6 import sip
from PyQt6.QtCore import QEvent, Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QToolButton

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


class SessionDrafts(TestCase):
    def setUp(self):
        self.api = Api(Path(self.enterContext(TemporaryDirectory())))
        self.api.rpc = Mock()
        self.api.direct = Mock()
        self.api.data.update(board=[], motion=False, layouts=[
            dict(name='Blank', board=[]),
            dict(name='Plan', board=['Today', 'Today#2', 'Tasks']),
            dict(name='Chat', board=['J.A.R.V.I.S', 'J.A.R.V.I.S#2', 'J.A.R.V.I.S#3']),
            dict(name='Music', board=['Spotify']),
            dict(name='Search', board=['Notes', 'Files', 'Downloads', 'GitHub', 'Packages', 'Terminal']),
            dict(name='Personal', board=['Notes', 'Tasks', 'Calendar']),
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
        return [self.desk.tiles[k].body for k in self.desk.board]

    def assert_disposable(self):
        self.apply('Blank')
        self.assertFalse(self.desk.tiles)

    def test_task_drafts_keep_separate_due_dates(self):
        first, second, tasks = self.apply('Plan')
        dates = [date.today() + timedelta(days=offset) for offset in (3, 11)]
        for widget, day in zip((first, second), dates):
            widget.choose(day)
            widget.input.setText('Draft for ' + day.isoformat())
        tasks.quick.setText('Draft without a date')
        tasks.quick.setCursorPosition(3)
        self.apply('Blank')
        self.assertNotIn('Draft', str(self.api.data))
        click(self.desk.layoutFeedback.undo)
        self.assertEqual(tasks.quick.cursorPosition(), 3)
        self.assertEqual(tasks.quick.text(), 'Draft without a date')
        for widget in (first, second):
            QTest.keyClick(widget.input, Qt.Key.Key_Return)
        self.assertEqual([t['due'] for t in self.api.get(TASKS)], [d.isoformat() for d in dates])
        tasks.quick.clear()
        self.assert_disposable()

    def test_explicit_close_discards_only_that_copys_draft(self):
        first, second, tasks = self.apply('Plan')
        first.input.setText('Keep this')
        second.choose(date.today() + timedelta(days=11))
        second.input.setText('Future task')
        tasks.quick.setText('Another draft')
        for key in ('Today#2', 'Tasks'):
            header = self.desk.tiles[key].head
            click(next(b for b in header.findChildren(QToolButton) if b.accessibleName() == 'Close'))
        self.desk.duplicate('Today')
        self.desk.open('Tasks', True)
        flush()
        self.assertEqual(self.desk.tiles['Today#2'].body.input.text(), '')
        self.assertEqual(self.desk.tiles['Tasks'].body.quick.text(), '')
        self.assertEqual(first.input.text(), 'Keep this')

    def test_undo_keeps_new_draft_and_pending_reply(self):
        draft, pending, unused = self.apply('Chat')
        draft.open_chat()
        draft.entry.setPlainText('Unsent message')
        pending.open_chat()
        pending.entry.setPlainText('Pending question')
        click(pending.send_button)
        reply, = [call.args[2] for call in self.api.rpc.call_args_list if call.args[0] == 'chat']
        click(self.desk.layoutFeedback.undo)
        self.assertTrue(sip.isdeleted(unused))
        reply('Delayed answer', '')
        self.apply('Chat')
        self.assertEqual(draft.entry.toPlainText(), 'Unsent message')
        self.assertEqual(pending.history[-1]['text'], 'Delayed answer')
        self.apply('Blank')
        for text in ('Unsent message', 'Pending question', 'Delayed answer'):
            self.assertNotIn(text, str(self.api.data))
        click(self.desk.layoutFeedback.undo)
        self.assertIn('Delayed answer', pending.log.toPlainText())
        draft.new_chat()
        pending.new_chat()
        self.assert_disposable()

    def test_unsaved_tempo_on_the_same_track(self):
        music, = self.apply('Music')
        music.set_data(dict(available=True, title='Song', bpm=114))
        music.details()
        music.panel.spin.setValue(173)
        self.desk.activateWindow()
        self.apply('Blank')
        self.assertFalse(music.poll.isActive())
        self.assertIsNone(self.api.get('media.tempo'))
        click(self.desk.layoutFeedback.undo)
        music.details()
        self.assertEqual(music.panel.spin.value(), 173)
        click(music.panel.apply)
        self.assertEqual(self.api.get('media.tempo')[music.titlekey], 173)
        self.assert_disposable()

    def test_search_fields_survive_until_cleared(self):
        notes, *tools = self.apply('Search')
        # Saved commands remain searchable even after the shell exits.
        terminal = self.desk.tiles['Terminal'].body
        self.assertFalse(terminal.session.running)
        self.assertTrue(terminal.search.isVisible())
        fields = [notes.query] + [w.search for w in tools]
        for i, field in enumerate(fields):
            field.setText(f'private query {i}')
        self.apply('Blank')
        self.assertIn('Terminal', self.desk.parked)
        self.assertNotIn('private query', str(self.api.data))
        click(self.desk.layoutFeedback.undo)
        for i, field in enumerate(fields):
            self.assertEqual(field.text(), f'private query {i}')
            field.clear()
        self.assert_disposable()

    def test_layout_undo_preserves_item_undo(self):
        day = date.today().isoformat()
        self.api.set('ion.notebook', [dict(id='note', name='Note', body='Keep me')])
        self.api.set(TASKS, [dict(id='task', name='Task', state=0, due=day)])
        self.api.set(CAL, dict(events=[dict(id='event', name='Event', day=day, time='09:00', kind='Personal')]))
        widgets = self.apply('Personal')
        for widget in widgets:
            widget.delete(widget.items[0])
        self.apply('Blank')
        click(self.desk.layoutFeedback.undo)
        for widget in widgets:
            click(widget.undoBtn)
            self.assertEqual(len(widget.items), 1)
        self.assert_disposable()


if __name__ == '__main__':
    sys.argv.remove('--test')
    main(verbosity=2)
