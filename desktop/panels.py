import copy, sys, weakref
from common import *
from workspace import saved_board, caption, kind
from quick_switch import QuickSwitch, LayoutFeedback, snapshot

class MuteSwitch(QCheckBox):
    def __init__(self,api):
        super().__init__('Mute banners')
        self.api=api
        self.read_setting('dnd')
        self.toggled.connect(lambda value:api.set('dnd',value))
        api.changed.connect(self.read_setting)

    def read_setting(self,name):
        if name=='dnd':
            with QSignalBlocker(self):self.setChecked(bool(self.api.get(name,False)))


class Shade(QWidget):
    def __init__(self,h):
        super().__init__(h)
        self.h=h
        self.focus_target=h._panel_focus()
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.setObjectName('shade')
        self.setStyleSheet('#shade{background:rgba(9,6,18,148);}')
    def mousePressEvent(self,e):
        if not self.h.panel.geometry().contains(e.position().toPoint()):self.h.close_panel()

class Panels:
    def show_panel(self,name,width,height):
        from desktop import Header
        self.close_panel();self.modal=Shade(self);self.panel=QFrame(self.modal);self.panel.setObjectName('panel')
        self.ps=QSize(width,height);self.maxpanel=False
        self.place_panel()
        v=QVBoxLayout(self.panel);v.setContentsMargins(9,3,9,11);v.setSpacing(7)
        v.addWidget(Header(self.panel,self,name,True))
        box=QVBoxLayout();box.setContentsMargins(10,0,10,6);box.setSpacing(9);v.addLayout(box,1)
        self.modal.show();self.modal.raise_()
        self.panel.setFocusPolicy(Qt.FocusPolicy.ClickFocus);self.panel.setFocus()
        if self.motion:
            r=self.panel.geometry();animate(self.panel,b'geometry',r.translated(0,20),r,210)
        return box
    def zoom_panel(self):
        self.maxpanel=not self.maxpanel;self.place_panel()
    def place_panel(self):
        self.modal.setGeometry(self.rect())
        animation=getattr(self.panel,'_fadeAnim',None)
        if animation:animation.stop()
        if isinstance(self.panel,QuickSwitch):
            self.panel.place()
            return
        lim=self.size()-QSize(40,36)
        size=lim if self.maxpanel else self.ps.boundedTo(lim)
        r=QRect(QPoint(),size);r.moveCenter(self.rect().center());self.panel.setGeometry(r)
    def close_panel(self):
        if getattr(self,'layoutFeedback',None):self.layoutFeedback.dismiss()
        if not self.modal:return
        modal=self.modal
        self.panel=self.modal=None
        target=modal.focus_target()
        # A click on the shade can close Apps while Controls stays open.
        # Let Controls return to the original editor when it closes later.
        old=getattr(self.center,'return_focus',None)
        if old is not None and not sip.isdeleted(old) and modal.isAncestorOf(old):
            self.center.return_focus=target
        # Restore before hiding. Qt's default next tab stop can be a
        # different widget's header button, which Space would activate.
        focused=self.focusWidget()
        if focused is modal or modal.isAncestorOf(focused):
            if not self._restore_control(target):self.area.setFocus()
        modal.hide();modal.deleteLater()
    def settings(self,name='Home',instance=''):
        import preferences
        self.settings_key=instance
        box=self.show_panel('Settings',935,665)
        page=preferences.create(name,self.api)
        box.addWidget(page)
        page.show();page.focusSearch()
    def apps(self):
        from launcher import AppLauncher
        box=self.show_panel('Apps',524,455)
        launcher=AppLauncher(self)
        box.addWidget(launcher,1)
        launcher.query.setFocus()
    def edit_pins(self):
        box=self.show_panel('Edit pins',470,595);box.addWidget(label('Drag pins on the sidebar to change their order. Alt + 1–9 opens the first nine.'))
        buttons=scrollbox(box)
        def change(n,enable,check):
            if enable:
                if len(self.pins)>=14:
                    check.blockSignals(True);check.setChecked(False);check.blockSignals(False);self.toast('Unpin an app to make room.');return
                self.pins.append(n)
            else:self.pins.remove(n)
            self.api.set('pins',self.pins);self.window_list();self.redraw_rail()
        for n in APPS:
            if n=='Performance':continue
            b=QCheckBox(n);b.setIcon(self.api.icon(n));b.setChecked(n in self.pins)
            b.toggled.connect(lambda on,k=n,w=b:change(k,on,w));buttons.addWidget(b)
        box.addWidget(simple('Done',self.close_panel,primary=True))
    def live_sessions(self):
        """These widgets own work which a saved layout cannot reconstruct."""
        from session_drafts import has_draft
        browsers=self.browser_windows().values()
        for key,tile in self.tiles.items():
            body=tile.body
            if kind(key)=='Terminal' and getattr(getattr(body,'session',None),'running',False):
                yield key
            elif kind(key)=='Focus' and body.state in ('Focus','Paused'):
                yield key
            elif kind(key)=='Browser':
                # Opening a pinned site can leave the Horizon search box empty.
                if key in browsers or getattr(body,'ticket',None) is not None:
                    yield key
                    continue
                page=body
                if hasattr(body,'stack') and hasattr(body,'tabs'):
                    page=body.stack.currentWidget()
                    if body.tabs.count()>1 or body.video or body.is_web_view(page) or body.address.text():
                        yield key
                        continue
                if hasattr(page,'q') and page.q.text():
                    yield key
            elif has_draft(kind(key),body):
                yield key

    def _panel_focus(self):
        """Remember the workspace control for dismissal and layout Undo."""
        original=self.focusWidget()
        # Opening a panel dismisses the preview cards.
        if self.shelf.isAncestorOf(original):original=self.shelf.anchor
        # Tab can move keyboard focus to another copy without changing current.
        owner=page=None
        if isinstance(original,QLineEdit):
            owner=next((tile for tile in self.tiles.values() if tile.body.isAncestorOf(original)),None)
            if owner is not None and original is getattr(owner.body,'address',None):
                page=owner.body.stack.currentWidget()
        key=owner.name if owner is not None else ''
        name=original.accessibleName() if key else ''

        def target(*,undo=False):
            field=original
            tile=self.tiles.get(key)
            # Only a rebuilt tile needs a replacement editor. A surviving
            # browser may have closed the original tab and opened another.
            if undo and name and tile is not None and tile is not owner:
                matches=[w for w in tile.body.findChildren(QLineEdit)
                         if w.accessibleName()==name and w.isVisible() and w.isEnabled()]
                field=matches[0] if len(matches)==1 else None
            elif page is not None and tile is owner and tile.body.stack.currentWidget() is not page:
                field=None  # The shared address bar now belongs to a different tab.
            return field
        return target

    def layouts(self,message=''):
        self.close_panel()
        self.timer.stop()
        self.status.hide()
        presets=copy.deepcopy(self.api.get('layouts',STARTERS))[:6]
        def store():
            self.api.set('layouts',presets)
            self.layouts('✓   Layouts updated')
        def apply(item,minimized=(),current=None):
            board=saved_board(item.get('board',[]))
            self._keep_browsers_hidden(set(board).difference(minimized))
            # A preset replaces the board, but must never terminate a shell or lose a draft.
            self.parked={k:self.parked.get(k,self.bounds.get(k))
                         for k in self.live_sessions() if k not in board}
            self.lastLayoutName=item.get('name','')
            self.board=board
            self.minimized=set(minimized).intersection(board)
            if current is not None:self.current=current
            self.free=bool(item.get('free',False));self.clean=False;self.full='';self.pair=False
            self.bounds=copy.deepcopy(item.get('bounds',{}))
            self.splits=copy.deepcopy(item.get('splits',{}))
            self.close_panel();self.reconcile()
            if self.free and self.current:self.tiles[self.current].raise_()
            if current is None:self.focus_current()  # Undo restores focus after stacking.
        def use(item):
            previous=snapshot(self)
            previous['name']=getattr(self,'lastLayoutName','')
            full,clean,current=self.full,self.clean,self.current
            minimized=self.minimized.copy()
            parked=copy.deepcopy(self.parked)
            stacking=[w.name for w in self.area.children() if w in self.tiles.values()]
            def undo():
                apply(previous,minimized,current)
                for key in self.parked.keys() & parked.keys():self.parked[key]=parked[key]
                if full in self.board:self.full=full
                self.clean=clean
                self.arrange()
                if self.free:
                    for key in stacking:
                        if key in self.board:self.tiles[key].raise_()
                if not self._restore_control(focus_target(undo=True)):self.area.setFocus()
                self.toast('Previous layout restored')
            apply(item)
            self.layoutFeedback=LayoutFeedback(self,item['name']+' applied',undo)
        def save(i=None):
            if i is None and len(presets)>=6:return
            replace=i is not None;old=presets[i] if replace else {}
            edit=self.show_panel('Edit layout' if replace else 'Save current layout',438,245)
            name=QLineEdit(old.get('name',''));name.setMaxLength(40);name.setPlaceholderText('Layout name')
            edit.addWidget(name);edit.addWidget(label('Current widgets   ·   '+('   ·   '.join(map(caption,saved_board(self.board))) or 'Empty desktop')))
            def commit(key):
                text=name.text().strip()
                if not text:self.toast('Give the layout a name.');return
                if any(k!=i and p['name'].casefold()==text.casefold() for k,p in enumerate(presets)):self.toast('This layout name is already in use.');return
                if key=='rename':presets[i]['name']=text
                else:
                    snap=dict(name=text,**snapshot(self))
                    if replace:presets[i]=snap
                    else:presets.append(snap)
                self.lastLayoutName=text
                store()
            def confirm():
                pane=self.show_panel('Remove layout?',370,162)
                pane.addWidget(label(old['name']+' will be removed. Your current desktop stays open.'))
                row(pane,simple('Cancel',self.layouts),None,simple('Remove',lambda:(presets.pop(i),store()),primary=True))
            if replace:row(edit,simple('Delete',confirm),None,simple('Rename',lambda:commit('rename')),simple('Replace with current',lambda:commit('replace'),primary=True))
            else:row(edit,simple('Cancel',self.layouts),None,simple('Save layout',lambda:commit('save'),primary=True))
            name.returnPressed.connect(lambda:commit('rename' if replace else 'save'))
            name.setFocus()
        if self.linked and not message:message='Switching layouts detaches external windows'
        self.modal=Shade(self)
        focus_target=self.modal.focus_target
        self.modal.setStyleSheet('#shade{background:rgba(9,6,18,58)}')
        self.panel=QuickSwitch(self,presets,use,save,message)
        self.place_panel()
        self.modal.show();self.modal.raise_()
        self.panel.initial.setFocus()
        if self.motion:
            end=self.panel.pos()
            animate(self.panel,b'pos',end+QPoint(0,18),end,160)

    def all_alerts(self):
        # Session alerts must never enter self.notes, which aliases Api.data.
        return sorted(self.notes+getattr(self,'_session_alerts',[]),
                      key=lambda a:a.get('received',0),reverse=True)

    def unread(self,n):
        return any(not a.get('read') and (a['app']==n or n=='alerts')
                   for group in (self.notes,getattr(self,'_session_alerts',())) for a in group)

    def take_notifications(self):
        if not backend.alerts:return
        for a in backend.rpc('notifications',{}):
            if not self.api.get('previews',True):a.update(text='',title='New notification')
            if self.notes and all(self.notes[0].get(k)==a[k] for k in ('title','app','text')) and time.time()-self.notes[0].get('received',0)<4:continue
            self.notes.insert(0,{**a,'received':time.time()})
            if not self.api.get('dnd',False) and not self.clean:self.toast(a['app']+'   '+a['title'])
        self.notes=self.notes[:80];self.update_alerts()

    def refresh_alerts(self):
        shelf=getattr(self,'shelf',None)
        if shelf and shelf.name in INBOX:shelf.dismiss()
        self.place_rail()
        for view in list(getattr(self,'_alert_views',())):
            if not sip.isdeleted(view):view.reload()

    def update_alerts(self):
        if not self.api.get('previews',True):
            for item in getattr(self,'_session_alerts',()):
                item['title']='New notification'
        self.api.set('alerts',self.notes)
        self.refresh_alerts()

    def _watch_alerts(self,pane):
        if not hasattr(self,'_alert_views'):self._alert_views=weakref.WeakSet()
        self._alert_views.add(pane)

    def inbox(self,name=''):
        pane=QWidget();layout=QVBoxLayout(pane);layout.setContentsMargins(1,2,1,2)
        if name:layout.addWidget(simple('Open '+name,lambda:self.api.direct(name)))
        else:
            dnd=MuteSwitch(self.api)
            dnd.setToolTip('Mute workspace banners. Plasma controls system banners.')
            def mark():
                for item in self.all_alerts():item['read']=True
                self.update_alerts()
            def clear_all():
                self.notes.clear();self._session_alerts=[];self.update_alerts()
            row(layout,dnd,None,simple('Mark read',mark),simple('Clear',clear_all))
        items=scrollbox(layout)
        def dismiss(item):
            group=self._session_alerts if 'session_id' in item else self.notes
            if item in group:
                group.remove(item)
                self.update_alerts()
        def refresh():
            clear(items)
            for a in self.all_alerts():
                if name and a['app']!=name:continue
                title=a['app']+('' if a.get('read') else '   •')
                if a.get('received'):
                    title+='   '+time.strftime('%H:%M',time.localtime(a['received']))
                def open_item(item=a):
                    item['read']=True;self.update_alerts()
                btn=simple(title.replace('&','&&'),open_item)
                btn.setToolTip('Mark as read')
                btn.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Fixed)
                btn.setStyleSheet('text-align:left;font-weight:600;padding:6px 9px')
                row(items,btn,tool(self.api,'close','Dismiss notification',lambda item=a:dismiss(item))).setStretch(0,1)
                if self.api.get('previews',True):
                    detail=label((a['title']+'  '+a.get('text','')).strip()[:240])
                    detail.setContentsMargins(10,0,12,6)
                    items.addWidget(detail)
            if not items.count():items.addWidget(label('No notifications yet.'))
        pane.reload=refresh
        self._watch_alerts(pane)
        refresh()
        return pane

    def show_alerts(self):
        self.show_panel('Notifications',535,550).addWidget(self.alerts_widget(),1)

    def alerts_widget(self):
        """Reusable in the desktop panel and the global controls window."""
        pane=QWidget()
        box=QVBoxLayout(pane);box.setContentsMargins(0,0,0,0);box.setSpacing(9)
        box.addWidget(self.inbox(),1)
        status=label('')
        box.addWidget(status)
        desktop=simple('All apps',lambda:self.toggle_relay('desktop'))
        teams=simple('Teams only',self.toggle_teams)
        stop=simple('Stop and clear live alerts',lambda:self.toggle_relay('stop'))
        row(box,desktop,teams,stop)
        def refresh():
            active=getattr(self,'relay',None) is not None
            desktop.setVisible(not active);teams.setVisible(not active);stop.setVisible(active)
            stop.setEnabled(not getattr(self,'_relay_stopping',False))
            if active:
                status.setText(self._relay_status)
            else:
                previews='app names and titles' if self.api.get('previews',True) else 'app names'
                status.setText(getattr(self,'_relay_error','')+
                    'Connect for this session. Plasma sends all alerts to a local filter. '
                    'Show '+previews+' or generic Teams alerts. Live alerts stay in memory.')
        pane.reload=refresh
        self._watch_alerts(pane)
        refresh()
        return pane

    def toggle_teams(self):
        self.toggle_relay('teams')

    def toggle_relay(self,mode):
        proc=getattr(self,'relay',None)
        if proc is not None:
            self._relay_status='Disconnecting…'
            self._relay_stopping=True
            self._session_alerts=[]
            self.refresh_alerts()
            proc.terminate()
            return
        if mode not in ('desktop','teams'):return
        self._session_alerts=[]
        self._relay_stopping=False
        self._relay_status='Connecting to Plasma…'
        self._relay_error=''
        self._relay_mode=mode
        self.relay=proc=QProcess(self)
        proc.setStandardErrorFile(QProcess.nullDevice())
        def ended(*_):
            if self.relay is not proc:return
            self.relay=None
            if not self._relay_stopping:
                self._relay_error='Plasma disconnected. Try connecting again.  '
            self._relay_stopping=False
            self._session_alerts=[]
            self.refresh_alerts()
            proc.deleteLater()
        def received():
            if self.relay is not proc or self._relay_stopping:return
            while proc.canReadLine():
                try:event=json.loads(bytes(proc.readLine()))
                except (ValueError,UnicodeError):continue
                if event.get('ready'):
                    mode_text='All apps' if mode=='desktop' else 'Teams only'
                    self._relay_status=mode_text+'   ·   Live until you disconnect or close the workspace'
                elif 'id' in event:
                    self._receive_live(event)
            self.refresh_alerts()
        proc.readyReadStandardOutput.connect(received)
        proc.finished.connect(ended)
        proc.errorOccurred.connect(lambda e:ended() if e==QProcess.ProcessError.FailedToStart else None)
        args=['-I','-B',str(ROOT/'plasma_teams.py'),'--stream','--'+mode]
        if mode=='desktop' and self.api.get('previews',True):args.append('--previews')
        proc.start(sys.executable,args)
        self.refresh_alerts()

    def _receive_live(self,event):
        # Replace progress updates by Plasma ID. Plasma already displays the banner.
        key=event['id']
        title=event['title'] if self.api.get('previews',True) else 'New notification'
        self._session_alerts=[a for a in self._session_alerts if a['session_id']!=key][:79]
        self._session_alerts.insert(0,dict(session_id=key,app=event['app'],title=title,received=time.time()))
