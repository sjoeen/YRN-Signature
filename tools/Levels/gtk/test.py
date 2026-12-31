#!/usr/bin/env python3
"""Exercise both installed GTK parsers and the installer in a temporary profile."""
from pathlib import Path
import hashlib
import os
import re
import stat
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent

# Separate processes avoid conflicts between GTK 3 and GTK 4 symbols. No display,
# PyGObject or developer packages are required to parse the stylesheets.
PARSE = r'''
import ctypes as c, os, sys
lib = c.CDLL(sys.argv[1])
lib.gtk_css_provider_new.restype = c.c_void_p
provider = c.c_void_p(lib.gtk_css_provider_new())
class Error(c.Structure):
    _fields_ = [('domain', c.c_uint), ('code', c.c_int), ('message', c.c_char_p)]
errors = []
@c.CFUNCTYPE(None, c.c_void_p, c.c_void_p, c.POINTER(Error), c.c_void_p)
def report(provider, section, error, data):
    errors.append(error.contents.message.decode('utf-8', 'replace'))
lib.g_signal_connect_data(provider, b'parsing-error', report, None, None, 0)
params = [provider, os.fsencode(sys.argv[2])]
if 'gtk-3' in sys.argv[1]:
    params.append(None)
lib.gtk_css_provider_load_from_path(*params)
if errors:
    sys.exit('\n'.join(errors))
'''


class Orbit(unittest.TestCase):
    def setUp(self):
        profile = tempfile.TemporaryDirectory(dir=HERE)
        self.addCleanup(profile.cleanup)
        root = Path(profile.name)
        self.env = dict(os.environ, XDG_CONFIG_HOME=str(root), HOME=str(root))
        self.files = [root / f'gtk-{v}.0' / 'gtk.css' for v in (3, 4)]
        self.originals = [b"@import 'colors.css';",
                          b"@import 'colors.css';\n/* Existing note */\n"]
        for file, content in zip(self.files, self.originals):
            file.parent.mkdir()
            file.write_bytes(content)
            file.chmod(0o640)
            (file.parent / 'colors.css').write_bytes(b'/* KDE colors */\n')

    def command(self, action, expected=0):
        result = subprocess.run([sys.executable, HERE / 'install.py', action],
                                env=self.env, capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, expected, result.stdout + result.stderr)

    def test_round_trip(self):
        self.command('check', 1)
        self.command('apply')
        self.command('check')
        installed = [f.read_bytes() for f in self.files]
        timestamps = [f.stat().st_mtime_ns for f in self.files]
        self.command('apply')
        for file, original, applied, time in zip(self.files, self.originals, installed, timestamps):
            self.assertTrue(applied.startswith(original))
            self.assertEqual(applied.count(b'YRN Orbit + Glass begin'), 1)
            self.assertEqual(file.read_bytes(), applied)
            self.assertEqual(file.stat().st_mtime_ns, time)
            self.assertEqual(stat.S_IMODE(file.stat().st_mode), 0o640)
        self.command('remove')
        self.command('remove')
        self.assertEqual([f.read_bytes() for f in self.files], self.originals)

    def test_upgrade_preserves_surrounding_css(self):
        # Simulate a checksummed release with a different CSS payload.
        old = b"window.background { color: #ccc; }\n"
        block = (b"\n/* YRN Orbit + Glass begin " + hashlib.sha256(old).hexdigest().encode()
                 + b" */\n" + old + b"/* YRN Orbit + Glass end */\n")
        tail = b"button { letter-spacing: 1px; }\n"
        for file, original in zip(self.files, self.originals):
            file.write_bytes(original + block + tail)
        self.command('check', 1)
        self.command('apply')
        self.command('check')
        for file, original in zip(self.files, self.originals):
            applied = file.read_bytes()
            self.assertEqual(applied.count(b'YRN Orbit + Glass begin'), 1)
            self.assertTrue(applied.startswith(original) and applied.endswith(tail))
            self.assertNotIn(old, applied)
        self.command('remove')
        for file, original in zip(self.files, self.originals):
            self.assertEqual(file.read_bytes(), original + tail)

    def test_preserves_new_css(self):
        self.command('apply')
        suffix = b'\nbutton { letter-spacing: 1px; }\n'
        for file in self.files:
            file.write_bytes(file.read_bytes() + suffix)
        self.command('check')
        self.command('remove')
        for file, original in zip(self.files, self.originals):
            self.assertEqual(file.read_bytes(), original + suffix)

    def test_managed_edit_blocks_both_writes(self):
        self.command('apply')
        file = self.files[1]
        file.write_bytes(file.read_bytes().replace(b'#171521', b'#151515', 1))
        expected = [f.read_bytes() for f in self.files]
        self.command('remove', 2)
        self.command('apply', 2)
        self.assertEqual([f.read_bytes() for f in self.files], expected)

    def test_symlink_rejected(self):
        file = self.files[1]
        file.rename(file.with_suffix('.original'))
        file.symlink_to(file.with_suffix('.original'))
        self.command('apply', 2)
        self.assertEqual([f.read_bytes() for f in self.files], self.originals)

    def test_installed_gtk_parsers(self):
        self.command('apply')
        for file, lib in zip(self.files, ('libgtk-3.so.0', 'libgtk-4.so.1')):
            with self.subTest(library=lib):
                result = subprocess.run([sys.executable, '-c', PARSE, lib, file],
                                        env=self.env, capture_output=True, text=True, timeout=10)
                self.assertEqual(result.returncode, 0, result.stderr)

    def test_fallback_surfaces(self):
        # Inspect actual installed rule pairs, including selectors shared by
        # both GTK versions. The GTK parser test validates syntax separately.
        self.command('apply')
        for file in self.files:
            with self.subTest(toolkit=file.parent.name):
                css = re.sub(r'/\*.*?\*/', '', file.read_text(), flags=re.S)
                rules = {}
                for selectors, declarations in re.findall(r'([^{}]+)\{([^{}]*)\}', css):
                    properties = dict(re.findall(r'([\w-]+):\s*([^;]+);', declarations))
                    for selector in selectors.split(','):
                        rules.setdefault(selector.strip(), {}).update(properties)
                for selector, foreground, background in [
                        ('notebook > stack', '#f5efff', '#211c30'),
                        ('notebook > header > tabs > tab:checked:not(:disabled)', '#ffffff', '#624b85'),
                        ('entry selection', '#f5efff', '#624b85'),
                        ('list > row:selected:not(:disabled)', '#f5efff', '#624b85'),
                        ('switch:checked:not(:disabled)', '#f5efff', '#624b85'),
                        ('checkbutton > check:checked:not(:disabled)', '#f5efff', '#624b85'),
                        ('dropdown > button:not(:disabled)', '#f5efff', '#362c49'),
                        ('combobox > box > button.combo:not(:disabled)', '#f5efff', '#362c49'),
                        ('entry:not(.flat):not(.error):not(.warning):not(.success):not(:disabled)',
                         '#f5efff', '#171521')]:
                    self.assertEqual(rules[selector]['background-color'], background, selector)
                    self.assertEqual(rules[selector]['color'], foreground, selector)
                self.assertEqual(rules['progressbar trough progress']['background-color'], '#b79ada')
                self.assertEqual(rules['scale:not(:disabled) slider']['background-color'], '#d4bfff')
                self.assertEqual(rules['button.titlebutton.close']['min-width'], '30px')
                self.assertEqual(rules['windowcontrols button.close']['min-height'], '30px')

    def test_glass_symbols(self):
        self.command('apply')
        for file in self.files:
            css = re.sub(r'/\*.*?\*/', '', file.read_text(), flags=re.S)
            # Only replace title symbols which have local artwork.
            layers = {}
            hidden = set()
            for selectors, declarations in re.findall(r'([^{}]+)\{([^{}]*)\}', css):
                for selector in map(str.strip, selectors.split(',')):
                    if '-gtk-icon-transform: scale(0)' in declarations:
                        hidden.add(selector)
                    if 'background-image:' in declarations:
                        layers[selector] = declarations.count('linear-gradient(')
            self.assertNotRegex(css, r'(?i)@import\s+url|url\s*\(')
            paths = ('button.titlebutton', 'windowcontrols button')
            self.assertEqual(hidden, {prefix + '.' + role + ' image'
                                      for prefix in paths for role in ('minimize', 'maximize')})
            for prefix in paths:
                self.assertEqual(layers[prefix + '.minimize image'], 1)
                self.assertEqual(layers[prefix + '.maximize image'], 5)
                self.assertEqual(layers['window.maximized ' + prefix + '.maximize image'], 6)

    def test_orbit_contrast(self):
        def luminance(hexcode):
            values = [int(hexcode[i:i+2], 16) / 255 for i in (0, 2, 4)]
            linear = [v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4
                      for v in values]
            return sum(c * w for c, w in zip(linear, (0.2126, 0.7152, 0.0722)))
        for fg, bg in [('f5efff', '171521'), ('f5efff', '211c30'), ('f5efff', '42345b'),
                       ('f5efff', '624b85'), ('ffaac5', '412438'), ('ffd294', '40302c'),
                       ('171521', 'd4bfff'), ('171521', 'b79ada'), ('f5efff', '362c49'),
                       ('ffffff', '624b85'), ('d7cae8', '362c49'), ('d7cae8', '2b233d'),
                       ('f5efff', '49395f'), ('a39ab2', '302842')]:
            dim, bright = sorted((luminance(fg), luminance(bg)))
            self.assertGreaterEqual((bright + 0.05) / (dim + 0.05), 4.5, (fg, bg))


if __name__ == '__main__':
    unittest.main(verbosity=2)
