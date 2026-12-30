"""Offline tests. All profile writes are confined to temporary home directories."""
import contextlib
import io
import json
import os
from pathlib import Path
import re
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import packages as pkg

SOURCE = Path(__file__).resolve().parent
APPS = Path.home() / '.local/share/flatpak/app'


def installed(app):
    return APPS / app / 'current/active/files'


def resource(archive, name):
    """Read one packaged asset without starting the Flatpak."""
    with archive.open('rb') as file:
        header = struct.unpack('<4I', file.read(16))
        entry = json.loads(file.read(header[3]))
        for item in name.split('/'):
            entry = entry['files'][item]
        file.seek(header[1] + 8 + int(entry['offset']))
        return file.read(entry['size']).decode()


def contrast(a, b):
    def luminance(color):
        channels = [int(color[i:i+2], 16) / 255 for i in (1, 3, 5)]
        linear = [v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4 for v in channels]
        return sum(x*y for x, y in zip(linear, [0.2126, 0.7152, 0.0722]))
    lo, hi = sorted((luminance(a), luminance(b)))
    return (hi + 0.05) / (lo + 0.05)


class InstalledAssets(unittest.TestCase):
    def test_vscode(self):
        app = installed(pkg.CODE) / 'extra/vscode/resources/app'
        settings = json.loads((SOURCE / 'vscode.json').read_bytes())
        themes = app / 'extensions/theme-defaults'
        registered = json.loads((themes / 'package.json').read_bytes())['contributes']['themes']
        theme = next(t for t in registered if t['id'] == settings['workbench.colorTheme'])
        palette = json.loads((themes / theme['path']).read_bytes())['colors']
        ui = (app / 'out/vs/workbench/workbench.desktop.main.js').read_text()
        self.assertIn('"window.titleBarStyle":{type:"string",enum:["native","custom"]', ui)
        self.assertIn('"workbench.colorCustomizations":', ui)
        colors = settings['workbench.colorCustomizations']['[Dark 2026]']
        self.assertGreaterEqual(len(colors), 230)
        for key in colors:
            self.assertTrue(key in palette or f'"{key}"' in ui, key)
        for name, background in colors.items():
            if not name.endswith('Background') and not name.endswith('background'):
                continue
            foreground = name.replace('Background', 'Foreground').replace('background', 'foreground')
            if foreground in colors and len(background) == 7:
                self.assertGreaterEqual(contrast(background, colors[foreground]), 4.5, name)

    def test_teams(self):
        archive = installed(pkg.TEAMS) / 'teams-for-linux/resources/app.asar'
        schema = json.loads(resource(archive, 'docs-site/static/config-schema.json'))
        options = {row['name']: row for row in schema['options']}
        self.assertIs(options['window']['default']['frame'], True)
        self.assertEqual(options['window']['default']['titleBar'], 'system')
        self.assertIn('cssName', options['appearance']['default'])
        docs = resource(archive, 'docs-site/docs/configuration.md')
        for fragment in ('custom:my-theme', 'theme.json', 'theme.css', 'teams-for-linux/themes/'):
            self.assertIn(fragment, docs)
        self.assertGreaterEqual(contrast('#f5efff', '#7959a4'), 4.5)

    def test_obsidian(self):
        archive = installed(pkg.OBSIDIAN) / 'resources/obsidian.asar'
        css = resource(archive, 'app.css')
        snippet = (SOURCE / 'orbit-obsidian.css').read_text()
        for key in re.findall(r'(--[-a-z0-9]+):', snippet):
            self.assertIn(key + ':', css)
        main = resource(archive, 'main.js')
        for fragment in ('Native frame', '.frame==="native"', 'getPath("userData")', 'Se("obsidian")'):
            self.assertIn(fragment, main)

    def test_css_bounded(self):
        for name in ('teams.css', 'orbit-obsidian.css'):
            css = (SOURCE / name).read_text()
            self.assertNotRegex(css, r'(?i)@import|url\s*\(|javascript:|https?:|data:')
            self.assertEqual(css.count('{'), css.count('}'))
            self.assertIn('(forced-colors: none)', css)
            for line in css.splitlines():
                if line.strip().startswith('--'):
                    self.assertRegex(line, r'^\s*--[\w-]+: #[a-f0-9]{6}(?:[a-f0-9]{2})?(?: !important)?;$')


class Profile(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        for app in (pkg.CODE, pkg.TEAMS, pkg.OBSIDIAN):
            (self.home / '.local/share/flatpak/app' / app / 'current/active/files').mkdir(parents=True)
        self.state = self.home / '.local/state/yrn-orbit-packages/installed.json'
        self.enterContext(mock.patch.multiple(pkg, HOME=self.home, STATE=self.state))
        self.enterContext(contextlib.redirect_stdout(io.StringIO()))
        self.rows = pkg.assets()
        self.code, self.css, self.manifest, self.teams, self.obsidian = self.rows

    def run_action(self, action, expected=0):
        output = subprocess.run([sys.executable, '-B', str(SOURCE / 'packages.py'), action],
                                env={**os.environ, 'HOME': str(self.home)}, capture_output=True)
        self.assertEqual(output.returncode, expected, output.stderr)

    def test_cli(self):
        self.run_action('check')
        self.assertFalse(self.state.parent.exists())
        self.run_action('apply')
        self.run_action('verify')
        self.run_action('apply')
        for path, data in self.rows.items():
            self.assertEqual(path.read_bytes(), data)
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.run_action('restore')
        self.run_action('restore')
        self.assertFalse(any(p.is_file() for p in self.home.rglob('*')))

    def test_changed_settings(self):
        pkg.apply(self.rows)
        code = json.loads(self.code.read_bytes())
        code['editor.fontSize'] = 18
        code['workbench.colorCustomizations']['[Dark 2026]']['editor.background'] = '#abcdef'
        self.code.write_bytes(pkg.encode(code))
        teams = json.loads(self.teams.read_bytes())
        teams['window']['frame'] = False
        teams['tray'] = {'iconType': 'light'}
        self.teams.write_bytes(pkg.encode(teams))
        self.obsidian.write_bytes(pkg.encode({'frame': 'native', 'language': 'ja', 'vaults': {}}))
        pkg.restore(self.rows)
        self.assertEqual(json.loads(self.code.read_bytes()), {
            'editor.fontSize': 18,
            'workbench.colorCustomizations': {'[Dark 2026]': {'editor.background': '#abcdef'}},
        })
        self.assertEqual(json.loads(self.teams.read_bytes()),
                         {'window': {'frame': False}, 'tray': {'iconType': 'light'}})
        self.assertEqual(json.loads(self.obsidian.read_bytes()), {'language': 'ja', 'vaults': {}})
        self.assertFalse(self.css.exists())

    def test_existing_profile(self):
        self.obsidian.parent.mkdir(parents=True)
        self.obsidian.write_bytes(b'unchanged')
        with self.assertRaises(ValueError):
            pkg.apply(self.rows)
        self.assertFalse(self.code.exists())
        self.assertFalse(self.state.exists())
        self.assertEqual(self.obsidian.read_bytes(), b'unchanged')

    def test_symlinks_rejected(self):
        self.code.parent.parent.mkdir(parents=True)
        self.code.parent.symlink_to(self.home)
        with self.assertRaises(ValueError):
            pkg.apply(self.rows)
        self.assertFalse((self.home / 'settings.json').exists())

    def test_abort_rolls_back(self):
        raw = pkg.put
        def fail(path, data):
            if path == self.teams:
                raise OSError('simulated')
            raw(path, data)
        with mock.patch.object(pkg, 'put', fail), self.assertRaises(OSError):
            pkg.apply(self.rows)
        self.assertFalse(self.state.exists())
        self.assertTrue(all(not p.exists() for p in self.rows))

    def test_comments_preserved(self):
        pkg.apply(self.rows)
        self.code.write_bytes(b'{// original comment\n}')
        with self.assertRaises(ValueError):
            pkg.restore(self.rows)
        self.assertTrue(all(p.is_file() for p in self.rows))
        self.assertEqual(self.code.read_bytes(), b'{// original comment\n}')

    def test_modified_css_preserved(self):
        pkg.apply(self.rows)
        self.css.write_bytes(b'/* local override */')
        with self.assertRaises(ValueError):
            pkg.restore(self.rows)
        self.assertTrue(all(p.is_file() for p in self.rows))


if __name__ == '__main__':
    unittest.main(verbosity=2)
