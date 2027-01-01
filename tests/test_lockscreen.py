"""Use KDE's actual configuration tools in a synthetic home, never a greeter."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from unittest.mock import patch

sys.path.insert(0, str(Path('tools').resolve()))
with tempfile.TemporaryDirectory() as tmp:
    home = Path(tmp)
    os.environ.clear()
    os.environ.update(HOME=tmp, PATH='/usr/bin:/bin', LANG='C.UTF-8',
                      XDG_CONFIG_HOME=str(home/'config'), XDG_CONFIG_DIRS=str(home/'vendor'),
                      XDG_DATA_HOME=str(home/'data # one'), XDG_STATE_HOME=str(home/'state'),
                      XDG_RUNTIME_DIR=tmp, QT_QPA_PLATFORM='offscreen',
                      DBUS_SESSION_BUS_ADDRESS='unix:path=/nonexistent',
                      DBUS_SYSTEM_BUS_ADDRESS='unix:path=/nonexistent')
    import lockscreen as lock
    from PyQt6.QtGui import QImage, QImageReader

    def run(mode):
        with patch.object(sys, 'argv', ['lockscreen.py', mode]):
            lock.main()

    def refused(fn):
        try:
            fn()
        except RuntimeError:
            return
        raise AssertionError('Conflicting changes were accepted')

    # A fresh checkout must include the asset referenced by the installer.
    reader = QImageReader(str(lock.SOURCE), b'png')
    assert reader.canRead() and not reader.read().isNull()
    lock.SOURCE = home/'source.png'
    sample = QImage(64, 40, QImage.Format.Format_RGB32)
    sample.fill(0xff341f5c)
    assert sample.save(str(lock.SOURCE))
    assert all(p.is_relative_to(home) for p in (lock.BACKUP, lock.IMAGE, lock.CONFIG))
    run('apply')
    assert '%23' in lock.read('Image') and lock.IMAGE.read_bytes() == lock.SOURCE.read_bytes()
    assert lock.BACKUP.stat().st_mode & 0o777 == 0o400
    before = lock.BACKUP.read_bytes(), lock.BACKUP.stat().st_ino
    run('apply')
    run('verify')
    assert before == (lock.BACKUP.read_bytes(), lock.BACKUP.stat().st_ino)
    # A lost backup is not a successful rollback, even if the installed image
    # has also disappeared while the local setting still points at it.
    saved = lock.BACKUP.rename(home/'saved')
    refused(lambda: run('restore'))
    image = lock.IMAGE.rename(home/'image')
    refused(lambda: run('restore'))
    assert lock.read('Image') == lock.TARGET['Image']
    image.rename(lock.IMAGE)
    saved.rename(lock.BACKUP)
    # Another configuration profile can share the data and state directories.
    # Its missing overrides must not count as an already completed restoration.
    alternate = home/'other-config'
    result = subprocess.run([sys.executable, '-B', lock.__file__, 'restore'],
                            env={**os.environ, 'XDG_CONFIG_HOME': str(alternate)},
                            capture_output=True, text=True, timeout=10)
    assert result.returncode != 0 and 'configuration path' in result.stderr, result
    assert not alternate.exists() and before == (lock.BACKUP.read_bytes(), lock.BACKUP.stat().st_ino)
    run('verify')
    run('restore')
    run('restore')
    assert all(lock.read(k) is None for k in lock.TARGET)
    assert not lock.BACKUP.exists() and not lock.IMAGE.exists()

    # Publishing a file is not complete until its parent directory is synced.
    # Interrupt both publications before the first settings write, then retry.
    sync = lock.sync_directory
    for directory in (lock.STATE, lock.IMAGE.parent):
        def interrupt(path):
            if path == directory:
                raise RuntimeError('Interrupted directory sync')
            sync(path)
        with (patch.object(lock, 'sync_directory', interrupt),
              patch.object(lock, 'write', side_effect=AssertionError('Wrote settings before sync'))):
            refused(lambda: run('apply'))
        assert lock.BACKUP.exists() and lock.IMAGE.exists() == (directory == lock.IMAGE.parent)
        run('restore')
        assert not lock.BACKUP.exists() and not lock.IMAGE.exists()

    run('apply')
    write = lock.write
    def edit_during_restore(key, value):
        write(key, value)
        if key == 'Image':
            lock.IMAGE.unlink()
            lock.IMAGE.write_bytes(b'new wallpaper')
    with patch.object(lock, 'write', edit_during_restore):
        refused(lambda: run('restore'))
    assert lock.IMAGE.read_bytes() == b'new wallpaper' and lock.BACKUP.exists()
    lock.IMAGE.write_bytes(lock.SOURCE.read_bytes())
    run('restore')

    image_group = '[Greeter][Wallpaper][org.kde.image][General]'
    vendor = home/'vendor'/'kscreenlockerrc'
    vendor.parent.mkdir(exist_ok=True)

    # A local path and a file URL can select the same wallpaper. Never adopt
    # that selection as the original value when there is no backup to restore.
    local_url = lock.IMAGE.as_uri().replace('file:///', 'file://localhost/') + '#day-night'
    for value in (str(lock.IMAGE), local_url):
        write('Image', value)
        for mode in ('apply', 'restore'):
            refused(lambda: run(mode))
        assert lock.read('Image') == value and not lock.IMAGE.exists() and not lock.BACKUP.exists()
        write('Image', None)

    # A settings editor can save again after the restore check, even while
    # files are being moved aside. Keep both original inodes until commit.
    rename = Path.rename
    for moment in ('sync', 'image', 'backup', 'edit', 'interrupt'):
        run('apply')
        originals = [(p, p.stat(), p.read_bytes()) for p in (lock.IMAGE, lock.BACKUP)]

        def race_sync(path):
            sync(path)
            if moment == 'sync' and path == lock.CONFIG.parent:
                write('Image', lock.TARGET['Image'])

        def race_rename(path, dest):
            result = rename(path, dest)
            if path == lock.IMAGE:
                if moment == 'image':
                    vendor.write_text(image_group + '\nImage=' + str(lock.IMAGE) + '\n')
                elif moment == 'edit':
                    write('FillMode', '5')
                elif moment == 'interrupt':
                    raise KeyboardInterrupt
            elif moment == 'backup' and path == lock.BACKUP:
                vendor.write_text(image_group + '\nImage=' + local_url + '\n')
            return result

        with patch.object(lock, 'sync_directory', race_sync), patch.object(Path, 'rename', race_rename):
            if moment == 'interrupt':
                try:
                    run('restore')
                except KeyboardInterrupt:
                    pass
                else:
                    raise AssertionError('Missed interruption during image removal')
            else:
                refused(lambda: run('restore'))
        for path, original, data in originals:
            assert os.path.samestat(path.stat(), original) and path.read_bytes() == data, moment
        if moment == 'edit':
            assert lock.read('FillMode') == '5'
            write('FillMode', None)
        elif moment != 'interrupt':
            assert lock.referenced(), moment
            vendor.unlink(missing_ok=True)
        run('restore')
        assert not lock.BACKUP.exists() and not lock.IMAGE.exists() and not lock.referenced()

    # An interrupted commit must never leave a managed image without its
    # backup. In particular a successful unlink can still raise on return.
    unlink = Path.unlink
    for target in (lock.IMAGE, lock.BACKUP):
        for after in (False, True):
            run('apply')
            interrupted = []

            def interrupt_unlink(path, *args, **kwargs):
                if not interrupted and path.parent.parent == target.parent and path.name == target.name:
                    interrupted.append(path)
                    if after:
                        unlink(path, *args, **kwargs)
                    raise KeyboardInterrupt
                return unlink(path, *args, **kwargs)

            with patch.object(Path, 'unlink', interrupt_unlink):
                try:
                    run('restore')
                except KeyboardInterrupt:
                    pass
                else:
                    raise AssertionError('Missed interruption during commit')
            assert not interrupted[0].parent.exists()
            assert lock.IMAGE.exists() == (target == lock.IMAGE and not after)
            assert lock.BACKUP.exists() == (target != lock.BACKUP or not after)
            run('restore')
            assert not lock.BACKUP.exists() and not lock.IMAGE.exists()

    run('apply')
    vendor.write_text(image_group+'\nImage='+lock.TARGET['Image']+'\n')
    refused(lambda: run('restore'))
    assert lock.read('Image') is None and lock.read('Image', effective=True) == lock.TARGET['Image']
    assert lock.BACKUP.exists() and lock.IMAGE.exists()
    vendor.unlink()
    run('restore')
    for path in (lock.CONFIG, vendor):
        for text in ('[$i]\n[Daemon]\nAutolock=false\n',
                     '[Greeter][$i]\nWallpaperPlugin=org.kde.color\n',
                     '[Greeter][Wallpaper][$i]\n',
                     '[Greeter]\nWallpaperPlugin[$i]=org.kde.slideshow\n',
                     image_group+'\nImage[$d]\n',
                     image_group+'\nImage[$e]=file://$HOME/old.jpg\n',
                     image_group+' # background\nImage[$e]=file://$HOME/old.jpg\n',
                     image_group+'\n\\x49mage[$e]=file://$HOME/old.jpg\n',
                     image_group.replace('image', '\\x69mage')+'\nImage[$d]\n',
                     image_group.replace('][', r'\x1D')+'\nImage[$e]=file://$HOME/old.jpg\n',
                     image_group+'\nImage[nb]=file:///old.jpg\n',
                     image_group+'\nFillMode[$i]=4\n'):
            path.write_text(text)
            before_stat = path.stat()
            with patch.object(lock, 'create', side_effect=AssertionError('Published before preflight')):
                refused(lambda: run('apply'))
            assert path.read_text() == text and path.stat().st_mtime_ns == before_stat.st_mtime_ns
            assert not lock.BACKUP.exists() and not lock.IMAGE.exists()
        path.unlink()

    # Ordinary inherited defaults remain inherited, including the day/night URL.
    inherited = 'file:///usr/share/wallpapers/Kubuntu/#day-night'
    vendor.write_text(image_group+'\nImage='+inherited+'\nDynamicMode=1\n')
    # KDE treats an escaped group separator as a nested group. A deleted key
    # masks the vendor image, which would reappear after a string-only restore.
    masked = image_group.replace('][', r'\x1d')+'\nImage[$d]\n'
    lock.CONFIG.write_text(masked)
    assert lock.read('Image', effective=True) is None
    refused(lambda: run('apply'))
    assert lock.CONFIG.read_text() == masked and lock.read('Image', effective=True) is None
    assert not lock.BACKUP.exists() and not lock.IMAGE.exists()
    lock.CONFIG.write_text('[Daemon]\nAutolock=false\nLockOnResume=false\nTimeout=0\n')
    assert lock.read('Image') is None and lock.read('Image', effective=True) == inherited
    run('apply')
    assert lock.read('Image', effective=True) == lock.TARGET['Image']
    installed = lock.CONFIG.read_text()
    lock.CONFIG.write_text(installed.replace('Image=', 'Image[$e]='))
    for mode in ('apply', 'verify', 'restore'):
        refused(lambda: run(mode))
    assert lock.BACKUP.exists() and lock.IMAGE.exists() and 'Image[$e]=' in lock.CONFIG.read_text()
    lock.CONFIG.write_text(installed)
    run('restore')
    assert lock.read('Image') is None and lock.read('Image', effective=True) == inherited
    assert lock.CONFIG.read_text() == '[Daemon]\nAutolock=false\nLockOnResume=false\nTimeout=0\n'
    vendor.unlink()

    unrelated = ['Autolock=true', 'Timeout=10', 'alwaysShowClock=false', 'PreviewImage=null',
                 'DarkLightScheduleState=old', 'DynamicMode=1']
    lock.CONFIG.write_text('''[Daemon]
Autolock=true
Timeout=10

[Greeter]
WallpaperPlugin=org.kde.slideshow

[Greeter][LnF][General]
alwaysShowClock=false

[Greeter][Wallpaper][org.kde.image][General]
DynamicMode=1
DarkLightScheduleState=old
Image=file:///tmp/Dynamic#day-night
PreviewImage=null
FillMode=6
''')
    old = {k: lock.read(k) for k in lock.TARGET}
    assert old == dict(Image='file:///tmp/Dynamic#day-night', FillMode='6',
                       WallpaperPlugin='org.kde.slideshow')
    run('apply')
    assert all(line in lock.CONFIG.read_text().splitlines() for line in unrelated)
    lock.write('Image', 'file:///custom.png#dark')
    changed = lock.CONFIG.read_bytes()
    for mode in ('apply', 'verify', 'restore'):
        refused(lambda: run(mode))

    # A wallpaper conflict must still let every unrelated rollback step run.
    tools = home/'tools'
    steps = ['Levels/packages/packages.py', 'Levels/gtk/install.py', 'Levels/manage.py',
             'Levels/alerts.py', 'quiet_levels.py', 'swipe.py', 'appearance.py',
             'screenshots.py', 'restore-panel.sh', 'deploy.py', 'scroll.py', 'prism.py', 'login.py']
    for name in steps:
        stub = tools/name
        stub.parent.mkdir(parents=True, exist_ok=True)
        stub.write_text(f'#!/usr/bin/python3\nprint({name!r})\n')
        stub.chmod(0o700)
    for name in ('rollback.sh', 'lockscreen.py'):
        shutil.copyfile(Path('tools')/name, tools/name)
    result = subprocess.run(['/bin/sh', str(tools/'rollback.sh')], cwd=tools,
                            capture_output=True, text=True, timeout=15)
    assert result.returncode != 0 and 'Lock screen settings changed' in result.stderr, result
    assert result.stdout.splitlines() == steps, result
    assert lock.CONFIG.read_bytes() == changed and lock.BACKUP.exists()
    lock.write('Image', lock.TARGET['Image'])
    lock.IMAGE.unlink()
    lock.IMAGE.write_bytes(b'custom')
    refused(lambda: run('restore'))
    assert lock.IMAGE.read_bytes() == b'custom'
    lock.IMAGE.write_bytes(lock.SOURCE.read_bytes())
    lock.CONFIG.write_text(lock.CONFIG.read_text().replace('Timeout=10','Timeout=9'))
    run('restore')
    assert old == {k: lock.read(k) for k in lock.TARGET}
    assert 'Timeout=9' in lock.CONFIG.read_text()

    def fail(key, value):
        if key == 'FillMode' and value == '2':
            raise RuntimeError('Forced failure')
        write(key, value)
    with patch.object(lock, 'write', fail):
        refused(lambda: run('apply'))
    assert old == {k: lock.read(k) for k in lock.TARGET}
    assert not lock.BACKUP.exists() and not lock.IMAGE.exists()
    lock.IMAGE.write_bytes(b'unmanaged')
    refused(lambda: run('apply'))
    assert lock.IMAGE.read_bytes() == b'unmanaged'
    print('PASS native wallpaper settings, defaults, read-only backup, drift checks and rollback')
