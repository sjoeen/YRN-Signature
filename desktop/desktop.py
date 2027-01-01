"""Native Ion desktop surface. Integrated controls for the KDE session."""
from common import *
import math
from capsule import Capsule
from stories import StoryShelf, stories, paint_button, present
from panels import Panels
from controls import ControlCenter, RailStatus
from today import Today, DeskTime
from workspace import Workspace, LinkedWindow, caption, saved_board, kind

class IconButton(QAbstractButton):
    def __init__(self,host,name,tip,action,pin=False):
        super().__init__(host.rail)
        self.host,self.name,self.action,self.pin=host,name,action,pin
        self.app_button=pin or name in host.unpinned or name.startswith("@") or name=='Performance'
        self.setAccessibleName(tip);self.setToolTip(tip)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.clicked.connect(lambda:self.activate(MOD.NoModifier))
        self.origin=None;self.hover=0.
        self.roll=QVariantAnimation(self);self.roll.valueChanged.connect(self._hover)
    def _hover(self,v):self.hover=float(v);self.update()
    def _transition(self,n):
        self.roll.stop();self.roll.setStartValue(self.hover);self.roll.setEndValue(float(n))
        self.roll.setDuration(120 if self.host.motion else 0);self.roll.start()
    def enterEvent(self,e):
        self._transition(1)
        if self.app_button or self.name in self.host.groups:self.host.shelf.watch(self)
        super().enterEvent(e)
    def leaveEvent(self,e):
        self._transition(0)
        if self.host.shelf.anchor is self:self.host.shelf.away()
        super().leaveEvent(e)
    def paintEvent(self,e):paint_button(self)
    def activate(self,mods):
        self.host.shelf.dismiss()
        if not mods and not self.host.pair and (self.app_button or self.name in self.host.groups) and len(stories(self.host,self.name))>1:
            self.host.shelf.anchor=self;self.host.shelf.peek(True)
        elif self.name in self.host.groups and not mods and not self.host.pair:
            self.host.choose_running(self.name,self.mapToGlobal(self.rect().topRight()))
        elif (self.pin or self.name in self.host.unpinned) and mods & MOD.ControlModifier:self.host.duplicate(self.name)
        elif self.pin or self.name in self.host.unpinned:self.host.open(self.name,bool(mods & (MOD.AltModifier|MOD.ShiftModifier)))
        else:self.action()
    def mousePressEvent(self,e):
        if e.button()==Qt.MouseButton.MiddleButton and (self.pin or self.name in self.host.unpinned):
            if self.name in TILES:self.host.duplicate(self.name)
            else:self.host.open(self.name)
            return
        if e.button()==Qt.MouseButton.LeftButton:self.origin=e.globalPosition().toPoint();self.mods=e.modifiers();self.setFocus()
    def contextMenuEvent(self,e):
        self.host.shelf.dismiss()
        if self.name in self.host.groups or self.app_button:self.host.rail_menu(self.name,e.globalPos())
        else:super().contextMenuEvent(e)
    def wheelEvent(self,e):
        items=stories(self.host,self.name)
        if not items:return super().wheelEvent(e)
        dy=wheel_delta(self,e)
        if not dy:e.accept();return
        if e.modifiers()==MOD.ControlModifier:
            native=[i for i in items if i.wid]
            if native:
                selected=next((i for i in native if i.selected),None)
                if len(native)>1 and not selected:
                    self.host.shelf.anchor=self;self.host.shelf.peek(True)
                    self.host.toast('Use Ctrl+wheel on the window preview you want.')
                else:self.host.external_tab((selected or native[0]).wid,1 if dy<0 else -1)
                e.accept();return
        self.host.shelf.dismiss()
        step=1 if dy<0 else -1
        ix=next((i for i,w in enumerate(items) if w.selected),-1 if step>0 else 0)
        present(self.host,items[(ix+step)%len(items)])
        e.accept()
    def mouseReleaseEvent(self,e):
        if self.origin is None:return
        p=e.globalPosition().toPoint();delta=(p-self.origin).manhattanLength();self.origin=None
        if self.pin and delta>=QApplication.startDragDistance():
            for b in self.host.buttons:
                if b.pin and b.isVisible() and b.geometry().contains(self.host.rail.mapFromGlobal(p)):
                    self.host.move_pin(self.name,self.host.pins.index(b.name));return
        elif self.rect().contains(e.position().toPoint()):self.activate(self.mods|e.modifiers())
    def keyPressEvent(self,e):
        if self.pin and e.modifiers() & MOD.ControlModifier and e.key() in (Key.Key_Up,Key.Key_Down):
            self.host.move_pin(self.name,self.host.pins.index(self.name)+(1 if e.key()==Key.Key_Down else -1));return
        if e.key() in (Key.Key_Return,Key.Key_Enter,Key.Key_Space):self.activate(e.modifiers());return
        super().keyPressEvent(e)

class Header(QWidget):
    def __init__(self,parent,host,name,dialog=False):
        super().__init__(parent);self.container=parent;self.host=host;self.name=name;self.dialog=dialog;self.pos0=None
        self.setFixedHeight(39 if not dialog else 44)
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        bar=QHBoxLayout(self);bar.setContentsMargins(11,1,6,1);bar.setSpacing(5)
        base=kind(name);linked=host.linked.get(name)
        emblem=host.api.icon('tile' if linked else 'workspace' if dialog else base)
        icon=QLabel();icon.setPixmap(emblem.pixmap(QSize(16,16)))
        title=QLabel();title.setTextFormat(Qt.TextFormat.PlainText)
        title.setText('Workspace' if linked else caption(name))
        title.setMinimumWidth(0);title.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Preferred)
        title.setStyleSheet('font-size:16px;font-weight:600' if dialog else 'font-size:12px;color:#e7dcf6;')
        for w in (icon,title):w.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        bar.addWidget(icon);bar.addWidget(title,1)
        self.emblem=icon;self.caption=title;self.dupe=None;self.terminal_menu=None
        actions=[]
        if linked:
            actions.append(('tile','Fit this window',lambda:parent.body.select(parent.body.wid)))
        elif not dialog:
            duplicate=tool(host.api,'duplicate','New '+base+' widget',lambda:host.duplicate(name))
            duplicate.setCursor(Qt.CursorShape.PointingHandCursor)
            bar.addWidget(duplicate);self.dupe=duplicate
            actions.append(('settings','Widget settings',lambda:host.settings(base,name)))
            actions.append(('minimize','Minimize',lambda:host.minimize(name)))
        actions.append(('expand','Maximize or restore',self.zoom))
        actions.append(('close','Detach workspace' if linked else 'Close',host.close_panel if dialog else lambda:host.remove(name)))
        self.actions=Capsule(host.api,actions)
        bar.addWidget(self.actions)
    def resizeEvent(self,e):
        # Leave room for the Terminal menu and keep all window controls reachable.
        w=self.width()
        if self.terminal_menu:
            self.terminal_menu.setVisible(w>=129)
            if w>=129:w-=self.terminal_menu.width()+self.layout().spacing()
        buttons=self.actions.findChildren(QToolButton)
        count=len(buttons)
        needed=17+28*count+4*(count-1)+2+(32 if self.dupe else 0)
        self.caption.setVisible(w>=needed+26+self.caption.fontMetrics().horizontalAdvance(self.caption.text()))
        self.emblem.setVisible(w>=needed+21)
        if self.dupe:self.dupe.setVisible(w>=needed)
        self.layout().setContentsMargins(2 if w<needed else 11,1,2 if w<needed else 6,1)
        gap=4 if w>=94 else 1
        self.actions.layout().setSpacing(gap)
        width=trim((w-6-gap*(count-1))//count,9,28)
        for button in buttons:
            if button.width()!=width:
                button.setFixedWidth(width)
                size=min(width-2,16)
                button.setIconSize(QSize(size,size))
        super().resizeEvent(e)
    def zoom(self):
        if self.dialog:self.host.zoom_panel()
        else:self.host.expand(self.name)
    def wheelEvent(self,e):
        if self.dialog:return super().wheelEvent(e)
        delta=wheel_delta(self,e)
        if delta:
            self.host.current=self.name
            self.host.cycle_widgets(-delta)
        e.accept()
    def mouseDoubleClickEvent(self,e):
        self.pos0=None
        if self.dialog:self.zoom()
    def mousePressEvent(self,e):
        if e.button()==Qt.MouseButton.MiddleButton and not self.dialog:
            # Buttons can pass ignored middle presses up to the title bar.
            if self.childAt(e.position().toPoint()) is None:self.host.remove(self.name)
            e.accept();return
        if e.button()!=Qt.MouseButton.LeftButton:return
        if not self.dialog:self.host.current=self.name
        self.pos0=e.globalPosition().toPoint();self.xy=self.container.pos()
        animation=getattr(self.container,'_fadeAnim',None)
        if animation:animation.stop()
        if self.dialog or self.host.free:self.container.raise_()
        self.setCursor(Qt.CursorShape.ClosedHandCursor)
    def mouseMoveEvent(self,e):
        if not self.pos0:return
        delta=e.globalPosition().toPoint()-self.pos0
        if self.dialog or (self.host.free and not self.host.full):
            new=self.xy+delta;w=self.container;area=w.parentWidget()
            w.move(trim(new.x(),0,area.width()-w.width()),trim(new.y(),0,area.height()-w.height()))
        elif delta.manhattanLength()>6:self.host.highlight(self.host.tile_at(e.globalPosition().toPoint()))
    def mouseReleaseEvent(self,e):
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        if not self.pos0:return
        end=e.globalPosition().toPoint();d=(end-self.pos0).manhattanLength();self.pos0=None
        if self.dialog:return
        h=self.host;h.highlight(None)
        if d<6:self.zoom()
        elif h.free and not h.full:h.capture()
        elif not h.full:
            other=h.tile_at(end)
            if other:h.swap(self.name,other)

def _native_tile_width(tile):
    client=getattr(getattr(tile,'body',None),'native_min_width',0)
    # The tile has 8px of margins and borders. Leave room for fractional scaling.
    return client+12 if client else 0

def _tile_cell(i,cols,span):
    if not span:return divmod(i,cols)
    if i==0:return 0,0
    row,col=divmod(i-1,cols-1)
    return row,col+1

def _column_limits(tiles,layout,cols,w):
    limits=[0]*cols
    for i,name in enumerate(layout):
        width=_native_tile_width(tiles.get(name))
        if width:
            _,col=_tile_cell(i,cols,len(layout) in (3,5))
            # Each divider consumes 5px on either side of its center line.
            limits[col]=max(limits[col],width+(5 if col in (0,cols-1) else 10))
    if not any(limits) or w<104*cols:
        return [min(272/max(w,1),1/cols)]*cols
    # Narrow ordinary columns first, keeping room for their header controls.
    # If the clients still cannot fit, share the shortfall between them.
    others=limits.count(0)
    normal=trim((w-sum(limits))//max(1,others),104,272)
    shortfall=max(0,sum(limits)+normal*others-w)
    reduction=math.ceil(shortfall/(cols-others))
    return [(width-reduction if width else normal)/w for width in limits]

class Grip(QWidget):
    def __init__(self,parent,host,edge,idx=0):
        super().__init__(parent);self.edge=edge;self.host=host;self.idx=idx;self.start=None
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        shapes={'x':Qt.CursorShape.SplitHCursor,'y':Qt.CursorShape.SplitVCursor,'xy':Qt.CursorShape.SizeAllCursor,
                'l':Qt.CursorShape.SizeHorCursor,'r':Qt.CursorShape.SizeHorCursor,'t':Qt.CursorShape.SizeVerCursor,
                'b':Qt.CursorShape.SizeVerCursor,'rb':Qt.CursorShape.SizeFDiagCursor}
        self.setCursor(shapes[edge]);self.setToolTip('Drag or use arrow keys to resize' + (' · Double-click to balance' if edge in ('x','y','xy') else ''))
    def paintEvent(self,e):
        p=QPainter(self);p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self.edge=='rb':
            p.setPen(QPen(QColor('#d1b9f3' if self.underMouse() or self.hasFocus() else '#9181a8'),1.4))
            for i in (4,9,14):p.drawLine(17-i,16,16,17-i)
        elif (self.underMouse() or self.hasFocus()) and self.edge in ('x','y','xy'):
            p.setPen(QPen(QColor('#b29ae5'),2.5));p.drawLine(self.rect().center()-QPoint(0 if self.edge=='x' else 15,15 if self.edge=='x' else 0),self.rect().center()+QPoint(0 if self.edge=='x' else 15,15 if self.edge=='x' else 0))
    def enterEvent(self,e):self.update()
    def leaveEvent(self,e):self.update()
    def mouseDoubleClickEvent(self,e):
        if self.edge in ('x','y','xy'):self.host.balance(self.edge)
    def begin(self):
        h=self.host
        if self.edge in ('x','y','xy'):self.orig=list(h.divisions())
        else:
            if not h.free or h.full:h.set_free(True)
            self.orig=self.parentWidget().geometry();self.parentWidget().raise_()
    def mousePressEvent(self,e):
        if e.button()!=Qt.MouseButton.LeftButton:return
        self.start=e.globalPosition().toPoint();self.orig=None
    def mouseMoveEvent(self,e):
        if self.start is not None:
            d=e.globalPosition().toPoint()-self.start
            if self.orig is None:
                if d.manhattanLength()<4:return
                self.begin()
            self.adjust(d)
    def mouseReleaseEvent(self,e):
        self.start=None;self.host.persist()
    def keyPressEvent(self,e):
        d={Key.Key_Left:(-1,0),Key.Key_Right:(1,0),Key.Key_Down:(0,1),Key.Key_Up:(0,-1)}.get(e.key())
        if d:self.begin();self.adjust(QPoint(*d)*(1 if e.modifiers()&MOD.ShiftModifier else 10));self.host.persist()
        else:super().keyPressEvent(e)
    def adjust(self,d):
        h=self.host;w=h.area.width();t=h.area.height()
        if self.edge in ('x','y','xy'):
            v=self.orig.copy()
            if 'x' in self.edge:v[self.idx]+=d.x()/max(w,1)
            if 'y' in self.edge:v[-1]+=d.y()/max(t,1)
            h.splits[str(len(h.layout_board))]=h.norm(v);h.arrange();return
        r=QRect(self.orig);k=self.edge
        minimum=max(264,_native_tile_width(self.parentWidget()))
        if 'l'in k:r.setLeft(trim(r.left()+d.x(),0,r.right()+1-minimum))
        if 't'in k:r.setTop(trim(r.top()+d.y(),0,r.bottom()-162))
        if 'r'in k:r.setRight(trim(r.right()+d.x(),min(r.left()+minimum,w)-1,w-1))
        if 'b'in k:r.setBottom(trim(r.bottom()+d.y(),r.top()+162,t-1))
        self.parentWidget().setGeometry(r);h.capture()

class Tile(QFrame):
    def __init__(self,h,name):
        super().__init__(h.area);self.setObjectName('tile');self.h=h;self.name=name
        lay=QVBoxLayout(self);lay.setContentsMargins(3,1,3,4);lay.setSpacing(0);lay.setSizeConstraint(QLayout.SizeConstraint.SetNoConstraint)
        self.head=Header(self,h,name);lay.addWidget(self.head)
        key=name;name=kind(key)
        if name=='Window':
            self.body=LinkedWindow(h,key)
            lay.addWidget(self.body.strip)
        elif name=='Browser':
            import browser_tabs
            self.body=browser_tabs.create(h.api)
        elif name=='Today':self.body=Today(h.api,key)
        elif name=='Tasks':
            from personal import Tasks
            self.body=Tasks(h.api,key)
        elif name=='Focus':
            from focus import Focus
            self.body=Focus(h.api)
        elif name in INBOX:self.body=h.inbox(name)
        else:
            if name in ('Notes','Calendar'):import personal as module
            elif name in ('Spotify','J.A.R.V.I.S'):import media_native as module
            else:import tools_native as module
            self.body=module.create(name,h.api)
            if name=='Terminal' and hasattr(self.body,'mount_header'):
                self.body.mount_header(self.head)
                self.head.terminal_menu=self.body.actions
        self.body.setMinimumSize(0,0);lay.addWidget(self.body,1)
        self.grips=[Grip(self,h,k) for k in ('l','r','t','b','rb')]
    def set_video_mode(self,enabled):
        self.head.setVisible(not enabled)
        margins=(0,0,0,0) if enabled else (3,1,3,4)
        self.layout().setContentsMargins(*margins)
        self.layout().activate()
    def resizeEvent(self,e):self.edges()
    def edges(self):
        w,t=self.width(),self.height()
        for g,box in zip(self.grips,[(0,6,5,t-12),(w-5,6,5,t-12),(8,0,w-16,4),(8,t-5,w-16,5),(w-20,t-20,18,18)]):
            g.setGeometry(*box);g.setVisible(g.edge=='rb' or (self.h.free and not self.h.full));g.raise_()

class Backdrop(QWidget):
    def mouseDoubleClickEvent(self,e):
        if self.parent().clean:self.parent().hide_tiles()
        else:self.parent().apps()
    def mousePressEvent(self,e):self.parent().close_panel()
    def contextMenuEvent(self,e):self.parent().apps()

class Desktop(Workspace,Panels,QWidget):
    def __init__(self,api):
        super().__init__()
        self.setWindowTitle('Workspace')
        self.setObjectName('desktop');self.api=api;api.host=self
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint|Qt.WindowType.WindowStaysOnBottomHint|Qt.WindowType.Window)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self.board=saved_board(api.get('board',START))
        self.minimized=set()
        # Live sessions omitted by a layout keep their original floating bounds in memory.
        self.parked={}
        self.pins=clean(api.get('pins',PINS),APPS,14)
        self.splits=api.get('splits',{});self.bounds=api.get('bounds',{})
        self.free=bool(api.get('free',False));self.clean=bool(api.get('cleanStartup',False))
        self.full='';self.pair=False;self.motion=api.get('motion',True)
        self.panel=None;self.modal=None;self.buttons=[];self.tiles={};self.dividers=[];self.notes=api.get('alerts',[])
        self.area=Backdrop(self);self.rail=QWidget(self);self.rail.setObjectName('rail')
        self.status=QLabel(self);self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setStyleSheet('background:#352d49;border:1px solid #695985;border-radius:13px;padding:9px 16px')
        self.status.hide();self.timer=QTimer(self);self.timer.setSingleShot(True);self.timer.timeout.connect(self.status.hide)
        self.restore=simple('Restore widgets',self.hide_tiles,primary=True);self.restore.setParent(self)
        self._hidden_focus=None
        self.start_links()
        self.shelf=StoryShelf(self)
        self.deskTime=DeskTime(self)
        self.indicator=RailStatus(self)
        self.center=ControlCenter(self)
        self.redraw_rail()
        api.changed.connect(self.changed)
        self.poll=QTimer(self);self.poll.timeout.connect(self.take_notifications);self.poll.start(1650)
        self._space_chord=False
        self._remap_pending=None
        self._after_expose=None
        self._pending_power=None
        q=QApplication.instance();q.installEventFilter(self)
        self.reconcile()
    def changed(self,key):
        if key=='motion':self.motion=self.api.get('motion',True)
        if key=='desktopClock':self.deskTime.place()
        if key=='previews' and getattr(self,'relay',None) and self._relay_mode=='desktop':
            self.relay.write(b'1' if self.api.get('previews',True) else b'0')
            self.relay.waitForBytesWritten(20)
        if key in ('clearRail','floatingRail'):
            self.indicator.update()
            for b in self.buttons:b.update()
        if key=='plain':self.update()
    def _covered_control(self,widget):
        # An empty QListWidget is falsy but remains a keyboard target.
        if widget is None or widget is self.area:return False
        if not self.area.isAncestorOf(widget):return False
        point=widget.rect().center()
        # A hover card can cover a button in any layout. Keep typing in
        # editors uninterrupted and ignore transparent space between cards.
        if self.shelf.isVisible() and isinstance(widget,QAbstractButton):
            if self.shelf.childAt(widget.mapTo(self,point)-self.shelf.pos()) is not None:return True
        if not self.free or self.full:return False
        hit=self.area.childAt(widget.mapTo(self.area,point))
        return any((tile is hit or tile.isAncestorOf(hit)) and
                   tile is not widget and not tile.isAncestorOf(widget)
                   for tile in self.tiles.values())
    def _clear_covered_focus(self):
        # Resizing, toggling the sidebar or sliding into a saved layout can
        # cover a previously exposed control, even partway through a motion.
        if self._covered_control(self.focusWidget()):self.area.setFocus()
    def _restore_control(self,widget,within=None):
        if widget is None or sip.isdeleted(widget):return False
        while widget.focusProxy() is not None:widget=widget.focusProxy()
        if within is not None and widget is not within and not within.isAncestorOf(widget):return False
        if not widget.isVisible() or not widget.isEnabled():return False
        if self._covered_control(widget):return False
        widget.setFocus()
        return True
    def _focus_in_panel(self,panel,focused,forward):
        start=focused if focused is not None and panel.isAncestorOf(focused) else panel
        nxt=start
        while True:
            nxt=nxt.nextInFocusChain() if forward else nxt.previousInFocusChain()
            if nxt is start:
                # Power options can replace every button in one event.
                # Do not leave focus on a button queued for deletion.
                if not start.isVisible() or not start.isEnabled():panel.setFocus()
                return True
            if (nxt is panel or not panel.isAncestorOf(nxt) or nxt.focusProxy() is not None
                    or not nxt.isVisible() or not nxt.isEnabled() or not nxt.focusPolicy() & Qt.FocusPolicy.TabFocus):
                continue
            nxt.setFocus(Qt.FocusReason.TabFocusReason if forward else Qt.FocusReason.BacktabFocusReason)
            # Manual traversal bypasses QScrollArea's focus scrolling.
            parent=nxt.parentWidget()
            while parent is not None and parent is not panel:
                if isinstance(parent,QScrollArea):parent.ensureWidgetVisible(nxt)
                parent=parent.parentWidget()
            return True
    def focusNextPrevChild(self,forward):
        center=getattr(self,'center',None)
        if not center or sip.isdeleted(center):return super().focusNextPrevChild(forward)
        start=self.focusWidget()
        if start is None:start=self
        # Hiding Controls also asks Qt for the next tab stop. Return to the
        # user's previous control instead of arming a random header button.
        if not center.isVisible() and center.isAncestorOf(start):
            panel=self.panel if self.panel and self.panel.isVisible() else None
            if not self._restore_control(getattr(center,'return_focus',None),panel):
                (panel if panel is not None else self.area).setFocus()
            return True
        # Arrow keys on ordinary buttons also traverse Qt's focus chain.
        # Keep them inside the open panel without intercepting arrows that
        # menus, editors, grids and the layout picker handle themselves.
        if center.isVisible() and center.isAncestorOf(start):
            return self._focus_in_panel(center,start,forward)
        if self.panel and self.panel.isVisible():
            return self._focus_in_panel(self.panel,start,forward)
        if (not self.free or self.full) and not self.shelf.isVisible():
            return super().focusNextPrevChild(forward)
        # Skip controls covered by another floating tile, without moving the
        # tiles or taking focus away from the exposed part of a lower tile.
        nxt=start
        skipped=False
        while True:
            nxt=nxt.nextInFocusChain() if forward else nxt.previousInFocusChain()
            if nxt is start:break
            if (nxt.focusProxy() is not None or not nxt.focusPolicy() & Qt.FocusPolicy.TabFocus
                    or not nxt.isEnabled() or not nxt.isVisible()):continue
            if self._covered_control(nxt):
                skipped=True
                continue
            if not skipped:break
            nxt.setFocus(Qt.FocusReason.TabFocusReason if forward else Qt.FocusReason.BacktabFocusReason)
            return True
        return skipped or super().focusNextPrevChild(forward)
    def eventFilter(self,obj,e):
        if (self._remap_pending or self._after_expose) and obj is self.windowHandle():
            if e.type()==QEvent.Type.Hide:
                self._remap_pending=self._after_expose=self._pending_power=None
            elif (e.type()==QEvent.Type.Expose and obj.isExposed()
                    and self._after_expose and not self._remap_pending):
                QTimer.singleShot(0,self._after_expose)
        if self.shelf.isVisible():
            if obj is self.shelf and e.type() in (QEvent.Type.Show,QEvent.Type.Move):
                self._clear_covered_focus()
            if e.type()==QEvent.Type.Show and (obj is self.modal or obj is self.center):
                # A panel takes over from the previews. Controls must return
                # to the icon, not to a card that dismissal is about to delete.
                if obj is self.center and self.shelf.isAncestorOf(getattr(obj,'return_focus',None)):
                    obj.return_focus=self.shelf.anchor
                self.shelf.dismiss()
            if e.type()==QEvent.Type.MouseButtonPress and isinstance(obj,QWidget) and obj!=self.shelf and not self.shelf.isAncestorOf(obj):
                self.shelf.dismiss()
        if (e.type()==QEvent.Type.MouseButtonPress and isinstance(obj,QWidget)
                and self.area.isAncestorOf(obj) and (not self.free or e.button()==Qt.MouseButton.LeftButton)):
            parent=obj
            while parent is not None and parent!=self.area:
                if isinstance(parent,Tile):
                    self.current=parent.name
                    for b in self.buttons:b.update()
                    if self.free:
                        parent.raise_()
                        # A blank part of a floating widget does not take focus.
                        # Do not leave the keyboard operating a tile underneath.
                        focused=self.focusWidget()
                        if self.area.isAncestorOf(focused) and focused is not parent and not parent.isAncestorOf(focused):
                            parent.body.setFocus()
                    break
                parent=parent.parentWidget()
        # Qt can finish a pending mouse click on Space release. Match the
        # initial press, since Ctrl, Alt or Meta can change while Space is held.
        if e.type()==QEvent.Type.KeyRelease and e.key()==Key.Key_Space and isinstance(obj,QAbstractButton):
            return self._space_chord
        if e.type()==QEvent.Type.KeyPress:
            m=e.modifiers();k=e.key()
            modified_space=k==Key.Key_Space and bool(m & (MOD.ControlModifier|MOD.AltModifier|MOD.MetaModifier))
            if k==Key.Key_Space and not e.isAutoRepeat():self._space_chord=modified_space
            button_space=modified_space and isinstance(obj,QAbstractButton)
            target=obj.window() if isinstance(obj,QWidget) else obj
            # Dialogs own shortcuts and Tab traversal. Still guard buttons
            # against modified Space, including on the independent Controls
            # layer when a window-modal editor blocks only Home.
            if (isinstance(target,QDialog) or (isinstance(target,QWindow) and target.type()==Qt.WindowType.Dialog)
                    or QApplication.activeModalWidget() is not None or QApplication.activePopupWidget() is not None):
                return button_space
            on_center=self.center.shell and target is self.center.windowHandle() and self.center.isVisible()
            if (k in (Key.Key_Tab,Key.Key_Backtab) and (target is self or target is self.windowHandle())
                    and (self._pending_power==self.center.rev or
                         (self.center.shell and self.center.energy.isVisible() and
                          not self.center.windowHandle().isExposed()))):
                return True
            if k==Key.Key_Escape:
                if on_center:
                    self.center.dismiss();return True
                if target is self or target is self.windowHandle():
                    # Cancel Power even before it has a surface. Keep the
                    # remap callback for a later Controls request.
                    if self._pending_power==self.center.rev:
                        self._pending_power=None
                        return True
                    if self.center.shell and (self.center.energy.isVisible()
                            or (self._after_expose and self.center.isVisible())):
                        self.center.dismiss();return True
                    if self.shelf.isVisible():self.shelf.dismiss();return True
                    # The window handle sees Escape first. Wait for delivery
                    # to the widget so suggestions, video or search can use it.
                    if obj is self.windowHandle():return False
                elif target is not self.center and target is not self.center.windowHandle():
                    return False
            # During a layer change Qt can target the new window before
            # updating the application-wide focus widget.
            focused=self.center.focusWidget() if on_center else QApplication.focusWidget()
            if focused is None and (target is self or target is self.windowHandle()):
                focused=self.focusWidget()
            # An external activation can raise a tile without requesting Qt
            # focus. Never send the next keystroke through it to a hidden tile.
            if obj is focused and self._covered_control(focused):
                self.area.setFocus()
                return True
            in_center=on_center or self.center.isVisible() and any(isinstance(w,QWidget) and
                      (self.center is w or self.center.isAncestorOf(w)) for w in (focused,obj))
            if k==Key.Key_F4 and m==MOD.AltModifier and isinstance(obj,QWidget) and obj.window() in (self,self.center):
                if not e.isAutoRepeat():
                    if in_center:self.center.dismiss()
                    else:self.center.show_power()
                return True
            if focused and (focused.inherits('Konsole::TerminalDisplay') or focused.property('nativeTerminal')):
                if k in (Key.Key_Tab,Key.Key_Backtab) and m & MOD.ControlModifier:
                    self.cycle_widgets(-1 if k==Key.Key_Backtab or m&MOD.ShiftModifier else 1)
                    return True
                if not (k==Key.Key_Space and m==MOD.MetaModifier):return False
            active=self.center if in_center else self.panel
            if active and k in (Key.Key_Tab,Key.Key_Backtab) and m in (MOD.NoModifier,MOD.ShiftModifier):
                backwards=k==Key.Key_Backtab or bool(m&MOD.ShiftModifier)
                return self._focus_in_panel(active,focused,not backwards)
            if (isinstance(obj,QKeySequenceEdit) or isinstance(focused,QKeySequenceEdit)
                    or (focused and isinstance(focused.parentWidget(),QKeySequenceEdit))):
                if k==Key.Key_Escape and self.panel:self.close_panel();return True
                return False
            if k==Key.Key_Space and m==MOD.MetaModifier:self.center.toggle();return True
            if in_center:
                if k==Key.Key_Escape:self.center.dismiss();return True
                # Only the Controls shortcut can toggle its own panel here.
                if QKeySequence(e.keyCombination())==QKeySequence(self.shortcuts['Controls']):
                    if not e.isAutoRepeat():self.center.toggle()
                    return True
                return button_space
            if k==Key.Key_Escape:
                if self.panel and isinstance(obj,QLineEdit) and obj.property('settingsSearch') and obj.text().strip():
                    return False
                if self.panel:self.close_panel()
                elif self.clean:self.hide_tiles()
                elif self.pair:self.pair=False;self.rail.update()
                elif self.full:self.full='';self.arrange(True)
                else:return False
                return True
            if self.trigger_key(e) or button_space:return True
            if m==MOD.AltModifier and Key.Key_1<=k<=Key.Key_9:
                i=k-Key.Key_1
                if i<len(self.pins):self.open(self.pins[i])
                return True
        return False
    def paintEvent(self,e):
        p=QPainter(self);r=self.rect()
        if self.api.get('plain',False):p.fillRect(r,QColor('#352b4e'));return
        g=QRadialGradient(QPointF(25,20),self.width()*1.22);g.setColorAt(0,QColor('#4b4162'));g.setColorAt(1,QColor('#1a1628'));p.fillRect(r,g)
        if self.clean or not self.layout_board or self.free:
            g=QLinearGradient(0,0,0,r.height());g.setColorAt(0,QColor('#1c1931'));g.setColorAt(.6,QColor('#70528b'));g.setColorAt(.79,QColor('#b193c5'));g.setColorAt(1,QColor('#403451'));p.fillRect(r,g)
            p.setRenderHint(QPainter.RenderHint.Antialiasing);p.setPen(Qt.PenStyle.NoPen)
            for i in range(130):
                p.setBrush(QColor(247,239,255,55+i%111));p.drawEllipse(QPointF((i*1999.7)%self.width(),(i*i*3.73)%(self.height()*.64)),.8,.8)
            p.setBrush(QColor('#ede1fc'));p.drawEllipse(QPointF(r.width()*.78,r.height()*.46),r.height()*.048,r.height()*.048)
            for j,col in enumerate(['#84699e','#705687','#4b3c67','#342b50','#201c37']):
                poly=QPolygon([r.bottomLeft()])
                for i in range(35):
                    x=i/34; y=.66+j*.061+.05*math.sin(x*10+j)+.054*math.cos(x*9+j*.4)+.018*math.sin(i*93+j)
                    poly.append(QPoint(round(x*r.width()),round(y*r.height())))
                poly.append(r.bottomRight());p.setBrush(QColor(col));p.drawPolygon(poly)
    def redraw_rail(self):
        self.shelf.dismiss()
        for b in self.buttons:b.hide();b.deleteLater()
        self.buttons=[]
        for key,tip,fn in [('controls','Desktop controls   Meta+Space',self.center.toggle),('Apps','Apps   '+self.shortcuts['Apps'],self.apps),('tile','Tile next app',self.tile_next),('desk','Show desktop   '+self.shortcuts['Hide widgets'],self.hide_tiles)]:
            self.buttons.append(IconButton(self,key,tip,fn))
        for name in self.pins:self.buttons.append(IconButton(self,name,name,None,True))
        for name in self.unpinned:self.buttons.append(IconButton(self,name,name,None))
        for group in self.extras:
            self.buttons.append(IconButton(self,group,self.groups[group][0]['app'],lambda:None))
        self.nextPage=IconButton(self,'more','More apps',self.next_rail_page)
        self.buttons.append(self.nextPage)
        for key,tip,fn in [('layouts','Desktop layouts',self.layouts),('alerts','Notifications',lambda:self.center.open_page('Alerts')),('Performance','Performance',lambda:self.open('Performance')),('settings','Settings',self.settings)]:
            self.buttons.append(IconButton(self,key,tip,fn))
        self._refresh_rail_hints()
        self.place_rail()
    def next_rail_page(self):
        self.railPage+=1
        self.place_rail()
    def place_rail(self):
        self.indicator.setGeometry(2,self.height()-59,56,52)
        h=self.height()-59
        if not self.buttons:return
        middle=self.buttons[4:-5]
        # Page long app lists rather than hiding running programs at the bottom.
        slots=max(2,int((h-20)/24)-8)
        overflow=len(middle)>slots
        if overflow:slots-=1
        self.railSlots=slots
        pages=max(1,math.ceil(len(middle)/slots))
        self.railPage%=pages
        start=self.railPage*slots
        visible=self.buttons[:4]+middle[start:start+slots]
        if overflow:
            self.nextPage.setToolTip(f'More apps   ·   {self.railPage+1} of {pages}')
            visible.append(self.nextPage)
        visible.extend(self.buttons[-4:])
        for b in self.buttons:
            if b not in visible:b.hide()
        step=min(51,(h-19)/(len(visible)+.4))
        split=len(visible)-4
        for i,b in enumerate(visible):
            y=8+i*step if i<split else h-8-step*(len(visible)-i)
            b.setGeometry(1,int(y),58,max(1,int(step)-2));b.show();b.update()
        # Widgets are still hidden at this point. Without the sidebar Qt has
        # no next tab stop and can keep sending Space to the hidden button.
        if not self.clean and self.focusWidget() is self.restore:self.area.setFocus()
        self.restore.setVisible(self.clean);self.restore.adjustSize();self.restore.move((self.width()-self.restore.width())//2,self.height()-68)
        if self.status.isVisible():self.place_status()
    def move_pin(self,n,i):
        if n in self.pins and 0<=i<len(self.pins):
            self.railPage=i//self.railSlots
            self.pins.remove(n);self.pins.insert(i,n);self.api.set('pins',self.pins);self.redraw_rail()
            for b in self.buttons:
                if b.pin and b.name==n:b.setFocus();break
    def resizeEvent(self,e):
        if getattr(self,'layoutFeedback',None):self.layoutFeedback.place()
        self.resize_workspace()
        if self.panel:self.place_panel()
        if not self.center.shell and self.center.isVisible():self.center.setGeometry(self.rect())
    def place_status(self):
        self.status.setMaximumWidth(max(180,self.width()-80))
        feedback=getattr(self,'layoutFeedback',None)
        bottom=feedback.y()-10 if feedback and feedback.isVisible() else self.height()-24
        if self.clean:bottom=min(bottom,self.restore.y()-10)
        self.status.adjustSize();self.status.move((self.width()-self.status.width())//2,bottom-self.status.height())
    def toast(self,msg):
        self.status.setText(str(msg)[:174]);self.status.setWordWrap(True)
        feedback=getattr(self,'layoutFeedback',None)
        if feedback and feedback.isVisible():feedback.timer.start()
        self.place_status()
        self.status.raise_();self.status.show();self.timer.start(3300)
    def persist(self):
        self.api.set('board',saved_board(self.board))
        self.api.set('bounds',{k:v for k,v in self.bounds.items() if kind(k)!='Window'})
        for k in ('free','splits','pins'):self.api.set(k,getattr(self,k))
    def fade_tile(self,w):
        # Animate a non-interactive snapshot. Stop the real widget and its timers immediately.
        ghost=QLabel(self.area)
        ghost.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        ghost.setPixmap(w.grab());ghost.setGeometry(w.geometry())
        fx=QGraphicsOpacityEffect(ghost);ghost.setGraphicsEffect(fx)
        ghost.show();ghost.raise_()
        animate(ghost,b'pos',ghost.pos(),ghost.pos()+QPoint(0,11),145)
        animate(fx,b'opacity',1.,0.,145)
        fx._fadeAnim.finished.connect(ghost.deleteLater)

    def reconcile(self):
        for key in self.board:self.parked.pop(key,None)
        self.minimized.intersection_update(self.all_widgets)
        self.minimized.update(self.parked)
        layout=self.layout_board
        if self.current not in layout:self.current=layout[-1] if layout else ''
        for n in list(self.tiles):
            if n in self.parked:
                self.tiles[n].hide()
            elif n not in self.board:
                w=self.tiles.pop(n)
                if n in self.linked:
                    w.body.release();self.linked.pop(n,None);self.bounds.pop(n,None)
                elif hasattr(w.body,'close_browser'):
                    w.body.detach()
                if self.motion and w.isVisible() and not self.clean:
                    self.fade_tile(w)
                w.close();w.deleteLater()
        for n in self.board:
            if n not in self.tiles:self.tiles[n]=Tile(self,n)
        self.window_list()
        self.arrange(True);self.persist()
    @property
    def all_widgets(self):
        return self.board+list(self.parked)
    @property
    def layout_board(self):
        # Retain the actual widgets, their state and their places in the saved board.
        return [key for key in self.board if key not in self.minimized]
    def resume_parked(self,key):
        if key not in self.parked:return True
        if len(self.board)>=6:
            self.toast('Six widgets are open. Close one to restore this session.')
            return False
        bounds=self.parked.pop(key)
        if bounds is not None:self.bounds[key]=bounds
        self.board.append(key)
        self.persist()
        return True
    def minimize(self,key):
        if key in self.linked or key in self.minimized:return
        self._leave_tile(key,closing=False)
    def remove(self,name):
        self._leave_tile(name,closing=True)
    def _leave_tile(self,key,*,closing):
        if key not in self.tiles:return
        if closing and hasattr(self.tiles[key].body,'close_browser'):
            self.tiles[key].body.close_browser()
        if key in self.parked:
            if closing:
                del self.parked[key]
                self.reconcile()
            return
        if key not in self.board:return
        tile=self.tiles[key]
        focused=self.focusWidget()
        transfer=focused is tile or tile.isAncestorOf(focused)
        if closing:self.board.remove(key)
        else:self.minimized.add(key)
        if self.full==key:self.full=''
        if self.current==key:
            # Raising a floating widget changes Qt's stacking order, not the board order.
            remaining=self.layout_board
            self.current=next((w.name for w in reversed(self.area.children())
                               if isinstance(w,Tile) and w.name in remaining and
                               self.tiles.get(w.name) is w),'')
        if closing:self.reconcile()
        else:self.arrange(True)
        # Qt's default tab order can move focus to a button on a covered tile.
        # Leave an editor elsewhere alone when closing by middle-click or a link event.
        if not transfer:return
        self.focus_current()
    def focus_current(self):
        target=self.tiles.get(self.current)
        if target and target.isVisible():
            if self._restore_control(target.body.focusWidget()):return
            if not self._restore_control(target.body):self.area.setFocus()
        else:
            next((b for b in self.buttons if b.name=='Apps' and b.isVisible()),self.area).setFocus()
    def divisions(self):
        n=len(self.layout_board);return self.norm(self.splits.get(str(n),[1/3,2/3,.5] if n>=5 else [.5,.5]))
    def norm(self,values):
        layout=self.layout_board
        w=self.area.width();h=self.area.height();cols=3 if len(layout)>=5 else 2
        x=_column_limits(self.tiles,layout,cols,w);y=min(171/max(h,1),.5)
        v=list(values)
        if len(v)!=cols:v=[1/3,2/3,.5] if cols==3 else [.5,.5]
        v[-1]=trim(v[-1],y,1-y)
        if cols==3:v[1]=trim(v[1],x[0]+x[1],1-x[2]);v[0]=trim(v[0],x[0],v[1]-x[1])
        else:v[0]=trim(v[0],x[0],1-x[1])
        return v
    def balance(self,axis='xy'):
        old=self.divisions();self.splits.pop(str(len(self.layout_board)),None)
        new=self.divisions()
        if axis=='x':new[-1]=old[-1]
        if axis=='y':new[:-1]=old[:-1]
        self.splits[str(len(self.layout_board))]=new;self.arrange(True);self.persist()
    def capture(self):
        a=self.area
        for n,t in self.tiles.items():
            if t.isHidden():continue
            self.bounds[n]=[t.x()/a.width(),t.y()/a.height(),t.width()/a.width(),t.height()/a.height()]
        self.persist()
    def set_free(self,flag):
        if flag and not self.free:
            self.full='';self.arrange();self.capture()
        self.free=flag;self.full='';self.arrange();self.persist()
    def arrange(self,animated=False):
        if not hasattr(self,'area'):return
        layout=self.layout_board
        n=len(layout);w=self.area.width();h=self.area.height();v=self.divisions()
        self.shelf.dismiss();self.deskTime.place();self.place_rail();self.update()
        cols=3 if n>=5 else 2; rows=1 if n<3 else 2
        xs=[0]+[round(w*x) for x in v[:-1]]+[w];ys=[0,round(h*v[-1]),h] if rows==2 else [0,h]
        span=n in (3,5);spaces=[]
        if n>1 and not self.full and not self.free and not self.clean:
            for i,x in enumerate(xs[1:-1]):spaces.append(('x',i,QRect(x-5,0,10,h)))
            if rows==2:
                left=xs[1] if span else 0
                spaces.append(('y',0,QRect(left,ys[1]-5,w-left,10)))
                for i,x in enumerate(xs[1:-1]):spaces.append(('xy',i,QRect(x-6,ys[1]-6,12,12)))
        if [(k,i) for k,i,r in spaces]!=[(g.edge,g.idx) for g in self.dividers]:
            for g in self.dividers:g.hide();g.deleteLater()
            self.dividers=[Grip(self.area,self,k,i) for k,i,r in spaces]
        for i,name in enumerate(self.board):
            tile=self.tiles[name]
            entering=tile.isHidden() or not getattr(tile,'positioned',False)
            show=name not in self.minimized and not self.clean and (not self.full or self.full==name)
            if name in self.linked and tile.isVisible()!=show:
                if show:self.links.release_parked([tile.body.wid])
                else:self.links.park(tile.body.wid)
            tile.setVisible(show)
            if tile.isHidden():continue
            if self.full:r=self.area.rect()
            elif self.free:
                default={'Today':[.06,.12,.37,.54], 'Focus':[.49,.12,.29,.48]}.get(name,[.06*i,.06*i,.53,.55])
                xx,yy,ww,hh=self.bounds.get(name,default)
                width=trim(round(ww*w),min(w,max(265,_native_tile_width(tile))),w)
                height=trim(round(hh*h),min(h,164),h)
                r=QRect(trim(round(xx*w),0,w-width),trim(round(yy*h),0,h-height),width,height)
            elif n==1:r=self.area.rect()
            else:
                i=layout.index(name)
                rr,col=_tile_cell(i,cols,span)
                bottom=h if span and i==0 else ys[rr+1]
                a=xs[col]+(5 if col else 0);b=ys[rr]+(5 if rr else 0)
                r=QRect(a,b,xs[col+1]-a-(5 if col<cols-1 else 0),bottom-b-(5 if bottom<h else 0))
            if getattr(tile,'_fadeAnim',None):tile._fadeAnim.stop()
            tile.positioned=True
            if animated and self.motion and tile.isVisible() and entering:
                tile.setGeometry(r)
                animate(tile,b'pos',r.topLeft()+QPoint(0,14),r.topLeft(),195)
                tile._fadeAnim.valueChanged.connect(self._clear_covered_focus)
            elif animated and self.motion and tile.isVisible() and tile.geometry()!=r:
                animate(tile,b'geometry',tile.geometry(),r,225)
                tile._fadeAnim.valueChanged.connect(self._clear_covered_focus)
            else:tile.setGeometry(r)
            tile.edges()
        for g,(_,__,r) in zip(self.dividers,spaces):g.setGeometry(r);g.show();g.raise_()
        self._clear_covered_focus()
    def open(self,name,tile=False):
        if name not in APPS:return
        copies=[k for k in self.board if kind(k)==name]
        hidden=next((k for k in copies if k in self.minimized),None)
        # A parked draft needs a free slot. On a full board use an existing
        # copy if possible, even when another widget is currently maximized.
        if not hidden and (len(self.board)<6 or not copies):
            hidden=next((k for k in self.parked if kind(k)==name),None)
        if hidden and not self.resume_parked(hidden):
            self.pair=False;self.place_rail();return
        self.close_panel()
        if hidden:
            if not (tile or self.pair):return self.switch_to(hidden)
            self.minimized.remove(hidden)
            name=hidden
        elif name in DIRECT and (name not in TILES or not (tile or self.pair)):
            self.pair=False;self.api.direct(name);self.place_rail();return
        tile=tile or self.pair
        if name not in self.board and copies:name=copies[0]
        if name not in self.board and len(self.board)>=6 and not (tile and self.full):
            self.pair=False;self.place_rail();self.toast('Six widgets are open. Close one to add another.');return
        self.pair=False;self.clean=False
        if tile and self.full and self.full!=name:
            # Retain open widgets, including any running timer or unsaved input.
            if name not in self.board:
                if len(self.board)>=6:self.toast('Six widgets are open. Close one to add another.');return
                self.board.append(name)
            self.full='';self.free=False
        elif tile or (name not in self.board and (self.free or not self.board)):
            if name not in self.board:
                if len(self.board)>=6:self.toast('Six widgets are open. Close one to add another.');return
                if not self.board and not tile:self.free=True
                self.board.append(name)
            self.full=''
        elif name in self.board:self.expand(name);return
        else:
            if len(self.board)>=6:self.toast('Six widgets are open. Close one to add another.');return
            self.board.append(name);self.full=name
        focused=self.focusWidget()
        if self.full:self._keep_browsers_hidden((self.full,))
        self.current=name;self.reconcile()
        self._raise_opened_tile(name,focused)
    def _raise_opened_tile(self,name,focused):
        # A pin shortcut can cover another tile's editor or Close button.
        # Preserve the current control only when it was already in this tile.
        tile=self.tiles[name]
        if focused is tile or tile.isAncestorOf(focused):tile.raise_()
        else:self.focus_tile(name)
    def tile_next(self):
        self.pair=not self.pair;self.place_rail()
        if self.pair:self.toast('Choose an app to tile')
    def expand(self,name):
        if not self.resume_parked(name):return
        self.minimized.discard(name)
        focused=self.focusWidget()
        self.current=name;self.full='' if self.full==name else name
        if self.full:self._keep_browsers_hidden((name,))
        self.arrange(True)
        self._raise_opened_tile(name,focused)
    def tile_at(self,g):
        for name,t in self.tiles.items():
            if t.isVisible() and t.rect().contains(t.mapFromGlobal(g)):return name
    def highlight(self,n):
        for name,t in self.tiles.items():
            t.setProperty('active',name==n);t.style().unpolish(t);t.style().polish(t)
    def swap(self,a,b):
        i,j=self.board.index(a),self.board.index(b);self.board[i],self.board[j]=b,a
        self.arrange(True);self.persist()
    def dismiss_all(self):
        self.board=[];self.parked.clear();self.full='';self.clean=False;self.close_panel();self.reconcile()
    def hide_tiles(self):
        self.close_panel();self.clean=not self.clean
        if self.clean:self._hidden_focus=self.focusWidget()
        self._keep_browsers_hidden(() if self.clean else (self.full,) if self.full else self.layout_board)
        self.arrange(True)
        if self.clean:self.restore.setFocus()
        else:
            if not self._restore_control(self._hidden_focus):self.area.setFocus()
            self._hidden_focus=None
    def _can_remap(self):
        return (not sip.isdeleted(self) and self.isVisible() and not getattr(self,'_service_stop',False)
                and not QApplication.closingDown() and not QApplication.instance().isSavingSession())
    def closeEvent(self,e):
        # KWin sends a close request to the focused desktop layer on Alt+F4.
        # Let real application windows keep their normal close and save prompts.
        if hasattr(self,'_layer') and self._can_remap() and not sip.isdeleted(self.center):
            e.ignore()
            # Remapping Home after a separate Power layer steals keyboard
            # focus from it. Open that layer last, unless the user has since
            # opened or dismissed Controls.
            self._pending_power=None
            if self.center.isVisible():self.center.dismiss()
            elif self.center.shell:self._pending_power=self.center.rev
            else:self.center.show_power()
            if self._remap_pending:return
            def present():
                if sip.isdeleted(self) or self._after_expose is not present:return
                self._after_expose=None
                power,self._pending_power=self._pending_power,None
                if not self._can_remap() or sip.isdeleted(self.center) or not self.windowHandle().isExposed():return
                if self.center.isVisible():
                    # A newer Controls request won while Home was remapping.
                    # Preserve its page and selection, but map its layer last.
                    if self.center.rev==before_remap or not self.center.isActiveWindow():
                        self.center.hide()
                        self.center.show()
                elif self.center.rev==power:
                    self.center.show_power()
            # The compositor retires this particular layer-surface on close.
            # Re-map with a fresh role so subsequent requests still arrive.
            before_remap=None
            def remap():
                nonlocal before_remap
                if sip.isdeleted(self) or self._remap_pending is not remap:return
                self._remap_pending=None
                if not self._can_remap():
                    self._after_expose=self._pending_power=None
                    return
                action,self._after_expose=self._after_expose,None
                if not sip.isdeleted(self.center) and self.center.isVisible():before_remap=self.center.rev
                self.hide()
                # Wayland can map these layers in either order even if show()
                # is called on Home first. Wait for its first visible frame.
                self._after_expose=action
                self.show()
            self._remap_pending=remap
            self._after_expose=present if self.center.shell else None
            QTimer.singleShot(0,remap)
            return
        self._remap_pending=self._after_expose=self._pending_power=None
        if not sip.isdeleted(self.center) and self.center.isVisible():self.center.dismiss()
        if getattr(self,'relay',None):self.relay.terminate()
        for key in self.linked:self.tiles[key].body.release()
        for tile in self.tiles.values():
            if hasattr(tile.body,'close_browser'):tile.body.detach()
        self.api.save();e.accept()

