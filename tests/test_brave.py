"""Offline browser selection and URL handoff. No browser or session is used."""
from base64 import b64decode
from html.parser import HTMLParser
import json
from pathlib import Path
import sys
from unittest import TestCase, main
from unittest.mock import call, patch

with patch.object(sys, 'path', [str(Path(__file__).resolve().parents[1] / 'desktop'), *sys.path]):
    import backend


URL = 'https://example.org/a%20b?q=music&next=$(echo)+%23#details'
LAUNCH_ID = '0123456789abcdef' * 2
MARKED = dict(new_window=True, launch_id=LAUNCH_ID)


class Handoff(HTMLParser):
    """Parse the local page as seen with and without scripting enabled."""

    def __init__(self, page, scripting):
        super().__init__(scripting=scripting)
        self.tag = None
        self.titles, self.scripts, self.links, self.refresh, self.referrer = [], [], [], [], []
        self.feed(page)
        self.close()

    def handle_starttag(self, tag, attributes):
        self.tag = tag
        attrs = dict(attributes)
        if tag == 'a':
            self.links.append(attrs)
        elif tag == 'meta' and attrs.get('http-equiv') == 'refresh':
            self.refresh.append(attrs['content'])
        elif tag == 'meta' and attrs.get('name') == 'referrer':
            self.referrer.append(attrs['content'])

    def handle_data(self, data):
        if self.tag == 'title':
            self.titles.append(data)
        elif self.tag == 'script':
            self.scripts.append(data)

    def handle_endtag(self, tag):
        self.tag = None


class Brave(TestCase):
    def setUp(self):
        self.enterContext(patch.object(backend, 'WIN', False))
        self.enterContext(patch.object(backend, 'DEV', False))
        self.enterContext(patch.object(backend, 'HOME', Path('/fake/home')))
        self.enterContext(patch.dict(backend.os.environ, XDG_DATA_HOME=''))
        self.enterContext(patch('subprocess.Popen', side_effect=AssertionError('Unexpected subprocess')))
        self.installed = {}
        self.which = self.enterContext(patch.object(backend.shutil, 'which', side_effect=self.installed.get))
        self.launch = self.enterContext(patch.object(backend, 'launch'))

    def test_default_browser_depends_on_availability_outside_test_mode(self):
        self.installed.update({'brave-browser': '/bin/brave-browser', 'firefox': '/bin/firefox'})
        with patch.object(backend, 'DEV', True):
            self.assertEqual(backend.default_browser(), 'System default')
        self.which.assert_not_called()
        self.assertEqual(backend.default_browser(), 'Brave')
        del self.installed['brave-browser']
        self.assertEqual(backend.default_browser(), 'Built-in tabs')
        self.launch.assert_not_called()

    def test_explicit_new_brave_window_uses_native_wayland_only_in_wayland_sessions(self):
        self.installed['brave-browser'] = '/bin/brave-browser'
        for session in ('wayland', 'x11', ''):
            with self.subTest(session=session), patch.dict(backend.os.environ, XDG_SESSION_TYPE=session):
                self.launch.reset_mock()
                self.assertTrue(backend.rpc('web', dict(app='Brave', url=URL, new_window=True)))
                flags = ['--new-window']
                if session == 'wayland':
                    flags.append('--ozone-platform=wayland')
                self.launch.assert_called_once_with('/bin/brave-browser', *flags, URL)
                self.launch.reset_mock()
                backend.website(URL, app='Brave')
                self.launch.assert_called_once_with('/bin/brave-browser', URL)

    def test_marker_requires_lowercase_hex_and_an_explicit_new_brave_window(self):
        for value in (False, 1, b'a' * 32, [], '', LAUNCH_ID.upper(), LAUNCH_ID[:-1],
                      LAUNCH_ID + 'a', LAUNCH_ID + '\n', 'g' * 32, '０' * 32, '</title>'):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, 'Invalid Brave window'):
                backend.rpc('web', dict(app='Brave', url=URL, new_window=True, launch_id=value))
        for app, flag in (('System default', True), ('Firefox', True), ('Brave', False),
                          ('Brave', 1), ('Brave', 'true')):
            with self.subTest(app=app, flag=flag), self.assertRaisesRegex(ValueError, 'Invalid Brave window'):
                backend.rpc('web', dict(app=app, url=URL, new_window=flag, launch_id=LAUNCH_ID))
        self.which.assert_not_called()
        self.launch.assert_not_called()

    def marked_page(self, url, session):
        self.installed['brave-browser'] = '/bin/brave-browser'
        self.launch.reset_mock()
        with patch.dict(backend.os.environ, XDG_SESSION_TYPE=session):
            self.assertIs(backend.rpc('web', dict(app='Brave', url=url, **MARKED)), True)
        self.launch.assert_called_once()
        *command, page = self.launch.call_args.args
        flags = ['--ozone-platform=wayland'] if session == 'wayland' else []
        self.assertEqual(command, ['/bin/brave-browser', '--new-window', *flags])
        header, encoded = page.split(',', 1)
        self.assertEqual(header, 'data:text/html;charset=utf-8;base64')
        return b64decode(encoded, validate=True).decode('utf-8')

    def test_marker_and_destination_survive_html_parsing_in_both_modes(self):
        from html import escape
        unusual = ('https://example.org/Snø?q="double"&quote=\'single\'&literal=&copy;'
                   '&body=</script><b>text</b>&encoded=%2F%26%23#fin')
        clean = self.marked_page(URL, 'wayland')
        page = self.marked_page(unusual, 'x11')
        # Changing the URL may change only two escaped attribute values.
        self.assertEqual(clean.count(escape(URL, quote=True)), 2)
        self.assertEqual(page, clean.replace(escape(URL, quote=True), escape(unusual, quote=True)))
        for scripting in (False, True):
            with self.subTest(scripting=scripting):
                parsed = Handoff(page, scripting)
                self.assertEqual(parsed.titles, ['YRN-' + LAUNCH_ID])
                self.assertEqual(parsed.referrer, ['no-referrer'])
                self.assertEqual(parsed.links, [dict(href=unusual, rel='noreferrer')])
                self.assertEqual(parsed.refresh, [] if scripting else ['1;url=' + unusual])
                self.assertEqual(len(parsed.scripts), 1)
                self.assertNotIn(unusual, parsed.scripts[0])

    def test_enabled_script_replaces_the_page_once_with_the_link_destination(self):
        from PyQt6.QtCore import QCoreApplication
        from PyQt6.QtQml import QJSEngine
        app = QCoreApplication.instance() or QCoreApplication([])
        parsed = Handoff(self.marked_page(URL, 'wayland'), True)
        self.assertFalse(parsed.refresh)
        engine = QJSEngine(app)
        # Use a different resolved href so a hard-coded destination cannot pass.
        href = parsed.links[0]['href'] + '-resolved'
        engine.globalObject().setProperty('destination', href)
        # Evaluate the shipped script with no DOM, timer, network or browser.
        result = engine.evaluate("""
            const document = {links: [{href: destination}]};
            const requests = [], timers = [];
            const location = {replace: value => requests.push(value)};
            function setTimeout(callback, ms) { timers.push([callback, ms]); }
        """ + parsed.scripts[0] + """
            const hidden = document.links[0].hidden;
            const delays = timers.map(([callback, ms]) => { callback(); return ms; });
            JSON.stringify([hidden, delays, requests])
        """)
        self.assertFalse(result.isError(), result.toString())
        hidden, delays, requests = json.loads(result.toString())
        self.assertIs(hidden, True)
        self.assertEqual(len(delays), 1)
        self.assertGreater(delays[0], 0)
        self.assertEqual(requests, [href])

    def test_unavailable_marker_opens_original_url_once_for_manual_fit(self):
        for target, url in (('/snap/bin/brave', URL),
                            ('/var/lib/flatpak/exports/bin/com.brave.Browser', URL),
                            ('/bin/brave-browser', URL + 'x' * 45000),
                            ('/bin/brave-browser', URL + '&' * 10000)):
            # An otherwise short URL can exceed the argument budget after
            # escaping both attributes and encoding the page as base64.
            with (self.subTest(target=target, length=len(url)),
                  patch.dict(backend.os.environ, XDG_SESSION_TYPE='wayland')):
                self.installed.clear()
                self.installed[Path(target).name] = target
                self.launch.reset_mock()
                self.assertEqual(backend.rpc('web', dict(app='Brave', url=url, **MARKED)), 'separate')
                self.launch.assert_called_once_with(target, '--new-window', '--ozone-platform=wayland', url)

    def test_official_browser_precedes_aliases_and_other_browsers(self):
        self.installed.update({'firefox': '/bin/firefox', 'brave-browser': '/bin/brave-browser',
                               'brave': '/bin/brave', 'com.brave.Browser': '/bin/com.brave.Browser'})
        self.assertTrue(backend.browser_available('Brave'))
        self.assertEqual(backend.tool('Browser'), '/bin/brave-browser')
        self.launch.assert_not_called()
        self.assertTrue(backend.rpc('web', dict(app='Brave', url=URL)))
        self.assertTrue(backend.rpc('app', dict(name='Browser', action='start')))
        self.assertEqual(self.launch.call_args_list, [call('/bin/brave-browser', URL), call('/bin/brave-browser')])

    def test_aliases_and_flatpak_launchers_work_without_a_flatpak_query(self):
        for name in ('brave', 'brave-browser-stable', 'com.brave.Browser',
                     '/fake/home/.local/share/flatpak/exports/bin/com.brave.Browser',
                     '/var/lib/flatpak/exports/bin/com.brave.Browser'):
            with self.subTest(name=name):
                self.installed.clear()
                path = name if name.startswith('/') else '/bin/' + name
                self.installed.update({name: path, 'firefox': '/bin/firefox'})
                self.assertTrue(backend.browser_available('Brave'))
                self.assertEqual(backend.tool('Browser'), path)
                self.launch.reset_mock()
                backend.website('http://localhost:8080/', app='Brave')
                self.launch.assert_called_once_with(path, 'http://localhost:8080/')

    def test_custom_flatpak_export_directory(self):
        path = '/fake/data/flatpak/exports/bin/com.brave.Browser'
        self.installed[path] = path
        with patch.dict(backend.os.environ, XDG_DATA_HOME='/fake/data'):
            self.assertTrue(backend.browser_available('Brave'))
            backend.website(URL, app='Brave')
        self.launch.assert_called_once_with(path, URL)

    def test_missing_brave_only_allows_fallback_for_generic_browser(self):
        self.installed.update({'firefox': '/bin/firefox', 'flatpak': '/bin/flatpak', 'xdg-open': '/bin/xdg-open'})
        self.assertFalse(backend.browser_available('Brave'))
        self.assertEqual(backend.tool('Browser'), '/bin/firefox')
        with self.assertRaisesRegex(ValueError, 'Brave is not installed'):
            backend.rpc('web', dict(app='Brave', url=URL))
        self.launch.assert_not_called()

    def test_other_browser_choices_and_the_system_default_are_preserved(self):
        self.installed.update({'brave-browser': '/bin/brave-browser', 'firefox': '/bin/firefox', 'chrome': '/bin/chrome'})
        self.assertTrue(backend.browser_available('Chrome'))
        self.assertFalse(backend.browser_available('Edge'))
        self.assertFalse(backend.browser_available('not a browser'))
        for options in ({}, {'new_window': True}):
            with self.subTest(options=options), patch.dict(backend.os.environ, XDG_SESSION_TYPE='wayland'):
                self.launch.reset_mock()
                backend.website(URL, app='Firefox', **options)
                backend.website(URL, app='Chrome', **options)
                backend.website(URL, app='System default', **options)
                backend.website(URL, **options)
                with self.assertRaisesRegex(ValueError, 'Edge is not on PATH'):
                    backend.website(URL, app='Edge', **options)
                self.assertEqual(self.launch.call_args_list, [call('/bin/firefox', URL), call('/bin/chrome', URL),
                                                              call('xdg-open', URL), call('xdg-open', URL)])

    def test_invalid_or_non_web_links_never_reach_a_launcher(self):
        self.installed['brave-browser'] = '/bin/brave-browser'
        for url in (None, 1, '', '--new-window', 'file:///tmp/doc', 'javascript:alert(1)', 'brave://settings',
                    'data:text/html,unsupported',
                    'ftp://user:demo@files.example.org/private', 'mailto:user@example.org', 'http://localhost:65536',
                    'https:relative', 'http:///no-host', 'https://bad host', 'https://example.org:abc',
                    'https://user:password@example.org/', 'http://user@example.org/', 'https://@example.org/',
                    'https://[broken', URL + '\n', URL + '\x00'):
            for options in ({}, MARKED):
                with self.subTest(url=url, marked=bool(options)), self.assertRaises(ValueError):
                    backend.website(url, app='Brave', **options)
        self.which.assert_not_called()
        self.launch.assert_not_called()

    def test_dev_rpc_still_blocks_external_launch(self):
        with patch.object(backend, 'DEV', True), patch.object(backend, '_brave_start') as marker:
            for options in ({}, MARKED):
                with self.subTest(marked=bool(options)), self.assertRaisesRegex(ValueError, 'test mode'):
                    backend.rpc('web', dict(app='Brave', url=URL, **options))
            marker.assert_not_called()
        self.which.assert_not_called()
        self.launch.assert_not_called()


if __name__ == '__main__':
    main()
