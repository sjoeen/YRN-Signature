"""Window groups, duplicate widgets and user-defined shortcuts."""
from common import *
from window_links import WindowLinks

DEFAULTS={'Apps':'Ctrl+K','Hide widgets':'Ctrl+Shift+Space','Sidebar':'Ctrl+Alt+S',
          'Duplicate widget':'Ctrl+Alt+D','Next widget':'Alt+Right','Previous widget':'Alt+Left',
          'Layouts':'Ctrl+Alt+L','Controls':'Ctrl+Alt+C'}
# Avoid collisions with browser navigation and text-editing commands.
DEFAULTS.update({'Next widget':'Ctrl+Alt+Right','Previous widget':'Ctrl+Alt+Left'})
_OLD_CONTROLS='Ctrl+Alt+Space'
_RESERVED={'Meta+Space',*(f'Alt+{i}' for i in range(1,10))}


def shortcut_text(seq):
    if seq.count()!=1 or not seq[0].keyboardModifiers() & (MOD.ControlModifier|MOD.AltModifier|MOD.MetaModifier):
        return ''
    return seq.toString(QKeySequence.SequenceFormat.PortableText)


def workspace_shortcuts(api):
    keys=dict(DEFAULTS)
    saved=api.get('ionKeys')
    if not isinstance(saved,dict):return keys
    for name,value in saved.items():
        if name not in keys or not isinstance(value,str):continue
        key=shortcut_text(QKeySequence(value))
        if key and key not in _RESERVED:keys[name]=key

    # Older editors saved the entire list, including unchanged defaults.
    controls=keys.pop('Controls')
    if controls==_OLD_CONTROLS and api.get('ionKeysVersion',1)==1:
        controls=DEFAULTS['Controls']
    # Partial settings can shadow a default. Keep its owner, breaking ties
    # between custom bindings in editor order. Each reset can expose another
    # conflict, but always removes one override and leaves valid swaps alone.
    while len(set(keys.values()))<len(keys):
        values=list(keys.values())
        for name,key in reversed(keys.items()):
            if key!=DEFAULTS[name] and values.count(key)>1:
                keys[name]=DEFAULTS[name]
                break
    # Keep other assignments, including Hide widgets, ahead of Controls.
    # If both bindings are taken, at least one displaced default is free.
    choices=(controls,DEFAULTS['Controls'],_OLD_CONTROLS,*DEFAULTS.values())
    keys['Controls']=next(key for key in choices if key not in keys.values())
    return keys


def kind(key):
    return key.partition('#')[0]


def caption(key):
    return key.replace('#','  ')


def saved_board(items):
    if not isinstance(items,list):return []
    valid={key for name in TILES for key in [name]+[f'{name}#{i}' for i in range(2,7)]}
    return clean([v for v in items if isinstance(v,str)],valid,6)


def next_key(name,board):
    return next((k for k in [name]+[f'{name}#{i}' for i in range(2,7)] if k not in board),None)


from joined import LinkedWindow


class ShortcutEdit(QKeySequenceEdit):
    def keyPressEvent(self,event):
        # Qt clears the binding as soon as Shift goes down, before Tab
        # can move to the previous field. The next key carries its modifiers.
        if event.key() in (Key.Key_Shift,Key.Key_Control,Key.Key_Alt,Key.Key_Meta,
                           Key.Key_AltGr,Key.Key_Mode_switch,Key.Key_Super_L,Key.Key_Super_R,
                           Key.Key_Hyper_L,Key.Key_Hyper_R):
            event.accept()
            return
        super().keyPressEvent(event)


class Workspace:
    def start_links(self):
        self.links=WindowLinks(self)
        self.linked={}
        self.groups={}
        self.extras=[]
        self.unpinned=[]
        self.railPage=0
        self.signatures=None
        self._active_window=None
        self.links.changed.connect(self.window_list)
        self.links.changed.connect(self._browser_activation)
        self.current=''
        self.railHidden=bool(self.api.get('railHidden',False))
        self.shortcuts=workspace_shortcuts(self.api)

    def add_group_controls(self,center):
        if not self.links.live:
            center.box.addWidget(center.fit_mode)
            return
        from saved_groups import SavedGroups
        center.groups_button=simple('Saved groups',None,self.api.icon('pin'))
        center.groups_button.setAccessibleName('Saved groups')
        center.groups_button.setCheckable(True)
        center.joinRow=row(center.box,center.fit_mode,center.groups_button)
        center.group_panel=SavedGroups(center)
        center.box.addWidget(center.group_panel)
        center.groups_button.toggled.connect(center.group_panel.toggle)

    def browser_windows(self):
        """Map native IDs to the Browser tiles that still own their binding."""
        result={}
        for key,tile in self.tiles.items():
            if kind(key)!='Browser':continue
            wid=getattr(tile.body,'window_id',None)
            if wid and self.links.bound_id(tile.body)==wid:result[wid]=key
        return result

    def _keep_browsers_hidden(self,visible):
        # A native activation may already be queued when the user chooses a
        # layout. A tile that stays hidden will not receive another hideEvent.
        for wid,key in self.browser_windows().items():
            if key not in visible and self.tiles[key].isHidden():
                self.links.park(wid)

    def _browser_activation(self):
        # Alt+Tab can restore the native client while its tile is minimized.
        # A title change or a rail rebuild must never undo a minimization.
        active=next((w['id'] for w in self.links.windows if w['active'] and not w['minimized']),None)
        if active==self._active_window:return
        self._active_window=active
        # A status flushed by hideEvent predates the current hide. A different
        # copy may still need restoring, but only once arrange() has finished.
        if not active or active==self.links.parking_window:return
        if self.links.parking_window:
            QTimer.singleShot(0,lambda:self._show_browser(active,deferred=True))
        else:self._show_browser(active)

    def _show_browser(self,active,*,deferred=False):
        if deferred and (sip.isdeleted(self) or self._active_window!=active):return
        # While several windows are minimizing, KWin briefly focuses the next
        # one. Wait for the requested hide to take effect before restoring it.
        if active in self.links._pending_hide:return
        key=self.browser_windows().get(active)
        if not key:return
        hidden=self.clean or key in self.parked or (self.full and self.full!=key)
        # Hide widgets, maximize and a new layout also supersede a queued
        # activation of another copy. Its already hidden tile got no hideEvent.
        if deferred and hidden:
            self.links.park(active)
            return
        if key in self.minimized or self.clean or (self.full and self.full!=key):
            self.switch_to(key,focus=False)
        else:
            self.current=key
            self._raise_tile(key)

    def _raise_tile(self,key):
        # A native app takes focus outside Qt. When Home becomes active again,
        # a covered Close button must no longer be its last keyboard target.
        self.tiles[key].raise_()
        self._clear_covered_focus()

    def window_list(self):
        grouped={}
        used=set()
        browsers=self.browser_windows()
        unpinned=list(dict.fromkeys(kind(k) for k in self.all_widgets
            if kind(k) in APPS and kind(k) not in self.pins and kind(k)!='Performance'))
        for pin in self.pins+unpinned:
            matches=[w for w in self.links.for_app(pin) if w['id'] not in used
                     and (pin=='Browser' or w['id'] not in browsers)]
            if matches:
                grouped[pin]=matches
                used.update(w['id'] for w in matches)
        for w in self.links.windows:
            if w['id'] in used:continue
            key='Browser' if w['id'] in browsers else '@'+(w['desktop'] or w['app'])
            grouped.setdefault(key,[]).append(w)
        self.groups=grouped
        extras=[k for k in grouped if k.startswith('@')]
        sign=tuple(extras),tuple(unpinned)
        if self.signatures!=sign:
            self.signatures=sign
            self.extras=extras
            self.unpinned=unpinned
            self.redraw_rail()
        else:self._refresh_rail_hints()

    def _refresh_rail_hints(self):
        # Reuse the current groups after a shortcut change or a pin move.
        for b in self.buttons:
            items=self.groups.get(b.name,[])
            if items:
                names='\n'.join(str(w['title'])[:75] for w in items[:6])
                b.setToolTip('Windows\n'+names.replace('<','‹')+'\nCtrl+wheel to switch supported app tabs')
            elif b.pin or b.name in self.unpinned:
                b.setToolTip(b.name+'   ·   Middle-click for another widget' if b.name in TILES else b.name)
            b.update()

    def duplicate(self,key):
        name=kind(key)
        if name not in TILES:
            self.toast('Choose a widget to duplicate.');return
        if len(self.board)>=6:
            self.toast('Six widgets are open. Close one to make room.');return
        self.close_panel()
        k=next_key(name,self.all_widgets)
        if not k:
            self.toast('Six copies are open. Close one to make room.');return
        if not self.board:self.free=True
        maximized=bool(self.full)
        self.clean=False;self.pair=False;self.full=''
        if self.free and not maximized and key in self.tiles:
            a=self.area;t=self.tiles[key]
            if not t.isHidden():
                self.bounds[k]=[max(0,(t.x()+32)/max(1,a.width())),max(0,(t.y()+35)/max(1,a.height())),
                                t.width()/max(1,a.width()),t.height()/max(1,a.height())]
        self.board.append(k)
        self.current=k
        self.reconcile()
        self.focus_tile(k)
        self.toast(caption(k)+' opened')

    def present_window(self,wid):
        self.links.flush_status()
        if not self.links._known(wid):return False
        key=self.browser_windows().get(wid)
        if key:
            self.switch_to(key)
            return True
        for key in self.linked:
            body=self.tiles[key].body
            if wid in body.members:
                self.clean=False
                if self.full:self.full=key
                self.arrange()
                self._raise_tile(key)
                return body.select(wid)
        return self.links.activate(wid)

    def join_window(self,record,separate=False,target=None):
        self.close_panel()
        if self.center.isVisible():self.center.dismiss()
        self.links.flush_status()
        wid=record['id']
        record=next((w for w in self.links.windows if w['id']==wid),None)
        if not record:
            self.toast('That window is no longer available.');return
        if record['id'] in self.browser_windows() or any(record['id'] in self.tiles[k].body.members for k in self.linked):
            self.present_window(record['id']);return
        if self.linked and not separate:
            key=next((k for k in (target,self.current) if k in self.linked),next(iter(self.linked)))
            self.clean=False
            if self.full:self.full=key
            self.arrange()
            self._raise_tile(key)
            if not self.tiles[key].body.select(record['id']):
                self.toast('Unable to add this window. Try again from the desktop.')
            return
        if len(self.board)>=6:
            self.toast('Close one widget to make room for the window.');return
        key=next_key('Window',self.board)
        self.linked[key]=record
        self.board.append(key)
        self.clean=False;self.full=''
        self.reconcile();self.current=key
        body=self.tiles[key].body
        if not self.links.bind(body,record['id']):
            self.remove(key)
            self.toast('Window linking is unavailable. Try again from the desktop.')

    def external_tab(self,wid,step):
        self.links.flush_status()
        if not self.links._known(wid):
            self.toast('That window has closed.');return
        # Process one request at a time to avoid racing the selected tab.
        if getattr(self,'_tab_busy',False):
            if self._tab_busy==wid:
                self._tab_next=step
            return
        self._tab_busy=wid
        self._tab_next=0
        def done(result,error):
            self._tab_busy=None
            if error:self.toast(error);return
            if not result or not self.links._known(wid):return
            if self._tab_next:
                direction,self._tab_next=self._tab_next,0
                self.external_tab(wid,direction)
                return
            self.toast(f'App tab {result[0]} of {result[1]}')
        self.api.rpc('externalTab',dict(wid=wid,step=step),done)

    def rail_menu(self,name,pos):
        from stories import rail_items
        menu=QMenu(self)
        if name in APPS:
            menu.addAction('Open '+name,lambda:self.open(name))
        if name in TILES:
            menu.addAction('New '+name+' widget',lambda:self.duplicate(name))
        group,keys,browsers=rail_items(self,name)
        for key in keys:
            title=('Restore ' if key in self.minimized else '')+caption(key)
            menu.addAction(title,lambda checked=False,k=key:self.switch_to(k))
        for w in group:
            menu.addSeparator()
            key=browsers.get(w['id'])
            title=('Restore ' if key and key in self.minimized else '')+w['title'][:65].replace('&','&&')
            menu.addAction(self.links.icon(w),title,lambda checked=False,i=w['id']:self.present_window(i))
            tabs=menu.addMenu('Switch app tab')
            tabs.addAction('Previous tab',lambda checked=False,i=w['id']:self.external_tab(i,-1))
            tabs.addAction('Next tab',lambda checked=False,i=w['id']:self.external_tab(i,1))
            menu.addAction('Fit to widget',lambda checked=False,rec=w:self.join_window(rec))
            if self.linked:
                menu.addAction('Fit to a separate widget',lambda checked=False,rec=w:self.join_window(rec,True))
            if self.links.live:
                menu.addAction('Close window',lambda checked=False,i=w['id']:self.links.request_close(i))
        if not menu.isEmpty():menu.exec(pos)
        menu.deleteLater()

    def choose_running(self,group,point):
        windows=self.groups.get(group,[])
        if len(windows)==1:
            wid=windows[0]['id']
            key=self.browser_windows().get(wid)
            if key:
                if windows[0]['active'] and self.tiles[key].isVisible():self.minimize(key)
                else:self.present_window(wid)
            elif not windows[0]['active'] and any(wid in self.tiles[k].body.members for k in self.linked):
                self.present_window(wid)
            else:self.links.toggle(wid)
        elif windows:self.rail_menu(group,point)
        else:return False
        return True

    def switch_to(self,key,*,focus=True):
        if key not in self.tiles or not self.resume_parked(key):return
        # An observed KWin activation must leave an open editor intact.
        if focus:self.close_panel()
        self.minimized.discard(key)
        self.clean=False
        if self.full:self.full=key
        self.current=key
        if focus and self.full:self._keep_browsers_hidden((key,))
        self.arrange(animated=focus)
        if not focus:
            # KWin has already activated this client. Never request focus back.
            self._raise_tile(key)
            return
        self.focus_tile(key)
        if key in self.linked:self.present_window(self.linked[key]['id'])

    def focus_tile(self,key):
        # Keep typing and header actions on the copy now in front.
        self._raise_tile(key)
        target=self.tiles[key].body
        if hasattr(target,'focus_browser') and target.focus_browser():return
        field=next((w for w in target.findChildren(QLineEdit) if w.isVisible() and w.isEnabled() and not w.isReadOnly()),None)
        (field or target).setFocus()

    def cycle_widgets(self,step):
        keys=self.board if len(self.board)>=6 else self.all_widgets
        if not keys:return
        k=self.full or self.current
        idx=keys.index(k) if k in keys else (-1 if step>0 else 0)
        self.switch_to(keys[(idx+step)%len(keys)])

    def toggle_rail(self):
        self.railHidden=not self.railHidden
        self.api.set('railHidden',self.railHidden)
        self.resize_workspace()
        if self.panel:
            button=next((b for b in self.panel.findChildren(QPushButton) if b.accessibleName() in ('Show sidebar','Hide sidebar')),None)
            if button:
                v='Show sidebar' if self.railHidden else 'Hide sidebar'
                button.setAccessibleName(v);button.setText(v);button.setToolTip(v)
        if not self.railHidden and self.status.text().startswith('Sidebar hidden'):self.status.hide()
        if self.railHidden:self.toast('Sidebar hidden   ·   '+self.shortcuts['Sidebar']+' to show')

    def resize_workspace(self):
        inset=9 if self.railHidden else 62
        self.rail.setVisible(not self.railHidden)
        self.rail.setGeometry(0,0,60,self.height())
        self.area.setGeometry(inset,9,max(10,self.width()-inset-9),max(10,self.height()-18))
        self.arrange()

    def shortcut_panel(self):
        box=self.show_panel('Keyboard shortcuts',590,610)
        box.addWidget(label('These shortcuts work in the workspace. Change global shortcuts in KDE System Settings.'))
        body=scrollbox(box)
        fields={}
        for name,value in self.shortcuts.items():
            field=ShortcutEdit(QKeySequence(value))
            field.setMaximumSequenceLength(1);field.setAccessibleName(name)
            fields[name]=field
            row(body,label(name),None,field)
        def reset():
            for k,w in fields.items():w.setKeySequence(QKeySequence(DEFAULTS[k]))
        def save():
            values={}
            for k,w in fields.items():
                v=shortcut_text(w.keySequence())
                if not v:
                    self.toast('Use Ctrl, Alt or Meta with a key for '+k+'.');return
                if v in values.values() or v in _RESERVED:
                    self.toast('Already assigned   ·   '+v);return
                values[k]=v
            self.shortcuts=values
            self.api.set('ionKeys',values)
            self.api.set('ionKeysVersion',2)
            self.redraw_rail();self.close_panel();self.toast('Shortcuts saved')
        row(box,simple('Defaults',reset),simple('KDE shortcuts',self.global_keys),None,
            simple('Cancel',self.close_panel),simple('Save',save,primary=True))

    def global_keys(self):
        if not backend.DEV:QProcess.startDetached('systemsettings',['kcm_keys'])

    def trigger_key(self,e):
        if isinstance(QApplication.focusWidget(),QKeySequenceEdit) or any(isinstance(w,QKeySequenceEdit) and w.hasFocus() for w in self.findChildren(QKeySequenceEdit)):return False
        if not e.modifiers() & (MOD.ControlModifier|MOD.AltModifier|MOD.MetaModifier):return False
        pressed=QKeySequence(e.keyCombination()).toString(QKeySequence.SequenceFormat.PortableText)
        key=next((k for k,v in self.shortcuts.items() if v==pressed),None)
        if not key:return False
        if e.isAutoRepeat():return True
        def duplicate_focused():
            focused=QApplication.focusWidget()
            target=self.current or (self.board[-1] if self.board else '')
            if focused is not None:
                target=next((name for name,tile in self.tiles.items()
                             if focused is tile or tile.isAncestorOf(focused)),target)
            self.duplicate(self.full or target)
        actions={'Apps':self.apps,'Hide widgets':self.hide_tiles,'Sidebar':self.toggle_rail,
                 'Layouts':self.layouts,'Controls':self.center.toggle,
                 'Next widget':lambda:self.cycle_widgets(1),'Previous widget':lambda:self.cycle_widgets(-1),
                 'Duplicate widget':duplicate_focused}
        actions[key]()
        return True
