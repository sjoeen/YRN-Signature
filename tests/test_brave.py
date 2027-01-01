"""Offline browser selection and URL handoff. No browser or session is used."""
from pathlib import Path
import sys
from unittest import TestCase, main
from unittest.mock import call, patch

with patch.object(sys, 'path', [str(Path(__file__).resolve().parents[1] / 'desktop'), *sys.path]):
    import backend


URL = 'https://example.org/a%20b?q=music&next=$(echo)+%23#details'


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
                    'https:relative', 'http:///no-host', 'https://bad host', 'https://example.org:abc',
                    'https://user:password@example.org/', 'https://[broken', URL + '\n', URL + '\x00'):
            with self.subTest(url=url), self.assertRaises(ValueError):
                backend.website(url, app='Brave')
        self.which.assert_not_called()
        self.launch.assert_not_called()

    def test_dev_rpc_still_blocks_external_launch(self):
        with patch.object(backend, 'DEV', True), self.assertRaisesRegex(ValueError, 'test mode'):
            backend.rpc('web', dict(app='Brave', url=URL))
        self.which.assert_not_called()
        self.launch.assert_not_called()


if __name__ == '__main__':
    main()
