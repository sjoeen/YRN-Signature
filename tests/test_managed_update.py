"""Check atomic publication using real files and deterministic competing writes."""
from pathlib import Path
import errno
import os
import stat
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import managed_update


class ManagedUpdate(unittest.TestCase):
    old = b'old data'
    new = b'new data'
    edit = b'my edits'

    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.dest = self.root / 'installed/main.qml'
        self.draft = self.root / 'stage/main.qml'
        for path, data in ((self.dest, self.old), (self.draft, self.new)):
            path.parent.mkdir()
            path.write_bytes(data)
            path.chmod(0o600)
        self.expected = self.dest.stat()

    def publish(self):
        managed_update.replace_checked(self.draft, self.dest, self.old, self.new, self.expected)

    def assert_original(self):
        self.assertTrue(os.path.samestat(self.expected, self.dest.lstat()))
        self.assertEqual(self.dest.read_bytes(), self.old)

    def assert_recovery(self, data, error):
        # The caller deletes the staging directory even on a conflict.
        saved, = self.dest.parent.glob('.yrn-conflict-*/main.qml')
        self.assertEqual(saved.read_bytes(), data)
        self.assertIn(str(saved.parent), str(error))

    def test_success_installs_draft_and_keeps_open_reader_on_original(self):
        staged = self.draft.stat()
        with self.dest.open('rb') as reader:
            self.publish()
            self.assertEqual(reader.read(), self.old)
        self.assertTrue(os.path.samestat(staged, self.dest.lstat()))
        self.assertEqual(self.dest.read_bytes(), self.new)
        self.assertFalse(self.draft.exists())

    def test_exchange_failure_never_falls_back_to_overwrite(self):
        unsupported = OSError(errno.EOPNOTSUPP, 'exchange unavailable')
        with patch.object(managed_update, 'exchange', side_effect=unsupported):
            with self.assertRaises(OSError):
                self.publish()
        self.assert_original()

    def test_interruption_just_after_exchange_restores_displaced_file(self):
        exchange = managed_update.exchange
        for data in (self.old, self.edit):
            with self.subTest(data=data):
                def interrupt(a, b):
                    if swap.call_count == 1:
                        b.write_bytes(data)
                    exchange(a, b)
                    if swap.call_count == 1:
                        raise KeyboardInterrupt

                with patch.object(managed_update, 'exchange', side_effect=interrupt) as swap:
                    with self.assertRaises(KeyboardInterrupt):
                        self.publish()
                self.assertTrue(os.path.samestat(self.expected, self.dest.lstat()))
                self.assertEqual(self.dest.read_bytes(), data)
                self.assertEqual(self.draft.read_bytes(), self.new)

    def test_edit_after_publication_survives_interruption(self):
        exchange = managed_update.exchange

        def interrupt(a, b):
            exchange(a, b)
            b.write_bytes(self.edit)
            raise KeyboardInterrupt

        with patch.object(managed_update, 'exchange', side_effect=interrupt):
            with self.assertRaises(RuntimeError) as raised:
                self.publish()
        self.assertEqual(self.dest.read_bytes(), self.edit)
        self.assert_recovery(self.old, raised.exception)

    def test_second_edit_during_compensating_exchange_is_saved(self):
        exchange = managed_update.exchange
        later = b'my second edit'

        def interleave(a, b):
            b.write_bytes(self.edit if swap.call_count == 1 else later)
            exchange(a, b)

        with patch.object(managed_update, 'exchange', side_effect=interleave) as swap:
            with self.assertRaises(RuntimeError) as raised:
                self.publish()
        self.assertEqual(self.dest.read_bytes(), self.edit)
        self.assert_recovery(later, raised.exception)

    def test_exchange_returning_without_swapping_is_not_success(self):
        with patch.object(managed_update, 'exchange', return_value=None) as exchange:
            with self.assertRaises(RuntimeError):
                self.publish()
        exchange.assert_called()
        self.assert_original()

    def test_draft_alias_must_not_unlink_the_destination(self):
        with self.assertRaises(RuntimeError):
            managed_update.replace_checked(self.dest, self.dest, self.old, self.old, self.expected)
        self.assert_original()

    def test_changed_files_rejected_before_exchange(self):
        for path in (self.draft, self.dest):
            with self.subTest(path=path):
                path.write_bytes(self.edit)
                with patch.object(managed_update, 'exchange') as exchange:
                    with self.assertRaises(RuntimeError):
                        self.publish()
                exchange.assert_not_called()
                self.assertEqual(path.read_bytes(), self.edit)
                path.write_bytes(self.new if path == self.draft else self.old)

    def test_unexpected_owner_rejected_before_exchange(self):
        # Vary the expected owner without needing privileges to chown a file.
        fields = list(self.expected)
        fields[stat.ST_UID] += 1
        self.expected = os.stat_result(fields)
        with patch.object(managed_update, 'exchange') as exchange:
            with self.assertRaises(RuntimeError):
                self.publish()
        exchange.assert_not_called()
        self.assert_original()

    def race(self, change):
        # Run the writer after validation, immediately before the kernel swap.
        # A second exchange can then restore the displaced file.
        exchange = managed_update.exchange

        def interleave(a, b):
            if swap.call_count == 1:
                change()
            exchange(a, b)

        with patch.object(managed_update, 'exchange', side_effect=interleave) as swap:
            with self.assertRaises(RuntimeError) as raised:
                self.publish()
        swap.assert_called()
        return raised.exception

    def test_in_place_edit_at_exchange_is_restored(self):
        self.race(lambda: self.dest.write_bytes(self.edit))
        self.assertEqual(self.dest.read_bytes(), self.edit)
        self.assertTrue(os.path.samestat(self.expected, self.dest.lstat()))

    def test_new_inode_with_identical_bytes_at_exchange_is_restored(self):
        replacement = self.root / 'editor-save'
        replacement.write_bytes(self.old)
        replacement.chmod(0o600)
        saved = replacement.stat()
        self.race(lambda: replacement.replace(self.dest))
        self.assertTrue(os.path.samestat(saved, self.dest.lstat()))
        self.assertEqual(self.dest.read_bytes(), self.old)

    def test_permission_change_at_exchange_is_restored(self):
        self.race(lambda: self.dest.chmod(0o400))
        self.assert_original()
        self.assertEqual(self.dest.stat().st_mode & 0o777, 0o400)

    def test_changed_draft_at_exchange_preserves_the_original(self):
        error = self.race(lambda: self.draft.write_bytes(self.edit))
        self.assertEqual(self.dest.read_bytes(), self.edit)
        self.assert_recovery(self.old, error)

    def test_failed_restore_saves_displaced_edit_outside_stage(self):
        exchange = managed_update.exchange

        def conflict(a, b):
            if swap.call_count == 1:
                self.dest.write_bytes(self.edit)
                exchange(a, b)
            else:
                raise OSError(errno.EIO, 'restore failed')

        with patch.object(managed_update, 'exchange', side_effect=conflict) as swap:
            with self.assertRaises(RuntimeError) as raised:
                self.publish()
        self.assert_recovery(self.edit, raised.exception)


if __name__ == '__main__':
    unittest.main()
