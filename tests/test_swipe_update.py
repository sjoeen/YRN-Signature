"""Exercise gesture upgrades against a temporary managed package without a session bus."""
import hashlib
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import swipe


class GestureUpdate(unittest.TestCase):
    def setUp(self):
        temp = self.enterContext(tempfile.TemporaryDirectory())
        home = Path(temp)
        self.state = home / '.local/state' / swipe.ID
        self.enterContext(patch.object(Path, 'home', return_value=home))
        self.enterContext(patch.dict(os.environ, XDG_STATE_HOME=str(self.state.parent)))
        self.key = self.enterContext(patch.object(swipe, 'get_key', return_value='true'))
        self.target = home / '.local/share/kwin/scripts' / swipe.ID
        self.enterContext(patch.object(swipe, 'TARGET', self.target))
        shutil.copytree(swipe.SOURCE, self.target)
        (self.target / swipe.MARKER).write_text(swipe.ID)
        self.path = self.target / swipe.MAIN
        self.before = b'original gesture QML'
        self.path.write_bytes(self.before)
        self.enterContext(patch.object(swipe, 'PREVIOUS_MAIN', hashlib.sha256(self.before).hexdigest()))

    def test_stage_once(self):
        swipe.update()
        self.assertTrue(swipe.same_package())
        swipe.update()
        backup, = self.state.iterdir()
        self.assertEqual(backup.read_bytes(), self.before)
        self.assertEqual(backup.stat().st_mode & 0o777, 0o400)

    def test_truncated_source(self):
        broken = self.state.parent / 'source'
        shutil.copytree(swipe.SOURCE, broken)
        (broken / swipe.MAIN).write_text('import QtQuick\nItem {')
        with patch.object(swipe, 'SOURCE', broken):
            with self.assertRaisesRegex(RuntimeError, 'source'):
                swipe.update()
            (broken / swipe.MAIN).write_bytes(self.before)
            with self.assertRaisesRegex(RuntimeError, 'source'):
                swipe.update()
        self.assertTrue(swipe.same_package(previous=True))
        self.assertFalse(self.state.exists())

    def test_preserve_modified_or_disabled(self):
        self.key.return_value = 'false'
        with self.assertRaises(RuntimeError):
            swipe.update()
        self.key.return_value = 'true'
        self.path.write_bytes(b'Edited')
        with self.assertRaises(RuntimeError):
            swipe.update()
        self.assertEqual(self.path.read_bytes(), b'Edited')
        self.assertFalse(self.state.exists())

    def test_link(self):
        original = self.path.rename(self.path.parents[3] / 'other')
        self.path.symlink_to(original)
        with self.assertRaises(RuntimeError):
            swipe.update()
        self.assertTrue(self.path.is_symlink())
        self.assertEqual(original.read_bytes(), self.before)

    def test_backup_failure(self):
        with patch.object(swipe, 'sync_dir', side_effect=OSError):
            with self.assertRaises(OSError):
                swipe.update()
        self.assertTrue(swipe.same_package(previous=True))

    def test_concurrent_change(self):
        def edit(_folder):
            self.path.write_bytes(b'Edited')
        with patch.object(swipe, 'sync_dir', side_effect=edit):
            with self.assertRaises(RuntimeError):
                swipe.update()
        self.assertEqual(self.path.read_bytes(), b'Edited')
        backup, = self.state.iterdir()
        self.assertEqual(backup.read_bytes(), self.before)

    def test_backup_not_published_on_write_failure(self):
        with patch.object(os, 'fsync', side_effect=OSError):
            with self.assertRaises(OSError):
                swipe.update()
        self.assertTrue(swipe.same_package(previous=True))
        self.assertFalse(list(self.state.iterdir()))

    def test_state_inside_package(self):
        with patch.dict(os.environ, XDG_STATE_HOME=str(self.target)):
            with self.assertRaises(RuntimeError):
                swipe.update()
        self.assertTrue(swipe.same_package(previous=True))

    def test_changed_permissions(self):
        with patch.object(swipe, 'sync_dir', side_effect=lambda _: self.path.chmod(0o400)):
            with self.assertRaises(RuntimeError):
                swipe.update()
        self.assertTrue(swipe.same_package(previous=True))
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o400)

    def test_changed_backup(self):
        def edit(state):
            backup, = state.iterdir()
            backup.unlink()
            backup.write_bytes(b'Changed backup')
            backup.chmod(0o400)
        with patch.object(swipe, 'sync_dir', side_effect=edit):
            with self.assertRaises(RuntimeError):
                swipe.update()
        self.assertTrue(swipe.same_package(previous=True))

    def test_install_sync_failure(self):
        with patch.object(swipe, 'sync_dir', side_effect=[None, OSError()]):
            with self.assertRaisesRegex(RuntimeError, 'installed but could not be synced'):
                swipe.update()
        self.assertTrue(swipe.same_package())
        backup, = self.state.iterdir()
        self.assertEqual(backup.read_bytes(), self.before)


if __name__ == '__main__':
    unittest.main()
