"""Ion Horizon tabs. No user browser profile, remote debugging, or native JS bridge."""
from common import *
from personal import Browser, key, DEFAULT_SITES
from browser_horizon import Horizon, APPS_ROW

def _bindings_path():
    import PyQt6
    folder=str(ROOT/'qt-bindings')
    if folder not in PyQt6.__path__:PyQt6.__path__.append(folder)


def engine_available():
    """Check for the bindings without loading Chromium to draw the Qt start page."""
    from importlib.util import find_spec
    _bindings_path()
    return all(find_spec('PyQt6.'+name) is not None
               for name in ('QtWebEngineCore','QtWebEngineWidgets'))


def load_engine():
    _bindings_path()
    from PyQt6 import QtWebEngineCore as web
    from PyQt6.QtWebEngineWidgets import QWebEngineView
    return web,QWebEngineView


def create(api):
    # Keep the launcher available when Qt WebEngine isn't installed.
    choice=api.get('Browser',{}).get('browser') or backend.default_browser()
    if choice=='Brave' and getattr(getattr(getattr(api,'host',None),'links',None),'live',False) is True:
        from brave_tile import BraveTile
        return BraveTile(api)
    if choice not in ('Built-in tabs','Ion tabs'):
        # Keep the chosen browser even when KWin cannot fit its window.
        return Browser(api,default_app=choice)
    try:
        return Tabs(api)
    except (ImportError, OSError):
        api.toast('Built-in tabs unavailable. Opening links with your default browser.')
        return Browser(api)


class TabStrip(QTabBar):
    def __init__(self,parent=None):
        super().__init__(parent)
        self._close_target=None
        self._left_down=False

    def tabInserted(self,index):
        super().tabInserted(index)
        # A page can close itself or move between middle press and release.
        # QTabBar keeps this identity with the tab as its index changes.
        self.setTabData(index,object())

    def tabSizeHint(self,index):
        width=max(93,min(176,self.width()//max(1,self.count())))
        return QSize(width,36)

    def minimumTabSizeHint(self,index):
        return QSize(93,36)

    def wheelEvent(self,e):
        if not self.count():return super().wheelEvent(e)
        delta=wheel_delta(self,e)
        if not delta:e.accept();return
        self.setCurrentIndex((self.currentIndex()-delta)%self.count())
        e.accept()

    def mousePressEvent(self,e):
        if e.button()==Qt.MouseButton.LeftButton:self._left_down=True
        if e.button()==Qt.MouseButton.MiddleButton:
            i=self.tabAt(e.position().toPoint())
            self._close_target=self.tabData(i) if i>=0 else None
            e.accept()
        else:super().mousePressEvent(e)

    def mouseReleaseEvent(self,e):
        if e.button()==Qt.MouseButton.LeftButton:self._left_down=False
        if e.button()==Qt.MouseButton.MiddleButton:
            target,self._close_target=self._close_target,None
            i=self.tabAt(e.position().toPoint())
            if target is not None and i>=0 and self.tabData(i) is target:
                self.tabCloseRequested.emit(i)
            e.accept()
        else:super().mouseReleaseEvent(e)

    def finish_drag(self):
        # Qt ignores selection changes while dragging and keeps an index
        # into the tab list until release. Finish only the strip's gesture
        # before a shortcut or a self-closing page changes that list.
        if not self._left_down:return
        self._left_down=False
        pos=QPointF(QCursor.pos())
        super().mouseReleaseEvent(QMouseEvent(QEvent.Type.MouseButtonRelease,
            self.mapFromGlobal(pos),pos,Qt.MouseButton.LeftButton,Qt.MouseButton.NoButton,MOD.NoModifier))



class VideoWindow(QWidget):
    """Host the original WebEngine view while a site uses the Fullscreen API."""
    def __init__(self,tabs,view,origin,in_widget=False):
        flags=Qt.WindowType.Widget if in_widget else Qt.WindowType.Window|Qt.WindowType.FramelessWindowHint
        super().__init__(tabs,flags)
        self.in_widget=in_widget
        self.setAttribute(Qt.WidgetAttribute.WA_QuitOnClose,False)
        self.setWindowTitle('Fullscreen video')
        self.setObjectName('videoScreen')
        self.setStyleSheet('QWidget#videoScreen { background:black }')
        self.tabs=tabs
        self.view=view
        self.origin=origin
        self.slot=QWidget()
        self.exiting=False
        self.box=QVBoxLayout(self)
        self.box.setContentsMargins(0,0,0,0)
        self.box.setSizeConstraint(QLayout.SizeConstraint.SetNoConstraint)
        self.tip=QLabel(self)
        self.tip.setTextFormat(Qt.TextFormat.PlainText)
        self.tip.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.tip.setStyleSheet('background:#ed271e39;color:#f5efff;border:1px solid #867499;'
                               'border-radius:16px;padding:8px 15px;font-size:14px')
        self.tip.setAccessibleName('Press Escape to leave fullscreen')
        self.timeout=QTimer(self,singleShot=True,interval=2400)
        self.timeout.timeout.connect(self.tip.hide)

    def present(self):
        stack=self.tabs.stack
        focus=QApplication.focusWidget()
        take_focus=focus is None or focus is self.tabs or self.tabs.isAncestorOf(focus)
        i=stack.indexOf(self.view)
        with QSignalBlocker(stack):
            stack.insertWidget(i,self.slot)
            stack.setCurrentWidget(self.slot)
            stack.removeWidget(self.view)
        self.box.addWidget(self.view)
        QApplication.instance().installEventFilter(self)
        if self.in_widget:
            self.old_proxy=self.tabs.focusProxy()
            self.tabs.setFocusProxy(self.view)
            self.tabs.set_video_mode(True)
            self.setGeometry(self.tabs.rect())
            self.show()
            self.raise_()
        else:
            screen=self.tabs.screen()
            if screen:
                self.setScreen(screen)
                self.setGeometry(screen.geometry())
            self.showFullScreen()
            self.activateWindow()
        self.view.show()
        if take_focus or not self.in_widget:self.view.setFocus()
        self.tip.show()
        self.tip.raise_()
        self.place_tip()
        self.timeout.start()

    def place_tip(self):
        hint='   ·   Esc' if self.width()<385 else '   ·   Esc to exit fullscreen'
        metrics=self.tip.fontMetrics()
        room=max(1,self.width()-metrics.horizontalAdvance(hint)-48)
        name=metrics.elidedText(self.origin,Qt.TextElideMode.ElideMiddle,room)
        self.tip.setText(name+hint)
        self.tip.adjustSize()
        self.tip.move(max(0,(self.width()-self.tip.width())//2),24)

    def resizeEvent(self,event):
        if hasattr(self,'tip'):self.place_tip()
        super().resizeEvent(event)

    def eventFilter(self,obj,event):
        if (not self.exiting and event.type() in (QEvent.Type.ShortcutOverride,QEvent.Type.KeyPress)
                and isinstance(obj,QWidget) and (obj is self or self.isAncestorOf(obj))):
            # A monitor-filling player is a separate window, outside the tab
            # strip's shortcut context. Handle the same keys in both modes.
            key,mods=event.key(),event.modifiers()
            if key==Qt.Key.Key_Escape:step=0
            elif (key in (Qt.Key.Key_Tab,Qt.Key.Key_Backtab) and
                  mods in (MOD.ControlModifier,MOD.ControlModifier|MOD.ShiftModifier)):
                step=-1 if key==Qt.Key.Key_Backtab or mods & MOD.ShiftModifier else 1
            else:return False
            event.accept()
            if event.type()==QEvent.Type.KeyPress:
                resume=not self.in_widget and self.isActiveWindow() and not self.isMinimized()
                if step:self.tabs.cycle(step)
                else:self.finish()
                if resume and self.exiting and self.tabs.isVisible():self.tabs.window().activateWindow()
            return True
        return False

    def closeEvent(self,event):
        event.ignore()
        self.finish()

    def finish(self,notify=True):
        if self.exiting:return
        self.exiting=True
        QApplication.instance().removeEventFilter(self)
        self.timeout.stop()
        tabs,view=self.tabs,self.view
        focus=QApplication.focusWidget()
        reclaim=focus is self or (focus is not None and self.isAncestorOf(focus))
        tabs.video=None
        if self.in_widget:
            tabs.setFocusProxy(self.old_proxy)
            tabs.set_video_mode(False)
        if notify and not sip.isdeleted(view):
            view.page().triggerAction(tabs.web.QWebEnginePage.WebAction.ExitFullScreen)
        stack=tabs.stack
        index=stack.indexOf(self.slot)
        if index>=0 and not sip.isdeleted(view):
            self.box.removeWidget(view)
            with QSignalBlocker(stack):
                stack.removeWidget(self.slot)
                stack.insertWidget(index,view)
                stack.setCurrentIndex(tabs.tabs.currentIndex())
            self.slot.deleteLater()
            current=stack.currentWidget()
            if current==view:
                view.show()
                tabs.update_bar(view,preserve_draft=True)
            # Reparenting the player can send focus to a sidebar button.
            # Keep it in the newly selected tab only if it belonged to us.
            if reclaim and current is not None and tabs.isVisible():
                (current.q if isinstance(current,Horizon) else current).setFocus()
            # A minimized player was already invisible before switching tabs.
            # In that case there is no second visibleChanged(False) on return.
            if not view.isVisible():
                view.settings().setAttribute(tabs.web.QWebEngineSettings.WebAttribute.FullScreenSupportEnabled,False)
        self.hide()
        self.deleteLater()


class Tabs(QWidget):
    def __init__(self,api):
        super().__init__()
        self.api=api
        if not engine_available():raise ImportError('Qt WebEngine bindings not installed')
        self.web=self.viewClass=None
        self.video=None
        self.setMinimumSize(0,0)
        self.setStyleSheet("""
          QTabBar {background:transparent;font-size:13px;font-weight:550}
          QTabBar::tab {color:#ece0fc;background:transparent;border-radius:10px;padding:2px 10px;margin:1px 3px}
          QTabBar::tab:hover {background:#362947}
          QTabBar::tab:selected {background:#443557;color:#faf6ff}
          QTabBar::close-button {image:url("@close");width:12px;height:12px;padding:3px;border-radius:8px;right:7px}
          QTabBar::close-button:hover {background:#785370}
          QTabBar QToolButton {background:#211c30;border:none;border-radius:5px;padding:0}
          QFrame#location {background:#211c30;border:none}
          QLineEdit#url {background:#171521;color:#f7efff;placeholder-text-color:#c4b6da;
             font-size:13px;padding:3px 10px;border-radius:16px;border:1px solid transparent}
          QLineEdit#url:focus {border-color:#a480d2}
          QPushButton#nav {padding:0;background:transparent;border:none;border-radius:14px;font-size:18px}
          QPushButton#nav:hover,QPushButton#nav:focus {background:#433759}
        """.replace('@close',api.asset('close.svg')))
        box=QVBoxLayout(self);box.setContentsMargins(3,2,3,3);box.setSpacing(0)
        box.setSizeConstraint(QLayout.SizeConstraint.SetNoConstraint)
        self.tabs=TabStrip();self.tabs.setExpanding(False);self.tabs.setTabsClosable(True)
        self.tabs.setDocumentMode(True);self.tabs.setDrawBase(False)
        self.tabs.setMovable(True)
        self.tabs.setElideMode(Qt.TextElideMode.ElideRight)
        self.tabs.setIconSize(QSize(16,16))
        self.tabs.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Fixed)
        self.stack=QStackedWidget()
        self.stack.setMinimumSize(0,0)
        self.stack.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Ignored)
        self.tabs.currentChanged.connect(self.switched)
        self.tabs.currentChanged.connect(self.refresh_rail)
        self.tabs.tabCloseRequested.connect(self.close_tab)
        self.tabs.tabMoved.connect(self.moved)
        def nav(text,tip,fn,pic=None):
            b=simple(text,fn,pic)
            b.setObjectName('nav');b.setToolTip(tip);b.setAccessibleName(tip);b.setFixedSize(29,29)
            b.setIconSize(QSize(18,18))
            return b
        self.plus=nav('+','New tab',self.new_tab)
        self.chrome=QWidget()
        chrome=QVBoxLayout(self.chrome)
        chrome.setContentsMargins(0,0,0,0);chrome.setSpacing(0)
        bar=row(chrome,self.tabs,self.plus)
        bar.setSpacing(2);bar.setContentsMargins(4,3,4,5)
        bar.setStretch(0,1)
        bar.setAlignment(Qt.AlignmentFlag.AlignLeft)
        self.address=QLineEdit();self.address.setObjectName('url');self.address.setPlaceholderText('Search or enter address')
        self._address_page=None
        self.address.setFixedHeight(33)
        self.address.setMinimumWidth(0);self.address.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Fixed)
        Browser.attach_suggestions(self.address,api,lambda url:self.navigate(url))
        self.address.setAccessibleName('Address');self.address.returnPressed.connect(self.submit)
        settings=self.address.addAction(api.icon('settings'),QLineEdit.ActionPosition.LeadingPosition)
        settings.setText('Browser settings')
        settings.triggered.connect(self.options)
        self.back=nav('','Back',lambda:self.action('back'),api.icon('back'))
        forward=api.icon('back').pixmap(36,36).transformed(QTransform().rotate(180))
        self.forward=nav('','Forward',lambda:self.action('forward'),QIcon(forward))
        self.reload=nav('↻','Reload',lambda:self.action('reload'))
        self.external=nav('↗','Open externally',self.outside)
        self.more=nav('','More',self.menu,api.icon('more'))
        strip=QFrame();strip.setObjectName('location')
        line=QHBoxLayout(strip);line.setContentsMargins(8,6,8,6);line.setSpacing(5)
        for b in (self.back,self.forward,self.reload,self.address,self.external,self.more):
            line.addWidget(b,1 if b is self.address else 0)
        chrome.addWidget(strip)
        box.addWidget(self.chrome);box.addWidget(self.stack,1)
        for seq,fn in [('Ctrl+T',self.new_tab),('Ctrl+W',lambda:self.close_tab(self.tabs.currentIndex())),
                       ('Ctrl+L',self.focus_url),('Ctrl+Tab',lambda:self.cycle(1)),('Ctrl+Shift+Tab',lambda:self.cycle(-1)),
                       ('Alt+Left',self.back.click),('Alt+Right',self.forward.click),
                       ('Ctrl+R',self.reload.click)]:
            key(self,seq,fn)
        self.new_tab()
        api.changed.connect(self.preference)
        QApplication.styleHints().colorSchemeChanged.connect(self.system_colors)

    def resizeEvent(self,event):
        self.fit_bar()
        if self.video and self.video.in_widget:self.video.setGeometry(self.rect())

    def set_video_mode(self,enabled):
        self.chrome.setVisible(not enabled)
        tile=self.parentWidget()
        if tile is not None and hasattr(tile,'set_video_mode'):
            tile.set_video_mode(enabled)

    def hideEvent(self,event):
        # A hidden tile must reclaim its view. KWin can minimize the separate
        # fullscreen window for Home without ending the site's fullscreen session.
        if self.video and not event.spontaneous():self.video.finish()
        super().hideEvent(event)

    def is_web_view(self,view):
        return self.viewClass is not None and isinstance(view,self.viewClass)

    def fit_bar(self):
        on_page=self.is_web_view(self.stack.currentWidget())
        self.external.setVisible(on_page and self.width()>400)
        self.forward.setVisible(on_page and self.width()>290)
        self.reload.setVisible(self.width()>228)
        self.tabs.setMaximumWidth(max(1,min(self.width()-48,self.tabs.count()*176)))

    def options(self):
        self.api.settings('Browser')

    def menu(self):
        menu=QMenu(self)
        menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        menu.addAction(self.api.icon('Browser'),'New tab',self.new_tab)
        home=self.stack.currentWidget()
        if isinstance(home,Horizon):
            menu.addAction('Recent sites',home.history)
        else:
            menu.addAction('Recent sites',self.recent_sites)
            menu.addAction('Open externally',self.outside)
            menu.addAction('Reload',lambda:self.action('reload'))
        menu.addAction(self.api.icon('Downloads'),'Downloads',lambda:self.api.launch('Downloads'))
        sites=menu.addMenu('Suggested sites')
        for pair in self.api.get('Browser',{}).get('sites',DEFAULT_SITES):
            if not isinstance(pair,(list,tuple)) or len(pair)!=2 or not all(isinstance(v,str) and v for v in pair):continue
            name,url=pair
            sites.addAction(name.replace('&','&&'),lambda checked=False,u=url:self.navigate(u))
        sites.setEnabled(bool(sites.actions()))
        apps=menu.addMenu('Widgets')
        for name in APPS_ROW:
            apps.addAction(self.api.icon(name),name,lambda checked=False,k=name:self.api.launch(k))
        menu.addSeparator()
        menu.addAction(self.api.icon('settings'),'Browser settings',self.options)
        menu.popup(self.more.mapToGlobal(QPoint(0,self.more.height())))

    def recent_sites(self):
        self.new_tab()
        self.stack.currentWidget().history()

    def focus_url(self,*,preserve_draft=False):
        if self.video and self.video.in_widget:self.video.finish()
        self.address.suggestions.dismiss()
        self.address.setFocus()
        if not (preserve_draft and self.address.isModified()):self.address.selectAll()

    def cycle(self,step):
        self.tabs.finish_drag()
        if self.tabs.count():self.tabs.setCurrentIndex((self.tabs.currentIndex()+step)%self.tabs.count())

    def finish_address_edit(self):
        self.address.suggestions.dismiss()
        self.address.setModified(False)

    def action(self,cmd):
        if self.video:self.video.finish()
        view=self.stack.currentWidget()
        if self.is_web_view(view):
            self.finish_address_edit()
            getattr(view,cmd)()

    def outside(self):
        view=self.stack.currentWidget()
        if self.is_web_view(view) and Browser.valid(view.url().toString()):
            self.api.rpc('web',{'url':view.url().toString()})

    def refresh_rail(self):
        host=getattr(self.api,'host',None)
        if host is not None:
            for button in getattr(host,'buttons',()):
                if button.name=='Browser':button.update()

    def focus_browser(self):
        video=self.video
        if not video or video.exiting:return False
        if not video.in_widget:
            if video.isMinimized():video.showFullScreen()
            video.activateWindow()
        video.view.setFocus()
        return True

    def new_tab(self,*,focus=True):
        self.tabs.finish_drag()
        if self.video:self.video.finish()
        page=Horizon(self.api,self.navigate,self.submit_text)
        i=self.stack.addWidget(page)
        self.tabs.addTab(self.api.icon('Browser'),'New tab')
        self.tabs.setCurrentIndex(i)
        self.switched(i)
        if focus and self.isVisible():self.focus_url()

    def close_tab(self,i):
        if not 0<=i<self.stack.count():return
        self.tabs.finish_drag()
        current=i==self.tabs.currentIndex()
        if current:
            # A site can close itself while the user types in another tile
            # or a panel. Check ownership before removing the focused page.
            focused=QApplication.focusWidget()
            resume=focused is self or self.isAncestorOf(focused)
            if self.video:
                resume=resume or focused is self.video or self.video.isAncestorOf(focused)
                self.video.finish()
            # While another window or dialog is active, Qt remembers Home's
            # last control. Retire a stale target without arming another tab.
            if not resume and self.isAncestorOf(self.window().focusWidget()):
                self.setFocus()
        page=self.stack.widget(i)
        self.stack.removeWidget(page);page.deleteLater()
        self.tabs.removeTab(i)
        self.refresh_rail()
        # A background page can close itself while someone is typing or watching video.
        if not current:
            self.fit_bar()
            return
        if not self.tabs.count():self.new_tab(focus=False)
        else:self.switched(self.tabs.currentIndex())
        if resume:self.focus_url(preserve_draft=True)

    def switched(self,i):
        if self.video:
            if i==self.stack.indexOf(self.video.slot):return
            self.video.finish()
        if 0<=i<self.stack.count():
            self.stack.setCurrentIndex(i)
            self.update_bar(self.stack.widget(i),preserve_draft=True)

    def moved(self,source,destination):
        if self.video:self.video.finish()
        page=self.stack.widget(source)
        if page is None:return
        self.stack.removeWidget(page)
        self.stack.insertWidget(destination,page)
        self.switched(self.tabs.currentIndex())

    def switch_address(self,view):
        # The editor is shared. Keep unfinished text with the page so moving
        # tabs, or opening a different tab from a sidebar preview, is harmless.
        field=self.address
        old=self._address_page
        # Controls and Hide widgets remember a widget, not its owning tab.
        # Dismissal must never resume a different page's address draft.
        host=self.window()
        center=getattr(host,'center',None)
        if getattr(center,'return_focus',None) is field:center.return_focus=None
        if getattr(host,'_hidden_focus',None) is field:host._hidden_focus=None
        if old is not None and field.isModified() and self.stack.indexOf(old)>=0:
            cursor=field.cursorPosition()
            anchor=cursor
            if field.hasSelectedText():
                anchor=field.selectionEnd() if cursor==field.selectionStart() else field.selectionStart()
            old._address_draft=(field.text(),anchor,cursor)
        field.suggestions.dismiss()
        self._address_page=view
        draft=getattr(view,'_address_draft',None)
        if draft is None:
            field.setModified(False)
            return
        del view._address_draft
        text,anchor,cursor=draft
        field.setText(text)
        field.setSelection(anchor,cursor-anchor)
        field.setModified(True)

    def update_bar(self,view,*,preserve_draft=False):
        if self.stack.currentWidget()!=view:return
        is_web=self.is_web_view(view)
        if view is not self._address_page:self.switch_address(view)
        # A slow response can arrive after the user starts typing another
        # query. Keep that edit even if focus moved to a menu in the meantime.
        if not (preserve_draft and self.address.isModified()):
            self.address.suggestions.dismiss()
            self.address.setText(view.url().toString() if is_web else '')
            self.address.setCursorPosition(0)
        self.fit_bar()
        self.back.setEnabled(is_web and view.history().canGoBack())
        self.forward.setEnabled(is_web and view.history().canGoForward())
        self.reload.setEnabled(is_web);self.external.setEnabled(is_web)

    def submit(self):
        self.submit_text(self.address.text())

    def submit_text(self,text):
        Browser.submit_input(self.api,text,self.navigate)

    def preference(self,k):
        if k=='Browser':
            # Fullscreen leaves a placeholder in the stack while the player owns the view.
            if self.video:self.colors(self.video.view)
            for i in range(self.stack.count()):
                view=self.stack.widget(i)
                if self.is_web_view(view):self.colors(view)

    def system_colors(self):
        if self.api.get('Browser',{}).get('scheme')=='System':self.preference('Browser')

    def changeEvent(self,event):
        super().changeEvent(event)
        if event.type()==QEvent.Type.PaletteChange and hasattr(self,'stack'):
            self.system_colors()

    def colors(self,view):
        theme=self.api.get('Browser',{}).get('scheme','Dark')
        scheme=QApplication.styleHints().colorScheme()
        dark=scheme==Qt.ColorScheme.Dark or (scheme==Qt.ColorScheme.Unknown and
              QApplication.palette().color(QPalette.ColorRole.Window).lightness()<128)
        view.page().setBackgroundColor(QColor('#171521' if theme=='Dark' or dark else '#ffffff'))
        view.settings().setAttribute(self.web.QWebEngineSettings.WebAttribute.ForceDarkMode,theme=='Dark')

    def navigate(self,url):
        url=Browser.address(url)
        if not Browser.valid(url):
            self.api.toast('Use an HTTP or HTTPS address.');return
        if self.video:self.video.finish()
        view=self.stack.currentWidget()
        if not self.is_web_view(view):
            if self.web is None:
                try:self.web,self.viewClass=load_engine()
                except (ImportError,OSError):
                    # A module may exist but have missing native dependencies.
                    self.api.toast('Built-in tabs unavailable. Opening links with your default browser.')
                    self.api.rpc('web',{'url':url})
                    return
            idx=self.stack.currentIndex()
            home=view
            view=self.web_view()
            self.stack.removeWidget(home);home.deleteLater()
            self.stack.insertWidget(idx,view)
            self.stack.setCurrentIndex(idx)
        self._address_page=view
        self.finish_address_edit()
        view.setUrl(QUrl(url));view.setFocus()

    def fullscreen(self,view,request):
        if not request.toggleOn():
            request.accept()
            if self.video and self.video.view is view:self.video.finish(False)
            return
        origin=request.origin()
        if (self.video or view is not self.stack.currentWidget() or not view.isVisible() or
                origin.scheme() not in ('http','https') or not origin.host()):
            request.reject()
            return
        embedded=self.api.get('Browser',{}).get('videoFullscreen')!='Fill display'
        self.video=VideoWindow(self,view,origin.host(QUrl.ComponentFormattingOption.EncodeUnicode),embedded)
        request.accept()
        self.video.present()

    def web_view(self):
        web=self.web
        # Horizon is a native widget. Start Chromium only on the first web navigation.
        api=self.api
        if not hasattr(api,'webProfile'):
            # Keep cookies and site preferences in an isolated, per-user Chromium store.
            profile=web.QWebEngineProfile('Ion',api)
            profile.setPersistentStoragePath(str(api.path.parent/'web-profile'))
            profile.setCachePath(str(api.path.parent/'web-cache'))
            profile.settings().setAttribute(web.QWebEngineSettings.WebAttribute.JavascriptCanOpenWindows,False)
            api.webProfile=profile
        class Page(web.QWebEnginePage):
            def acceptNavigationRequest(page,url,kind,main):
                if not main:return True
                if url.scheme() not in ('http','https','about'):return False
                nav=page.NavigationType
                if (kind in (nav.NavigationTypeLinkClicked,nav.NavigationTypeFormSubmitted)
                        and self.stack.currentWidget() is v):
                    self.finish_address_edit()
                return True
        v=self.viewClass()
        v.setPage(Page(self.api.webProfile,v))
        self.colors(v)
        v.settings().setAttribute(web.QWebEngineSettings.WebAttribute.FullScreenSupportEnabled,True)
        def allow_fullscreen(visible):
            # A hidden tab's delayed request can leave Chromium waiting for a
            # response even after Qt rejects it. Gate it before dispatch. The
            # live player can briefly hide while moving to its fullscreen host.
            if self.video and self.video.view is v:return
            v.settings().setAttribute(web.QWebEngineSettings.WebAttribute.FullScreenSupportEnabled,visible)
        v.page().visibleChanged.connect(allow_fullscreen)
        v.page().fullScreenRequested.connect(lambda r:self.fullscreen(v,r))
        def leave_video(*args):
            if self.video and self.video.view is v:self.video.finish()
        v.loadStarted.connect(leave_video)
        v.page().renderProcessTerminated.connect(leave_video)
        def tab_index():
            return self.stack.indexOf(self.video.slot if self.video and self.video.view is v else v)
        def title(text):
            i=tab_index()
            if i>=0:
                self.tabs.setTabText(i,(text or 'Tab')[:23].replace('&','&&'))
                self.tabs.setTabToolTip(i,text[:120])
        def loaded(ok):
            if self.stack.indexOf(v)<0:return
            self.update_bar(v,preserve_draft=True)
            url=v.url().toString()
            if ok and Browser.valid(url):
                history=self.api.get('horizon.visits',[])
                self.api.set('horizon.visits',[url]+[a for a in history if a!=url and Browser.valid(a)][:17])
        def request(r):
            if r.isUserInitiated() and r.requestedUrl().scheme() in ('http','https'):
                self.new_tab();self.navigate(r.requestedUrl().toString())
        v.page().newWindowRequested.connect(request)
        def tab_icon(image):
            i=tab_index()
            if i>=0:self.tabs.setTabIcon(i,image if not image.isNull() else self.api.icon('Browser'))
        v.iconChanged.connect(tab_icon)
        v.titleChanged.connect(title)
        v.urlChanged.connect(lambda _:self.update_bar(v,preserve_draft=True))
        v.loadFinished.connect(loaded)
        v.page().windowCloseRequested.connect(lambda:self.close_tab(tab_index()))
        return v
