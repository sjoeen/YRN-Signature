"""Exercise the Linux directory exchange against a disposable installation."""
import importlib.util
import fcntl
import json
import marshal
import os
from pathlib import Path
import py_compile
import shlex
import shutil
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'desktop'))
import deploy
import ion_native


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

    def queue_live(self):
        stamp='20270101-190000'
        self.enterContext(patch.object(deploy,'stamp',stamp))
        self.previous=deploy.folder/('previous-'+stamp)
        self.saved=self.target/('.ion-entry-'+stamp)
        shutil.copyfile(ion_native.__file__,self.source/'ion_native.py')
        old_entry=(self.target/'ion_native.py').stat()
        with (self.state.parent/'native.lock').open('a+b') as owner:
            fcntl.flock(owner,fcntl.LOCK_EX)
            self.install()
            self.assertEqual((self.target/'backend.py').read_bytes(),self.old)
            self.assertEqual((self.previous/'backend.py').read_bytes(),self.new)
            self.assertTrue(os.path.samestat(old_entry,self.saved.stat()))
            self.assertFalse((self.target/'ion_native.py').samefile(self.previous/'ion_native.py'))
            with self.assertRaisesRegex(SystemExit,'already waiting'):self.install()

    def test_live_deploy_preserves_lazy_imports_until_first_start(self):
        self.queue_live()
        ion_native.activate_update(self.target)
        self.assertEqual((self.target/'desktop.py').read_bytes(),self.new)
        self.assertEqual((self.previous/'desktop.py').read_bytes(),self.old)
        self.assertEqual((self.previous/'ion_native.py').read_bytes(),self.old)
        self.assertFalse(list(deploy.folder.glob('*/.ion-entry-*')))
        ion_native.activate_update(self.target)
        self.assertEqual((self.target/'desktop.py').read_bytes(),self.new)
        deploy.exchange(self.previous,self.target)
        self.assertEqual((self.target/'ion_native.py').read_bytes(),self.old)

    def test_late_autostart_leaves_running_workspace_and_queue_alone(self):
        self.queue_live()
        entry=next(p for p in self.launchers if p.parent.name=='autostart')
        command=next(line[5:] for line in entry.read_text().splitlines() if line.startswith('Exec='))
        for path,original in self.launchers.items():self.assertEqual(path.read_text(),original)
        state=self.state.parent
        group=f'0::/user.slice/user-1000.slice/user@1000.service/app.slice/{deploy.unit}\n'.encode()
        with (state/'native.lock').open('a+b') as owner, \
                patch.object(Path,'home',return_value=deploy.home), \
                patch.object(sys,'argv',shlex.split(command)[2:]), \
                patch.dict(os.environ,SYSTEMD_EXEC_PID=str(os.getpid())), \
                patch.object(Path,'read_bytes',return_value=group), \
                patch.object(ion_native,'activate_update') as activate, \
                patch.object(ion_native,'run_desktop') as run:
            fcntl.flock(owner,fcntl.LOCK_EX)
            self.assertEqual(ion_native.main(),0)
            self.assertEqual({p.name for p in state.iterdir()},{'native.lock','state.json'})
            # The service can also arrive after an explicit request was queued.
            for name in ('controls','reveal'):(state/name).touch()
            self.assertEqual(ion_native.main(),0)
            self.assertTrue((state/'controls').exists() and (state/'reveal').exists())
            activate.assert_not_called()
            run.assert_not_called()
        self.assertEqual((self.target/'backend.py').read_bytes(),self.old)
        self.assertTrue(self.saved.exists())
        ion_native.activate_update(self.target)
        self.assertEqual((self.target/'backend.py').read_bytes(),self.new)

    def test_damaged_staged_module_keeps_previous_desktop(self):
        self.queue_live()
        (self.previous/'backend.py').write_bytes(b'VERSION = 3\n')
        with patch.object(os,'execv',side_effect=SystemExit('relaunch')) as launch:
            with self.assertRaisesRegex(SystemExit,'relaunch'):
                ion_native.activate_update(self.target)
        self.assertEqual(launch.call_args.args[1][2],str(self.target/'ion_native.py'))
        self.assertEqual((self.target/'ion_native.py').read_bytes(),self.old)
        self.assertEqual((self.target/'backend.py').read_bytes(),self.old)
        self.assertFalse(self.saved.exists())

    def check_failed_update_requests(self,launcher,*args):
        entry=self.target/'ion_native.py'
        entry.write_bytes(launcher)
        self.queue_live()
        original=self.saved.stat()
        manifest=self.previous/'.ion-managed'
        manifest.write_bytes(b'{')
        state=self.state.parent
        requests={}
        read=Path.read_bytes
        def during_check(path):
            if path==manifest:
                for controls in (True,False):
                    with (state/'native.lock').open('a+b') as request:
                        self.assertFalse(ion_native.claim_instance(state,request,controls,True))
                for name in ('controls','reveal'):
                    requests[state/name]=(state/name).stat()
            return read(path)
        with patch.object(Path,'read_bytes',during_check),patch.object(Path,'home',return_value=deploy.home), \
                patch.object(sys,'argv',[str(entry),'--desktop',*args]),patch.object(ion_native,'__file__',str(entry)), \
                patch.object(ion_native,'_managed_autostart',return_value=False), \
                patch.object(os,'execv',side_effect=AssertionError('would clear fresh requests')):
            result=ion_native.main()
        self.assertEqual(len(requests),2)
        for path,before in requests.items():
            self.assertTrue(os.path.samestat(before,path.stat()))
            self.assertEqual(before.st_mtime_ns,path.stat().st_mtime_ns)
        self.assertTrue(os.path.samestat(original,entry.stat()))
        self.assertEqual((self.target/'backend.py').read_bytes(),self.old)
        self.assertFalse(self.saved.exists())
        return result

    def test_unchanged_launcher_keeps_fresh_requests_after_failed_update(self):
        with patch.object(ion_native,'run_desktop',return_value=0) as run:
            self.assertEqual(self.check_failed_update_requests(Path(ion_native.__file__).read_bytes()),0)
        run.assert_called_once_with(deploy.home,self.state.parent,True,False)

    def test_previous_launcher_handles_fresh_requests_without_reclaiming_lock(self):
        prior=b"""def claim_instance(state,lock,controls):
    raise AssertionError('already claimed')
def run_desktop(home,state,live,controls):
    return home,state,live,controls
if __name__=='__main__':raise AssertionError('restarted launcher')
"""
        with patch.object(ion_native,'run_desktop',side_effect=AssertionError('new launcher')):
            result=self.check_failed_update_requests(prior,'--controls')
        self.assertEqual(result,(deploy.home,self.state.parent,True,True))

    def test_previous_launcher_load_failure_still_restarts_restored_entry(self):
        entry=self.target/'ion_native.py'
        prior=Path(ion_native.__file__).read_bytes()+b'# previous release\n'
        entry.write_bytes(prior)
        self.queue_live()
        (self.previous/'.ion-managed').unlink()
        with patch('runpy.run_path',side_effect=OSError('read failed')), \
                patch.object(os,'execv',side_effect=SystemExit('relaunch')) as launch:
            with self.assertRaisesRegex(SystemExit,'relaunch'):
                ion_native.activate_update(self.target)
        self.assertEqual(launch.call_args.args[1][2],str(entry))
        self.assertEqual(entry.read_bytes(),prior)
        self.assertFalse(self.saved.exists())

    def test_unreadable_launcher_comparison_still_restores_and_relaunches(self):
        entry=self.target/'ion_native.py'
        shutil.copyfile(ion_native.__file__,entry)
        self.queue_live()
        original=self.saved.stat()
        (self.previous/'.ion-managed').unlink()
        with patch.object(Path,'read_bytes',side_effect=OSError('read failed')), \
                patch.object(os,'execv',side_effect=SystemExit('relaunch')) as launch:
            with self.assertRaisesRegex(SystemExit,'relaunch'):
                ion_native.activate_update(self.target)
        self.assertEqual(launch.call_args.args[1][2],str(entry))
        self.assertTrue(os.path.samestat(original,entry.stat()))
        self.assertFalse(self.saved.exists())

    def test_interrupted_preparation_can_be_retried(self):
        marker=self.target/'.ion-entry-20270101-180000'
        marker.hardlink_to(self.target/'ion_native.py')
        self.queue_live()
        self.assertFalse(marker.exists())
        self.assertTrue(self.saved.exists())

    def test_first_upgrade_allows_an_ungated_launcher_to_start_during_install(self):
        stamp='20270101-180000'
        entry=self.target/'ion_native.py'
        entry.write_bytes(b"lock=(state/'native.lock').open('a+b')\n")
        original=entry.stat()
        shutil.copyfile(ion_native.__file__,self.source/'ion_native.py')
        previous=deploy.folder/('previous-'+stamp)
        saved=self.target/('.ion-entry-'+stamp)
        replace=os.replace
        flock=fcntl.flock
        with (self.state.parent/'native.lock').open('a+b') as legacy:
            def installer_lock(fd,flags):
                number=fd if isinstance(fd,int) else fd.fileno()
                self.assertFalse(os.path.sameopenfile(number,legacy.fileno()))
                return flock(fd,flags)
            def simultaneous_start(src,dest):
                if dest==entry:
                    # The old launcher has loaded, but has yet to claim its lock.
                    flock(legacy,fcntl.LOCK_EX|fcntl.LOCK_NB)
                return replace(src,dest)
            with patch.object(deploy,'stamp',stamp),patch.object(fcntl,'flock',installer_lock), \
                    patch.object(os,'replace',simultaneous_start):
                self.install()
            self.assertTrue(os.path.samestat(original,saved.stat()))
            self.assertEqual((self.target/'backend.py').read_bytes(),self.old)
            self.assertEqual((previous/'backend.py').read_bytes(),self.new)
            with (self.state.parent/'native.lock').open('a+b') as second:
                with self.assertRaises(BlockingIOError):flock(second,fcntl.LOCK_EX|fcntl.LOCK_NB)
        ion_native.activate_update(self.target)
        self.assertEqual((self.target/'backend.py').read_bytes(),self.new)
        self.assertTrue(os.path.samestat(original,(previous/'ion_native.py').stat()))

    def test_idle_launcher_with_claim_instance_still_swaps_immediately(self):
        entry=self.target/'ion_native.py'
        shutil.copyfile(ion_native.__file__,entry)
        original=entry.stat()
        self.install()
        self.assertEqual(entry.read_bytes(),self.new)
        self.assertTrue(os.path.samestat(original,(self.previous/'ion_native.py').stat()))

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

    def test_launchers_must_work_on_kde(self):
        for path,original in self.launchers.items():
            blocked=['OnlyShowIn=GNOME;XFCE;', 'NotShowIn=GNOME;KDE;',
                     f'TryExec={self.source}/missing', 'Hidden=invalid']
            if path.parent.name=='autostart':
                blocked.extend(('X-systemd-skip=true','X-KDE-autostart-condition=ionrc:General:Enabled:false'))
            for key in blocked:
                with self.subTest(path=path,key=key):
                    path.write_text(original+key+'\n')
                    with self.assertRaisesRegex(SystemExit,'workspace launcher'):self.install()
                    self.unchanged()
                    self.assertFalse(self.archive.exists())
            # Only autostart entries get the extra systemd conditions on KDE.
            condition='' if path.parent.name=='autostart' else 'ionrc:General:Enabled:false'
            path.write_text(original+'OnlyShowIn=GNOME;KDE;\nTryExec=/usr/bin/python3\n'
                            f'X-KDE-autostart-condition={condition}\n')
        self.install()
        self.assertEqual((self.target/'ion_native.py').read_bytes(),self.new)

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
                              ('search_grid.py',b'"""Search the grid."""\n'),
                              ('ion_native.py',b'import os,sys\n'),
                              ('controls.py',b'"""Control panel."""\nfrom common import *\n'),
                              ('launcher.py',b'from common import *\nimport os\n')]:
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

    def test_incomplete_backups_are_never_published(self):
        for failure in (patch.object(tarfile.TarFile,'add',side_effect=OSError('read failed')),
                        patch.object(os,'fsync',side_effect=OSError('write failed'))):
            with failure,self.assertRaises(OSError):self.install()
            self.unchanged()
            self.assertEqual(list(self.archive.parent.iterdir()),[])
        self.install()
        self.assertEqual(list(self.archive.parent.iterdir()),[self.archive])

    def test_save_during_backup_keeps_a_complete_state_file(self):
        before=self.state.read_bytes()
        after=b'{"board":["Terminal","Notes","Browser"]}'
        member=str(self.state.relative_to(deploy.home))
        get_info=tarfile.TarFile.gettarinfo
        def save(tar,*args,**kwargs):
            info=get_info(tar,*args,**kwargs)
            if info.name==member:
                # A running desktop saves by atomically replacing state.json.
                draft=self.state.with_suffix('.tmp')
                draft.write_bytes(after)
                draft.replace(self.state)
            return info
        with patch.object(tarfile.TarFile,'gettarinfo',save):self.install()
        self.assertEqual(self.state.read_bytes(),after)
        with tarfile.open(self.archive) as backup:
            self.assertEqual(backup.extractfile(member).read(),before)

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
