"""Exercise the launcher lock, notifications and native start page without a session."""
import fcntl
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase, main
from unittest.mock import Mock, patch

root=Path(__file__).resolve().parents[1]/'desktop'
sys.path.insert(0,str(root))
os.environ['QT_QPA_PLATFORM']='offscreen'
from PyQt6.QtCore import QFileSystemWatcher,QObject,Qt,QUrl,pyqtSignal
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication,QWidget
from PyQt6 import sip
from common import Api
import browser_tabs
import ion_native
import window_links
from ion_native import watch_requests

QApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts)
app=QApplication(['Workspace'])


class Startup(TestCase):
    def setUp(self):
        self.home=Path(self.enterContext(TemporaryDirectory()))

    def relaunch(self,*args):
        # -S excludes distro packages, including Qt. The lock path must exit first.
        subprocess.run([sys.executable,'-S','-B',str(root/'ion_native.py'),*args],
                       env={'HOME':str(self.home),'QT_QPA_PLATFORM':'offscreen'},
                       check=True,timeout=5)

    def test_relaunch_needs_no_qt(self):
        for args,profile,request in [
            (['--desktop'],'ion','reveal'),
            (['--desktop','--controls'],'ion','controls'),
            (['--desktop','--test'],'ion-dev','reveal'),
            (['--window'],'ion-dev','reveal'),
            (['--window','--test'],'ion-dev','reveal'),
            (['--window','--controls'],'ion-dev','controls'),
        ]:
            state=self.home/'.local/state'/profile
            state.mkdir(parents=True,exist_ok=True)
            with (state/'native.lock').open('a+b') as lock:
                fcntl.flock(lock,fcntl.LOCK_EX)
                self.relaunch(*args)
            self.assertEqual({p.name for p in state.iterdir()},{'native.lock',request})
            (state/request).unlink()

    def test_autostart_is_only_the_direct_systemd_launch(self):
        unit=rb'app-ion\x2dworkspace@autostart.service'
        group=b'0::/user.slice/user-1000.slice/user@1000.service/app.slice/'+unit+b'\n'
        pid=str(os.getpid())
        state=self.home/'.local/state/ion'
        state.mkdir(parents=True)
        self.addCleanup(os.umask,os.umask(0o077))
        with (state/'native.lock').open('a+b') as owner, \
                patch.object(Path,'home',return_value=self.home), \
                patch.object(subprocess,'check_output',side_effect=AssertionError('unexpected systemctl call')), \
                patch.object(ion_native,'run_desktop') as run:
            fcntl.flock(owner,fcntl.LOCK_EX)
            for exec_pid,scope,args,expected in (
                (pid,group,(),None),
                (pid,group.rstrip()+b'/main.scope\n',(),None),
                (pid,group,('--controls',),'controls'),
                # A child launched from YRN's Terminal can inherit both environment and scope.
                (str(os.getppid()),group,(),'reveal'),
                (pid,group.replace(unit,b'app-other@autostart.service'),(),'reveal'),
                (pid,group.replace(unit,b'other-'+unit),(),'reveal'),
                (pid,group.replace(unit,f'app-ion-workspace-{os.getppid()}.scope'.encode()),(),'reveal'),
            ):
                with self.subTest(exec_pid=exec_pid,scope=scope,args=args), \
                        patch.dict(os.environ,SYSTEMD_EXEC_PID=exec_pid), \
                        patch.object(Path,'read_bytes',return_value=scope), \
                        patch.object(sys,'argv',['ion_native.py','--desktop',*args]):
                    self.assertEqual(ion_native.main(),0)
                    requests={p.name for p in state.iterdir()}-{'native.lock'}
                    for name in requests:(state/name).unlink()
                    self.assertEqual(requests,{expected} if expected else set())
            run.assert_not_called()

    def test_direct_systemd_start_in_a_moved_scope(self):
        pid=str(os.getpid())
        scope=f'0::/user.slice/app.slice/app-ion-workspace-{pid}.scope/main.scope\n'.encode()
        with patch.dict(os.environ,SYSTEMD_EXEC_PID=pid), \
                patch.object(Path,'read_bytes',return_value=scope) as read, \
                patch.object(subprocess,'check_output',return_value=pid.encode()+b'\n') as show:
            self.assertTrue(ion_native._managed_autostart())
            self.assertEqual(show.call_args.args[0],['/usr/bin/systemctl','--user','show',
                             r'app-ion\x2dworkspace@autostart.service','-p','MainPID','--value'])
            self.assertLess(show.call_args.kwargs['timeout'],1)
            show.return_value=b'0\n'
            self.assertFalse(ion_native._managed_autostart())
            read.side_effect=OSError('procfs unavailable')
            show.return_value=pid.encode()
            self.assertTrue(ion_native._managed_autostart())
            show.side_effect=subprocess.TimeoutExpired('show',.3)
            self.assertFalse(ion_native._managed_autostart())

    def test_requests_belong_to_one_instance(self):
        state=self.home/'.local/state/ion'
        state.mkdir(parents=True)
        def send_both():
            self.relaunch('--desktop')
            self.relaunch('--desktop','--controls')
            self.assertTrue((state/'reveal').exists() and (state/'controls').exists())
        # The previous desktop exits with both requests still pending.
        with (state/'native.lock').open('a+b') as previous:
            fcntl.flock(previous,fcntl.LOCK_EX)
            send_both()
        def start(home,directory,live,controls):
            self.assertEqual((home,directory,live,controls),(self.home,state,True,False))
            self.assertFalse((state/'reveal').exists() or (state/'controls').exists())
            # A duplicate launch while importing Qt must survive until the
            # first event loop iteration, before the directory watcher exists.
            if fresh:send_both()
            owner=QObject()
            surface=Mock(links=Mock(live=False))
            try:
                watch_requests(owner,surface,state,controls)
                app.processEvents()
            finally:
                sip.delete(owner)
            self.assertEqual(surface.links.reveal_home.call_count,int(fresh))
            self.assertEqual(surface.center.toggle.call_count,int(fresh))
            surface.center.open_page.assert_not_called()
            return 0
        self.addCleanup(os.umask,os.umask(0o077))
        with patch.object(sys,'argv',['ion_native.py','--desktop']), \
                patch.object(Path,'home',return_value=self.home), \
                patch.object(ion_native,'run_desktop',side_effect=start) as run:
            for fresh in (False,True):
                self.assertEqual(ion_native.main(),0)
            self.assertEqual(run.call_count,2)

    def test_requests_at_startup_and_after(self):
        owner=QObject()
        self.addCleanup(sip.delete,owner)
        surface=Mock(links=Mock(live=False))
        (self.home/'controls').touch()
        (self.home/'reveal').touch()
        watch_requests(owner,surface,self.home,True)
        app.processEvents()
        surface.center.open_page.assert_called_once_with()
        surface.center.toggle.assert_not_called()
        surface.show.assert_called_once_with()
        self.assertFalse(surface.clean)
        self.assertFalse(list(self.home.iterdir()))
        for count in (1,2):
            (self.home/'controls').touch()
            for _ in range(100):
                QTest.qWait(10)
                if surface.center.toggle.call_count==count:break
            self.assertEqual(surface.center.toggle.call_count,count)
        (self.home/'state.json').touch()
        QTest.qWait(30)
        surface.center.open_page.assert_called_once_with()
        surface.show.assert_called_once_with()
        self.assertEqual(surface.center.toggle.call_count,2)

    def test_staged_preview_uses_previous_window_links(self):
        # The next-login launcher runs alongside the previous modules until
        # the live instance lock is free. Older links have no reveal_home.
        owner=QObject()
        self.addCleanup(sip.delete,owner)
        surface=Mock(links=Mock(spec=['live'],live=False))
        (self.home/'reveal').touch()
        with patch.object(sys,'excepthook') as error:
            watch_requests(owner,surface,self.home,True)
            app.processEvents()
            error.assert_not_called()
        surface.center.open_page.assert_called_once_with()
        surface.arrange.assert_called_once_with()
        surface.show.assert_called_once_with()
        surface.toast.assert_called_once()
        self.assertFalse(surface.clean)
        self.assertFalse((self.home/'reveal').exists())

    def test_relaunch_restores_minimized_windows(self):
        for request,prior in [('reveal',Qt.WindowState.WindowNoState),
                              ('reveal',Qt.WindowState.WindowMaximized),
                              ('controls',Qt.WindowState.WindowFullScreen)]:
            with self.subTest(request=request,prior=prior):
                surface=QWidget()
                self.addCleanup(sip.delete,surface)
                surface.links=Mock(live=False)
                surface.arrange=Mock()
                surface.center=Mock()
                surface.setWindowState(prior)
                surface.show()
                surface.showMinimized()
                app.processEvents()
                self.assertTrue(surface.isMinimized())
                state=self.home/prior.name
                state.mkdir()
                (state/request).touch()
                watch_requests(surface,surface,state,False)
                app.processEvents()
                self.assertTrue(surface.isVisible())
                self.assertFalse(surface.isMinimized())
                self.assertEqual(surface.windowState() & ~Qt.WindowState.WindowActive,prior)
                if request=='controls':
                    surface.center.open_page.assert_called_once_with()
                    surface.center.toggle.assert_not_called()
                    surface.links.reveal_home.assert_not_called()
                else:
                    surface.links.reveal_home.assert_called_once_with()
                    surface.center.open_page.assert_not_called()

    def test_locked_launch_does_not_change_widgets_or_restore_a_window(self):
        for layer in (False,True):
            for request in ('controls','reveal'):
                with self.subTest(layer=layer,request=request):
                    surface=QWidget()
                    self.addCleanup(sip.delete,surface)
                    surface.arrange=Mock()
                    surface.center=Mock()
                    surface.toast=Mock()
                    surface.clean=True
                    surface.show()
                    if layer:surface._layer=object()
                    else:surface.showMinimized()
                    app.processEvents()
                    with patch.object(window_links.backend,'DEV',True):
                        links=surface.links=window_links.WindowLinks(surface)
                    links.live=links._registered=links._watching=links._home_ready=True
                    links._bus=Mock()
                    links._bus.call.return_value.arguments.return_value=[True]
                    state=self.home/(request+str(layer))
                    state.mkdir()
                    (state/request).touch()
                    with patch.object(window_links,'_script') as script:
                        watch_requests(surface,surface,state,False)
                        app.processEvents()
                        self.assertFalse((state/request).exists())
                        links._bus.call.return_value.arguments.return_value=[False]
                        (state/'state.json').touch()
                        app.processEvents()
                        script.assert_not_called()
                    self.assertEqual(surface.isMinimized(),not layer)
                    self.assertTrue(surface.clean)
                    surface.arrange.assert_not_called()
                    surface.center.open_page.assert_not_called()
                    surface.center.toggle.assert_not_called()
                    surface.toast.assert_not_called()

    def test_controls_leave_independent_layer_alone(self):
        owner=QObject()
        self.addCleanup(sip.delete,owner)
        surface=Mock(_layer=object(),links=Mock(live=False))
        (self.home/'controls').touch()
        watch_requests(owner,surface,self.home,False)
        app.processEvents()
        surface.center.toggle.assert_called_once_with()
        surface.isMinimized.assert_not_called()
        surface.show.assert_not_called()
        surface.links.reveal_home.assert_not_called()

    def test_watch_unavailable(self):
        owner=QObject()
        self.addCleanup(sip.delete,owner)
        surface=Mock(links=Mock(live=False))
        with patch.object(QFileSystemWatcher,'addPath',return_value=False):
            watch_requests(owner,surface,self.home,False)
        app.processEvents()
        (self.home/'reveal').touch()
        QTest.qWait(550)
        surface.show.assert_called_once_with()
        surface.center.toggle.assert_not_called()

    def test_web_engine_waits_for_a_valid_navigation(self):
        api=Api(self.home)
        api.data={'Browser':{'browser':'Built-in tabs'}}
        api.rpc=Mock()
        api.toast=Mock()
        with patch.object(browser_tabs,'engine_available',return_value=True), \
                patch.object(browser_tabs,'load_engine') as load:
            tabs=browser_tabs.create(api)
            self.addCleanup(sip.delete,tabs)
            tabs.new_tab()
            tabs.close_tab(0)
            tabs.navigate('file:///tmp/ignored')
            load.assert_not_called()
            api.rpc.assert_not_called()
            self.assertFalse(hasattr(api,'webProfile'))
            home=tabs.stack.currentWidget()
            load.side_effect=OSError('Missing library')
            tabs.navigate('example.org')
            self.assertIs(home,tabs.stack.currentWidget())
            api.rpc.assert_called_once_with('web',{'url':'https://example.org'})
            load.reset_mock(side_effect=True)
            class View(QWidget):
                def setUrl(self,url):self.address=url.toString()
            load.return_value=Mock(),View
            with patch.object(tabs,'web_view',side_effect=View):
                tabs.navigate('example.net')
                tabs.navigate('example.com')
                load.assert_called_once_with()
                self.assertEqual(tabs.stack.currentWidget().address,'https://example.com')

    def test_delayed_navigation_and_reload_keep_new_query(self):
        class Page:
            def __init__(self,profile,parent):pass
        class View(QWidget):
            urlChanged=pyqtSignal(QUrl)
            loadFinished=pyqtSignal(bool)
            def __init__(self):
                super().__init__()
                self.page=Mock()
                self.settings=Mock()
                self.loadStarted=self.iconChanged=self.titleChanged=Mock()
                self.history=Mock()
                self.history().canGoBack.return_value=False
                self.history().canGoForward.return_value=False
                self.reload=Mock()
                self.back=Mock()
            def setPage(self,page):pass
            def setUrl(self,url):self.current=url
            def url(self):return self.current
        api=Api(self.home)
        api.data={'Browser':{'browser':'Built-in tabs'}}
        api.webProfile=Mock()
        api.set=Mock()
        with patch.object(browser_tabs,'engine_available',return_value=True), \
                patch.object(browser_tabs,'load_engine',return_value=(Mock(QWebEnginePage=Page),View)):
            tabs=browser_tabs.create(api)
            self.addCleanup(sip.delete,tabs)
            tabs.show()
            app.processEvents()
            tabs.navigate('example.org')
            view=tabs.stack.currentWidget()
            tabs.focus_url()
            QTest.keyClicks(tabs.address,'another query')
            view.urlChanged.emit(view.url())
            self.assertEqual(tabs.address.text(),'another query')
            self.assertTrue(tabs.reload.isEnabled())
            view.loadFinished.emit(True)
            self.assertEqual(tabs.address.text(),'another query')
            tabs.reload.click()
            view.reload.assert_called_once_with()
            tabs.focus_url()
            QTest.keyClicks(tabs.address,'example.net')
            view.setFocus()
            self.assertFalse(tabs.address.hasFocus())
            view.loadFinished.emit(True)
            self.assertEqual(tabs.address.text(),'example.net')
            tabs.submit()
            view.urlChanged.emit(view.url())
            self.assertEqual(tabs.address.text(),'https://example.net')
            tabs.focus_url()
            QTest.keyClicks(tabs.address,'abandoned draft')
            tabs.action('back')
            view.setUrl(QUrl('https://example.org'))
            view.urlChanged.emit(view.url())
            self.assertEqual(tabs.address.text(),'https://example.org')

    def test_fullscreen_returns_to_a_hidden_browser_tile(self):
        class View(QWidget):
            def setUrl(self,url):self.current=url
            def url(self):return self.current
        tile=QWidget()
        self.addCleanup(sip.delete,tile)
        with patch.object(browser_tabs,'engine_available',return_value=True):
            tabs=browser_tabs.Tabs(Api(self.home))
        tabs.api.data['Browser']={'videoFullscreen':'Fill display'}
        tabs.setParent(tile)
        tile.show()
        with patch.object(browser_tabs,'load_engine',return_value=(Mock(),View)), \
                patch.object(tabs,'web_view',side_effect=View):
            tabs.navigate('example.org')
        app.processEvents()
        view=tabs.stack.currentWidget()
        view.page=Mock()
        view.settings=Mock()
        view.history=Mock()
        view.history().canGoBack.return_value=False
        view.history().canGoForward.return_value=False
        request=Mock()
        request.toggleOn.return_value=True
        request.origin.return_value=view.url()
        tabs.fullscreen(view,request)
        request.accept.assert_called_once_with()
        video=tabs.video
        self.assertIs(tabs.stack.currentWidget(),video.slot)

        # Home minimizes only the separate video window. Switching back resumes it.
        video.showMinimized()
        app.processEvents()
        self.assertTrue(video.isMinimized())
        video.showFullScreen()
        app.processEvents()
        self.assertIs(tabs.video,video)
        self.assertIs(view.window(),video)
        view.page().triggerAction.assert_not_called()

        # On Home, a draft typed before minimizing the tile must survive restore.
        video.showMinimized()
        app.processEvents()
        tabs.focus_url()
        QTest.keyClicks(tabs.address,'new query')
        tile.hide()
        self.assertIsNone(tabs.video)
        self.assertFalse(video.isVisible())
        view.page().triggerAction.assert_called_once_with(tabs.web.QWebEnginePage.WebAction.ExitFullScreen)
        tile.show()
        app.processEvents()
        self.assertIs(tabs.stack.currentWidget(),view)
        self.assertEqual(tabs.stack.count(),1)
        self.assertTrue(view.isVisible())
        self.assertEqual(tabs.address.text(),'new query')

    def test_missing_bindings_offer_the_external_launcher(self):
        api=Api(self.home)
        api.data={'Browser':{'browser':'Built-in tabs'}}
        api.toast=Mock()
        with patch.object(browser_tabs,'engine_available',return_value=False):
            browser=browser_tabs.create(api)
            self.addCleanup(sip.delete,browser)
            self.assertIsInstance(browser,browser_tabs.Browser)
            api.toast.assert_called_once()


if __name__=='__main__':
    if '--test' in sys.argv:sys.argv.remove('--test')
    main(verbosity=2)
