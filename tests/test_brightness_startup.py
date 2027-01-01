"""Exercise brightness hotkeys and upgrades in a disposable profile, with no live D-Bus calls."""
import configparser
import json
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path('tools').resolve()))
import quiet_levels as q


class BrightnessStartup(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.root = root
        state = root/'state'
        entry = root/'applications'/q.APP
        state.mkdir()
        entry.parent.mkdir()
        self.enterContext(patch.multiple(q, STATE=state, ENTRY=entry, BACKUP=state/'before.json',
                                         CONFIG=root/'config'))
        self.before = json.dumps(dict(steps=q.STEPS, volume='true')).encode()
        q.BACKUP.write_bytes(self.before)
        q.ENTRY.write_text(q.LEGACY_BODY)
        self.previous = state/'before-wait.desktop'
        self.api = Mock()
        self.api.shortcutKeys.return_value = []
        for name, value in (('verify_service', None), ('get_audio', 'false'), ('set_audio', None),
                            ('matches', True), ('saved', True), ('refresh', None), ('assign', None)):
            self.enterContext(patch.object(q, name, return_value=value))

    def test_actions(self):
        # Replace only the executable paths. The shell receives each generated
        # command verbatim, so a failed wait must prevent the brightness call.
        fake = self.root/'gdbus'
        fake.write_text("""#!/bin/sh
echo "$@" >> "$LOG"
if [ "$1" = wait ]; then exit "$READY"; fi
exit "$RESULT"
""")
        fake.chmod(0o700)
        log = self.root/'log'
        actions = configparser.ConfigParser(interpolation=None)
        actions.read_string(q.BODY)
        for step, (_, target, shortcut) in enumerate(q.STEPS):
            action = actions['Desktop Action '+target]
            self.assertEqual(action['X-KDE-Shortcuts'], shortcut)
            cmd = shlex.split(action['Exec'])
            self.assertEqual(cmd[:2], ['/bin/sh', '-c'])
            self.assertEqual(len(cmd), 3)
            cmd[2] = cmd[2].replace('/usr/bin/gdbus', shlex.quote(str(fake)))
            wait = f'wait --session --timeout=2 {q.SERVICE}'
            call = (f'call --session --dest {q.SERVICE} --object-path {q.OBJECT} '
                    f'--method {q.SERVICE}.AdjustBrightnessStep {step} 1')
            for ready, result in ((0, 0), (1, 0), (0, 1)):
                log.write_text('')
                env = dict(LOG=str(log), READY=str(ready), RESULT=str(result),
                           DBUS_SESSION_BUS_ADDRESS='unix:path=/nonexistent')
                run = subprocess.run(cmd, env=env, timeout=5)
                self.assertEqual(run.returncode, ready or result)
                self.assertEqual(log.read_text().splitlines(), [wait] if ready else [wait, call])

    def test_upgrade_preserves_assignments_and_backup(self):
        q.apply(self.api)
        q.apply(self.api)
        self.assertEqual(q.ENTRY.read_text(), q.BODY)
        self.assertEqual(self.previous.read_text(), q.LEGACY_BODY)
        self.assertEqual(self.previous.stat().st_mode & 0o777, 0o600)
        self.assertEqual(q.BACKUP.read_bytes(), self.before)
        q.refresh.assert_called_once()
        q.assign.assert_not_called()
        q.set_audio.assert_not_called()

    def test_rollback_on_update_failure(self):
        for fail in ('refresh', 'wait_for'):
            with self.subTest(fail=fail):
                with patch.object(q, fail, side_effect=[RuntimeError('simulated'), None]):
                    with self.assertRaisesRegex(RuntimeError, 'simulated'):
                        q.apply(self.api)
                self.assertEqual(q.ENTRY.read_text(), q.LEGACY_BODY)
                self.assertEqual(q.BACKUP.read_bytes(), self.before)
        q.assign.assert_not_called()
        q.set_audio.assert_not_called()

    def test_user_edits_never_replaced(self):
        altered = q.LEGACY_BODY + '# customized\n'
        q.ENTRY.write_text(altered)
        for op in (q.apply, q.restore):
            with self.assertRaisesRegex(RuntimeError, 'edited launcher'):
                op(self.api)
        self.assertEqual(q.ENTRY.read_text(), altered)
        q.ENTRY.write_text(q.LEGACY_BODY)
        q.matches.return_value = False
        with self.assertRaisesRegex(RuntimeError, 'Existing backup'):
            q.apply(self.api)
        q.matches.return_value = True
        self.api.shortcutKeys.return_value = [([1],)]
        with self.assertRaisesRegex(RuntimeError, 'customized'):
            q.apply(self.api)
        self.api.shortcutKeys.return_value = []
        self.previous.symlink_to(q.BACKUP)
        with self.assertRaisesRegex(RuntimeError, 'Unexpected brightness launcher backup'):
            q.apply(self.api)
        self.assertEqual(q.BACKUP.read_bytes(), self.before)
        self.assertEqual(q.ENTRY.read_text(), q.LEGACY_BODY)
        q.refresh.assert_not_called()
        q.assign.assert_not_called()
        q.set_audio.assert_not_called()

    def test_user_edit_during_failed_upgrade(self):
        def edit():
            q.ENTRY.write_text('# personal\n')
            raise RuntimeError('simulated')
        q.refresh.side_effect = edit
        with self.assertRaisesRegex(RuntimeError, 'edited launcher'):
            q.apply(self.api)
        self.assertEqual(q.ENTRY.read_text(), '# personal\n')
        self.assertEqual(q.BACKUP.read_bytes(), self.before)

    def test_restore_accepts_both_managed_versions(self):
        self.api.getGlobalShortcutsByKey.return_value = []
        for body in (q.LEGACY_BODY, q.BODY):
            q.ENTRY.write_text(body)
            q.BACKUP.write_bytes(self.before)
            q.restore(self.api)
            self.assertFalse(q.ENTRY.exists())
            self.assertFalse(q.BACKUP.exists())
            q.set_audio.assert_called_with('true')

    def test_fresh_apply_keeps_shortcuts_and_original_backup(self):
        q.ENTRY.unlink()
        q.BACKUP.unlink()
        self.api.allActionsForComponent.return_value = []
        q.get_audio.return_value = 'true'
        q.apply(self.api)
        self.assertEqual(q.ENTRY.read_text(), q.BODY)
        self.assertEqual(q.read_backup(), 'true')
        self.assertFalse(self.previous.exists())
        self.assertEqual(q.assign.call_count, len(q.STEPS))
        q.set_audio.assert_called_once_with('false')


if __name__ == '__main__':
    unittest.main(argv=[sys.argv[0]], verbosity=2)
