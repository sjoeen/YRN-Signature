"""Check session-only edits through the layout picker on an offscreen desktop."""
from datetime import date, timedelta
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase, main
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'desktop'))
from common import Api, STYLE, backend
from desktop import Desktop
from today import CAL, TASKS
from PyQt6 import sip
from PyQt6.QtCore import QEvent, Qt
from PyQt6.QtGui import QKeySequence
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QToolButton, QWidget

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

    def test_incomplete_utf16_edit_does_not_block_other_saves(self):
        # An interrupted Qt edit can leave a lone surrogate in one field.
        self.api.set('interrupted', 'partial\ud83d')
        self.api.set('valid', 'Ålesund 🚤')
        self.api.save()
        restored = Api(self.api.path.parent)
        self.assertEqual(restored.get('valid'), 'Ålesund 🚤')
        self.assertEqual(restored.get('interrupted'), 'partial\ud83d')
        self.assertIn('Ålesund 🚤', self.api.path.read_text(encoding='utf-8'))

    def browser(self):
        self.api.set('Browser', dict(browser='Built-in tabs', onlineSuggestions=False,
                                     sites=[['Guide', 'guide.example.org']]))
        self.enterContext(patch('browser_tabs.engine_available', return_value=True))
        self.desk.open('Browser', True)
        flush()
        return self.desk.tiles['Browser'].body

    def test_address_drafts_follow_tabs_through_parking_and_reordering(self):
        browser = self.browser()
        field = browser.address
        browser.focus_url()
        QTest.keyClicks(field, 'first draft')
        field.setCursorPosition(3)
        browser.new_tab()
        self.assertEqual(field.text(), '')
        QTest.keyClicks(field, 'second draft')
        self.apply('Blank')
        click(next(b for b in self.desk.buttons if b.name == 'Browser'))
        click(self.desk.shelf.cards[0])
        self.assertEqual((field.text(), field.cursorPosition()), ('first draft', 3))
        browser.tabs.moveTab(0, 1)
        self.assertEqual(field.text(), 'first draft')
        browser.cycle(1)
        self.assertEqual(field.text(), 'second draft')
        browser.close_tab(1)
        self.assertEqual(field.text(), 'second draft')
        self.assertNotIn('draft', str(self.api.data))
        browser.close_tab(0)
        self.assertEqual(field.text(), '')
        self.assert_disposable()

    def check_undo_after_tab_close(self, *, address):
        browser = self.browser()
        original = browser.stack.currentWidget()
        browser.new_tab()
        other = browser.stack.currentWidget().q
        other.setText('Keep this search')
        browser.focus_url()
        QTest.keyClicks(browser.address, 'Keep this address')
        browser.cycle(-1)
        click(browser.address if address else original.q)
        self.api.set('layouts', [dict(name='Web', board=['Browser'])])
        self.apply('Web')
        # The tabs have identically named search fields and share an address bar.
        browser.close_tab(0)
        flush()
        self.assertTrue(sip.isdeleted(original))
        click(self.desk.layoutFeedback.undo)
        self.assertTrue(other.isVisible())
        QTest.keyClick(self.desk.windowHandle(), Qt.Key.Key_X)
        self.assertEqual(other.text(), 'Keep this search')
        self.assertEqual(browser.address.text(), 'Keep this address')

    def test_undo_after_closing_a_tab_with_search_focus(self):
        self.check_undo_after_tab_close(address=False)

    def test_undo_after_closing_a_tab_with_address_focus(self):
        self.check_undo_after_tab_close(address=True)

    def web_page(self, browser):
        class View(QWidget):
            def setUrl(self, url):
                self.url = Mock(return_value=url)
                self.page = Mock()
                self.settings = Mock()
                self.history = Mock()
                self.history().canGoBack.return_value = self.history().canGoForward.return_value = False
                self.reload, self.back, self.forward = Mock(), Mock(), Mock()

        with patch('browser_tabs.load_engine', return_value=(Mock(), View)), \
                patch.object(browser, 'web_view', side_effect=View):
            browser.navigate('example.org')
        page = browser.stack.currentWidget()
        browser.update_bar(page)
        return page

    def test_ctrl_w_resumes_an_edit_but_selects_an_unedited_address(self):
        browser = self.browser()
        field = browser.address

        def open_and_close():
            QTest.keyClick(field, Qt.Key.Key_T, Qt.KeyboardModifier.ControlModifier)
            self.assertEqual(browser.tabs.count(), 2)
            QTest.keyClick(field, Qt.Key.Key_W, Qt.KeyboardModifier.ControlModifier)
            flush()
            self.assertEqual(browser.tabs.count(), 1)
            self.assertTrue(field.hasFocus())

        browser.focus_url()
        QTest.keyClicks(field, 'marin')
        field.setCursorPosition(3)
        open_and_close()
        QTest.keyClicks(field, 'test')
        self.assertEqual(field.text(), 'martestin')
        field.setSelection(7, -4)
        open_and_close()
        self.assertEqual((field.selectedText(), field.cursorPosition()), ('test', 3))
        QTest.keyClick(field, Qt.Key.Key_L, Qt.KeyboardModifier.ControlModifier)
        self.assertEqual(field.selectedText(), field.text())
        page = self.web_page(browser)
        browser.focus_url()
        field.setCursorPosition(3)
        open_and_close()
        self.assertEqual(field.selectedText(), page.url().toString())

    def test_background_close_and_unavailable_history_leave_typing_alone(self):
        browser = self.browser()
        browser.new_tab()
        page = self.web_page(browser)
        field = browser.address
        browser.focus_url()
        QTest.keyClicks(field, 'guide')
        for key in (Qt.Key.Key_Left, Qt.Key.Key_Right):
            QTest.keyClick(field, key, Qt.KeyboardModifier.AltModifier)
        page.back.assert_not_called()
        page.forward.assert_not_called()
        browser.close_tab(0)
        self.assertTrue(field.hasFocus() and field.isModified())
        QTest.keyClicks(field, 's')
        self.assertEqual(field.text(), 'guides')

    def test_middle_click_does_not_close_a_replacement_tab(self):
        browser = self.browser()
        self.web_page(browser)
        browser.new_tab()
        middle = browser.stack.currentWidget()
        browser.new_tab()
        last = browser.stack.currentWidget()
        last.q.setText('Keep this search')
        flush()
        bar = browser.tabs
        button = Qt.MouseButton.MiddleButton
        point = bar.tabRect(1).center()
        QTest.mousePress(bar, button, pos=point)
        browser.close_tab(0)  # A background page requests its own close.
        flush()
        self.assertEqual(bar.tabAt(point), 1)
        QTest.mouseRelease(bar, button, pos=point)
        flush()
        self.assertEqual(bar.count(), 2)
        self.assertIs(browser.stack.currentWidget(), last)
        self.assertEqual(last.q.text(), 'Keep this search')

        # Closing the pressed tab by keyboard must not also close its successor.
        browser.cycle(-1)
        self.assertIs(browser.stack.currentWidget(), middle)
        point = bar.tabRect(0).center()
        QTest.mousePress(bar, button, pos=point)
        QTest.keyClick(self.desk.windowHandle(), Qt.Key.Key_W, Qt.KeyboardModifier.ControlModifier)
        flush()
        self.assertTrue(sip.isdeleted(middle))
        QTest.mouseRelease(bar, button, pos=point)
        flush()
        self.assertIs(browser.stack.currentWidget(), last)
        self.assertEqual(last.q.text(), 'Keep this search')

    def test_middle_click_follows_tab_identity_across_reordering(self):
        browser = self.browser()
        first = browser.stack.currentWidget()
        browser.new_tab()
        second = browser.stack.currentWidget()
        flush()
        bar = browser.tabs
        button = Qt.MouseButton.MiddleButton
        left, right = (bar.tabRect(i).center() for i in range(2))
        QTest.mouseRelease(bar, button, pos=left)  # No matching press.
        self.assertEqual(bar.count(), 2)
        QTest.mousePress(bar, button, pos=left)
        bar.moveTab(0, 1)
        QTest.mouseRelease(bar, button, pos=left)
        QTest.mousePress(bar, button, pos=left)
        QTest.mouseRelease(bar, button, pos=right)
        self.assertEqual(bar.count(), 2)
        self.assertIs(browser.stack.currentWidget(), second)

        QTest.mousePress(bar, button, pos=right)
        bar.moveTab(1, 0)
        QTest.mouseRelease(bar, button, pos=left)
        flush()
        self.assertTrue(sip.isdeleted(first))
        self.assertIs(browser.stack.currentWidget(), second)
        QTest.mouseClick(bar, button, pos=bar.tabRect(0).center())
        flush()
        self.assertTrue(sip.isdeleted(second))
        self.assertEqual(bar.count(), 1)
        self.assertEqual(browser.stack.currentWidget().q.text(), '')

    def test_background_close_keeps_fullscreen_page_and_edit(self):
        browser = self.browser()
        browser.new_tab()
        page = self.web_page(browser)
        browser.focus_url()
        QTest.keyClicks(browser.address, 'keep this')
        request = Mock()
        request.toggleOn.return_value = True
        request.origin.return_value = page.url()
        browser.fullscreen(page, request)
        request.accept.assert_called_once()
        browser.close_tab(0)
        self.assertIs(browser.video.view, page)
        browser.video.finish()
        self.assertIs(browser.stack.currentWidget(), page)
        self.assertEqual(browser.address.text(), 'keep this')

    def start_player(self, browser, page, mode):
        self.api.set('Browser', dict(self.api.get('Browser'), videoFullscreen=mode))
        browser.tabs.setCurrentIndex(browser.stack.indexOf(page))
        page.setFocus()
        request = Mock()
        request.toggleOn.return_value = True
        request.origin.return_value = page.url()
        browser.fullscreen(page, request)
        flush()
        request.accept.assert_called_once()
        self.assertTrue(page.hasFocus())
        return browser.video

    def test_fullscreen_tab_shortcuts_keep_the_destination_focused(self):
        browser = self.browser()
        home = browser.stack.currentWidget()
        home.q.setText('unfinished search')
        browser.focus_url()
        QTest.keyClicks(browser.address, 'first draft')
        browser.address.setSelection(7, -4)
        browser.new_tab()
        page = self.web_page(browser)
        page.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        browser.new_tab()
        with patch.object(browser, 'web_view', side_effect=type(page)):
            browser.navigate('other.example.org')
        other = browser.stack.currentWidget()
        other.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        browser.tabs.setCurrentIndex(1)
        browser.focus_url()
        QTest.keyClicks(browser.address, 'second draft')
        for mode in ('Fill widget', 'Fill display'):
            for keys, reverse, target in [('Ctrl+Tab', 'Ctrl+Shift+Tab', other),
                                          ('Ctrl+Shift+Tab', 'Ctrl+Tab', home.q)]:
                with self.subTest(mode=mode, keys=keys):
                    player = self.start_player(browser, page, mode)
                    # Send via the top level. Targeting a child directly would
                    # mask focus falling through to the workspace sidebar.
                    QTest.keySequence(player.window().windowHandle(), QKeySequence(keys))
                    flush()
                    if browser.video:
                        browser.video.finish()
                        self.fail('The player ignored the tab shortcut')
                    self.assertIs(app.focusWidget(), target)
                    if target is home.q:
                        self.assertEqual(home.q.text(), 'unfinished search')
                        self.assertEqual(browser.address.text(), 'first draft')
                        self.assertEqual(browser.address.cursorPosition(), 3)
                    QTest.keySequence(self.desk.windowHandle(), QKeySequence(reverse))
                    flush()
                    self.assertIs(browser.stack.currentWidget(), page)
                    self.assertIs(app.focusWidget(), page)
                    self.assertEqual(browser.address.text(), 'second draft')
            player = self.start_player(browser, page, mode)
            QTest.keyClick(player.window().windowHandle(), Qt.Key.Key_Escape)
            flush()
            self.assertIsNone(browser.video)
            self.assertIs(app.focusWidget(), page)

    def test_site_exiting_fullscreen_leaves_another_editor_focused(self):
        browser = self.browser()
        page = self.web_page(browser)
        page.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.desk.open('Today', True)
        field = self.desk.tiles['Today'].body.input
        for mode in ('Fill widget', 'Fill display'):
            with self.subTest(mode=mode):
                player = self.start_player(browser, page, mode)
                if not player.in_widget:
                    player.showMinimized()
                    self.desk.activateWindow()
                    flush()
                click(field)
                self.assertIs(app.focusWidget(), field)
                player.finish(False)
                flush()
                self.assertIs(app.focusWidget(), field)

    def test_sidebar_player_preview_restores_focus_and_escape(self):
        browser = self.browser()
        browser.new_tab()
        page = self.web_page(browser)
        page.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        button = next(b for b in self.desk.buttons if b.name == 'Browser')
        for mode in ('Fill widget', 'Fill display'):
            with self.subTest(mode=mode):
                self.api.set('Browser', dict(self.api.get('Browser'), videoFullscreen=mode))
                page.setFocus()
                request = Mock()
                request.toggleOn.return_value = True
                request.origin.return_value = page.url()
                browser.fullscreen(page, request)
                flush()
                player = browser.video
                if not player.in_widget:
                    player.showMinimized()
                    self.desk.activateWindow()
                    flush()
                click(button)
                card = self.desk.shelf.cards[-1]
                self.assertIs(card.item.page, page)
                click(card)
                self.assertIs(browser.video, player)
                self.assertFalse(player.isMinimized())
                self.assertIs(app.focusWidget(), page)
                QTest.keyClick(app.focusWidget(), Qt.Key.Key_Escape)
                flush()
                self.assertIsNone(browser.video)
                self.assertIs(browser.stack.currentWidget(), page)
                self.assertEqual(browser.tabs.currentIndex(), 1)

    def test_sidebar_player_preview_survives_fullscreen_exit(self):
        browser = self.browser()
        browser.new_tab()
        page = self.web_page(browser)
        page.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        request = Mock()
        request.toggleOn.return_value = True
        request.origin.return_value = page.url()
        browser.fullscreen(page, request)
        flush()
        click(next(b for b in self.desk.buttons if b.name == 'Browser'))
        preview = self.desk.shelf.cards[-1]
        browser.video.finish(False)
        flush()
        click(preview)
        self.assertIsNone(browser.video)
        self.assertIs(browser.stack.currentWidget(), page)
        self.assertIs(app.focusWidget(), page)

    def test_sidebar_switch_after_minimizing_display_video_blocks_background_fullscreen(self):
        browser = self.browser()
        self.api.set('Browser', dict(self.api.get('Browser'), videoFullscreen='Fill display'))
        browser.new_tab()
        page = self.web_page(browser)
        request = Mock()
        request.toggleOn.return_value = True
        request.origin.return_value = page.url()
        browser.fullscreen(page, request)
        flush()
        browser.video.showMinimized()
        self.desk.activateWindow()
        flush()
        page.settings.reset_mock()
        click(next(b for b in self.desk.buttons if b.name == 'Browser'))
        click(self.desk.shelf.cards[0])
        self.assertIsNone(browser.video)
        self.assertFalse(page.isVisible())
        page.settings().setAttribute.assert_called_with(
            browser.web.QWebEngineSettings.WebAttribute.FullScreenSupportEnabled, False)

    def test_navigation_retires_only_the_current_address_edit(self):
        browser = self.browser()
        page = self.web_page(browser)
        page.history().canGoBack.return_value = page.history().canGoForward.return_value = True
        browser.update_bar(page)
        field = browser.address
        for command in ('reload', 'back', 'forward'):
            browser.focus_url()
            QTest.keyClicks(field, 'guide')
            self.assertTrue(field.suggestions.popup.isVisible())
            browser.action(command)
            getattr(page, command).assert_called_once()
            self.assertFalse(field.suggestions.popup.isVisible())
            self.assertFalse(field.isModified())
            browser.focus_url()
            QTest.keyClicks(field, 'next edit')
            browser.new_tab()
            browser.cycle(-1)
            browser.update_bar(page, preserve_draft=True)
            self.assertEqual(field.text(), 'next edit')
            self.assertTrue(field.isModified())
            browser.close_tab(1)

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
