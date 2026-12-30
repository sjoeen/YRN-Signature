#!/usr/bin/env python3
"""Exercise both installed GTK parsers and the installer in a temporary profile."""
from pathlib import Path
import os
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

    def test_orbit_contrast(self):
        def luminance(hexcode):
            values = [int(hexcode[i:i+2], 16) / 255 for i in (0, 2, 4)]
            linear = [v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4
                      for v in values]
            return sum(c * w for c, w in zip(linear, (0.2126, 0.7152, 0.0722)))
        for fg, bg in [('f5efff', '171521'), ('f5efff', '211c30'), ('f5efff', '42345b'),
                       ('f5efff', '624b85'), ('ffaac5', '412438'), ('ffd294', '40302c'),
                       ('171521', 'd4bfff'), ('171521', 'b79ada')]:
            dim, bright = sorted((luminance(fg), luminance(bg)))
            self.assertGreaterEqual((bright + 0.05) / (dim + 0.05), 4.5, (fg, bg))


if __name__ == '__main__':
    unittest.main(verbosity=2)
