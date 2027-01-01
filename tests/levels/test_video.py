"""Exercise fullscreen ownership and tab restoration in Qt, offline with a stub page."""
import os,sys
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock
sys.path.insert(0,str(Path(sys.argv[1]).resolve()))
sys.argv[:]=['Fullscreen regression','--test']
with TemporaryDirectory(dir=Path(__file__).resolve().parent) as home:
    os.environ.clear()
    os.environ.update(HOME=home,XDG_RUNTIME_DIR=home,PATH='/usr/bin:/bin',LANG='C.UTF-8',
                      QT_QPA_PLATFORM='offscreen',DBUS_SESSION_BUS_ADDRESS='unix:path=/nonexistent',
                      DBUS_SYSTEM_BUS_ADDRESS='unix:path=/nonexistent')
    from browser_tabs import Tabs
    from PyQt6.QtWidgets import QWidget,QApplication,QTabBar,QStackedWidget,QVBoxLayout
    from PyQt6.QtCore import QUrl,Qt,QEvent
    from PyQt6.QtTest import QTest
    app=QApplication([])
    class TestView(QWidget):
        def __init__(self):
            super().__init__()
            self.client=Mock()
            self.settings=Mock()
        def page(self):return self.client
    class Browser(Tabs):
        def __init__(self):
            QWidget.__init__(self)
            self.video=None
            self.api={'Browser':{'videoFullscreen':'Fill display'}}
            self.web=SimpleNamespace(QWebEnginePage=SimpleNamespace(WebAction=SimpleNamespace(ExitFullScreen=1)),
                                     QWebEngineSettings=SimpleNamespace(WebAttribute=SimpleNamespace(FullScreenSupportEnabled=2)))
            self.tabs=QTabBar()
            self.stack=QStackedWidget()
            box=QVBoxLayout(self)
            box.addWidget(self.tabs);box.addWidget(self.stack)
            self.update_bar=Mock()
            self.refresh_rail=Mock()
            self.focus_url=Mock()
            self.fit_bar=Mock()
            self.tabs.currentChanged.connect(self.switched)
            for title in ['First','Video','Last']:
                self.stack.addWidget(TestView());self.tabs.addTab(title)
            self.tabs.setCurrentIndex(1)
    browser=Browser()
    def pump():
        app.processEvents();app.sendPostedEvents(None,QEvent.Type.DeferredDelete)
    def request(view,expected=True,on=True,url='https://www.youtube.com/'):
        event=Mock()
        event.toggleOn.return_value=on
        event.origin.return_value=QUrl(url)
        browser.fullscreen(view,event);pump()
        assert (event.accept.call_count,event.reject.call_count)==((1,0) if expected else (0,1))
    first,video,last=[browser.stack.widget(i) for i in range(3)]
    request(video,False)
    browser.show();pump()
    request(first,False)
    for url in ['file:///tmp/local','about:blank','https:///missing','data:text/html,hello']:
        request(video,False,url=url)
    for action in ['Escape','site','close','switch','remove']:
        request(video)
        screen=browser.video
        assert screen.isFullScreen() and video.window()==screen and screen.origin=='www.youtube.com'
        assert browser.stack.count()==3 and browser.stack.widget(1)==screen.slot
        request(video,False)
        request(first,on=False)
        assert browser.video is screen
        video.client.reset_mock()
        if action=='Escape':QTest.keyClick(video,Qt.Key.Key_Escape)
        elif action=='site':request(video,on=False)
        elif action=='close':screen.close()
        elif action=='switch':browser.tabs.setCurrentIndex(2)
        else:browser.close_tab(1)
        pump()
        assert browser.video is None
        assert video.client.triggerAction.call_count==(0 if action=='site' else 1)
        assert browser.stack.widget(0)==first
        if action=='remove':
            assert browser.stack.count()==browser.tabs.count()==2 and browser.stack.widget(1)==last
        else:
            assert browser.stack.widget(1)==video and browser.stack.widget(2)==last
            assert browser.stack.currentWidget()==(last if action=='switch' else video)
            browser.tabs.setCurrentIndex(1);pump()
    browser.close();browser.deleteLater();pump()
    print('PASS fullscreen origin and foreground checks, Escape, site exit, window close, switching and removing tabs')
