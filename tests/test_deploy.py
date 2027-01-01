"""Exercise the Linux directory exchange against a disposable installation."""
import importlib.util
import json
import marshal
import os
from pathlib import Path
import py_compile
import shutil
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
import deploy


class NextLogin(unittest.TestCase):
    def setUp(self):
        base=Path(self.enterContext(tempfile.TemporaryDirectory()))
        home=base/'home'
        root=base/'checkout/tools'
        root.mkdir(parents=True)
        folder=home/'.local/share/ion-workspace'
        self.target=folder/'current'
        self.previous=folder/'previous-test'
        self.archive=root/'backups/before-deploy-test.tar.gz'
        self.source=root.parent/'desktop'
        self.source.mkdir()
        self.old=b'VERSION = 1\n'
        self.new=b'VERSION = 2\n'
        for path,code in ((self.target,self.old),(self.source,self.new)):
            path.mkdir(parents=True,exist_ok=True)
            for name in ('ion_native','desktop','common','backend','snip','controls','launcher','plasma_teams'):
                (path/(name+'.py')).write_bytes(code)
            (path/'registry.json').write_text(json.dumps({
                'apps':{'Sample':{'file':'sample','design':'Sample'},'J.A.R.V.I.S':{'file':'voice'}},
                'settings':{'Home':[],'System':['Display']},
            }))
        for name in (*deploy.startup_assets,'assets/Sample.svg','assets/media-reactor.png'):
            file=self.source/name
            file.parent.mkdir(exist_ok=True)
            file.write_bytes(b'asset')
        from PyQt6.QtGui import QImage
        image=QImage(512,512,QImage.Format.Format_ARGB32)
        image.fill(0xff9567ad)
        self.assertTrue(image.save(str(self.source/'assets/workspace.png')))
        (self.target/'.ion-managed').touch()
        self.bindings=self.target/'qt-bindings'
        self.bindings.mkdir()
        (self.bindings/'QtWebEngineCore.so').write_bytes(b'local binding')
        self.launchers={}
        for parent in ('.config/autostart','.local/share/applications'):
            path=home/parent/'ion-workspace.desktop'
            path.parent.mkdir(parents=True)
            text=(f'[Desktop Entry]\nType=Application\nExec=/usr/bin/python3 -B '
                  f'{self.target}/ion_native.py --desktop\n\n{deploy.managed}\n')
            path.write_text(text)
            self.launchers[path]=text
        self.state=home/'.local/state/ion/state.json'
        self.state.parent.mkdir(parents=True)
        self.state.write_bytes(b'{"board":["Terminal"]}')
        self.enterContext(patch.object(deploy,'target',self.target))
        self.enterContext(patch.multiple(deploy,root=root,home=home,folder=folder,
                                        entries=[(p,None) for p in self.launchers],stamp='test'))
        self.enterContext(patch.object(deploy,'ctl',side_effect=AssertionError('systemd call')))
        self.enterContext(patch.object(deploy.subprocess,'run',side_effect=AssertionError('external call')))
        self.addCleanup(os.umask,os.umask(0o077))

    def install(self):
        deploy.deploy(False,defer=True)

    def unchanged(self):
        self.assertEqual((self.target/'ion_native.py').read_bytes(),self.old)
        self.assertFalse(self.previous.exists())

    def test_swap_and_rollback(self):
        loaded=(self.target/'ion_native.py').stat()
        self.install()
        self.assertEqual((self.target/'ion_native.py').read_bytes(),self.new)
        self.assertTrue((self.target/'.ion-managed').is_file())
        self.assertTrue(os.path.samestat(loaded,(self.previous/'ion_native.py').stat()))
        self.assertEqual((self.bindings/'QtWebEngineCore.so').read_bytes(),b'local binding')
        self.assertEqual(self.archive.stat().st_mode&0o777,0o400)
        with tarfile.open(self.archive) as backup:
            for path,text in self.launchers.items():
                self.assertEqual(path.read_text(),text)
                self.assertEqual(backup.extractfile(str(path.relative_to(deploy.home))).read(),text.encode())
            for path in (self.previous/'ion_native.py',self.previous/'qt-bindings/QtWebEngineCore.so'):
                old=self.target/path.relative_to(self.previous)
                self.assertEqual(backup.extractfile(str(old.relative_to(deploy.home))).read(),path.read_bytes())
            self.assertEqual(backup.extractfile('.local/state/ion/state.json').read(),self.state.read_bytes())
        deploy.exchange(self.previous,self.target)
        self.assertEqual((self.target/'ion_native.py').read_bytes(),self.old)

    def test_refuse_wrong_or_missing_launcher(self):
        for path,original in self.launchers.items():
            for invalid in (original.replace(deploy.managed,''),original.replace('--desktop','--test'),
                            original+'Hidden=true\n'):
                path.write_text(invalid)
                with self.assertRaises(SystemExit):self.install()
                self.unchanged()
            path.unlink()
            with self.assertRaises(SystemExit):self.install()
            path.write_text(original)
        self.assertFalse(self.archive.exists())

    def test_refuse_linked_bindings_and_marker(self):
        for path in (self.bindings,self.target/'.ion-managed'):
            copy=path.with_suffix('.old')
            path.rename(copy)
            path.symlink_to(copy)
            with self.assertRaises(SystemExit):self.install()
            self.unchanged()
            path.unlink()
            copy.rename(path)

    def test_bad_build(self):
        (self.source/'broken.py').write_text('if :')
        with self.assertRaises(py_compile.PyCompileError):self.install()
        self.unchanged()
        (self.source/'broken.py').unlink()
        (self.source/'snip.py').unlink()
        with self.assertRaises(SystemExit):self.install()
        self.unchanged()

    def check_missing_files(self,names):
        for name in names:
            path=self.source/name
            original=path.read_bytes()
            path.unlink()
            for defer in (True,False):
                with self.subTest(missing=name,defer=defer),patch.object(deploy,'check_service'), \
                        patch.object(deploy,'backup'),self.assertRaisesRegex(SystemExit,name):
                    deploy.deploy(False,defer=defer)
                self.unchanged()
                self.assertFalse((deploy.folder/'build-test').exists())
            path.write_bytes(original)

    def test_missing_dependencies_block_both_install_paths(self):
        # Include a future lazy dependency unknown when the installer was written.
        (self.source/'launcher.py').write_text('def show():\n    from search_grid import Grid\n')
        (self.source/'search_grid.py').write_text('class Grid: pass')
        self.check_missing_files(('controls.py','launcher.py','search_grid.py'))

    def check_bad_source(self,name,contents,error):
        path=self.source/name
        original=path.read_bytes()
        path.write_bytes(contents)
        try:
            for defer in (True,False):
                with self.subTest(file=name,contents=contents,defer=defer),patch.object(deploy,'check_service'), \
                        patch.object(deploy,'backup'),self.assertRaisesRegex(SystemExit,error):
                    deploy.deploy(False,defer=defer)
                self.unchanged()
                self.assertFalse((deploy.folder/'build-test').exists())
        finally:
            path.write_bytes(original)

    def test_empty_modules_block_both_install_paths(self):
        (self.source/'launcher.py').write_text('def show():\n    from search_grid import Grid\n')
        (self.source/'search_grid.py').write_text('class Grid: pass')
        for name,contents in [('ion_native.py',b''),('launcher.py',b'# Header only\n'),
                              ('search_grid.py',b'"""Search the grid."""\n')]:
            self.check_bad_source(name,contents,name)

    def test_invalid_registry_blocks_both_install_paths(self):
        self.check_bad_source('registry.json',b'{','Invalid app registry')
        registry=json.loads((self.source/'registry.json').read_bytes())
        for key,value in [('apps',{}),('apps',{'Sample':None}),('apps',{'Sample':{'design':[]}}),
                          ('settings',None),('settings',{'System':[{}]})]:
            data=json.dumps({**registry,key:value}).encode()
            self.check_bad_source('registry.json',data,'Invalid .* registry')

    def test_missing_assets_block_both_install_paths(self):
        # A leftover thumbnail cannot substitute for the original launcher icon.
        (self.source/'assets/workspace-128.png').write_bytes(b'old preview')
        self.check_missing_files(('assets/workspace.png','assets/Apps.svg','assets/search.svg',
                                  'assets/back.svg','assets/more.svg','assets/minimize.svg',
                                  'assets/Sample.svg','assets/media-reactor.png','assets/media-can.png','browser_horizon.svg',
                                  'konsole/YRNGlass.profile','konsole/YRNGlass.colorscheme'))
        self.assertFalse(self.archive.exists())

    def test_empty_assets_are_rejected(self):
        for name in ('assets/search.svg','assets/Sample.svg','konsole/YRNGlass.profile'):
            path=self.source/name
            path.write_bytes(b'')
            with self.subTest(asset=name),self.assertRaisesRegex(SystemExit,name):self.install()
            self.unchanged()
            path.write_bytes(b'asset')

    def test_old_restore_without_new_tools(self):
        (self.source/'registry.json').write_text('{"apps":{"Sample":{}}}')
        for name in ('controls.py','launcher.py','snip.py','browser_horizon.svg'):
            (self.source/name).unlink()
        for name in ('assets','konsole'):shutil.rmtree(self.source/name)
        deploy.build(self.source,deploy.folder/'old-build',legacy=True)
        self.unchanged()

    def test_stage_caches(self):
        from PyQt6.QtGui import QImage
        assets=self.source/'assets'
        self.install()
        self.assertFalse((assets/'workspace-128.png').exists())
        self.assertFalse((self.source/'__pycache__').exists())
        original=self.target/'assets/workspace.png'
        self.assertEqual(original.read_bytes(),(assets/'workspace.png').read_bytes())
        icon=QImage(str(original.with_name('workspace-128.png')))
        self.assertEqual((icon.width(),icon.height()),(128,128))
        self.assertEqual(icon.pixel(32,32),0xff9567ad)
        file=self.target/'desktop.py'
        cache=Path(importlib.util.cache_from_source(str(file))).read_bytes()
        self.assertEqual(int.from_bytes(cache[4:8],'little'),3)
        self.assertEqual(cache[8:16],importlib.util.source_hash(file.read_bytes()))
        self.assertEqual(marshal.loads(cache[16:]).co_filename,str(file))

    def test_never_overwrite_backup_or_previous(self):
        self.archive.parent.mkdir()
        self.archive.write_bytes(b'earlier backup')
        with self.assertRaises(FileExistsError):self.install()
        self.assertEqual(self.archive.read_bytes(),b'earlier backup')
        self.unchanged()
        self.previous.mkdir()
        (self.previous/'original').touch()
        with self.assertRaises(FileExistsError):self.install()
        self.assertTrue((self.previous/'original').is_file())

    def test_exchange_failure(self):
        with patch.object(deploy,'exchange',side_effect=OSError('unsupported filesystem')):
            with self.assertRaises(OSError):self.install()
        self.unchanged()
        self.assertTrue(self.archive.exists())

    def test_interrupt_after_swap(self):
        exchange=deploy.exchange
        def interrupt(*args):
            exchange(*args)
            raise KeyboardInterrupt
        with patch.object(deploy,'exchange',interrupt):
            with self.assertRaises(KeyboardInterrupt):self.install()
        self.assertEqual((self.target/'ion_native.py').read_bytes(),self.new)
        self.assertEqual((self.previous/'ion_native.py').read_bytes(),self.old)


if __name__=='__main__':unittest.main()
