"""Tab groups for explicitly joined KWin windows."""
from common import *
from saved_groups import current_group, saved_groups, save_group

class WindowBar(QTabBar):
    def __init__(self,workspace):
        super().__init__()
        self.workspace=workspace
        self._detach_wid=None
        self.setDocumentMode(True)
        self.setDrawBase(False)
        self.setExpanding(False)
        self.setUsesScrollButtons(True)
        self.setElideMode(Qt.TextElideMode.ElideRight)
        self.setAccessibleName('Joined windows')
        self.setMinimumWidth(0)
        self.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Fixed)
        self.setIconSize(QSize(16,16))
        self.setStyleSheet("""
          QTabBar::tab {color:#e8dff7;font-size:12px;background:#292334;
            border:1px solid #463b58;border-radius:8px;padding:6px 12px;margin-right:5px;max-width:148px}
          QTabBar::tab:hover {background:#403252}
          QTabBar::tab:selected {background:#53406f;border-color:#cbb1f8;color:#fffaff}
          QTabBar:focus::tab:selected {border-color:white}
        """)
    def wheelEvent(self,e):
        if not self.count():return super().wheelEvent(e)
        d=wheel_delta(self,e)
        if not d:e.accept();return
        if e.modifiers()==MOD.ControlModifier:
            i=self.tabAt(e.position().toPoint())
            if i>=0:
                self.workspace.host.external_tab(self.tabData(i),1 if d<0 else -1)
                e.accept();return
        self.setCurrentIndex((self.currentIndex()-d)%self.count())
        e.accept()
    def mousePressEvent(self,e):
        index=self.tabAt(e.position().toPoint())
        if e.button()==Qt.MouseButton.MiddleButton:
            self._detach_wid=self.tabData(index) if index>=0 else None
            e.accept();return
        if e.button()==Qt.MouseButton.LeftButton and index>=0 and index==self.currentIndex():
            # Qt normally resolves the index again after tabBarClicked. A refit
            # can consume a pending close and put a different tab at that point.
            self.tabBarClicked.emit(index)
            e.accept();return
        super().mousePressEvent(e)
    def mouseReleaseEvent(self,e):
        if e.button()==Qt.MouseButton.MiddleButton:
            wid,self._detach_wid=self._detach_wid,None
            index=self.tabAt(e.position().toPoint())
            if wid and index>=0 and self.tabData(index)==wid:self.workspace.detach(wid)
            e.accept()
        else:super().mouseReleaseEvent(e)

class LinkedWindow(QWidget):
    def __init__(self,host,key):
        super().__init__()
        self.host=host
        self.key=key
        self.wid=host.linked[key]['id']
        self.members=[self.wid]
        self.dead=False
        self._observed=None
        self.strip=QWidget()
        line=QHBoxLayout(self.strip)
        line.setContentsMargins(7,0,7,5)
        line.setSpacing(5)
        self.strip.setFixedHeight(39)
        self.tabs=WindowBar(self)
        line.addWidget(self.tabs,1)
        self.add=tool(host.api,'Apps','Join another window',self.add_window)
        self.add.setCursor(Qt.CursorShape.PointingHandCursor)
        self.pin=tool(host.api,'pin','Save window group',self.save_tabs)
        self.pin.setCursor(Qt.CursorShape.PointingHandCursor)
        self.pin.setStyleSheet('QToolButton:checked {background:#594476; border:1px solid #b698e8}')
        line.addWidget(self.pin)
        line.addWidget(self.add)
        self.detach_button=simple('−  Detach',lambda:self.detach(self.wid))
        self.detach_button.setAccessibleName('Detach selected window')
        self.detach_button.setStyleSheet("""
           QPushButton {background:#d6bcff;color:#251936;border:none;padding:6px 11px;
            border-radius:13px;font-size:12px;font-weight:600}
           QPushButton:hover,QPushButton:focus {background:#f2deff}
        """)
        line.addWidget(self.detach_button)
        space=QVBoxLayout(self)
        space.setSizeConstraint(QLayout.SizeConstraint.SetNoConstraint)
        space.addStretch()
        self.title=label('','heading')
        self.title.setAlignment(C)
        space.addWidget(self.title)
        self.fit=simple('Fit window',lambda:self.select(self.wid),primary=True)
        row(space,None,self.fit,None)
        space.addStretch()
        self.tabs.currentChanged.connect(self.choose)
        self.tabs.tabBarClicked.connect(self.refit)
        host.links.groups_changed.connect(self.update_state)
        self.update_state()

    def update_pin(self):
        group=current_group(self)
        stored=bool(group and group in saved_groups(self.host.api))
        self.pin.setEnabled(bool(group and self.host.links.live))
        self.pin.setCheckable(stored)
        self.pin.setChecked(stored)
        tip='Manage saved window groups' if stored else 'Save window group'
        if not group:tip='Each window needs an app ID to save the group'
        self.pin.setAccessibleName(tip)
        self.pin.setToolTip(tip)

    def save_tabs(self):
        if self.dead:return
        self.host.links.flush_status()
        if current_group(self) in saved_groups(self.host.api):
            self.update_pin()
            self.host.center.open_page('Apps')
            self.host.center.groups_button.click()
        else:save_group(self)

    def add_window(self):
        center=self.host.center
        center.open_page('Apps')
        center.join_target=self.key
        if not center.fit_mode.isChecked():center.fit_mode.click()

    def refit(self,i):
        if i>=0 and self.tabs.tabData(i)==self.wid:self.select(self.wid)

    def choose(self,i):
        if i>=0:self.select(self.tabs.tabData(i))

    def render(self,records):
        # A manual fit supersedes Horizon's pending launch, even if the user
        # detaches the window again before that launch finishes settling.
        launch=getattr(self.host.links,'_brave_launch',None)
        if launch is not None:launch.joined.update(self.members)
        # Preserve scroll position and keyboard focus while captions change.
        with QSignalBlocker(self.tabs):
            while self.tabs.count()>len(self.members):
                self.tabs.removeTab(self.tabs.count()-1)
            for i,wid in enumerate(self.members):
                info=records[wid]
                if i==self.tabs.count():self.tabs.addTab('')
                title=' '.join(info['title'].split())
                app=info['app']
                if sum(records[v]['app']==app for v in self.members)>1:app=title or app
                self.tabs.setTabData(i,wid)
                self.tabs.setTabIcon(i,self.host.links.icon(info))
                self.tabs.setTabText(i,app[:42].replace('&','&&'))
                self.tabs.setTabToolTip(i,title.replace('<','‹')+'\nCtrl+wheel to switch supported app tabs')
                if wid==self.wid:self.tabs.setCurrentIndex(i)
        active=records.get(self.wid)
        self.fit.setEnabled(bool(active))
        self.update_pin()
        if active:self.host.linked[self.key]=active
        self.title.setText(active['app'] if active else 'Window closed')
        self.detach_button.setToolTip('Detach without closing the application' if active else 'Remove this empty workspace')

    def update_state(self):
        if self.dead:return
        links=self.host.links
        records={v['id']:v for v in links.windows}
        self.members=[v for v in self.members if v in records]
        previous=self._observed
        self._observed=next((v for v in self.members if records[v]['active'] and not records[v]['minimized']),None)
        # Several Alt+Tab selections can reach KWin in a single status batch.
        # Park skipped tabs against the final snapshot, never the next target.
        recent=[wid for wid in links._batch_active if wid in self.members and
                (not records[wid]['minimized'] or records[wid].get('tucked'))]
        selected=self._observed or (recent[-1] if recent else None)
        for wid in recent:
            if wid not in (self.wid,selected):links.park(wid)
        # A status flushed as the group hides can report another tab coming
        # forward. Park it too, keeping the binding that is being hidden.
        if selected and selected!=self.wid and links.parking_window==self.wid:
            links.park(selected)
        # Alt+Tab and KDE's overview can bring an inactive member forward.
        elif (selected and selected not in (previous,self.wid) and self.isVisible()
                and selected not in links._pending_hide and self not in links._pending_fit):
            self.select(selected,activate=False)
            return
        if self.members and self.wid not in self.members:
            # A background close changes the binding, not the user's focus.
            # Only continue a foreground group with a tab it can safely show.
            resume=None
            if previous==self.wid and self.isVisible() and links.parking_window!=self.wid:
                resume=next((wid for wid in self.members if not records[wid]['minimized']
                             or wid in links._parked),None)
            if self.select(resume or self.members[0],activate=False) and resume:
                links.fit(self,resume=True)
            return
        self.render(records)

    def select(self,wid,*,activate=True):
        if self.dead or sip.isdeleted(self):return False
        links=self.host.links
        # A close can still be queued when a tab or Fit action is clicked.
        # Refresh while the old binding and member list are still consistent.
        links.flush_status()
        if self.dead or sip.isdeleted(self) or not links._known(wid):return False
        old=self.wid
        if wid!=self.wid or not self.members:
            if not links.bind(self,wid,activate=False):return False
            if wid not in self.members:self.members.append(wid)
            self.wid=wid
            self.render({w['id']:w for w in links.windows})
        # Fit first on an existing tile. This avoids a delayed focus request
        # and an intermediate status with both tabs minimized on rapid clicks.
        if activate:
            links._pending_fit.pop(self,None)
            if old!=wid:self._observed=None
            links.fit(self)
        if self.dead or sip.isdeleted(self) or self.wid!=wid:return False
        if old!=wid and old in self.members:links.park(old)
        if activate or (wid==self._observed and self.isVisible()):self.host.current=self.key
        return True

    def detach(self,wid):
        if self.dead:return
        self.host.links.flush_status()
        if wid in self.members:self.members.remove(wid)
        self.host.links.release_parked([wid])
        if not self.members:
            self.host.remove(self.key)
        elif self.wid not in self.members:
            self.select(self.members[0])
        else:
            self.update_state()

    def release(self):
        if self.dead:return
        self.dead=True
        self.host.links.unbind(self)
        self.host.links.release_parked(self.members)
