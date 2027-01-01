"""Offline package checks. The native DBus tests run separately inside private KDE."""
import json,os,sys,tempfile,configparser
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path('tools').resolve()))
with tempfile.TemporaryDirectory() as root:
    directory=Path(root)
    for name,folder in zip(('XDG_DATA_HOME','XDG_CONFIG_HOME','XDG_STATE_HOME'),('data','config','state')):
        os.environ[name]=str(directory/folder)
    import appearance as theme
    import managed_update,quiet_levels,swipe
    assert theme.DATA.parent==directory
    theme.STATE.mkdir(parents=True,exist_ok=True)
    assets=theme.files()
    assert assets['color-schemes/YRNOrbit.colors']==assets['plasma/desktoptheme/yrn-orbit/colors']
    cp=configparser.ConfigParser();cp.read_string(assets['color-schemes/YRNOrbit.colors'].decode())
    assert cp['Colors:View']['BackgroundNormal']=='23,21,33'
    assert cp['Colors:Window']['BackgroundNormal']=='33,28,48'
    for path in ('kwin/decorations/org.yrn.signature.glass','kwin/tabbox/yrn-glass-home','plasma/desktoptheme/yrn-orbit'):
        assert json.loads(assets[path+'/metadata.json'])['KPlugin']['Id']==Path(path).name
    assert assets['konsole/YRNGlass.profile'] and assets['konsole/YRNGlass.colorscheme']
    assert json.loads((swipe.SOURCE/'metadata.json').read_bytes())['KPlugin']['Id']==swipe.ID
    assert len(quiet_levels.STEPS)==4
    assert 'AdjustBrightnessStep' in quiet_levels.BODY
    print('PASS package IDs, palette, startup profiles, four brightness bindings')
    old={k:theme.MISSING for k in theme.TARGET}
    old.update({theme.PALETTE:'BreezeLight',theme.PLASMA:'kubuntu','portal':'prefer-light'})
    values=old.copy()
    def save(k,v):values[k]=v
    def fail(k,v):
        if v=='yrn-glass-home':raise RuntimeError('simulated KWin failure')
        save(k,v)
    def refuse(fn,what):
        try:fn()
        except RuntimeError as exc:assert what in str(exc),(what,exc)
        else:raise AssertionError(what)
    with patch.object(theme,'read',side_effect=values.get),patch.object(theme,'write',side_effect=save),patch.object(theme.time,'sleep'),patch.object(theme,'run',return_value='org.yrn.signature.glass'):
        with patch.object(theme,'write',side_effect=fail):
            refuse(theme.apply,'simulated')
        assert values==old and not theme.BACKUP.exists()
        theme.apply();theme.apply();theme.verify()
        assert values==theme.TARGET
        file=theme.DATA/'konsole/YRNGlass.profile'
        file.write_text('custom');refuse(theme.restore,'edited')
        assert file.read_text()=='custom'
        file.write_bytes(assets['konsole/YRNGlass.profile'])
        values[theme.PLASMA]='custom';refuse(theme.restore,'later preference')
        values[theme.PLASMA]='yrn-orbit'
        theme.restore();theme.restore()
        assert values==old and not theme.BACKUP.exists()
        print('PASS conflict protection, forced rollback, reapply and exact settings restoration')

        switcher=theme.DATA/theme.SWITCHER
        previous=b'// synthetic older managed QML\n'
        refuse(theme.update_switcher,'No managed')
        with patch.object(theme,'files',return_value={**assets,theme.SWITCHER:previous}):
            theme.apply()
        record=theme.BACKUP.read_bytes()
        def snapshots():
            return set(theme.STATE.glob('before-switcher-*'))
        def untouched():
            return {name:((theme.DATA/name).stat().st_ino,(theme.DATA/name).read_bytes())
                    for name in assets if name!=theme.SWITCHER}
        with (patch.object(theme,'run',side_effect=AssertionError('Unexpected session call')),
              patch.object(theme,'read',side_effect=AssertionError('Unexpected settings read')),
              patch.object(theme,'write',side_effect=AssertionError('Unexpected settings write'))):
            for path in (file,switcher):
                data=path.read_bytes()
                path.write_bytes(b'my version')
                refuse(theme.update_switcher,'edited')
                assert path.read_bytes()==b'my version' and theme.BACKUP.read_bytes()==record
                path.write_bytes(data)
            for path in (theme.BACKUP,switcher,switcher.parent):
                saved=path.rename(directory/'saved')
                path.symlink_to(saved)
                refuse(theme.update_switcher,'linked')
                assert path.is_symlink()
                path.unlink();saved.rename(path)
            for path in (theme.BACKUP,switcher):
                alias=directory/'alias'
                alias.hardlink_to(path)
                refuse(theme.update_switcher,'linked')
                alias.unlink()
            with patch.object(theme,'files',return_value={**assets,'konsole/YRNGlass.profile':b'new release'}):
                refuse(theme.update_switcher,'Other appearance')
            # A damaged source must fail even if it matches the installed file.
            for broken in (b'import QtQuick\nItem {',previous):
                with patch.object(theme,'files',return_value={**assets,theme.SWITCHER:broken}):
                    refuse(theme.update_switcher,'source does not match this release')
                assert switcher.read_bytes()==previous and theme.BACKUP.read_bytes()==record
            malformed=json.loads(record)
            del malformed['assets'][theme.SWITCHER]
            theme.BACKUP.write_text(json.dumps(malformed))
            refuse(theme.update_switcher,'Incomplete')
            theme.BACKUP.write_bytes(record)
            save_file=theme.save_file
            def backup_failure(path,data,mode):
                if path.name=='initial.json':raise RuntimeError('simulated backup failure')
                save_file(path,data,mode)
            with patch.object(theme,'save_file',side_effect=backup_failure):
                refuse(theme.update_switcher,'simulated backup failure')
            assert switcher.read_bytes()==previous and theme.BACKUP.read_bytes()==record
            assert not snapshots()
            others=untouched()

            # Check both published copies on disk before changing either file.
            sync=theme.sync_directory
            for damage in ('missing','corrupt','mode','original'):
                prior=snapshots()
                original_mode=switcher.stat().st_mode & 0o777
                def damage_copy(path):
                    sync(path)
                    if path!=theme.STATE:return
                    backup,=snapshots()-prior
                    if damage=='missing':(backup/'initial.json').unlink()
                    if damage=='mode':(backup/'main.qml').chmod(0o600)
                    if damage=='corrupt':
                        copy=backup/'main.qml'
                        copy.chmod(0o600);copy.write_bytes(b'bad');copy.chmod(0o400)
                    if damage=='original':switcher.chmod(0o400)
                with (patch.object(theme,'sync_directory',side_effect=damage_copy),
                      patch.object(managed_update,'replace_checked',
                                   side_effect=AssertionError('Replaced before backup validation'))):
                    refuse(theme.update_switcher,'during update')
                if damage=='original':
                    assert switcher.stat().st_mode & 0o777==0o400
                    switcher.chmod(original_mode)
                assert switcher.read_bytes()==previous and theme.BACKUP.read_bytes()==record

            # Both files must be backed up before even the first replacement.
            replace=managed_update.replace_checked
            def interrupted(source,dest,before,after,expected):
                if source.name=='new':
                    backup,=snapshots()-prior
                    assert (backup/'initial.json').read_bytes()==record
                    assert (backup/'main.qml').read_bytes()==previous
                    if dest==theme.BACKUP:
                        assert switcher.read_bytes()==assets[theme.SWITCHER]
                        if after_replace:replace(source,dest,before,after,expected)
                        raise RuntimeError('simulated interruption')
                else:
                    reverted.append(dest)
                replace(source,dest,before,after,expected)
            for after_replace in (False,True):
                prior=snapshots()
                reverted=[]
                with patch.object(managed_update,'replace_checked',side_effect=interrupted):
                    refuse(theme.update_switcher,'simulated interruption')
                assert reverted==([theme.BACKUP,switcher] if after_replace else [switcher])
                assert switcher.read_bytes()==previous and theme.BACKUP.read_bytes()==record
                assert set(switcher.parent.iterdir())=={switcher}

            # A signal can arrive after renameat2 completed but before the
            # helper unlinked the displaced file. Exercise both directions.
            exchange=managed_update.exchange
            for draft in ('new','old'):
                for target in (switcher,theme.BACKUP):
                    prior=snapshots()
                    signals=[]
                    def interrupt_exchange(source,dest):
                        exchange(source,dest)
                        if source.name==draft and dest==target and not signals:
                            signals.append(dest)
                            raise KeyboardInterrupt
                    def force_rollback(path):
                        sync(path)
                        if draft=='old' and path==theme.STATE and theme.BACKUP.read_bytes()!=record:
                            raise RuntimeError('trigger rollback')
                    with (patch.object(managed_update,'exchange',side_effect=interrupt_exchange),
                          patch.object(theme,'sync_directory',side_effect=force_rollback)):
                        if draft=='old':
                            refuse(theme.update_switcher,'trigger rollback')
                        else:
                            try:theme.update_switcher()
                            except KeyboardInterrupt:pass
                            else:raise AssertionError('Interruption ignored')
                    assert signals==[target]
                    backup,=snapshots()-prior
                    assert (backup/'initial.json').read_bytes()==record
                    assert (backup/'main.qml').read_bytes()==previous
                    assert switcher.read_bytes()==previous and theme.BACKUP.read_bytes()==record
                    theme.check_files(json.loads(record))
                    assert set(switcher.parent.iterdir())=={switcher}

            # Even if the metadata was removed, replaced by a user, or cannot
            # be synced during rollback, still restore and sync the QML.
            for failure in ('none','missing','replacement','sync'):
                events=[]
                def fail_after_publish(path):
                    if path not in (theme.STATE,switcher.parent):return sync(path)
                    events.append(path)
                    if len(events)==3:
                        if failure=='missing':theme.BACKUP.unlink()
                        if failure=='replacement':
                            mine=directory/'mine'
                            mine.write_bytes(theme.BACKUP.read_bytes())
                            mine.replace(theme.BACKUP)
                        raise RuntimeError('simulated final sync failure')
                    if len(events)==4 and failure=='sync':raise OSError('rollback sync failed')
                    sync(path)
                with patch.object(theme,'sync_directory',side_effect=fail_after_publish):
                    refuse(theme.update_switcher,'simulated final' if failure=='none' else 'Incomplete switcher')
                expected=[theme.STATE,switcher.parent,theme.STATE]
                if failure in ('none','sync'):expected.append(theme.STATE)
                assert events==expected+[switcher.parent],events
                assert switcher.read_bytes()==previous
                if failure=='missing':assert not theme.BACKUP.exists()
                elif failure=='replacement':assert theme.BACKUP.read_bytes()!=record
                else:assert theme.BACKUP.read_bytes()==record
                theme.BACKUP.write_bytes(record)

            prior=snapshots()
            theme.update_switcher()
            backup,=snapshots()-prior
            assert (backup/'initial.json').read_bytes()==record
            assert (backup/'main.qml').read_bytes()==previous
            assert switcher.read_bytes()==assets[theme.SWITCHER]
            expected=json.loads(record)
            expected['assets'][theme.SWITCHER]=theme.digest(assets[theme.SWITCHER])
            assert json.loads(theme.BACKUP.read_bytes())==expected
            written=(switcher.stat().st_ino,theme.BACKUP.stat().st_ino,snapshots())
            theme.update_switcher()
            assert written==(switcher.stat().st_ino,theme.BACKUP.stat().st_ino,snapshots())
            assert untouched()==others
        theme.apply();theme.verify();theme.restore()
        assert values==old and not theme.BACKUP.exists() and not switcher.exists()
        assert (backup/'initial.json').read_bytes()==record
        print('PASS managed switcher preflight, isolated backup, interrupted updates, no-op and restore')
