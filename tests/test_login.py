"""Exercise the installer in a synthetic home and system root, without a display manager."""
from contextlib import redirect_stderr, redirect_stdout
import io
import json
import os
from pathlib import Path
import shutil
import stat
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch
import zlib

sys.path.insert(0, str(Path(__file__).absolute().parents[1]/'tools'))
import login


def sample_png(compressed=zlib.compress(b'\x00\x55\x77\xff\xff')):
    def chunk(name, value):
        return struct.pack('>I', len(value)) + name + value + struct.pack('>I', zlib.crc32(name+value))
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', 1, 1, 8, 6, 0, 0, 0))
            + chunk(b'IDAT', compressed) + chunk(b'IEND', b''))


class LoginTest(unittest.TestCase):
    def setUp(self):
        self.assertNotEqual(os.geteuid(), 0, 'Run these tests as a regular user.')
        self.addCleanup(os.umask, os.umask(0o077))
        self.home = h = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, clear=True, HOME=str(h), LANG='C.UTF-8',
                                     XDG_CONFIG_HOME=str(h/'config'), XDG_CONFIG_DIRS=str(h/'policy'),
                                     XDG_STATE_HOME=str(h/'state'), XDG_DATA_HOME=str(h/'data #1'),
                                     XDG_RUNTIME_DIR=str(h), QT_QPA_PLATFORM='offscreen',
                                     DBUS_SESSION_BUS_ADDRESS='unix:path=/nonexistent',
                                     DBUS_SYSTEM_BUS_ADDRESS='unix:path=/nonexistent'))
        self.enterContext(redirect_stdout(io.StringIO()))
        self.splash = login.Paths.splash()
        self.greeter = login.Paths.greeter(h/'machine')
        self.source = h/'source'
        (self.source/'assets').mkdir(parents=True)
        for name in ('Main.qml', 'Splash.qml', 'Dial.qml', 'Fake.qml'):
            (self.source/name).write_text('import QtQuick\nItem {}\n')
        (self.source/'metadata.desktop').write_text(
            '[SddmGreeterTheme]\nMainScript=Main.qml\nQtVersion=6\nTheme-API=2.0\n')
        (self.source/'metadata.json').write_text(json.dumps(
            {'KPackageStructure': 'Plasma/LookAndFeel', 'KPlugin': {'Id': login.SPLASH}}))
        self.png = self.source/'assets/dial.png'
        self.png.write_bytes(sample_png())
        for path in (self.greeter.theme.parent, self.greeter.config.parent,
                     self.greeter.backup.parent.parent, self.greeter.system/'usr/lib/sddm/sddm.conf.d'):
            path.mkdir(parents=True)
            for parent in (path, *path.parents):
                if parent == self.greeter.system:
                    break
                parent.chmod(0o755)
        self.policy = h/'policy/ksplashrc'
        self.policy.parent.mkdir()
        self.splash.config.parent.mkdir()
        self.splash.config.parent.chmod(0o775)
        self.kubuntu = self.greeter.config.parent/'20-kubuntu.conf'
        self.kubuntu.write_text('[Theme]\nCurrent=kubuntu\n')
        self.kubuntu.chmod(0o644)
        self.wayland = self.greeter.config.parent/'10-wayland.conf'
        self.wayland.write_text('[General]\nDisplayServer=wayland\n')

    def invoke(self, paths, action='apply'):
        self.assertTrue(all(p.is_relative_to(self.home) for p in (paths.theme, paths.config, paths.backup)))
        login.run(paths, action, self.source)

    def test_roles_rejected_before_access(self):
        with (patch.object(login, 'run', side_effect=AssertionError('Accessed real settings')),
              redirect_stderr(io.StringIO())):
            for uid, kind in ((os.geteuid(), 'greeter'), (0, 'splash')):
                for action in ('apply', 'verify', 'restore'):
                    with (patch.object(os, 'geteuid', return_value=uid),
                          patch.object(sys, 'argv', ['login.py', f'{action}-{kind}']),
                          self.assertRaises(SystemExit) as failure):
                        login.main()
                    self.assertEqual(failure.exception.code, 2)

    def test_greeter_only_adds_selector_and_readable_files(self):
        p = self.greeter
        originals = {path: login.snapshot(path) for path in (self.kubuntu, self.wayland)}
        etc = p.system/'etc/sddm.conf'
        etc.write_text('[General]\nNumlock=on\n')
        originals[etc] = login.snapshot(etc)
        with patch.object(login.subprocess, 'check_output', side_effect=AssertionError('Spawned a process')):
            self.invoke(p)
            self.assertEqual(p.config.read_bytes(), b'[Theme]\nCurrent=yrn-escapement\n')
            self.assertEqual(stat.S_IMODE(p.config.stat().st_mode), 0o644)
            self.assertEqual(stat.S_IMODE(p.backup.stat().st_mode), 0o400)
            self.assertEqual(stat.S_IMODE(p.backup.parent.stat().st_mode), 0o700)
            self.assertEqual({str(x.relative_to(p.theme)) for x in p.theme.rglob('*') if x.is_file()},
                             {'Main.qml', 'Dial.qml', 'metadata.desktop', 'assets/dial.png'})
            for path in (p.theme, *p.theme.rglob('*')):
                self.assertEqual(path.stat().st_uid, os.geteuid())
                self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o755 if path.is_dir() else 0o644)
            record = json.loads(p.backup.read_bytes())
            self.assertIsNone(record['before'])
            self.assertEqual(record['defaults'], {str(path): image for path, image in originals.items()})
            inode = p.backup.stat().st_ino
            self.invoke(p, 'verify')
            self.invoke(p)
            self.assertEqual(p.backup.stat().st_ino, inode)
            self.invoke(p, 'restore')
            self.invoke(p, 'restore')
            self.assertFalse(any(x.exists() for x in (p.backup, p.theme, p.config)))
            for path in originals:
                self.assertEqual(login.snapshot(path), originals[path])

    def test_splash_missing_and_existing_settings(self):
        p = self.splash
        for before in (None, b'', b'[Other]\nKeep=true',
                       b'# comment\r\n[KSplash]\r\nTheme = breeze\r\nEngine=Other\r\n[Other]\r\nKeep=true'):
            if before is not None:
                p.config.write_bytes(before)
                p.config.chmod(0o640)
            original = login.snapshot(p.config)
            self.invoke(p)
            self.assertEqual(login.effective('Theme'), login.SPLASH)
            self.assertEqual(login.effective('Engine'), login.ENGINE)
            self.assertEqual(json.loads(p.backup.read_text())['before'], original)
            self.assertEqual((p.theme/'contents/splash/assets/dial.png').read_bytes(), self.png.read_bytes())
            self.assertFalse((p.theme/'contents/splash/Main.qml').exists())
            self.assertTrue((p.theme/'contents/splash/Splash.qml').is_file())
            self.assertEqual(stat.S_IMODE(p.config.stat().st_mode), 0o640 if original else 0o600)
            if before:
                self.assertIn(b'Keep=true', p.config.read_bytes())
            self.invoke(p)
            self.invoke(p, 'verify')
            self.invoke(p, 'restore')
            self.assertEqual(login.snapshot(p.config), original)
            self.assertFalse(p.backup.exists() or p.theme.exists())

    def test_splash_inheritance_and_unrelated_edits(self):
        p = self.splash
        self.policy.write_text('[KSplash]\nTheme=vendor\nEngine=KSplashQML\n')
        p.config.write_text('[KSplash]\nOther=yes\n')
        self.invoke(p)
        self.assertNotIn('Engine=', p.config.read_text())
        p.config.write_text(p.config.read_text().replace('yes', 'no'))
        self.invoke(p, 'verify')
        self.invoke(p, 'restore')
        self.assertEqual(p.config.read_text(), '[KSplash]\nOther=no\n')
        self.assertEqual(login.effective('Theme'), 'vendor')
        self.assertEqual(login.effective('Engine'), 'KSplashQML')

    def test_higher_priority_and_nonstandard_settings(self):
        p = self.greeter
        for path in (p.system/'etc/sddm.conf', p.config.parent/'99-local.conf'):
            for value in ('Current = later', 'ThemeDir=/custom/path'):
                path.write_text('[Theme]\nCursorSize=16\n    '+value+'\n')
                with self.assertRaises(RuntimeError):
                    self.invoke(p)
                self.assertFalse(any(x.exists() for x in (p.backup, p.theme, p.config)))
            path.unlink()
        self.invoke(p)
        path.write_text('[Theme]\nCurrent=later\n')
        with self.assertRaises(RuntimeError):
            self.invoke(p, 'verify')
        self.invoke(p, 'restore')
        self.assertEqual(path.read_text(), '[Theme]\nCurrent=later\n')
        p = self.splash
        for path in (p.config, self.policy):
            for settings in ('[$i]\n', '[KSplash][$i]\n', '[KSplash]\nTheme[$d]\n',
                             '[KSplash]\nEngine[nb]=old\n', '[KSplash]\n\\x54heme[$e]=$HOME\n'):
                path.write_text(settings)
                with self.assertRaises(RuntimeError):
                    self.invoke(p)
                self.assertFalse(p.backup.exists() or p.theme.exists())
                self.assertEqual(path.read_text(), settings)
            path.unlink()

    def test_unmanaged_and_linked_targets(self):
        sentinel = self.home/'foreign'
        sentinel.write_bytes(b'untouched')
        for p in (self.greeter, self.splash):
            p.theme.parent.mkdir(parents=True, exist_ok=True)
            p.backup.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
            for path in (p.theme, p.config, p.backup, self.png):
                if path == self.png:
                    self.png.rename(self.home/'art')
                path.symlink_to(sentinel)
                with self.assertRaises(RuntimeError):
                    self.invoke(p)
                self.assertTrue(path.is_symlink())
                path.unlink()
                if path == self.png:
                    (self.home/'art').rename(self.png)
            p.theme.mkdir()
            with self.assertRaises(RuntimeError):
                self.invoke(p)
            p.theme.rmdir()
            p.theme.parent.rename(self.home/'themes')
            p.theme.parent.symlink_to(self.home/'themes')
            with self.assertRaises(RuntimeError):
                self.invoke(p)
            p.theme.parent.unlink()
            (self.home/'themes').rename(p.theme.parent)
            self.assertEqual(sentinel.read_bytes(), b'untouched')
            self.assertFalse(p.backup.exists() or p.config.exists())
        self.greeter.config.write_bytes(login.SELECTOR)
        with self.assertRaises(RuntimeError):
            self.invoke(self.greeter)
        self.assertEqual(self.greeter.config.read_bytes(), login.SELECTOR)

    def test_rollback_on_publish_and_verification_errors(self):
        for p in (self.greeter, self.splash):
            if not p.system:
                p.config.write_bytes(b'[KSplash]\nTheme=previous\n')
            old = login.snapshot(p.config)
            for fn in ('publish', 'verify'):
                def fail(*args):
                    self.assertEqual(json.loads(p.backup.read_bytes())['before'], old)
                    self.assertEqual(p.theme.exists(), fn == 'verify')
                    self.assertEqual(login.snapshot(p.config) != old, fn == 'verify')
                    raise RuntimeError('forced failure')
                with patch.object(login, fn, fail), self.assertRaisesRegex(RuntimeError, 'forced failure'):
                    self.invoke(p)
                self.assertFalse(p.theme.exists() or p.backup.exists())
                self.assertEqual(login.snapshot(p.config), old)

    def test_preserve_conflicting_selector_and_backup(self):
        for p in (self.greeter, self.splash):
            self.invoke(p)
            before = p.config.read_bytes()
            backup = p.backup.read_bytes()
            changed = b'[Theme]\nCurrent=new\n' if p.system else b'[KSplash]\nTheme=new\n'
            p.config.write_bytes(changed)
            for action in ('apply', 'verify', 'restore'):
                with self.assertRaises(RuntimeError):
                    self.invoke(p, action)
                self.assertEqual(p.config.read_bytes(), changed)
                self.assertEqual(p.backup.read_bytes(), backup)
                self.assertTrue(p.theme.is_dir())
            p.config.write_bytes(before)
            p.config.rename(self.home/'real')
            p.config.symlink_to(self.home/'real')
            with self.assertRaises(RuntimeError):
                self.invoke(p, 'restore')
            self.assertEqual((self.home/'real').read_bytes(), before)
            p.config.unlink()
            (self.home/'real').rename(p.config)
            self.invoke(p, 'restore')

    def test_permission_and_asset_conflicts(self):
        for p in (self.greeter, self.splash):
            self.invoke(p)
            asset = next(p.theme.rglob('dial.png'))
            saved = asset.read_bytes()
            mode = stat.S_IMODE(asset.stat().st_mode)
            for path, unsafe in ((p.backup, 0o644), (p.backup.parent, 0o755),
                                 (asset, 0o666), (p.theme, 0o777)):
                original = stat.S_IMODE(path.stat().st_mode)
                path.chmod(unsafe)
                with self.assertRaises(RuntimeError):
                    self.invoke(p, 'verify')
                path.chmod(original)
            self.assertEqual(mode, 0o644 if p.system else 0o600)
            asset.write_bytes(b'edited')
            with self.assertRaises(RuntimeError):
                self.invoke(p, 'restore')
            self.assertFalse(p.config.exists())
            self.assertTrue(p.backup.exists())
            self.assertEqual(asset.read_bytes(), b'edited')
            asset.unlink()
            asset.symlink_to(self.png)
            with self.assertRaises(RuntimeError):
                self.invoke(p, 'restore')
            self.assertTrue(asset.is_symlink())
            asset.unlink()
            asset.write_bytes(saved)
            asset.chmod(mode)
            extra = p.theme/'keep'
            extra.write_bytes(b'other')
            extra.chmod(mode)
            with self.assertRaises(RuntimeError):
                self.invoke(p, 'restore')
            self.assertEqual(extra.read_bytes(), b'other')
            extra.unlink()
            self.invoke(p, 'restore')
            self.assertFalse(p.theme.exists() or p.backup.exists())

    def test_racing_writes_survive_atomic_publication(self):
        original = login.rename
        for p in (self.greeter, self.splash):
            if not p.system:
                p.config.write_bytes(b'[KSplash]\nTheme=previous\n')
            changed = b'[Theme]\nCurrent=custom\n' if p.system else b'[KSplash]\nTheme=custom\n'
            def race(src, dest, *, exchange=False):
                if (src if exchange else dest) == p.config:
                    p.config.write_bytes(changed)
                original(src, dest, exchange=exchange)
            with patch.object(login, 'rename', race), self.assertRaises((RuntimeError, OSError)):
                self.invoke(p)
            self.assertEqual(p.config.read_bytes(), changed)
            self.assertTrue(p.backup.is_file())
            self.assertTrue(p.theme.is_dir())

    def test_interrupted_exchange_keeps_displaced_settings(self):
        initial = b'[KSplash]\nTheme=original\n'
        first = b'[KSplash]\nTheme=editor\n'
        later = b'[KSplash]\nTheme=later\n'
        original = login.rename
        for action in ('apply', 'restore'):
            for conflict in ('interrupt', 'second-edit', 'published-edit', 'replace-identically'):
                home = self.home/action/conflict
                with (self.subTest(action=action, conflict=conflict),
                      patch.dict(os.environ, XDG_CONFIG_HOME=str(home/'config'),
                                 XDG_DATA_HOME=str(home/'data'), XDG_STATE_HOME=str(home/'state'))):
                    p = login.Paths.splash()
                    p.config.parent.mkdir(parents=True)
                    p.config.write_bytes(initial)
                    if action == 'restore':
                        self.invoke(p)
                    installed = p.config.read_bytes()
                    prior = p.config.stat()
                    displaced = []

                    def race(src, dest, *, exchange=False):
                        if exchange and src == p.config and not displaced:
                            if conflict == 'replace-identically':
                                replacement = self.home/'editor-save'
                                replacement.write_bytes(installed)
                                replacement.replace(src)
                            else:
                                src.write_bytes(first)
                            displaced.append(src.stat())
                            original(src, dest, exchange=True)
                            if conflict == 'published-edit':
                                src.write_bytes(later)
                            if conflict in ('interrupt', 'published-edit'):
                                raise KeyboardInterrupt
                            return
                        if exchange and dest == p.config and conflict == 'second-edit':
                            dest.write_bytes(later)
                        original(src, dest, exchange=exchange)

                    with (patch.object(login, 'rename', race),
                          self.assertRaises((RuntimeError, KeyboardInterrupt)) as failure):
                        self.invoke(p, action)
                    self.assertTrue(displaced)
                    if action == 'apply' and conflict == 'replace-identically':
                        self.assertFalse(p.backup.exists() or p.theme.exists())
                    else:
                        self.assertTrue(p.backup.exists() and p.theme.is_dir())
                    if conflict == 'replace-identically':
                        self.assertFalse(os.path.samestat(prior, p.config.stat()))
                        self.assertTrue(os.path.samestat(displaced[0], p.config.stat()))
                        self.assertEqual(p.config.read_bytes(), installed)
                    else:
                        self.assertEqual(p.config.read_bytes(), later if conflict == 'published-edit' else first)
                    saved = list(p.config.parent.glob('.yrn-*/settings'))
                    if conflict in ('second-edit', 'published-edit'):
                        self.assertEqual(len(saved), 1)
                        self.assertIn(str(saved[0]), str(failure.exception))
                        self.assertEqual(saved[0].read_bytes(), first if conflict == 'published-edit' else later)
                    else:
                        self.assertEqual(saved, [])

    def test_interrupted_selector_removal_preserves_edits(self):
        p = self.greeter
        self.invoke(p)
        changed = b'[Theme]\nCurrent=custom\n'
        original = login.rename

        def race(src, dest, *, exchange=False):
            if src == p.config:
                src.write_bytes(changed)
                original(src, dest)
                raise KeyboardInterrupt
            original(src, dest, exchange=exchange)

        with patch.object(login, 'rename', race), self.assertRaises(KeyboardInterrupt):
            self.invoke(p, 'restore')
        self.assertEqual(p.config.read_bytes(), changed)
        self.assertTrue(p.backup.is_file() and p.theme.is_dir())

    def test_restore_keeps_reselected_theme_and_backup(self):
        original = login.rename
        for p in (self.greeter, self.splash):
            for moment in (p.config, p.theme):
                with self.subTest(config=p.config, moment=moment):
                    self.invoke(p)
                    backup = p.backup.read_bytes()
                    theme = p.theme.stat()
                    edit = self.home/'editor-save'
                    edited = p.config.read_bytes() + b'# concurrent edit\n'
                    edit.write_bytes(edited)
                    edit.chmod(stat.S_IMODE(p.config.stat().st_mode))
                    saved = edit.stat()

                    def race(src, dest, *, exchange=False):
                        original(src, dest, exchange=exchange)
                        if src == moment:
                            edit.replace(p.config)

                    with patch.object(login, 'rename', race), self.assertRaisesRegex(
                            RuntimeError, 'selector reappeared|still selected'):
                        self.invoke(p, 'restore')
                    self.assertTrue(os.path.samestat(p.config.stat(), saved))
                    self.assertEqual(p.config.read_bytes(), edited)
                    self.assertTrue(os.path.samestat(p.theme.stat(), theme))
                    self.assertEqual(p.backup.read_bytes(), backup)
                    self.assertFalse(list(p.theme.parent.glob('.yrn-*')))
                    # Once the editor's selection is cleared, restore can finish.
                    p.config.unlink()
                    self.invoke(p, 'restore')
                    self.assertFalse(p.theme.exists() or p.backup.exists())

    def test_interrupted_theme_removal_keeps_package_for_retry(self):
        p = self.greeter
        self.invoke(p)
        original = login.rename
        theme = p.theme.stat()

        def interrupt(src, dest, *, exchange=False):
            original(src, dest, exchange=exchange)
            if src == p.theme:
                raise KeyboardInterrupt

        with patch.object(login, 'rename', interrupt), self.assertRaises(KeyboardInterrupt):
            self.invoke(p, 'restore')
        self.assertTrue(os.path.samestat(p.theme.stat(), theme))
        self.assertTrue(p.backup.is_file())
        self.assertFalse(p.config.exists())
        self.invoke(p, 'restore')
        self.assertFalse(p.theme.exists() or p.backup.exists())

    def test_second_save_during_selector_removal_keeps_both_edits(self):
        p = self.greeter
        self.invoke(p)
        original = login.rename
        first = b'[Theme]\nCurrent=first\n'
        second = login.SELECTOR + b'# second save\n'

        def race(src, dest, *, exchange=False):
            if src == p.config:
                src.write_bytes(first)
                original(src, dest)
                src.write_bytes(second)
                raise KeyboardInterrupt
            original(src, dest, exchange=exchange)

        with patch.object(login, 'rename', race), self.assertRaises(login.SettingsConflict) as failure:
            self.invoke(p, 'restore')
        saved, = p.config.parent.glob('.yrn-*/settings')
        self.assertIn(str(saved), str(failure.exception))
        self.assertEqual(saved.read_bytes(), first)
        self.assertEqual(p.config.read_bytes(), second)
        self.assertTrue(p.backup.is_file() and p.theme.is_dir())

    def test_refuse_upgrade_and_wrong_profile(self):
        p = self.splash
        self.invoke(p)
        (self.source/'Dial.qml').write_text('updated')
        with self.assertRaises(RuntimeError):
            self.invoke(p)
        other = self.home/'elsewhere'
        other.mkdir()
        with patch.dict(os.environ, XDG_CONFIG_HOME=str(other)), self.assertRaises(RuntimeError):
            self.invoke(login.Paths.splash(), 'restore')
        self.invoke(p, 'verify')
        self.invoke(p, 'restore')

    def test_identical_racing_selector_is_not_ours(self):
        original = login.rename
        for p in (self.greeter, self.splash):
            other = {}
            def race(src, dest, *, exchange=False):
                if dest == p.config:
                    shutil.copyfile(src, p.config)
                    p.config.chmod(stat.S_IMODE(src.stat().st_mode))
                    other.update(login.snapshot(p.config))
                original(src, dest, exchange=exchange)
            with patch.object(login, 'rename', race), self.assertRaises(RuntimeError):
                self.invoke(p)
            for step in ('restore', 'verify'):
                with self.assertRaises(RuntimeError):
                    self.invoke(p, step)
            self.assertEqual(login.snapshot(p.config), other)
            self.assertTrue(p.backup.is_file() and p.theme.is_dir())

    def test_concurrent_update_before_selector_publication(self):
        p = self.splash
        before = '[KSplash]\nTheme=original\nEngine=Other\n'
        other = '[KSplash]\nTheme=original\nEngine=KSplashQML\nOtherSetting=yes\n'
        p.config.write_text(before)
        original = login.publish
        def race(*args):
            original(*args)
            p.config.write_text(other)
        with patch.object(login, 'publish', race), self.assertRaisesRegex(RuntimeError, 'Concurrent'):
            self.invoke(p)
        self.assertEqual(p.config.read_text(), other)
        self.assertTrue(p.backup.is_file() and p.theme.is_dir())
        with self.assertRaises(RuntimeError):
            self.invoke(p, 'restore')
        self.assertEqual(p.config.read_text(), other)
        p.config.write_text(before)
        self.invoke(p, 'restore')

    def test_missing_backup_with_remaining_theme_or_selector(self):
        for p in (self.greeter, self.splash):
            self.invoke(p, 'restore')
            self.invoke(p)
            selector = login.snapshot(p.config)
            p.backup.unlink()
            with self.assertRaisesRegex(RuntimeError, 'Missing backup'):
                self.invoke(p, 'restore')
            self.assertEqual(login.snapshot(p.config), selector)
            self.assertTrue(p.theme.is_dir())
            p.backup.parent.rmdir()
            other = p.theme.rename(self.home/'moved')
            with self.assertRaisesRegex(RuntimeError, 'Missing backup'):
                self.invoke(p, 'restore')
            self.assertEqual(login.snapshot(p.config), selector)
            other.rename(p.theme)
            p.config.unlink()
            with self.assertRaisesRegex(RuntimeError, 'Missing backup'):
                self.invoke(p, 'restore')
            self.assertTrue(p.theme.is_dir())

    def test_missing_theme_parent_allows_deselection(self):
        for p in (self.greeter, self.splash):
            if not p.system:
                p.config.write_text('[KSplash]\nTheme=breeze\n')
            before = login.snapshot(p.config)
            self.invoke(p)
            p.theme.parent.rename(self.home/('gone-'+p.theme.name))
            self.invoke(p, 'restore')
            self.assertEqual(login.snapshot(p.config), before)
            self.assertFalse(p.theme.parent.exists() or p.backup.exists())

    def test_missing_system_directory_preflight(self):
        p = self.greeter
        p.config.parent.rename(self.home/'sddm')
        with self.assertRaisesRegex(RuntimeError, 'directory must exist'):
            self.invoke(p)
        self.assertFalse(p.theme.exists() or p.backup.parent.exists() or p.config.parent.exists())

    def test_corrupt_pngs_rejected_before_publication(self):
        valid = sample_png()
        for broken in (b'', valid[:8]+valid[-12:], valid[:16]+b'\x01'+valid[17:],
                       sample_png(b'bad zlib'), sample_png(zlib.compress(b'')),
                       sample_png(zlib.compress(b'\x05rgba')), sample_png(zlib.compress(b'\x00rgbaextra'))):
            self.png.write_bytes(broken)
            with self.assertRaisesRegex(RuntimeError, 'Invalid PNG'):
                self.invoke(self.greeter)
            self.assertFalse(self.greeter.theme.exists() or self.greeter.config.exists()
                             or self.greeter.backup.exists())

    def test_corrupt_record_and_replaced_package(self):
        for p in (self.greeter, self.splash):
            self.invoke(p)
            selector = login.snapshot(p.config)
            original = p.backup.read_bytes()
            backup = json.loads(original)
            backup['before'] = login.image(b'other', 0o600)
            p.backup.chmod(0o600)
            p.backup.write_text(json.dumps(backup))
            p.backup.chmod(0o400)
            with self.assertRaisesRegex(RuntimeError, 'Damaged'):
                self.invoke(p, 'restore')
            self.assertEqual(login.snapshot(p.config), selector)
            p.backup.chmod(0o600)
            p.backup.write_bytes(original)
            p.backup.chmod(0o400)
            previous = p.theme.rename(self.home/'managed')
            shutil.copytree(previous, p.theme)
            with self.assertRaises(RuntimeError):
                self.invoke(p, 'restore')
            self.assertTrue(p.backup.exists() and p.theme.is_dir())
            p.theme.rename(self.home/('other-'+p.theme.name))
            previous.rename(p.theme)
            self.invoke(p, 'restore')

    def test_incomplete_art_and_untrusted_system_paths(self):
        p = self.greeter
        p.theme.parent.chmod(0o775)
        with self.assertRaises(RuntimeError):
            self.invoke(p)
        p.theme.parent.chmod(0o755)
        (self.source/'Dial.qml').write_text('Image { source: "assets/missing.png" }')
        for paths in (self.greeter, self.splash):
            with self.assertRaisesRegex(RuntimeError, 'Missing artwork'):
                self.invoke(paths)
            self.assertFalse(paths.theme.exists() or paths.config.exists() or paths.backup.exists())


if __name__ == '__main__':
    unittest.main()
