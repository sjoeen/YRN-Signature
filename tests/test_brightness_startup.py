"""Exercise brightness hotkeys and upgrades in a disposable profile, with no live D-Bus calls."""
import configparser
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path('tools').resolve()))
import quiet_levels as q


class Profile(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.root = root
        state = root/'state'
        entry = root/'applications'/q.APP
        state.mkdir()
        entry.parent.mkdir()
        self.enterContext(patch.multiple(q, STATE=state, ENTRY=entry, BACKUP=state/'before.json',
                                         CONFIG=root/'config'))
        self.api = Mock()
        self.api.shortcutKeys.return_value = []
        self.api.allActionsForComponent.return_value = []
        self.api.getGlobalShortcutsByKey.return_value = []
        for name, value in (('verify_service', None), ('matches', True), ('saved', True),
                            ('refresh', None), ('assign', None)):
            self.enterContext(patch.object(q, name, return_value=value))


class BrightnessStartup(Profile):
    def setUp(self):
        super().setUp()
        self.before = json.dumps(dict(steps=q.STEPS, volume='true')).encode()
        q.BACKUP.write_bytes(self.before)
        q.ENTRY.write_text(q.LEGACY_BODY)
        self.previous = q.STATE/'before-wait.desktop'
        self.enterContext(patch.object(q, 'get_audio', return_value='false'))
        self.enterContext(patch.object(q, 'set_audio'))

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
        q.ENTRY.chmod(0o640)
        q.apply(self.api)
        q.apply(self.api)
        self.assertEqual(q.ENTRY.read_text(), q.BODY)
        self.assertEqual(q.ENTRY.stat().st_mode & 0o777, 0o640)
        self.assertEqual(self.previous.read_text(), q.LEGACY_BODY)
        self.assertEqual(self.previous.stat().st_mode & 0o777, 0o600)
        self.assertEqual(q.BACKUP.read_bytes(), self.before)
        q.refresh.assert_called_once()
        q.assign.assert_not_called()
        q.set_audio.assert_not_called()

    def test_rollback_on_update_failure(self):
        q.ENTRY.chmod(0o640)
        for fail in ('refresh', 'wait_for'):
            with self.subTest(fail=fail):
                with patch.object(q, fail, side_effect=[RuntimeError('simulated'), None]):
                    with self.assertRaisesRegex(RuntimeError, 'simulated'):
                        q.apply(self.api)
                self.assertEqual(q.ENTRY.read_text(), q.LEGACY_BODY)
                self.assertEqual(q.ENTRY.stat().st_mode & 0o777, 0o640)
                self.assertEqual(q.BACKUP.read_bytes(), self.before)
                self.assertFalse((q.STATE/'.refresh-pending').exists())
        q.assign.assert_not_called()
        q.set_audio.assert_not_called()

    def test_retry_refreshes_an_interrupted_launcher_publication_once(self):
        unlink = Path.unlink

        def interrupt(path, *args, **kwargs):
            unlink(path, *args, **kwargs)
            if path.name == 'launcher':
                # The swap committed, but replace_launcher has not returned.
                raise KeyboardInterrupt()

        with patch.object(Path, 'unlink', interrupt), self.assertRaises(KeyboardInterrupt):
            q.apply(self.api)
        self.assertEqual(q.ENTRY.read_text(), q.BODY)
        q.refresh.assert_not_called()
        published = q.ENTRY.stat()
        with patch.object(q, 'refresh', side_effect=KeyboardInterrupt()), self.assertRaises(KeyboardInterrupt):
            q.apply(self.api)
        q.apply(self.api)
        q.apply(self.api)
        q.refresh.assert_called_once()
        self.assertTrue(os.path.samestat(published, q.ENTRY.stat()))
        self.assertEqual(q.BACKUP.read_bytes(), self.before)
        self.assertEqual(self.previous.read_text(), q.LEGACY_BODY)
        self.assertEqual(self.previous.stat().st_nlink, 1)
        q.assign.assert_not_called()
        q.set_audio.assert_not_called()

    def test_unrelated_pending_file_is_left_alone(self):
        marker = q.STATE/'.refresh-pending'
        marker.write_text('unrelated')
        with self.assertRaisesRegex(RuntimeError, 'pending'):
            q.apply(self.api)
        self.assertEqual(marker.read_text(), 'unrelated')
        self.assertEqual(q.ENTRY.read_text(), q.LEGACY_BODY)
        self.assertEqual(q.BACKUP.read_bytes(), self.before)
        q.refresh.assert_not_called()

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

    def test_editor_save_at_upgrade_or_rollback_exchange_survives(self):
        import managed_update
        exchange = managed_update.exchange
        for rollback in (False, True):
            with self.subTest(rollback=rollback):
                q.ENTRY.write_text(q.LEGACY_BODY)
                editor = self.root/'editor-save'
                edit = (q.BODY if rollback else q.LEGACY_BODY) + '# my changes\n'
                editor.write_text(edit)
                edited = editor.stat()

                def race(draft, dest):
                    # Save after validation, just before the first or second swap.
                    if swap.call_count == (2 if rollback else 1):
                        os.replace(editor, dest)
                    exchange(draft, dest)

                q.refresh.side_effect = RuntimeError('refresh failed') if rollback else None
                with patch.object(managed_update, 'exchange', side_effect=race) as swap:
                    with self.assertRaisesRegex(RuntimeError, 'changed during update'):
                        q.apply(self.api)
                self.assertTrue(os.path.samestat(edited, q.ENTRY.lstat()))
                self.assertEqual(q.ENTRY.read_text(), edit)
                self.assertEqual(self.previous.read_text(), q.LEGACY_BODY)
                self.assertEqual(q.BACKUP.read_bytes(), self.before)
        q.assign.assert_not_called()
        q.set_audio.assert_not_called()

    def test_rollback_cannot_replace_identical_editor_save(self):
        editor = self.root/'editor-save'
        editor.write_text(q.BODY)
        edited = editor.stat()

        def fail():
            os.replace(editor, q.ENTRY)
            raise RuntimeError('refresh failed')

        q.refresh.side_effect = fail
        with self.assertRaisesRegex(RuntimeError, 'changed before update'):
            q.apply(self.api)
        self.assertTrue(os.path.samestat(edited, q.ENTRY.lstat()))
        self.assertEqual(q.ENTRY.read_text(), q.BODY)
        self.assertEqual(q.BACKUP.read_bytes(), self.before)

    def test_restore_accepts_both_managed_versions(self):
        for body in (q.LEGACY_BODY, q.BODY):
            q.ENTRY.write_text(body)
            q.BACKUP.write_bytes(self.before)
            q.restore(self.api)
            self.assertFalse(q.ENTRY.exists())
            self.assertFalse(q.BACKUP.exists())
            q.set_audio.assert_called_with('true', local=False)

    def test_restore_preserves_saves_during_shortcut_checks(self):
        for body in (q.LEGACY_BODY, q.BODY):
            for path in (q.ENTRY, q.BACKUP):
                with self.subTest(legacy=body == q.LEGACY_BODY, path=path):
                    q.ENTRY.write_text(body)
                    q.BACKUP.write_bytes(self.before)
                    edited = self.root/'editor-save'
                    changed = (body + '# personal\n').encode() if path == q.ENTRY else self.before + b'\n'
                    edited.write_bytes(changed)
                    saved = edited.stat()

                    def save(*args):
                        if edited.exists():
                            edited.replace(path)
                        return []

                    self.api.getGlobalShortcutsByKey.side_effect = save
                    with self.assertRaises(RuntimeError):
                        q.restore(self.api)
                    self.assertTrue(os.path.samestat(path.stat(), saved))
                    self.assertEqual(q.ENTRY.read_bytes(), changed if path == q.ENTRY else body.encode())
                    self.assertEqual(q.BACKUP.read_bytes(), changed if path == q.BACKUP else self.before)
                    q.refresh.assert_not_called()
                    q.assign.assert_not_called()
                    q.set_audio.assert_not_called()

    def test_restore_checks_displaced_files_and_can_retry(self):
        rename = Path.rename
        for path in (q.ENTRY, q.BACKUP):
            for interrupt in (False, True):
                with self.subTest(path=path, interrupt=interrupt):
                    q.BACKUP.write_bytes(self.before)
                    q.ENTRY.write_text(q.BODY)
                    original = path.read_bytes()
                    edited = self.root/'editor-save'
                    # Even a save with identical bytes belongs to another writer.
                    edited.write_bytes(original)
                    saved = edited.stat()

                    def race(src, dest):
                        if src != path:
                            return rename(src, dest)
                        edited.replace(path)
                        rename(src, dest)
                        if interrupt:
                            raise KeyboardInterrupt

                    with (patch.object(Path, 'rename', race),
                          self.assertRaises(KeyboardInterrupt if interrupt else RuntimeError)):
                        q.restore(self.api)
                    self.assertTrue(os.path.samestat(path.stat(), saved))
                    self.assertEqual(path.read_bytes(), original)
                    self.assertEqual(q.BACKUP.read_bytes(), self.before)
                    q.restore(self.api)
                    self.assertFalse(q.ENTRY.exists() or q.BACKUP.exists())

    def test_restore_preserves_both_saves_during_removal(self):
        rename = Path.rename
        first, second = (q.BODY + '# first\n').encode(), (q.BODY + '# second\n').encode()

        def race(src, dest):
            if src == q.ENTRY:
                src.write_bytes(first)
                rename(src, dest)
                src.write_bytes(second)
                return
            return rename(src, dest)

        with patch.object(Path, 'rename', race), self.assertRaises(RuntimeError) as failure:
            q.restore(self.api)
        displaced, = q.ENTRY.parent.glob('*/' + q.ENTRY.name)
        self.assertIn(str(displaced), str(failure.exception))
        self.assertEqual(displaced.read_bytes(), first)
        self.assertEqual(q.ENTRY.read_bytes(), second)
        self.assertEqual(q.BACKUP.read_bytes(), self.before)
        q.refresh.assert_not_called()
        q.assign.assert_not_called()
        q.set_audio.assert_not_called()

    def test_recreated_launcher_stops_restore_before_reassigning_shortcuts(self):
        custom = q.BODY + '# restored by an editor\n'
        q.refresh.side_effect = lambda: q.ENTRY.write_text(custom)
        with self.assertRaises(RuntimeError):
            q.restore(self.api)
        self.assertEqual(q.ENTRY.read_text(), custom)
        self.assertEqual(q.BACKUP.read_bytes(), self.before)
        q.assign.assert_not_called()
        q.set_audio.assert_not_called()
        q.ENTRY.unlink()
        q.refresh.side_effect = None
        q.restore(self.api)
        self.assertFalse(q.BACKUP.exists())

    def test_restore_preserves_shortcut_edited_during_refresh(self):
        def edit():
            self.api.shortcutKeys.side_effect = lambda action: (
                [([q.code('Ctrl+F3')],)] if action[:2] == [q.APP, 'Up'] else [])

        q.refresh.side_effect = edit
        with self.assertRaisesRegex(RuntimeError, 'bindings changed'):
            q.restore(self.api)
        self.assertEqual(q.BACKUP.read_bytes(), self.before)
        self.api.unregister.assert_not_called()
        q.assign.assert_not_called()
        q.set_audio.assert_not_called()

    def test_restore_rechecks_each_action_before_unregistering(self):
        for _, target, key in q.STEPS:
            with self.subTest(target=target):
                q.ENTRY.write_text(q.BODY)
                q.BACKUP.write_bytes(self.before)
                self.api.unregister.reset_mock()
                q.set_audio.reset_mock()
                reads = 0

                def bindings(action):
                    nonlocal reads
                    if action[:2] != [q.APP, target]:
                        return []
                    # Both preflight checks pass. The action now has a user's key.
                    reads += 1
                    return [([q.code(key if reads <= 2 else 'Ctrl+F3')],)]

                self.api.shortcutKeys.side_effect = bindings
                with self.assertRaisesRegex(RuntimeError, 'bindings changed'):
                    q.restore(self.api)
                self.api.unregister.assert_not_called()
                q.set_audio.assert_not_called()
                self.assertEqual(q.BACKUP.read_bytes(), self.before)
                # Once the conflict is resolved, retry removes the managed key.
                self.api.shortcutKeys.side_effect = lambda action: (
                    [([q.code(key)],)] if action[:2] == [q.APP, target] else [])
                q.restore(self.api)
                self.api.unregister.assert_called_once_with(q.APP, target)
                self.assertFalse(q.BACKUP.exists())

    def test_interruption_after_launcher_removal_keeps_backup_for_retry(self):
        unlink = Path.unlink

        def interrupt(path, *args, **kwargs):
            unlink(path, *args, **kwargs)
            if path.name == q.ENTRY.name:
                raise KeyboardInterrupt

        with patch.object(Path, 'unlink', interrupt), self.assertRaises(KeyboardInterrupt):
            q.restore(self.api)
        self.assertFalse(q.ENTRY.exists())
        self.assertEqual(q.BACKUP.read_bytes(), self.before)
        q.refresh.assert_not_called()
        q.restore(self.api)
        q.refresh.assert_called_once()
        self.assertFalse(q.BACKUP.exists())

    def test_fresh_apply_keeps_shortcuts_and_original_backup(self):
        q.ENTRY.unlink()
        q.BACKUP.unlink()
        q.get_audio.return_value = 'true'
        q.apply(self.api)
        self.assertEqual(q.ENTRY.read_text(), q.BODY)
        self.assertEqual(q.read_backup()['volume'], 'true')
        self.assertFalse(self.previous.exists())
        self.assertEqual(q.assign.call_count, len(q.STEPS))
        q.set_audio.assert_called_once_with('false')


class VolumeRestore(Profile):
    """Use KDE's configuration tools in a disposable home with no session bus."""
    def setUp(self):
        super().setUp()
        self.user = q.CONFIG/'plasmaparc'
        self.vendor = self.root/'vendor'/'plasmaparc'
        self.user.parent.mkdir()
        self.vendor.parent.mkdir()
        self.enterContext(patch.dict(os.environ, clear=True, HOME=str(self.root), LANG='C.UTF-8',
                                     PATH='/usr/bin:/bin', XDG_CONFIG_HOME=str(q.CONFIG),
                                     XDG_CONFIG_DIRS=str(self.vendor.parent), XDG_RUNTIME_DIR=str(self.root),
                                     DBUS_SESSION_BUS_ADDRESS='unix:path=/nonexistent',
                                     DBUS_SYSTEM_BUS_ADDRESS='unix:path=/nonexistent'))

    def test_inherited_preference_follows_vendor_after_restore(self):
        for default in ('true', 'false', 'absent'):
            with self.subTest(default=default):
                self.user.write_text('[General]\nMuteOsd=true\n')
                if default == 'absent':
                    self.vendor.unlink(missing_ok=True)
                else:
                    self.vendor.write_text('[General]\nVolumeOsd='+default+'\n')
                q.apply(self.api)
                backup = q.BACKUP.read_bytes()
                self.assertEqual(q.read_backup()['local_volume'], 'absent')
                self.assertEqual(q.get_audio(), 'false')
                self.assertEqual(q.get_audio(local=True), 'absent' if default == 'false' else 'false')
                q.apply(self.api)
                self.assertEqual(backup, q.BACKUP.read_bytes())
                q.restore(self.api)
                self.assertEqual(self.user.read_text(), '[General]\nMuteOsd=true\n')
                self.assertEqual(q.get_audio(), default)
                self.vendor.write_text('[General]\nVolumeOsd=false\n')
                self.assertEqual(q.get_audio(), 'false')
                self.vendor.write_text('[General]\nVolumeOsd=true\n')
                self.assertEqual(q.get_audio(), 'true')

    def test_explicit_preference_and_old_backup(self):
        self.vendor.write_text('[General]\nVolumeOsd=true\n')
        self.user.write_text('[General]\nVolumeOsd=true\n')
        q.apply(self.api)
        self.assertEqual(q.read_backup()['local_volume'], 'true')
        q.restore(self.api)
        self.assertEqual(q.get_audio(local=True), 'true')
        self.vendor.write_text('[General]\nVolumeOsd=false\n')
        self.assertEqual(q.get_audio(), 'true')
        for value in ('true', 'false', 'absent'):
            with self.subTest(legacy=value):
                self.vendor.unlink(missing_ok=True)
                self.user.write_text('[General]\nVolumeOsd=false\n')
                q.ENTRY.write_text(q.LEGACY_BODY)
                q.BACKUP.write_text(json.dumps(dict(steps=q.STEPS, volume=value)))
                backup = q.BACKUP.read_bytes()
                q.apply(self.api)
                self.assertEqual(q.ENTRY.read_text(), q.BODY)
                self.assertEqual((q.STATE/'before-wait.desktop').read_text(), q.LEGACY_BODY)
                self.assertEqual(q.BACKUP.read_bytes(), backup)
                q.restore(self.api)
                self.assertEqual(q.get_audio(), value)

    def test_legacy_backup_preserves_later_expanded_volume(self):
        self.vendor.write_text('[General]\nVolumeOsd=true\n')
        os.environ['DEVICE_VOLUME_OSD'] = 'false'
        custom = '[General]\nVolumeOsd[$e]=$DEVICE_VOLUME_OSD\n'
        for value in ('true', 'absent'):
            with self.subTest(legacy=value):
                backup = json.dumps(dict(steps=q.STEPS, volume=value)).encode()
                q.BACKUP.write_bytes(backup)
                q.ENTRY.write_text(q.LEGACY_BODY)
                self.user.write_text(custom)
                # The expanded value looks identical to a managed setting.
                self.assertEqual(q.get_audio(), 'false')
                for op in (q.apply, q.restore):
                    with self.assertRaisesRegex(RuntimeError, 'VolumeOsd'):
                        op(self.api)
                    self.assertEqual(q.ENTRY.read_text(), q.LEGACY_BODY)
                    self.assertEqual(q.BACKUP.read_bytes(), backup)
                    self.assertEqual(self.user.read_text(), custom)
                q.refresh.assert_not_called()
                q.assign.assert_not_called()

    def test_legacy_volume_edit_during_restore(self):
        os.environ['DEVICE_VOLUME_OSD'] = 'false'
        custom = '[General]\nVolumeOsd[$e]=$DEVICE_VOLUME_OSD\n'
        self.user.write_text('[General]\nVolumeOsd=false\n')
        q.ENTRY.write_text(q.BODY)
        backup = json.dumps(dict(steps=q.STEPS, volume='true')).encode()
        q.BACKUP.write_bytes(backup)
        with patch.object(q, 'refresh', side_effect=lambda: self.user.write_text(custom)):
            with self.assertRaisesRegex(RuntimeError, 'VolumeOsd'):
                q.restore(self.api)
        self.assertEqual(q.BACKUP.read_bytes(), backup)
        self.assertEqual(self.user.read_text(), custom)

    def test_masked_preference_and_later_edits_are_preserved(self):
        self.vendor.write_text('[General]\nVolumeOsd=true\n')
        for key in ('VolumeOsd[$d]', 'VolumeOsd[$e]=true', 'VolumeOsd[nb]=true'):
            before = '[General]\n'+key+'\n'
            self.user.write_text(before)
            with self.assertRaisesRegex(RuntimeError, 'VolumeOsd'):
                q.apply(self.api)
            self.assertFalse(q.BACKUP.exists() or q.ENTRY.exists())
            self.assertEqual(self.user.read_text(), before)
        self.user.unlink()
        q.apply(self.api)
        managed = self.user.read_bytes()
        with patch.object(q, 'CONFIG', self.root/'other'):
            for action in (q.apply, q.restore):
                with self.assertRaisesRegex(RuntimeError, 'configuration path'):
                    action(self.api)
        self.assertTrue(q.BACKUP.exists() and q.ENTRY.exists())
        self.user.write_text('[General]\nVolumeOsd=true\n')
        with self.assertRaisesRegex(RuntimeError, 'Volume settings changed'):
            q.restore(self.api)
        self.assertTrue(q.BACKUP.exists() and q.ENTRY.exists())
        self.assertEqual(q.get_audio(local=True), 'true')
        self.user.write_bytes(managed)
        self.vendor.write_text('[General]\nVolumeOsd=false\n')
        q.restore(self.api)
        self.assertEqual(q.get_audio(local=True), 'absent')
        self.assertEqual(q.get_audio(), 'false')

    def test_edits_during_setup_and_restore(self):
        self.vendor.write_text('[General]\nVolumeOsd=true\n')
        def edit():
            self.user.write_text('[General]\nVolumeOsd=false\n')
            q.refresh.side_effect = None
        with patch.object(q, 'refresh', side_effect=edit):
            with self.assertRaisesRegex(RuntimeError, 'during setup'):
                q.apply(self.api)
        self.assertEqual(q.get_audio(local=True), 'false')
        self.assertFalse(q.BACKUP.exists() or q.ENTRY.exists())
        self.user.unlink()
        q.apply(self.api)
        with patch.object(q, 'refresh', side_effect=lambda: self.user.write_text('[General]\nVolumeOsd=true\n')):
            with self.assertRaisesRegex(RuntimeError, 'during restore'):
                q.restore(self.api)
        self.assertEqual(q.get_audio(local=True), 'true')
        self.assertTrue(q.BACKUP.exists())


if __name__ == '__main__':
    unittest.main(argv=[sys.argv[0]], verbosity=2)
