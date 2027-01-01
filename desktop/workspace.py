"""Window groups, duplicate widgets and user-defined shortcuts."""
from common import *
from window_links import WindowLinks

DEFAULTS={'Apps':'Ctrl+K','Hide widgets':'Ctrl+Shift+Space','Sidebar':'Ctrl+Alt+S',
          'Duplicate widget':'Ctrl+Alt+D','Next widget':'Alt+Right','Previous widget':'Alt+Left',
          'Layouts':'Ctrl+Alt+L','Controls':'Ctrl+Alt+Space'}
# Avoid collisions with browser navigation and text-editing commands.
DEFAULTS.update({'Next widget':'Ctrl+Alt+Right','Previous widget':'Ctrl+Alt+Left'})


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


class Workspace:
    def start_links(self):
        self.links=WindowLinks(self)
        self.linked={}
        self.groups={}
        self.extras=[]
        self.unpinned=[]
        self.railPage=0
        self.signatures=None
        self.links.changed.connect(self.window_list)
        self.current=''
        self.railHidden=bool(self.api.get('railHidden',False))
        self.shortcuts=dict(DEFAULTS)
        self.shortcuts.update({k:v for k,v in self.api.get('ionKeys',{}).items() if k in DEFAULTS})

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

    def window_list(self):
        grouped={}
        used=set()
        unpinned=list(dict.fromkeys(kind(k) for k in self.all_widgets
            if kind(k) in APPS and kind(k) not in self.pins and kind(k)!='Performance'))
        for pin in self.pins+unpinned:
            matches=[w for w in self.links.for_app(pin) if w['id'] not in used]
            if matches:
                grouped[pin]=matches
                used.update(w['id'] for w in matches)
        for w in self.links.windows:
            if w['id'] in used:continue
            key='@'+(w['desktop'] or w['app'])
            grouped.setdefault(key,[]).append(w)
        self.groups=grouped
        extras=[k for k in grouped if k.startswith('@')]
        sign=tuple(extras),tuple(unpinned)
        if self.signatures!=sign:
            self.signatures=sign
            self.extras=extras
            self.unpinned=unpinned
            self.redraw_rail()
        for b in self.buttons:
            items=self.groups.get(b.name,[])
            if items:
                names='\n'.join(str(w['title'])[:75] for w in items[:6])
                b.setToolTip('Windows\n'+names.replace('<','‹')+'\nCtrl+wheel to switch supported app tabs')
            elif b.pin:b.setToolTip(b.name+'   ·   Middle-click for another widget')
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
        if not self.links._known(wid):return False
        for key in self.linked:
            body=self.tiles[key].body
            if wid in body.members:
                self.clean=False
                if self.full:self.full=key
                self.arrange()
                self.tiles[key].raise_()
                return body.select(wid)
        return self.links.activate(wid)

    def join_window(self,record,separate=False,target=None):
        self.close_panel()
        if self.center.isVisible():self.center.dismiss()
        if record['id'] not in {w['id'] for w in self.links.windows}:
            self.toast('That window is no longer available.');return
        if any(record['id'] in self.tiles[k].body.members for k in self.linked):
            self.present_window(record['id']);return
        if self.linked and not separate:
            key=next((k for k in (target,self.current) if k in self.linked),next(iter(self.linked)))
            self.clean=False
            if self.full:self.full=key
            self.arrange()
            self.tiles[key].raise_()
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
        menu=QMenu(self)
        if name in APPS:
            menu.addAction('Open '+name,lambda:self.open(name))
        if name in TILES:
            menu.addAction('New '+name+' widget',lambda:self.duplicate(name))
        for key in self.all_widgets:
            if kind(key)==name:
                title=('Restore ' if key in self.minimized else '')+caption(key)
                menu.addAction(title,lambda checked=False,k=key:self.switch_to(k))
        for w in self.groups.get(name,[]):
            menu.addSeparator()
            menu.addAction(self.links.icon(w),w['title'][:65].replace('&','&&'),lambda checked=False,i=w['id']:self.present_window(i))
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
            if not windows[0]['active'] and any(wid in self.tiles[k].body.members for k in self.linked):
                self.present_window(wid)
            else:self.links.toggle(wid)
        elif windows:self.rail_menu(group,point)
        else:return False
        return True

    def switch_to(self,key):
        if key not in self.tiles or not self.resume_parked(key):return
        self.close_panel()
        self.minimized.discard(key)
        self.clean=False
        if self.full:self.full=key
        self.current=key
        self.arrange(True)
        self.focus_tile(key)
        if key in self.linked:self.present_window(self.linked[key]['id'])

    def focus_tile(self,key):
        # Keep typing and header actions on the copy now in front.
        self.tiles[key].raise_()
        target=self.tiles[key].body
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
            field=QKeySequenceEdit(QKeySequence(value))
            field.setMaximumSequenceLength(1);field.setAccessibleName(name)
            fields[name]=field
            row(body,label(name),None,field)
        def reset():
            for k,w in fields.items():w.setKeySequence(QKeySequence(DEFAULTS[k]))
        def save():
            values={}
            for k,w in fields.items():
                seq=w.keySequence()
                v=seq.toString(QKeySequence.SequenceFormat.PortableText)
                if not v or not seq[0].keyboardModifiers() & (MOD.ControlModifier|MOD.AltModifier|MOD.MetaModifier):
                    self.toast('Use Ctrl, Alt or Meta with a key for '+k+'.');return
                if v in values.values() or v in ['Alt+'+str(i) for i in range(1,10)] or v=='Meta+Space':
                    self.toast('Already assigned   ·   '+v);return
                values[k]=v
            self.shortcuts=values
            self.api.set('ionKeys',values)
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
            if focused:
                target=next((name for name,tile in self.tiles.items()
                             if focused is tile or tile.isAncestorOf(focused)),target)
            self.duplicate(self.full or target)
        actions={'Apps':self.apps,'Hide widgets':self.hide_tiles,'Sidebar':self.toggle_rail,
                 'Layouts':self.layouts,'Controls':self.center.toggle,
                 'Next widget':lambda:self.cycle_widgets(1),'Previous widget':lambda:self.cycle_widgets(-1),
                 'Duplicate widget':duplicate_focused}
        actions[key]()
        return True
