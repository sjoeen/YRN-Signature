"""Drive Horizon's three search fields offline, without Chromium or a desktop session."""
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

from PyQt6 import sip
from PyQt6.QtCore import QEvent, QPoint, QRect, Qt, QUrl
from PyQt6.QtGui import QKeySequence, QShortcut
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QComboBox, QDialog, QLineEdit, QPushButton, QWidget
from common import Api, STYLE, backend
from personal import ENGINES
from preferences import Preferences, Switch
from search_suggest import SearchSuggest
from browser_suggestions import local_matches
import browser_tabs

assert backend.DEV, 'Run with --test to disable the network provider'
app = QApplication(['Horizon suggestions'])
app.setStyle('Fusion')
app.setStyleSheet(STYLE)
Key = Qt.Key
LEFT = Qt.MouseButton.LeftButton
LOG = 'https://log.example.org/entries'
GUIDE = 'https://guide.example.org'


class LocalMatches(TestCase):
    def test_prefix_order_deduplication_and_malformed_history(self):
        sites = [('My guide', 'story.example.org'), ('Guidebook', 'guide.example.org'),
                 ('Guide', 'file:///tmp/guide'), ('Guide', None), ['broken'], None]
        visits = [GUIDE + '/', 'https://guide1.example.org', 'https://guide.example.org:invalid',
                  'https://user:password@guide.example.org', 'https://example.org/guide%0Abook',
                  ENGINES['Brave'] + 'Guide+to+maps', ENGINES['Google'] + 'GUIDE%20TO%20MAPS',
                  'https://[invalid', None, 1]
        matches = local_matches('  GUIDE ', sites, visits)
        self.assertEqual([(s.text, s.url) for s in matches], [
            ('Guidebook', GUIDE), ('guide1.example.org', 'https://guide1.example.org'),
            ('Guide to maps', ''), ('My guide', 'https://story.example.org')])

    def test_empty_queries_and_removed_shortcuts(self):
        self.assertEqual(local_matches('   '), [])
        self.assertTrue(local_matches('github'))
        self.assertEqual(local_matches('github', sites=[]), [])

    def test_recent_sites_deduplicate_without_displaying_query_strings_or_fragments(self):
        visits = ['https://docs.example.org/guide?share=latest#private',
                  'https://DOCS.example.org/guide?share=previous',
                  'https://www.google.com.example.org/search?q=private']
        match, = local_matches('docs', visits=visits)
        self.assertEqual((match.text, match.url), ('docs.example.org/guide', visits[0]))
        self.assertEqual(local_matches('private', visits=visits), [])
        sites = [('Guide 1', visits[0]), ('Guide 2', visits[1])]
        self.assertEqual([s.text for s in local_matches('guide', sites, visits)], ['Guide 1', 'Guide 2'])


class FakeView(QWidget):
    def __init__(self):
        super().__init__()
        self.urls = []
        self.history = Mock()
        self.history().canGoBack.return_value = self.history().canGoForward.return_value = False

    def setUrl(self, url):
        self.urls.append(url.toString(QUrl.ComponentFormattingOption.FullyEncoded))

    def url(self):
        return QUrl(self.urls[-1])


class BrowserSuggestions(TestCase):
    def setUp(self):
        self.api = Api(Path(self.enterContext(TemporaryDirectory())))
        self.addCleanup(self.api.saver.stop)
        self.api.host = Mock(buttons=(), tiles={})
        self.api.rpc = Mock()
        self.api.toast = Mock()
        self.api.data = {
            'motion': False,
            'Browser': {'browser': 'Built-in tabs', 'engine': 'Google',
                        'sites': [['Mariner log', LOG], ['Mariner guide', GUIDE]]},
            'horizon.visits': ['https://harbour.example.org/dock',
                               'https://duckduckgo.com:443/?q=coastal+walks%20in%20Oslo'],
        }
        self.enterContext(patch.object(browser_tabs, 'engine_available', return_value=True))
        self.load = self.enterContext(patch.object(browser_tabs, 'load_engine', return_value=(Mock(), FakeView)))
        self.enterContext(patch.object(browser_tabs.Tabs, 'web_view', side_effect=FakeView))

    def show(self, widget):
        self.addCleanup(sip.delete, widget)
        widget.resize(940, 670)
        widget.show()
        widget.activateWindow()
        app.processEvents()
        return widget

    def browser(self, **prefs):
        self.api.get('Browser').update(prefs)
        return self.show(browser_tabs.create(self.api))

    def settings_switch(self):
        settings = self.show(Preferences('Browser', self.api))
        switch, = [s for s in settings.findChildren(Switch) if s.accessibleName() == 'Online search suggestions']
        return switch

    def edit(self, field, text):
        field.setFocus()
        field.selectAll()
        if text.isascii():
            QTest.keyClicks(field, text)
        else:
            field.insert(text)  # QTest.keyClicks only accepts ASCII.
        app.processEvents()
        self.assertTrue(field.hasFocus())
        self.assertEqual(field.text(), text)
        return field.suggestions

    def click_row(self, controller, index):
        popup = controller.popup
        self.assertTrue(popup.isVisible())
        point = popup.visualItemRect(popup.item(index)).center()
        self.assertTrue(popup.viewport().rect().contains(point))
        self.assertIs(popup.window().childAt(popup.viewport().mapTo(popup.window(), point)), popup.viewport())
        QTest.mouseClick(popup.viewport(), LEFT, pos=point)
        app.processEvents()

    def assert_hidden(self, controller):
        app.processEvents()
        self.assertTrue(controller.popup is None or not controller.popup.isVisible())

    def maximized_workspace(self):
        from desktop import Desktop

        self.api.data['board'] = ['Focus', 'Browser']
        workspace = self.show(Desktop(self.api))
        workspace.expand('Browser')
        app.processEvents()
        self.assertEqual(workspace.full, 'Browser')
        return workspace

    def test_native_escape_dismisses_suggestions_before_restoring_the_tile(self):
        workspace = self.maximized_workspace()
        tabs = workspace.tiles['Browser'].body
        for field in (tabs.address, tabs.stack.currentWidget().q):
            suggestions = self.edit(field, 'marin')
            self.assertTrue(suggestions.popup.isVisible())
            QTest.keyClick(workspace.windowHandle(), Key.Key_Escape)
            self.assert_hidden(suggestions)
            self.assertEqual(workspace.full, 'Browser')
            self.assertTrue(field.hasFocus())
            self.assertEqual(field.text(), 'marin')
        QTest.keyClick(workspace.windowHandle(), Key.Key_Escape)
        self.assertFalse(workspace.full)

    def test_native_escape_leaves_video_before_restoring_the_tile(self):
        workspace = self.maximized_workspace()
        tabs = workspace.tiles['Browser'].body
        tabs.navigate('video.example.org')
        view = tabs.stack.currentWidget()
        view.page = Mock()
        view.settings = Mock()
        request = Mock()
        request.toggleOn.return_value = True
        request.origin.return_value = view.url()
        tabs.fullscreen(view, request)
        app.processEvents()
        self.assertTrue(tabs.video.in_widget and view.hasFocus())
        QTest.keyClick(workspace.windowHandle(), Key.Key_Escape)
        self.assertIsNone(tabs.video)
        self.assertIs(tabs.stack.currentWidget(), view)
        self.assertEqual(workspace.full, 'Browser')
        QTest.keyClick(workspace.windowHandle(), Key.Key_Escape)
        self.assertFalse(workspace.full)

    def test_native_escape_clears_settings_search_before_closing_the_panel(self):
        workspace = self.maximized_workspace()
        for width in (940, 480):
            with self.subTest(width=width):
                workspace.resize(width, 670)
                workspace.settings('Browser')
                app.processEvents()
                field = app.focusWidget()
                self.assertTrue(field.property('settingsSearch'))
                QTest.keyClicks(field, 'suggestions')
                self.assertEqual(field.text(), 'suggestions')
                QTest.keyClick(workspace.windowHandle(), Key.Key_Escape)
                self.assertIsNotNone(workspace.panel)
                self.assertTrue(field.hasFocus())
                self.assertEqual(field.text(), '')
                QTest.keyClick(workspace.windowHandle(), Key.Key_Escape)
                self.assertIsNone(workspace.panel)
                self.assertEqual(workspace.full, 'Browser')

    def test_page_closing_under_apps_or_settings_keeps_typing_in_search(self):
        from desktop import Desktop

        self.api.data['board'] = ['Today', 'Browser']
        workspace = self.show(Desktop(self.api))
        win = workspace.windowHandle()
        draft = workspace.tiles['Today'].body.input
        draft.setText('Plan trip')
        tabs = workspace.tiles['Browser'].body
        for panel in ('Apps', 'Settings'):
            for last in (False, True):
                with self.subTest(panel=panel, last=last):
                    if not last:
                        self.edit(tabs.address, 'keep this')
                        tabs.new_tab()
                    tabs.navigate(GUIDE)
                    if panel == 'Apps':
                        draft.setFocus()
                        QTest.keySequence(win, QKeySequence('Ctrl+K'))
                    else:
                        self.edit(tabs.address, 'closing tab')
                        workspace.settings('Browser')
                    app.processEvents()
                    query = app.focusWidget()
                    self.assertTrue(workspace.panel.isAncestorOf(query))
                    QTest.keyClick(win, Key.Key_K)
                    # A web page requests its own close while the panel is up.
                    tabs.close_tab(tabs.tabs.currentIndex())
                    app.processEvents()
                    QTest.keyClick(win, Key.Key_X)
                    self.assertTrue(query.hasFocus())
                    self.assertEqual(query.text(), 'kx')
                    self.assertEqual(tabs.tabs.count(), 1)
                    workspace.close_panel()
                    # The shared address bar now belongs to a different tab.
                    self.assertIs(app.focusWidget(), draft if panel == 'Apps' else workspace.area)
                    self.assertEqual(draft.text(), 'Plan trip')
                    self.assertEqual(tabs.address.text(), '' if last else 'keep this')

    def test_page_close_while_another_window_or_dialog_has_focus(self):
        workspace = self.maximized_workspace()
        tabs = workspace.tiles['Browser'].body
        self.edit(tabs.address, 'keep this')
        for other in (QWidget(), QDialog(workspace)):
            with self.subTest(window=type(other).__name__):
                tabs.new_tab()
                tabs.navigate(GUIDE)
                self.assertTrue(tabs.stack.currentWidget().hasFocus())
                if isinstance(other, QDialog):
                    other.setWindowModality(Qt.WindowModality.WindowModal)
                field = QLineEdit(other)
                self.show(other)
                field.setFocus()
                tabs.close_tab(1)
                QTest.keyClick(other.windowHandle(), Key.Key_X)
                self.assertEqual(field.text(), 'x')
                other.close()
                workspace.activateWindow()
                app.processEvents()
                self.assertTrue(tabs.hasFocus())
                QTest.keyClick(workspace.windowHandle(), Key.Key_X)
                self.assertEqual(tabs.address.text(), 'keep this')

    def test_controls_and_hide_widgets_skip_an_address_from_a_closed_tab(self):
        workspace = self.maximized_workspace()
        win = workspace.windowHandle()
        tabs = workspace.tiles['Browser'].body
        self.edit(tabs.address, 'keep this')
        for shortcut in ('Ctrl+Alt+C', 'Alt+F4', 'Ctrl+Shift+Space'):
            with self.subTest(shortcut=shortcut):
                tabs.new_tab()
                tabs.navigate(GUIDE)
                self.edit(tabs.address, 'closing tab')
                QTest.keySequence(win, QKeySequence(shortcut))
                self.assertTrue(workspace.center.isVisible() or workspace.clean)
                tabs.close_tab(1)
                QTest.keyClick(win, Key.Key_Escape)
                app.processEvents()
                self.assertFalse(workspace.center.isVisible() or workspace.clean)
                QTest.keyClick(win, Key.Key_X)
                self.assertEqual(tabs.address.text(), 'keep this')

    def test_shortcuts_during_tab_drag_keep_the_selected_page_and_draft_in_sync(self):
        for shortcut, expected in [('Ctrl+W', 'first'), ('Ctrl+T', ''), ('Ctrl+Tab', 'first')]:
            with self.subTest(shortcut=shortcut):
                tabs = self.browser(onlineSuggestions=False)
                self.edit(tabs.address, 'first')
                tabs.new_tab()
                self.edit(tabs.address, 'second')
                bar, win = tabs.tabs, tabs.windowHandle()
                left, right = (bar.mapTo(tabs, bar.tabRect(i).center()) for i in (0, 1))
                QTest.mousePress(win, LEFT, pos=right)
                try:
                    for step in range(1, 6):
                        QTest.mouseMove(win, right + (left - right) * (step / 5))
                    self.assertEqual(bar.currentIndex(), 0)
                    self.assertEqual(tabs.address.text(), 'second')
                    QTest.keySequence(win, QKeySequence(shortcut))
                    QTest.mouseMove(win, right)
                finally:
                    QTest.mouseRelease(win, LEFT, pos=right)
                app.processEvents()
                self.assertEqual(bar.count(), {'Ctrl+W': 1, 'Ctrl+T': 3, 'Ctrl+Tab': 2}[shortcut])
                self.assertEqual(bar.currentIndex(), tabs.stack.currentIndex())
                self.assertEqual(tabs.address.text(), expected)
                QTest.keyClick(win, Key.Key_X)
                self.assertEqual(tabs.address.text(), expected + 'x')
                tabs.hide()

    def test_arrow_keys_escape_and_selected_site_in_address_bar(self):
        tabs = self.browser()
        field = tabs.address
        escape = QShortcut(QKeySequence('Esc'), tabs)
        workspace_escape = Mock()
        escape.activated.connect(workspace_escape)
        suggestions = self.edit(field, 'marin')
        popup = suggestions.popup
        self.assertTrue(popup.isVisible())
        self.assertEqual(popup.currentRow(), -1)
        self.assertCountEqual([s.url for s in suggestions.choices], [LOG, GUIDE])
        for key, row in [(Key.Key_Down, 0), (Key.Key_Down, 1), (Key.Key_Up, 0)]:
            QTest.keyClick(field, key)
            self.assertEqual(popup.currentRow(), row)
            self.assertEqual(field.text(), 'marin')
        QTest.keyClick(field, Key.Key_Escape)
        self.assert_hidden(suggestions)
        self.assertEqual(field.text(), 'marin')
        self.assertTrue(field.hasFocus())
        self.load.assert_not_called()
        self.api.rpc.assert_not_called()
        workspace_escape.assert_not_called()
        QTest.keyClick(field, Key.Key_Escape)
        workspace_escape.assert_called_once()

        QTest.keyClicks(field, 'er l')
        QTest.keyClick(field, Key.Key_Down)
        QTest.keyClick(field, Key.Key_Return)
        self.assertEqual(tabs.stack.currentWidget().urls, [LOG])
        self.assert_hidden(suggestions)

    def test_unselected_return_searches_typed_text_in_each_field(self):
        for source in ('address', 'new tab', 'external'):
            with self.subTest(source=source):
                external = source == 'external'
                widget = self.browser(browser='Firefox' if external else 'Built-in tabs')
                field = widget.q if external else (
                    widget.address if source == 'address' else widget.stack.currentWidget().q)
                suggestions = self.edit(field, 'mariner g')
                self.assertTrue(suggestions.popup.isVisible())
                self.assertIn(GUIDE, [s.url for s in suggestions.choices])
                self.assertEqual(suggestions.popup.currentRow(), -1)
                QTest.keyClick(field, Key.Key_Return)
                expected = ENGINES['Google'] + 'mariner%20g'
                if external:
                    self.api.rpc.assert_called_once()
                    self.assertEqual(self.api.rpc.call_args.args[:2], ('web', {'url': expected, 'app': 'Firefox'}))
                    self.assert_hidden(suggestions)
                else:
                    self.assertEqual(widget.stack.currentWidget().urls, [expected])
                    self.api.rpc.assert_not_called()
                widget.hide()

    def test_unselected_address_opens_the_typed_host_and_rejects_invalid_schemes(self):
        tabs = self.browser(onlineSuggestions=True)
        field = tabs.address
        self.edit(field, 'file:///tmp/test')
        QTest.keyClick(field, Key.Key_Return)
        self.api.toast.assert_called_once()
        self.load.assert_not_called()
        suggestions = self.edit(field, 'log.example.org')
        self.assertTrue(suggestions.popup.isVisible())
        self.assertEqual([s.url for s in suggestions.choices], [LOG])
        QTest.keyClick(field, Key.Key_Return)
        self.assertEqual(tabs.stack.currentWidget().urls, ['https://log.example.org'])
        self.api.rpc.assert_not_called()

    def test_invalid_saved_shortcut_and_visit_never_replace_horizon(self):
        broken = 'https://payroll..example.org'
        self.api.data['horizon.visits'] = [broken, GUIDE]
        tabs = self.browser(sites=[['Payroll', broken]], onlineSuggestions=False)
        home = tabs.stack.currentWidget()
        self.assertEqual(home.visits, [GUIDE])
        for field in (tabs.address, home.q):
            suggestions = self.edit(field, 'payro')
            self.assert_hidden(suggestions)
            self.assertFalse(suggestions.choices)
        # The user can also click a shortcut saved by an older build.
        QTest.mouseClick(home.buttons[0][0], LEFT)
        self.api.toast.assert_called_once()
        self.assertIs(tabs.stack.currentWidget(), home)
        self.assertEqual(home.q.text(), 'payro')
        self.api.rpc.assert_not_called()
        self.load.assert_not_called()

    def test_shortcuts_with_nested_urls_and_local_hosts(self):
        for link in ('example.org/redirect?next=https://example.com', 'intranet:8080/report',
                     '[2001:db8::1]/docs', 'intranet/path?key=demo'):
            with self.subTest(link=link):
                expected = 'https://' + link
                sites = [['Documents', link]]
                match, = local_matches('documents', sites)
                self.assertEqual(match.url, expected)
                self.assertEqual(local_matches('demo', sites), [])
                tabs = self.browser(browser='Built-in tabs', sites=sites)
                home = tabs.stack.currentWidget()
                QTest.mouseClick(home.buttons[0][0], LEFT)
                self.assertEqual(tabs.stack.currentWidget().urls, [expected])
                tabs.hide()
                widget = self.browser(browser='Brave')
                self.api.rpc.reset_mock()
                QTest.mouseClick(widget.buttons[0][0], LEFT)
                self.assertEqual(self.api.rpc.call_args.args[:2], ('web', {'url': expected, 'app': 'Brave'}))
                widget.hide()
                self.api.toast.assert_not_called()

    def test_pasted_private_addresses_never_reach_an_engine(self):
        request = self.enterContext(patch.object(SearchSuggest, 'request', autospec=True))
        for external in (False, True):
            widget = self.browser(browser='Brave' if external else 'Built-in tabs', onlineSuggestions=True)
            fields = (widget.q,) if external else (widget.address, widget.stack.currentWidget().q)
            for field in fields:
                field.setFocus()
                for value in ('login..example.org/confirm?token=demo', 'name@host.example:8443/notes',
                              'user@example.org/private', 'git@github.com:user/private.git',
                              'user:pass word@example.com', 'foo.\texample.org?token=1234',
                              'name: demo@intranet.example.org:8443', 'name@intranet.example.org: 8443',
                              'name @intranet.example.org/private', 'name@ intranet.example.org/private',
                              'localhost: 80x/reset/private', '10.0.0.2: 8O80/accounts/private',
                              '10.0.0.2: bad port/accounts/private', 'intranet: 8080x/secret',
                              'www.example.org: 443/private', '192.168.0.5 :8080/secret',
                              'http ://host.example.org/private', 'foo.com\\path\\secret',
                              'https : //user:pass@host.example.org/payroll', 'custom+app:  //private/item',
                              '[2001:db8::1/private', '2001:db8::1/private', '::1/private',
                              'intranet:8080x/secret', 'slack:open?team=ABC', 'otpauth:totp/secret?key=demo',
                              'custom+app:private/abc', 'custom+app:open?key=demo',
                              'https;//localhost:8443/secret', 'https//host.example.org/payroll',
                              '10.0.0.1:bad port/private', 'localhost:bad port/private',
                              'user: password@foo.org/path', 'portal .example.org/invoice?token=x',
                              'portal. example.org/invoice?token=x', '10.0.0.1:bad port/private?token=x',
                              'foo\u3002 \u3002org/secret',
                              'portal . example . org/private', 'portal .example.org/private report',
                              'www.example.org: bad port/private', 'accounts.example.org: bad port/private',
                              'javascript: alert( document.title )', 'javascript: console.log( document.URL )',
                              'javascript: alert (document.title)', 'javascript: void 0',
                              'javascript: document.title + document.URL', 'javascript: log (token)',
                              'javascript: window . open (private)', 'javascript: new Date()',
                              'javascript: document . cookie', 'javascript: console . log ( document.title )',
                              'HTTPS: Intranet/Payroll June', 'http: intranet #private',
                              'https: intranet/payroll/June salaries', 'http: intranet/payroll notes',
                              'https: //company.example/private notes', 'https: localhost/private notes',
                              'http: company.example/private notes', 'https: company .example.org/private',
                              'javascript: alert("private message")', 'javascript: alert(1 + 2)',
                              'data: text/plain,private message', 'data: text/html;charset=utf-8,private notes',
                              'spotify: track:private identifier', 'brave: //settings/private notes',
                              'a' * (field.maxLength()-1) + '\U0001f600'):
                    with self.subTest(field=field.accessibleName(), text=value[:40]):
                        self.api.toast.reset_mock()
                        field.selectAll()
                        field.insert(value)
                        QTest.keyClick(widget.windowHandle(), Key.Key_Return)
                        self.api.toast.assert_called_once()
                        self.assertTrue(field.hasFocus())
                        request.assert_not_called()
                        self.api.rpc.assert_not_called()
                        self.load.assert_not_called()
            widget.hide()

    def test_international_and_rooted_hosts_open_without_suggestions_or_search(self):
        request = self.enterContext(patch.object(SearchSuggest, 'request', autospec=True))
        tabs = self.browser(onlineSuggestions=True)
        for value in ('intranet.example.org./private', 'localhost./private', '127.0.0.1./private',
                      'intranet/path?key=demo', 'intranet?key=demo', '[::1]:8080/docs',
                      'foo%2Ecom/private', 'mu\u0308nchen.de/path', '\u4f8b\u5b50\u3002\u6d4b\u8bd5/path',
                      '\u0909\u0926\u093e\u0939\u0930\u0923.\u092d\u093e\u0930\u0924/path'):
            with self.subTest(value=value):
                tabs.focus_url()
                tabs.address.insert(value)
                QTest.keyClick(tabs.windowHandle(), Key.Key_Return)
                expected = QUrl('https://' + value).toString(QUrl.ComponentFormattingOption.FullyEncoded)
                self.assertTrue(expected)
                self.assertEqual(tabs.stack.currentWidget().urls[-1], expected)
                request.assert_not_called()
                self.api.toast.assert_not_called()
                self.api.rpc.assert_not_called()

    def test_private_or_unsupported_addresses_never_become_searches(self):
        from brave_tile import BraveTile
        from window_links import WindowLinks

        tabs = self.browser(onlineSuggestions=False)
        external = self.browser(browser='System default')
        # Construct the listener offline. Simulate a ready KWin only after setup.
        self.api.host.links = links = WindowLinks(None)
        links.live = links._watching = True
        links._latest = '[]'
        brave = self.browser(browser='Brave')
        self.assertIsInstance(brave, BraveTile)
        before = list(self.api.get('horizon.visits'))
        for field in (tabs.address, tabs.stack.currentWidget().q, external.q, brave.q):
            field.window().activateWindow()
            app.processEvents()
            for text in ('file:///home/me/private', 'ftP://user:demo@files.example.org/secret',
                         'mailto:user@example.org', 'javascript:alert(1)', 'brave://settings',
                         "javascript: alert('private message')",
                         'sms:+15551234', 'geo:37,-122', 'tel: 12345', 'file: private notes',
                         'custom+app://private/document', 'custom+app:?account=private',
                         'file:/home/me/notes', '/home/me/Private Notes', '~/private',
                         'data:text/plain,private', 'http:relative', 'name:demo@example.org',
                         'https://user:demo@example.org/', 'http://name@example.org:8080/',
                         'https://@example.org/', 'https://bad host', 'https:///missing',
                         'https://[broken', 'https://example..org', 'https://example.org:bad',
                         'name: demo@intranet.example.org:8443', 'name@host: 8443',
                         'name @intranet.example.org/private', 'localhost: 80x/reset/private',
                         '10.0.0.2: 8O80/accounts/private',
                         'localhost:65536/private', 'intranet:99999/private notes'):
                with self.subTest(widget=type(field.window()).__name__, field=field.accessibleName(), text=text):
                    self.api.toast.reset_mock()
                    self.edit(field, text)
                    QTest.keyClick(field.window().windowHandle(), Key.Key_Return)
                    self.api.toast.assert_called_once()
                    self.assertTrue(field.hasFocus())
                    self.assertEqual(field.text(), text)
                    self.api.rpc.assert_not_called()
                    self.load.assert_not_called()
        self.assertFalse(brave.pending.isActive())
        self.assertEqual(self.api.get('horizon.visits'), before)

    def test_addresses_and_search_operators_resolve_the_same_in_all_fields(self):
        cases = [
            ('localhost:3000/docs', 'https://localhost:3000/docs'),
            ('[::1]:8443/path', 'https://[::1]:8443/path'),
            ('intranet:8080', 'https://intranet:8080'),
            ('log.example.org:8443/?q=a#b', 'https://log.example.org:8443/?q=a#b'),
            ('mail.example.org:8080?to=a@b', 'https://mail.example.org:8080?to=a@b'),
            ('mail.example.org?to=mailto:a@b', 'https://mail.example.org?to=mailto:a@b'),
            ('intranet:8080#@user', 'https://intranet:8080#@user'),
            ('log.example.org/help?next=https://example.org', 'https://log.example.org/help?next=https://example.org'),
            ('http://127.0.0.1:8080/path', 'http://127.0.0.1:8080/path'),
            ('https://example.org/user@site', 'https://example.org/user@site'),
            ('site:example.org maps', ENGINES['Google'] + 'site%3Aexample.org%20maps'),
            ('site:github.com @author', ENGINES['Google'] + 'site%3Agithub.com%20%40author'),
            ('intext:me@example.org', ENGINES['Google'] + 'intext%3Ame%40example.org'),
            ('site:https://example.org', ENGINES['Google'] + 'site%3Ahttps%3A%2F%2Fexample.org'),
            ('inurl:/blog/ python', ENGINES['Google'] + 'inurl%3A%2Fblog%2F%20python'),
            ('inurl:?id=', ENGINES['Google'] + 'inurl%3A%3Fid%3D'),
            ('before:2020', ENGINES['Google'] + 'before%3A2020'),
            ('AFTER:2024', ENGINES['Google'] + 'AFTER%3A2024'),
            ('JavaScript: promises and async', ENGINES['Google'] + 'JavaScript%3A%20promises%20and%20async'),
            ('filetype:pdf', ENGINES['Google'] + 'filetype%3Apdf'),
            ('weather: Oslo', ENGINES['Google'] + 'weather%3A%20Oslo'),
            ('JavaScript: what is a promise?', ENGINES['Google'] + 'JavaScript%3A%20what%20is%20a%20promise%3F'),
            ('HTTP: 404 error', ENGINES['Google'] + 'HTTP%3A%20404%20error'),
            ('HTTP: 404', ENGINES['Google'] + 'HTTP%3A%20404'),
            ('Chrome: change default search engine', ENGINES['Google'] + 'Chrome%3A%20change%20default%20search%20engine'),
            ('Brave: how to pin tabs', ENGINES['Google'] + 'Brave%3A%20how%20to%20pin%20tabs'),
            ("Brave: why isn't it working?", ENGINES['Google'] + 'Brave%3A%20why%20isn%27t%20it%20working%3F'),
            ('Chrome: what\u2019s new?', ENGINES['Google'] + 'Chrome%3A%20what%E2%80%99s%20new%3F'),
            ('node.js / npm', ENGINES['Google'] + 'node.js%20%2F%20npm'),
            ('weather? city=Oslo', ENGINES['Google'] + 'weather%3F%20city%3DOslo'),
            ('JavaScript: call map()?', ENGINES['Google'] + 'JavaScript%3A%20call%20map%28%29%3F'),
            ('hello...?', ENGINES['Google'] + 'hello...%3F'),
            ('AC/DC', ENGINES['Google'] + 'AC%2FDC'),
            ('50/50', ENGINES['Google'] + '50%2F50'),
            ('1..10', ENGINES['Google'] + '1..10'),
            ('example.com search test', ENGINES['Google'] + 'example.com%20search%20test'),
            ('find me@host.example', ENGINES['Google'] + 'find%20me%40host.example'),
            ('contact: me@host.example', ENGINES['Google'] + 'contact%3A%20me%40host.example'),
            ('node.js: fs/promises', ENGINES['Google'] + 'node.js%3A%20fs%2Fpromises'),
            ('12:30', ENGINES['Google'] + '12%3A30'),
        ]
        # Punctuation in a multiword search is not evidence of a mistyped URL.
        from urllib.parse import quote
        for query in (
                'How do I access .git/config?', 'how to create .github/workflows on GitHub',
                'How do I install .NET/C# on Linux?', 'windows 10 vs. Ubuntu Linux / KDE',
                '17. mai 2025/2026', "What's .NET/ASP.NET Core?", 'Brave: \u00bfc\u00f3mo sincronizo marcadores?',
                'Chrome: \u30d6\u30c3\u30af\u30de\u30fc\u30af\u3092\u4fdd\u5b58\u3059\u308b\u306b\u306f\uff1f',
                'Brave: tips (desktop)', 'HTTP: busy server (503)',
                'JavaScript: Node.js vs Deno', 'JavaScript: map() vs filter()',
                'Spotify: Rock & Roll', 'Spotify: Play/Pause not working', 'Brave: what\u2019s up, folks?',
                'Chrome: how to get 1080p/60fps', 'JavaScript: async/await \u2014 explained',
                'HTTP: help search #1', 'Chrome: the problem with tabs\u2026'):
            cases.append((query, ENGINES['Google'] + quote(query, safe='')))
        for name in ('address', 'new tab', 'Brave'):
            widget = self.browser(browser='Brave' if name == 'Brave' else 'Built-in tabs', onlineSuggestions=False)
            for i, (text, expected) in enumerate(cases):
                with self.subTest(field=name, text=text):
                    if name == 'new tab':
                        widget.new_tab()
                    field = (widget.q if name == 'Brave' else widget.address if name == 'address'
                             else widget.stack.currentWidget().q)
                    self.api.rpc.reset_mock()
                    self.api.toast.reset_mock()
                    self.edit(field, text)
                    if i % 2:
                        QTest.keyClick(widget.windowHandle(), Key.Key_Enter, Qt.KeyboardModifier.KeypadModifier)
                    else:
                        QTest.keyClick(widget.windowHandle(), Key.Key_Return)
                    self.api.toast.assert_not_called()
                    if name == 'Brave':
                        self.api.rpc.assert_called_once()
                        self.assertEqual(self.api.rpc.call_args.args[:2], ('web', {'url': expected, 'app': 'Brave'}))
                    else:
                        self.api.rpc.assert_not_called()
                        self.assertEqual(widget.stack.currentWidget().urls[-1], expected)
            widget.hide()

    def test_new_tab_clicks_history_and_address_bar_keeps_working_on_page(self):
        tabs = self.browser(onlineSuggestions=False)
        home = tabs.stack.currentWidget()
        suggestions = self.edit(home.q, 'harbour')
        self.load.assert_not_called()
        self.click_row(suggestions, 0)
        view = tabs.stack.currentWidget()
        self.assertEqual(view.urls, ['https://harbour.example.org/dock'])
        tabs.update_bar(view)
        QTest.keyClick(view, Key.Key_L, Qt.KeyboardModifier.ControlModifier)
        self.assertTrue(tabs.address.hasFocus())
        self.assert_hidden(tabs.address.suggestions)
        suggestions = self.edit(tabs.address, 'coastal')
        self.assertEqual([s.text for s in suggestions.choices], ['coastal walks in Oslo'])
        self.click_row(suggestions, 0)
        self.assertEqual(view.urls[-1], ENGINES['Google'] + 'coastal%20walks%20in%20Oslo')
        self.load.assert_called_once()
        self.api.rpc.assert_not_called()

    def test_external_click_opens_once_and_records_only_a_successful_visit(self):
        browser = self.browser(browser='Firefox', onlineSuggestions=False)
        before = list(self.api.get('horizon.visits'))
        for error in ('Browser unavailable', ''):
            suggestions = self.edit(browser.q, 'mariner g')
            self.click_row(suggestions, 0)
            self.assert_hidden(suggestions)
            self.api.rpc.assert_called_once()
            method, args, done = self.api.rpc.call_args.args
            self.assertEqual((method, args), ('web', {'url': GUIDE, 'app': 'Firefox'}))
            self.assertEqual(self.api.get('horizon.visits'), before)
            done(not error, error)
            if error:
                self.api.toast.assert_called_once_with(error)
                self.assertEqual(self.api.get('horizon.visits'), before)
            self.api.rpc.reset_mock()
        self.assertEqual(self.api.get('horizon.visits'), [GUIDE] + before)
        self.load.assert_not_called()

    def test_brave_as_external_browser_is_independent_of_the_search_engine(self):
        browser = self.browser(browser='Brave', engine='Brave')
        suggestions = self.edit(browser.q, 'weather')
        enable, = [b for b in suggestions.popup.findChildren(QPushButton) if b.isVisible()]
        self.assertIn('Brave', enable.text())
        self.assertIsNone(suggestions.suggest)
        QTest.mouseClick(enable, LEFT)
        self.assertIs(self.api.get('Browser')['onlineSuggestions'], True)
        self.api.rpc.assert_not_called()
        browser.engine.setFocus()
        QTest.keyClick(browser.engine, Key.Key_Down)
        self.assertEqual(self.api.get('Browser')['engine'], 'Google')
        self.assertEqual(self.api.get('Browser')['browser'], 'Brave')
        suggestions.suggest.ready.emit('weather', ['stale suggestion'])
        self.assert_hidden(suggestions)
        self.edit(browser.q, 'weather')
        suggestions.suggest.ready.emit('weather', ['weather in Oslo'])
        self.assertEqual([s.source for s in suggestions.choices], ['Google'])
        self.click_row(suggestions, 0)
        self.api.rpc.assert_called_once()
        self.assertEqual(self.api.rpc.call_args.args[:2], ('web', {
            'url': ENGINES['Google'] + 'weather%20in%20Oslo', 'app': 'Brave'}))
        self.load.assert_not_called()

    def test_resize_keeps_results_inside_window_and_off_the_input(self):
        tabs = self.browser(onlineSuggestions=False)
        external = self.browser(browser='Firefox', onlineSuggestions=False)
        for widget, field in [(tabs, tabs.address), (tabs, tabs.stack.currentWidget().q), (external, external.q)]:
            widget.activateWindow()
            app.processEvents()
            suggestions = self.edit(field, 'marin')
            for size in [(940, 670), (390, 310), (710, 520)]:
                with self.subTest(field=field.accessibleName(), size=size):
                    widget.resize(*size)
                    app.processEvents()
                    popup = suggestions.popup
                    self.assertTrue(popup.isVisible())
                    bounds = QRect(popup.mapTo(widget, QPoint()), popup.size())
                    entry = QRect(field.mapTo(widget, QPoint()), field.size())
                    self.assertTrue(widget.rect().contains(bounds), bounds)
                    self.assertFalse(bounds.intersects(entry), (bounds, entry))
                    self.assertTrue(bounds.left() <= entry.center().x() <= bounds.right())
                    self.assertTrue(popup.viewport().rect().contains(popup.visualItemRect(popup.item(0)).center()))

    def test_overlay_follows_a_moving_tile_and_dismisses_on_outside_click(self):
        workspace = QWidget()
        tabs = browser_tabs.create(self.api)
        tabs.setParent(workspace)
        tabs.setGeometry(550, 440, 380, 220)
        self.show(workspace)
        field = tabs.stack.currentWidget().q
        suggestions = self.edit(field, 'marin')
        popup = suggestions.popup
        self.assertIs(popup.window(), workspace)
        self.assertLess(popup.mapTo(workspace, popup.rect().bottomLeft()).y(), field.mapTo(workspace, QPoint()).y())
        tabs.move(10, 10)
        app.processEvents()
        self.assertGreater(popup.mapTo(workspace, QPoint()).y(), field.mapTo(workspace, field.rect().bottomLeft()).y())
        QTest.mouseClick(workspace, LEFT, pos=QPoint(900, 620))
        self.assert_hidden(suggestions)
        self.assertEqual(field.text(), 'marin')
        self.load.assert_not_called()

    def test_full_local_list_scrolls_to_the_keyboard_selection_without_online_requests(self):
        visits = ['https://harbour.example.org/' + str(i) for i in range(15)]
        self.api.data['horizon.visits'] = visits
        tabs = self.browser(onlineSuggestions=True)
        tabs.resize(390, 290)
        field = tabs.stack.currentWidget().q
        suggestions = self.edit(field, 'harbour')
        self.assertEqual([s.url for s in suggestions.choices], visits[:7])
        self.assertIsNone(suggestions.suggest)
        popup = suggestions.popup
        QTest.keyClick(field, Key.Key_Up)
        app.processEvents()
        self.assertEqual(popup.currentRow(), 6)
        self.assertTrue(popup.viewport().rect().contains(popup.visualItemRect(popup.currentItem()).center()))
        QTest.keyClick(field, Key.Key_Return)
        self.assertEqual(tabs.stack.currentWidget().urls, [visits[6]])

    def test_settings_explicit_opt_out_suppresses_prompt_and_preserves_sites(self):
        switch = self.settings_switch()
        self.assertFalse(switch.isChecked())
        old = self.api.get('Browser').copy()
        for enabled in (True, False):
            QTest.mouseClick(switch, LEFT)
            self.assertEqual(self.api.get('Browser'), dict(old, onlineSuggestions=enabled))
        switch.window().hide()
        tabs = self.browser()
        suggestions = self.edit(tabs.address, 'marin')
        self.assertTrue(suggestions.popup.isVisible())
        self.assertEqual(suggestions.popup.count(), len(suggestions.choices))
        self.assertIsNone(suggestions.suggest)
        self.edit(tabs.address, 'no local matches')
        self.assert_hidden(suggestions)
        self.assertIsNone(suggestions.suggest)

    def test_keyboard_scrolls_online_consent_into_view_in_a_small_settings_panel(self):
        from desktop import Desktop

        self.api.data['board'] = []
        workspace = self.show(Desktop(self.api))
        workspace.resize(352, 488)
        workspace.settings('Browser')
        app.processEvents()
        switch, = [s for s in workspace.panel.findChildren(Switch)
                   if s.accessibleName() == 'Online search suggestions']
        for _ in range(50):
            if switch.hasFocus():
                break
            QTest.keyClick(app.focusWidget(), Key.Key_Tab)
        self.assertTrue(switch.hasFocus())
        self.assertTrue(switch.visibleRegion().contains(switch.rect().center()))
        self.assertNotIn('onlineSuggestions', self.api.get('Browser'))
        QTest.keyClick(switch, Key.Key_Space)
        self.assertIs(self.api.get('Browser')['onlineSuggestions'], True)
        QTest.keyClick(switch, Key.Key_Tab)
        QTest.keyClick(app.focusWidget(), Key.Key_Backtab)
        self.assertTrue(switch.hasFocus())
        self.assertTrue(switch.visibleRegion().contains(switch.rect().center()))

    def test_online_opt_in_is_explicit_and_does_not_navigate(self):
        request = self.enterContext(patch.object(SearchSuggest, 'request', autospec=True))
        switch = self.settings_switch()
        tabs = self.browser()
        field = tabs.stack.currentWidget().q
        suggestions = self.edit(field, 'mountain trails')
        self.assertTrue(suggestions.popup.isVisible())
        self.assertIsNone(suggestions.suggest)
        QTest.keyClick(field, Key.Key_Down)
        self.assertEqual(suggestions.popup.currentRow(), -1)
        self.assertNotIn('onlineSuggestions', self.api.get('Browser'))
        request.assert_not_called()
        enable, = [b for b in suggestions.popup.findChildren(QPushButton) if b.isVisible()]
        self.assertIn('Google', enable.text())
        QTest.mouseClick(enable, LEFT)
        app.processEvents()
        self.assertIs(self.api.get('Browser')['onlineSuggestions'], True)
        self.assertTrue(switch.isChecked())
        self.assertTrue(field.hasFocus())
        self.assertEqual(field.text(), 'mountain trails')
        request.assert_called_once_with(suggestions.suggest, 'mountain trails')
        self.load.assert_not_called()
        self.api.rpc.assert_not_called()

    def test_remote_results_extend_a_selection_and_new_edits_reset_it(self):
        tabs = self.browser(onlineSuggestions=True)
        field = tabs.address
        suggestions = self.edit(field, 'marin')
        QTest.keyClick(field, Key.Key_Down)
        selected = suggestions.choices[0]
        suggestions.suggest.ready.emit('marin', ['MARIN', 'MARINER LOG', 'marin county', 'Marin County'])
        self.assertEqual([s.text for s in suggestions.choices], ['Mariner log', 'Mariner guide', 'marin county'])
        self.assertEqual(suggestions.choices[suggestions.popup.currentRow()], selected)
        QTest.mouseClick(field, LEFT)
        self.assertEqual(suggestions.popup.currentRow(), -1)
        QTest.keyClick(field, Key.Key_Down)
        QTest.keyClicks(field, 'er')
        self.assertEqual(suggestions.popup.currentRow(), -1)
        self.assertNotIn('marin county', [s.text for s in suggestions.choices])
        field.selectAll()
        QTest.keyClick(field, Key.Key_Backspace)
        self.assert_hidden(suggestions)
        field.setText('marin')
        self.assert_hidden(suggestions)
        self.load.assert_not_called()

    def test_network_failure_and_late_replies_do_not_replace_the_current_edit(self):
        tabs = self.browser(onlineSuggestions=True)
        field = tabs.address
        suggestions = self.edit(field, 'marin')
        reply = suggestions.suggest.ready
        local = list(suggestions.choices)
        self.assertEqual(len(local), 2)
        reply.emit('marin', [])
        self.assertEqual(suggestions.choices, local)
        self.assertTrue(suggestions.popup.isVisible())
        self.api.toast.assert_not_called()
        self.edit(field, 'weather')
        reply.emit('weather', ['weather tomorrow'])
        reply.emit('marin', ['mariner equipment'])
        self.assertEqual([s.text for s in suggestions.choices], ['weather tomorrow'])
        self.assertEqual(field.text(), 'weather')
        self.assertTrue(suggestions.popup.isVisible())
        QTest.keyClick(field, Key.Key_Escape)
        reply.emit('weather', ['weather after dismissal'])
        self.assert_hidden(suggestions)
        self.assertEqual(field.text(), 'weather')
        self.load.assert_not_called()

    def test_background_visit_preserves_the_selection_and_pending_results(self):
        tabs = self.browser(onlineSuggestions=True)
        field = tabs.address
        suggestions = self.edit(field, 'marin')
        QTest.keyClick(field, Key.Key_Down)
        with patch.object(suggestions.suggest, 'cancel') as cancel:
            self.api.set('horizon.visits', ['https://marina.example.org'] + self.api.get('horizon.visits'))
            cancel.assert_not_called()
        suggestions.suggest.ready.emit('marin', ['marin county'])
        self.assertTrue(suggestions.popup.isVisible())
        self.assertEqual(suggestions.popup.currentRow(), 0)
        self.assertEqual([s.text for s in suggestions.choices], ['Mariner log', 'Mariner guide', 'marin county'])
        QTest.keyClick(field, Key.Key_Return)
        self.assertEqual(tabs.stack.currentWidget().urls, [LOG])

    def test_history_reordering_keeps_a_recent_selection_but_clearing_removes_it(self):
        visits = ['https://harbour.example.org/' + str(i) for i in range(8)]
        self.api.data['horizon.visits'] = visits
        tabs = self.browser(onlineSuggestions=False)
        field = tabs.stack.currentWidget().q
        suggestions = self.edit(field, 'harbour')
        QTest.keyClick(field, Key.Key_Up)
        self.api.set('horizon.visits', visits[::-1])
        self.assertTrue(suggestions.popup.isVisible())
        self.assertEqual(suggestions.choices[suggestions.popup.currentRow()].url, visits[6])
        self.api.set('horizon.visits', [])
        self.assert_hidden(suggestions)
        self.assertFalse(suggestions.choices)
        self.load.assert_not_called()

    def test_removing_a_recent_search_preserves_the_selected_site_below_it(self):
        site = 'https://harbour.example.org/dock'
        self.api.data['horizon.visits'] = [ENGINES['Brave'] + 'harbour+maps', site]
        tabs = self.browser(onlineSuggestions=False)
        field = tabs.address
        suggestions = self.edit(field, 'harbour')
        QTest.keyClick(field, Key.Key_Up)
        self.assertEqual(suggestions.popup.currentRow(), 1)
        self.api.set('horizon.visits', [site])
        self.assertEqual(suggestions.popup.currentRow(), 0)
        self.assertEqual([c.url for c in suggestions.choices], [site])
        QTest.keyClick(field, Key.Key_Return)
        self.assertEqual(tabs.stack.currentWidget().urls, [site])

    def test_focus_tab_and_preference_changes_retire_pending_results(self):
        tabs = self.browser(onlineSuggestions=True)
        home = tabs.stack.currentWidget()
        first = self.edit(home.q, 'marin')
        home_popup = first.popup
        bar = self.edit(tabs.address, 'marin')
        first.suggest.ready.emit('marin', ['mariner supplies'])
        self.assert_hidden(first)
        self.assertTrue(bar.popup.isVisible())
        tabs.new_tab()
        bar.suggest.ready.emit('marin', ['mariner supplies'])
        self.assert_hidden(bar)
        self.assertEqual(tabs.address.text(), '')
        self.edit(tabs.address, 'marin')
        self.api.set('Browser', dict(self.api.get('Browser'), onlineSuggestions=False))
        bar.suggest.ready.emit('marin', ['mariner supplies'])
        self.assertNotIn('mariner supplies', [s.text for s in bar.choices])
        tabs.close_tab(0)
        # Destroying the page schedules a second deferred deletion for its window-owned popup.
        app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.assertTrue(sip.isdeleted(home))
        self.assertTrue(sip.isdeleted(home_popup))
        self.load.assert_not_called()

    def test_fullscreen_dismisses_suggestions_but_keeps_the_address_draft(self):
        for mode in ('Fill widget', 'Fill display'):
            with self.subTest(mode=mode):
                tabs = self.browser(onlineSuggestions=True, videoFullscreen=mode)
                tabs.navigate('video.example.org')
                view = tabs.stack.currentWidget()
                view.page = Mock()
                tabs.update_bar(view)
                suggestions = self.edit(tabs.address, 'marin')
                self.assertTrue(suggestions.popup.isVisible())
                request = Mock()
                request.toggleOn.return_value = True
                request.origin.return_value = view.url()
                tabs.fullscreen(view, request)
                app.processEvents()
                request.accept.assert_called_once()
                self.assertIs(view.window(), tabs.video if mode == 'Fill display' else tabs.window())
                self.assertTrue(view.hasFocus())
                suggestions.suggest.ready.emit('marin', ['mariner supplies'])
                self.assert_hidden(suggestions)
                if mode == 'Fill display':
                    QTest.keyClick(view, Key.Key_Escape)
                else:
                    self.assertIs(tabs.focusProxy(),view)
                    view.clearFocus()
                    tabs.setFocus()
                    self.assertTrue(view.hasFocus())
                    QTest.keyClick(view, Key.Key_L, Qt.KeyboardModifier.ControlModifier)
                    self.assertTrue(tabs.address.hasFocus())
                app.processEvents()
                self.assertIsNone(tabs.video)
                self.assertIsNone(tabs.focusProxy())
                self.assertIs(tabs.stack.currentWidget(), view)
                self.assertEqual(tabs.address.text(), 'marin')
                self.assert_hidden(suggestions)
                tabs.hide()

    def test_page_colors_update_fullscreen_and_background_tabs(self):
        for mode in ('Fill widget', 'Fill display'):
            with self.subTest(mode=mode):
                tabs = self.browser(videoFullscreen=mode, scheme='Dark')
                tabs.navigate('background.example.org')
                background = tabs.stack.currentWidget()
                tabs.new_tab()
                tabs.navigate('video.example.org')
                video = tabs.stack.currentWidget()
                for view in (background, video):
                    view.page = Mock()
                    view.settings = Mock()
                request = Mock()
                request.toggleOn.return_value = True
                request.origin.return_value = video.url()
                tabs.fullscreen(video, request)
                settings = self.show(Preferences('Browser', self.api))
                scheme, = [box for box in settings.findChildren(QComboBox)
                           if box.accessibleName() == 'Page colors in built-in tabs']
                force_dark = tabs.web.QWebEngineSettings.WebAttribute.ForceDarkMode
                for value in ('System', 'Dark'):
                    scheme.setCurrentText(value)
                    self.assertIs(tabs.video.view, video)
                    for view in (background, video):
                        view.settings().setAttribute.assert_called_with(force_dark, value == 'Dark')
                settings.hide()
                tabs.video.finish()
                self.assertIs(tabs.stack.currentWidget(), video)
                tabs.hide()

    def test_url_like_online_results_are_search_terms_in_both_modes(self):
        # Deliberately bypass provider filtering to exercise the UI's navigation boundary.
        for external, result in [(False, 'weather.example'), (True, 'https://weather.example/path?q=x&n=1')]:
            with self.subTest(result=result):
                widget = self.browser(browser='Firefox' if external else 'Built-in tabs', onlineSuggestions=True)
                field = widget.q if external else widget.stack.currentWidget().q
                suggestions = self.edit(field, 'weather')
                suggestions.suggest.ready.emit('weather', [result])
                self.assertTrue(suggestions.popup.isVisible())
                self.assertEqual(suggestions.popup.currentRow(), -1)
                QTest.keyClick(field, Key.Key_Down)
                QTest.keyClick(field, Key.Key_Enter)
                if external:
                    self.api.rpc.assert_called_once()
                    self.assertEqual(self.api.rpc.call_args.args[1]['url'],
                                     ENGINES['Google'] + 'https%3A%2F%2Fweather.example%2Fpath%3Fq%3Dx%26n%3D1')
                else:
                    self.assertEqual(widget.stack.currentWidget().urls, [ENGINES['Google'] + result])
                    self.api.rpc.assert_not_called()
                widget.hide()


if __name__ == '__main__':
    sys.argv.remove('--test')
    main(verbosity=2)
