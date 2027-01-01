"""Ion’s native settings panel. All local controls use the shared desktop store."""
from common import *
from personal import BROWSERS, ENGINES, DEFAULT_SITES, Browser, icon as glyph
from html import escape
import re


from device_settings import EXTRA
CATEGORIES = list(REG['settings'])
WIDGETS = [k for k,v in APPS.items() if v.get('file')]
DEVICE_PAGES = {'Display','Sound','Microphone','Storage','Power & battery','Wi-Fi','Bluetooth'}
LOCAL_PAGES = set(EXTRA) | DEVICE_PAGES | {'Notifications','Multitasking','About','Background','Colors',
                              'Installed apps','Startup apps','Date & time','Privacy','Location','Camera'}
TOPICS = {name:group for group,topics in REG['settings'].items() for name in topics}
STYLES = """
QWidget#ionOptions{background:transparent;}
QFrame#rail{background:#1c1828;border:1px solid #373047;border-radius:15px;}
QPushButton#category{font-size:13px;text-align:left;border:1px solid transparent;border-radius:9px;
  background:transparent;padding:0 9px;color:#ded8ef;}
QPushButton#category:hover{background:#2e273d;}
QPushButton#category:checked{background:#443555;color:white;}
QPushButton#category:focus,QPushButton#category:checked:focus{border-color:#a78ed8;}
QFrame#option{background:#2a2439;border:1px solid #40364e;border-radius:12px;}
QLabel#prefName{font-size:14px;font-weight:550;color:#f6f2ff;}
QLabel#caption{font-size:12px;color:#c2b8d5;}
QLabel#group{font-size:12px;font-weight:600;color:#c8b3e7;padding:8px 1px 2px;}
QLabel#page{font-size:24px;font-weight:600;color:#fffaff;}
QPushButton#jump{text-align:left;background:#292337;border:1px solid #3b324b;border-radius:11px;color:#f1ebff;padding:8px 12px;font-size:13px;}
QPushButton#jump:hover{background:#392f4b;border-color:#58486c;}
QPushButton#jump:focus{background:#372d4a;border-color:#bba2e3;}
QPushButton#jump:pressed{background:#4a3b5e;}
QPushButton#jump:disabled{color:#867a9c;}
QLineEdit{background:#1d1929;padding:6px 9px;font-size:13px;border-radius:9px;}
QComboBox{background:#201b2d;font-size:13px;padding:7px 10px;}
QComboBox QAbstractItemView{background:#262035;color:#f9f2ff;selection-background-color:#55416e;}
QProgressBar{background:#352e48;border:1px solid #534466;border-radius:8px;text-align:center;color:#fcf6ff;}
QProgressBar::chunk{background:#725398;border-radius:7px;}
QLabel#banner{background:qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #493763,stop:1 #30263e);
  border:1px solid #594774;border-radius:15px;font-size:15px;font-weight:500;color:#efe6ff;padding:15px;}
QPushButton#small{font-size:13px;padding:0 5px;}
QScrollArea#pageScroll,QWidget#port,QWidget#sheet{background:transparent;border:none;}
"""


class Switch(QAbstractButton):
    def __init__(self, api, name, initial, save):
        super().__init__()
        self.api=api
        self.setCheckable(True)
        self.setChecked(bool(initial))
        self.setAccessibleName(name)
        self.setToolTip(name)
        self.setFixedSize(48,30)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.position=float(self.isChecked())
        self.anim=QVariantAnimation(self)
        self.anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.anim.valueChanged.connect(self.advance)
        self.toggled.connect(self.slide)
        self.toggled.connect(save)

    def advance(self,v):
        self.position=v;self.update()

    def slide(self,v):
        self.anim.stop()
        if not self.api.get('motion',True):
            self.advance(float(v))
            return
        self.anim.setStartValue(self.position)
        self.anim.setEndValue(float(v))
        self.anim.setDuration(172)
        self.anim.start()

    def paintEvent(self,_):
        p=QPainter(self)
        if not self.isEnabled():p.setOpacity(.52)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        no=Qt.PenStyle.NoPen
        p.setPen(no)
        if self.hasFocus():
            p.setPen(QPen(QColor('#d7b9ff'),1))
            p.drawRoundedRect(QRectF(1,1,46,28),14,14)
            p.setPen(no)
        t=self.position
        rgb=[int(a+(b-a)*t) for a,b in [(84,206),(74,179),(102,255)]]
        p.setBrush(QColor(*rgb).lighter(113 if self.underMouse() else 100))
        p.drawRoundedRect(QRectF(4,4,40,22),11,11)
        p.setBrush(QColor('#2a1d41' if t>.5 else '#f0e9ff'))
        p.drawEllipse(QPointF(15+t*18,15),7.6,7.6)


class SuggestionSwitch(Switch):
    """Reflect opt-in from the Horizon menu even while Settings stays open."""
    def __init__(self,api,save):
        super().__init__(api,'Online search suggestions',api.get('Browser',{}).get('onlineSuggestions') is True,save)
        self.setAccessibleDescription('Horizon sends typed searches to your selected search engine before you press Enter.')
        api.changed.connect(self.refresh)

    def refresh(self,key):
        if key!='Browser':return
        enabled=self.api.get('Browser',{}).get('onlineSuggestions') is True
        if enabled!=self.isChecked():
            with QSignalBlocker(self):self.setChecked(enabled)
            self.slide(enabled)


class Jump(QPushButton):
    def __init__(self,text,fn,icon=None,system=False):
        super().__init__(text.replace('&','&&'))
        self.setObjectName('jump')
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(43)
        self.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Fixed)
        self.setAccessibleName(text)
        self.setToolTip(('Open in system settings   ·   ' if system else '')+text)
        if icon:
            self.setIcon(icon);self.setIconSize(QSize(19,19))
        self.system=system
        self.clicked.connect(lambda _:fn())

    def paintEvent(self,e):
        super().paintEvent(e)
        p=QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(QColor('#cab2eb'),1.6,Qt.PenStyle.SolidLine,Qt.PenCapStyle.RoundCap))
        p.translate(self.width()-22,self.height()/2)
        if self.system:
            p.drawLine(-4,4,4,-4);p.drawLine(-3,-4,4,-4);p.drawLine(4,-4,4,3)
        else:
            p.drawLine(-2,-4,2,0);p.drawLine(2,0,-2,4)


def stretchLine(text,placeholder):
    e=QLineEdit(text)
    e.setAccessibleName(placeholder)
    e.setPlaceholderText(placeholder)
    e.setMinimumWidth(0)
    e.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Fixed)
    return e


def option(box,name,detail='',control=None):
    pane=QFrame();pane.setObjectName('option')
    line=QHBoxLayout(pane);line.setContentsMargins(13,10,11,10)
    body=QVBoxLayout();body.setSpacing(3)
    body.addWidget(label(name,'prefName'))
    if detail:body.addWidget(label(detail,'caption'))
    line.addLayout(body,1)
    if control:line.addWidget(control)
    box.addWidget(pane)
    return control


class DevicePage(QWidget):
    """Read back device state after every action. Never write during initial setup."""
    def __init__(self,api,topic):
        super().__init__()
        self.api=api
        self.topic=topic
        self.level_key={'Display':'light','Sound':'volume'}.get(topic)
        self.level_field=None
        self.mutes={}
        self.shape=None
        self.levels=level_writes(api)
        self.writing=False
        self.reading=False
        self.revision=0
        layout=QVBoxLayout(self);layout.setContentsMargins(0,0,0,0)
        self.note=label('','caption')
        self.retry=simple('Refresh',self.refresh)
        self.retry.setAccessibleName('Refresh '+topic)
        row(layout,self.note,self.retry).setStretch(0,1)
        self.pane=QWidget()
        self.box=QVBoxLayout(self.pane);self.box.setContentsMargins(0,0,0,0)
        layout.addWidget(self.pane)
        if topic!='Storage' and (backend.DEV or os.getenv('ION_LIVE')!='1'):
            self.note.setText('Device controls are available on the live desktop.')
            self.retry.hide()
        else:
            if topic in ('Display','Sound','Microphone'):
                self.poll=QTimer(self,interval=2400)
                self.poll.timeout.connect(self.poll_levels)
                self.poll.start()
                self.levels.started.connect(self.level_started)
                self.levels.settled.connect(self.level_settled)
            self.refresh()

    def level_started(self,key):
        if key!=self.level_key or self.writing:return
        self.revision+=1
        self.retry.setEnabled(False)
        self.note.setText('Applying…')

    def level_settled(self,key,error):
        if key==self.level_key and not self.writing:self.refresh(error)

    def dragging(self):
        return self.level_field is not None and self.level_field[0].isSliderDown()

    def poll_levels(self):
        if self.isVisible() and not self.reading and self.retry.isEnabled() and not self.dragging():
            self.refresh(quiet=True)

    def sync_levels(self,data):
        """Refresh values in place so keyboard focus and active drags survive."""
        if self.topic not in ('Display','Sound','Microphone'):return False
        shape=(bool(data.get('light')),bool(data.get('volume')),bool(data.get('mic')),data.get('outputs'))
        if shape!=self.shape:
            self.shape=shape
            return False
        if self.level_field:
            slider,pct=self.level_field
            n=data[self.level_key][2 if self.level_key=='light' else 0]
            with QSignalBlocker(slider):slider.setValue(n)
            pct.setText(f'{n}%')
        for key,toggle in self.mutes.items():
            state=bool(data['volume' if key=='mute' else 'mic'][1])
            if toggle.isChecked()!=state:
                with QSignalBlocker(toggle):toggle.setChecked(state)
                toggle.slide(state)
        return True

    def refresh(self,warning='',quiet=False):
        if self.level_key in self.levels.active:
            self.level_started(self.level_key)
            return
        self.revision+=1
        rev=self.revision
        self.reading=True
        if not quiet:
            self.retry.setEnabled(False)
            self.note.setText(warning or 'Checking…')
        def received(data,error):
            if sip.isdeleted(self) or rev!=self.revision:return
            self.reading=False
            self.retry.setEnabled(True)
            self.pane.setEnabled(True)
            self.note.setText(warning or error or 'Current settings')
            if self.dragging():return
            if not error and data and self.sync_levels(data):return
            if error or not data:self.shape=None
            self.level_field=None
            self.mutes.clear()
            focus=QApplication.focusWidget()
            key=focus.accessibleName() if focus and self.pane.isAncestorOf(focus) else ''
            clear(self.box)
            if error or not data:return
            self.render(data)
            if key:
                for w in self.pane.findChildren(QWidget):
                    if w.accessibleName()==key and w.isEnabled() and not w.isHidden():
                        w.setFocus();break
        self.api.rpc('systemStatus',dict(page='settings/'+self.topic),received)

    def apply(self,action,value):
        if self.writing:return
        if action in ('light','volume'):
            self.levels.set(action,value)
            return
        self.writing=True
        self.revision+=1
        self.retry.setEnabled(False)
        self.note.setText('Applying…')
        self.pane.setEnabled(False)
        def done(result,error):
            if sip.isdeleted(self):return
            self.writing=False
            if not self.isVisible():return
            if action in ('wifi','bt','connect','pair'):self.api.host.indicator.refresh()
            self.refresh(error)
        self.api.rpc('systemAction',dict(action=action,value=value),done)

    def level(self,title,action,n):
        slider=QSlider(Qt.Orientation.Horizontal)
        slider.setRange(2 if action=='light' else 0,100)
        slider.setMinimumWidth(112);slider.setMaximumWidth(150)
        slider.setAccessibleName(title)
        slider.setValue(n);slider.setTracking(False)
        pct=label(f'{n}%','caption');pct.setFixedWidth(40)
        self.level_field=slider,pct
        slider.sliderMoved.connect(lambda v:pct.setText(f'{v}%'))
        slider.valueChanged.connect(lambda v:(pct.setText(f'{v}%'),self.apply(action,v)))
        panel=QWidget();line=QHBoxLayout(panel);line.setContentsMargins(0,0,0,0)
        line.addWidget(slider);line.addWidget(pct)
        option(self.box,title,'',panel)

    def switch(self,title,action,enabled,detail='',available=True):
        toggle=Switch(self.api,title,enabled,lambda v:self.apply(action,v))
        if action in ('mute','mic'):self.mutes[action]=toggle
        toggle.setEnabled(available)
        option(self.box,title,detail,toggle)

    def render(self,d):
        topic=self.topic
        if topic in EXTRA:
            for title,detail in d.get('facts',[]):option(self.box,title,detail)
            for title,key,enabled in d.get('switches',[]):self.switch(title,key,enabled)
        elif topic=='Storage':
            total,used,free=d['space']
            option(self.box,'Home filesystem',f'{free/2**30:.1f} GiB free of {total/2**30:.1f} GiB')
            bar=QProgressBar();bar.setAccessibleName('Disk usage')
            bar.setFixedHeight(22)
            bar.setValue(round(100*used/max(1,total)));bar.setFormat('%p% used')
            self.box.addWidget(bar)
        elif topic=='Display':
            if d.get('light'):self.level('Brightness','light',d['light'][2])
            else:option(self.box,'Brightness','The built-in display is unavailable.')
        elif topic=='Power & battery':
            if d.get('battery'):
                n,state=d['battery']
                option(self.box,'Battery',f'{n}%  ·  {state}')
            else:option(self.box,'Battery','No battery detected.')
            modes=d.get('modes',[])
            if d.get('profile') in modes:
                combo=QComboBox();combo.setAccessibleName('Power mode')
                for key in modes:combo.addItem(key.replace('-',' ').capitalize(),key)
                combo.setCurrentIndex(modes.index(d['profile']))
                combo.activated.connect(lambda i:self.apply('profile',combo.itemData(i)))
                option(self.box,'Power mode','',combo)
            else:option(self.box,'Power mode','Power profiles are unavailable.')
        elif topic in ('Sound','Microphone'):
            if topic=='Sound':
                if d.get('volume'):
                    n,muted=d['volume']
                    self.level('Volume','volume',n)
                    self.switch('Mute output','mute',muted)
                else:option(self.box,'Volume','No default audio output.')
                self.devices('output',d.get('outputs',[]),'No audio outputs.')
            if d.get('mic'):self.switch('Mute microphone','mic',d['mic'][1])
            else:option(self.box,'Microphone','No default microphone.')
        elif topic=='Wi-Fi':
            if not d.get('wifi'):
                option(self.box,'Wi-Fi','Network service unavailable.');return
            on,name,items,available=d['wifi']
            self.switch('Wi-Fi','wifi',on,('Connected' if name else 'Not connected') if available else 'Hardware radio disabled.',available)
            if on and available:self.devices('connect',items,'No saved networks.')
        elif topic=='Bluetooth':
            if not d.get('bt'):
                option(self.box,'Bluetooth','Adapter unavailable.');return
            _,on,items=d['bt']
            self.switch('Bluetooth','bt',on)
            if on:self.devices('pair',items,'No paired devices.')

    def devices(self,action,items,empty):
        title={'output':'Audio output','connect':'Saved networks','pair':'Paired devices'}[action]
        self.box.addWidget(label(title.upper(),'group'))
        if not items:self.box.addWidget(label(empty,'caption'))
        for uid,name,active in items:
            caption=' '.join(str(name).split()) or 'Unnamed device'
            verb=('Disconnect' if action=='pair' else 'Selected' if action=='output' else 'Connected') if active else (
                    'Select' if action=='output' else 'Connect')
            b=simple(verb,lambda key=uid:self.apply(action,key))
            b.setEnabled(not active or action=='pair')
            b.setAccessibleName(verb+' '+caption)
            b.setToolTip('<span>'+escape(caption)+'</span>')
            short=b.fontMetrics().elidedText(caption,Qt.TextElideMode.ElideRight,max(110,self.width()-165))
            option(self.box,short,'',b)


class Preferences(QWidget):
    def __init__(self,initial,api):
        super().__init__()
        self.api=api
        self.host=api.host
        self.setObjectName('ionOptions')
        self.setStyleSheet(STYLES)
        self.history=[]
        self.current='Home'
        self.resultButtons=[]
        self.removed=None
        self.siteRows=[]
        self.query=''
        self.setMinimumSize(0,0)
        self.outer=QVBoxLayout(self)
        self.outer.setContentsMargins(0,0,0,0)
        self.outer.setSizeConstraint(QLayout.SizeConstraint.SetNoConstraint)
        bar=QHBoxLayout()
        self.small=QComboBox()
        self.small.setAccessibleName('Settings category')
        self.small.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Fixed)
        self.small.addItems(CATEGORIES)
        self.small.activated.connect(lambda i:self.navigate(CATEGORIES[i]))
        self.smallSearch=self.searchBox()
        bar.addWidget(self.small,2);bar.addWidget(self.smallSearch,3)
        self.outer.addLayout(bar)
        split=QHBoxLayout();split.setSpacing(15)
        self.outer.addLayout(split,1)
        self.rail=QFrame();self.rail.setObjectName('rail');self.rail.setFixedWidth(225)
        split.addWidget(self.rail)
        left=QVBoxLayout(self.rail);left.setContentsMargins(10,12,10,10);left.setSpacing(8)
        self.search=self.searchBox()
        left.addWidget(self.search)
        self.nav=scrollbox(left);self.nav.setSpacing(3);self.nav.setContentsMargins(0,0,0,0)
        self.buttons={}
        for name in CATEGORIES:
            b=simple(name.replace('&','&&'),lambda n=name:self.navigate(n),api.icon(name if name!='Home' else 'workspace'))
            b.setObjectName('category');b.setFixedHeight(39)
            b.setAccessibleName(name);b.setIconSize(QSize(18,18))
            b.installEventFilter(self);b.setCheckable(True)
            self.buttons[name]=b
            self.nav.addWidget(b)
        content=QVBoxLayout();content.setSpacing(9)
        split.addLayout(content,1)
        self.backButton=tool(api,'back','Back  ·  Alt + Left',self.back)
        self.heading=label('Settings','page')
        self.heading.setWordWrap(False)
        self.heading.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Fixed)
        self.heading.setFixedHeight(40)
        self.path=label('','caption')
        self.path.setWordWrap(False)
        header=row(content,self.backButton,self.heading,self.path)
        header.setStretch(1,1)
        self.area=QScrollArea()
        self.area.setObjectName('pageScroll')
        self.area.setFrameShape(QFrame.Shape.NoFrame)
        self.area.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.area.setWidgetResizable(True)
        self.area.viewport().setObjectName('port')
        self.area.setMinimumSize(0,0)
        self.area.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Ignored)
        content.addWidget(self.area,1)
        self.motion=QVariantAnimation(self)
        self.motion.setStartValue(0.0);self.motion.setEndValue(1.0)
        self.motion.setDuration(275)
        self.motion.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.motion.valueChanged.connect(self.animatePage)
        self.motion.finished.connect(self.finishAnimation)
        self.overlay=None
        for combo,action in [('Alt+Left',self.back),('Ctrl+F',self.focusSearch)]:
            s=QShortcut(QKeySequence(combo),self)
            s.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            s.activated.connect(action)
        if initial in WIDGETS:self.history=['Home','Widgets']
        elif initial in INBOX:self.history=['Home','System']
        elif initial in LOCAL_PAGES:self.history=['Home',TOPICS[initial]]
        elif initial in CATEGORIES and initial!='Home':self.history=['Home']
        self.current=initial if initial in CATEGORIES+WIDGETS+list(INBOX) or initial in LOCAL_PAGES else 'Home'
        self.display(False)

    def minimumSizeHint(self):
        return QSize(270,150)

    def retargetControlsFocus(self,old,new):
        # Controls can cover Settings while a field or page is replaced.
        # Also update where its Escape key should return.
        if old is None:return
        center=getattr(self.host,'center',None)
        previous=getattr(center,'return_focus',None)
        if isinstance(previous,QWidget) and not sip.isdeleted(previous):
            if previous is old or old.isAncestorOf(previous):center.return_focus=new

    def resizeEvent(self,e):
        super().resizeEvent(e)
        compact=self.width()<640
        old,new=(self.search,self.smallSearch) if compact else (self.smallSearch,self.search)
        transfer=old.hasFocus()
        self.retargetControlsFocus(old,new)
        self.rail.setVisible(not compact)
        self.small.setVisible(compact)
        self.smallSearch.setVisible(compact)
        if transfer:new.setFocus()
        self.path.setVisible(self.width()>500)
        if self.overlay:self.finishAnimation()

    def searchBox(self):
        q=stretchLine('','Find a setting')
        q.setProperty('settingsSearch',True)
        q.addAction(glyph('Search','#cbb2f1'),QLineEdit.ActionPosition.LeadingPosition)
        q.setClearButtonEnabled(True);q.setFixedHeight(37)
        q.setToolTip('Search settings  ·  Ctrl + F')
        q.textEdited.connect(self.searchChanged)
        q.installEventFilter(self)
        return q

    def focusSearch(self):
        q=self.search if self.rail.isVisible() else self.smallSearch
        q.setFocus();q.selectAll()

    def eventFilter(self,obj,event):
        if event.type()==QEvent.Type.KeyPress:
            k=event.key()
            if obj in (self.search,self.smallSearch):
                if k==Key.Key_Escape and self.query:
                    self.searchChanged('');self.focusSearch();return True
                if self.query and self.resultButtons and k in (Key.Key_Down,Key.Key_Return,Key.Key_Enter):
                    if k==Key.Key_Down:self.resultButtons[0].setFocus()
                    else:self.resultButtons[0].click()
                    return True
            elif obj in self.buttons.values() and k in (Key.Key_Up,Key.Key_Down,Key.Key_Home,Key.Key_End):
                i=list(self.buttons.values()).index(obj)
                i=0 if k==Key.Key_Home else len(CATEGORIES)-1 if k==Key.Key_End else (i+(1 if k==Key.Key_Down else -1))%len(CATEGORIES)
                b=self.buttons[CATEGORIES[i]]
                b.setFocus();b.click();return True
            elif obj in self.resultButtons and k in (Key.Key_Return,Key.Key_Enter,Key.Key_Up,Key.Key_Down):
                if k in (Key.Key_Return,Key.Key_Enter):obj.click()
                else:
                    i=self.resultButtons.index(obj)+(1 if k==Key.Key_Down else -1)
                    if i<0:self.focusSearch()
                    elif i<len(self.resultButtons):self.resultButtons[i].setFocus()
                return True
        return super().eventFilter(obj,event)

    def setQuery(self,v):
        self.query=v.strip()
        for q in (self.search,self.smallSearch):
            if q.text()!=v:q.setText(v)

    def searchChanged(self,v):
        before=self.query
        self.setQuery(v)
        self.display(bool(before)!=bool(self.query))

    def back(self):
        if self.query:
            self.searchChanged('');self.focusSearch()
        elif self.history:
            self.current=self.history.pop()
            self.display(True,True)
        else:self.host.close_panel()

    def navigate(self,name):
        if self.current!=name:
            self.history=(self.history+[self.current])[-32:]
            self.current=name
        self.setQuery('')
        self.display()

    def finishAnimation(self):
        self.motion.stop()
        if self.overlay:
            self.overlay.hide();self.overlay.deleteLater()
            self.overlay=None
        if self.area.widget():self.area.widget().setGraphicsEffect(None)

    def animatePage(self,t):
        if self.overlay:
            self.overlay.move(round(-self.direction*t*37),0)
            self.overlay.graphicsEffect().setOpacity((1-t)*.75)
        if self.area.widget() and self.area.widget().graphicsEffect():
            self.area.widget().graphicsEffect().setOpacity(.16+.84*t)

    def display(self,animated=True,reverse=False):
        self.finishAnimation()
        animated=animated and self.api.get('motion',True) and self.isVisible()
        old=self.area.viewport().grab() if animated else None
        self.direction=-1 if reverse else 1
        self.resultButtons=[]
        self.siteRows=[]
        n=self.current
        category='Widgets' if n in WIDGETS else 'System' if n in INBOX else TOPICS.get(n,n)
        for name,b in self.buttons.items():b.setChecked(name==category and not self.query)
        self.small.setCurrentText(category)
        self.heading.setText('Search results' if self.query else n)
        self.backButton.setEnabled(bool(self.history or self.query))
        self.path.setText(category if not self.query and category!=n else '')
        page=QWidget();page.setObjectName('sheet')
        self.box=QVBoxLayout(page);self.box.setContentsMargins(1,1,4,12);self.box.setSpacing(7)
        self.box.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.box.setSizeConstraint(QLayout.SizeConstraint.SetMinAndMaxSize)
        if self.query:self.results()
        elif n in WIDGETS:self.widgetOptions(n)
        elif n in INBOX:self.alerts(n)
        elif n in LOCAL_PAGES:self.topic(n)
        else:self.category(n)
        # Keep focus in Settings when replacing the focused page. Let Tab
        # enter its new controls without first landing on a window button.
        self.retargetControlsFocus(self.area.widget(),self.area)
        if self.area.isAncestorOf(QApplication.focusWidget()):self.area.setFocus()
        prior=self.area.takeWidget()
        if prior:prior.hide();prior.deleteLater()
        self.area.setWidget(page);self.area.verticalScrollBar().setValue(0)
        if animated and old and not old.isNull():
            self.overlay=QLabel(self.area.viewport());self.overlay.setPixmap(old)
            self.overlay.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            self.overlay.resize(self.area.viewport().size())
            self.overlay.setGraphicsEffect(QGraphicsOpacityEffect(self.overlay))
            page.setGraphicsEffect(QGraphicsOpacityEffect(page))
            self.overlay.show();self.animatePage(0)
            self.motion.start()

    def section(self,t):
        self.box.addWidget(label(t.upper(),'group'))

    def jump(self,t,fn,pic=None,system=False):
        b=Jump(t,fn,self.api.icon(pic) if pic else None,system)
        b.installEventFilter(self)
        self.resultButtons.append(b)
        self.box.addWidget(b)
        return b

    def dest(self,name,title=None):
        return self.jump(title or name,lambda:self.navigate(name),name if name!='Home' else 'workspace')

    def external(self,t,title=None):
        def finished(message,error):
            if sip.isdeleted(button) or not button.isVisible():return
            if error or backend.DEV:
                self.api.toast(error or message)
        button=self.jump(title or t,lambda:self.api.rpc('systemSettings',{'topic':t},finished),system=True)
        if 'kde' in os.environ.get('XDG_CURRENT_DESKTOP','').lower():
            details={'Privacy':'Review recent file history','Microphone':'Select and adjust audio input devices',
                     'Sign-in options':'Configure the login screen'}
            if t in details:
                button.setToolTip(details[t])
                button.setAccessibleDescription(details[t])
        return button

    def device(self,t):
        if t in LOCAL_PAGES:return self.jump(t,lambda:self.navigate(t))
        return self.external(t)

    def appControls(self):
        host=self.host
        self.api.launch('Performance')
        key=getattr(host,'current','')
        if key.partition('#')[0]!='Performance':return
        body=getattr(host.tiles.get(key),'body',None)
        page=getattr(body,'page',None)
        if page is not None:page.setCurrentText('Applications')

    def card(self,name,detail='',control=None):
        return option(self.box,name,detail,control)

    def toggle(self,title,key,default=False,detail=''):
        return self.card(title,detail,Switch(self.api,title,self.api.get(key,default),lambda v:self.api.set(key,v)))

    def choice(self,title,items,value,callback,desc=''):
        cb=QComboBox();cb.addItems(list(items));cb.setCurrentText(value)
        cb.setMinimumWidth(110);cb.setMaximumWidth(195)
        cb.setAccessibleName(title)
        cb.currentTextChanged.connect(callback)
        return self.card(title,desc,cb)

    def results(self):
        matches=[]
        extra={'Home':'keyboard shortcuts custom sidebar pins desktop controls layouts',
               'System':'red light tint strength night display brightness alerts previews do not disturb',
               'Accessibility':'motion animation effects transition replay reduced',
               'Personalization':'theme background clean start wallpaper purple panels pins layout free startup',
               'Apps':'app switches pins startup',
               'Browser':'website links shortcuts search engine default browser brave google duckduckgo online suggestions autocomplete horizon clock history',
               'GitHub':'workbench repository github folder private editor projects',
               'J.A.R.V.I.S':'jarvis chat voice assistant codex claude microphone',
               'Spotify':'music tempo bpm vinyl record can snow',
               'Performance':'battery resources apps monitor power',
               'Notes':'pinboard notes font typeface',
               'Today':'desktop clock agenda week schedule tasks events',
               'Focus':'timer alarm concentration pomodoro duration',
               'Calendar':'date week events',
               'Tasks':'focus spotlight completed',
               'Display':'screen brightness monitor resolution red light',
               'Sound':'volume speakers mute output headphones',
               'Microphone':'mic input mute','Wi-Fi':'wifi wireless networks',
               'Bluetooth':'paired devices','Power & battery':'power profile saver performance',
               'Storage':'space disk usage','Date & time':'clock format week',
               'Background':'wallpaper landscape horizon','Startup apps':'login sign-in'}
        needle=self.query.casefold().split()
        for name in CATEGORIES+WIDGETS:
            search=(name+' '+extra.get(name,'')+' '+APPS.get(name,{}).get('design','')).casefold()
            if all(s in search for s in needle):
                matches.append((not all(s in name.casefold() for s in needle),name,False))
        for group,topics in REG['settings'].items():
            for topic in topics:
                if all(s in (topic+' '+extra.get(topic,'')).casefold() for s in needle):
                    matches.append((not all(s in topic.casefold() for s in needle),topic,True))
        if matches:
            for _,name,system in sorted(matches):
                if system:self.device(name)
                else:self.dest(name)
        else:self.card('No settings found','Try “red light”, “browser” or “Wi-Fi”.')

    def red(self):
        from night_control import NightBinding
        switch=Switch(self.api,'Red light',False,lambda _:None)
        self.card('Red light','Checking Night Light…',switch)
        slider=QSlider(Qt.Orientation.Horizontal);slider.setRange(1,100)
        slider.setAccessibleName('Red light strength')
        try:slider.setValue(int(self.api.get('strength',20)))
        except (TypeError,ValueError,OverflowError):slider.setValue(20)
        slider.setMinimumWidth(76);slider.setMaximumWidth(155)
        panel=QWidget();bar=QHBoxLayout(panel);bar.setContentsMargins(0,0,0,0)
        value=label(f'{slider.value()}%','caption');value.setFixedWidth(max(42,value.fontMetrics().horizontalAdvance('100%')+5))
        bar.addWidget(slider);bar.addWidget(value)
        self.card('Strength','',panel)
        NightBinding(self.api,switch,slider,value)

    def alerts(self,n=None):
        self.toggle('Do not disturb','dnd',False,'Mute workspace banners. Use Quiet in desktop controls for Plasma alerts.')
        def preview(enabled):
            self.api.set('previews',enabled)
            if hasattr(self.host,'update_alerts'):self.host.update_alerts()
        self.card('Show previews','Include message text in workspace alerts.',
                  Switch(self.api,'Show previews',self.api.get('previews',True),preview))
        self.jump('Notification center',self.host.show_alerts,'alerts')
        if n:self.jump('Open '+n,lambda:self.api.launch(n),n)

    def sidebarStyle(self):
        def sidebar(choice):
            self.api.set('floatingRail',choice=='Transparent')
            self.api.set('clearRail',choice=='Rings')
        current='Transparent' if self.api.get('floatingRail',True) else 'Rings' if self.api.get('clearRail',False) else 'Filled'
        self.choice('Sidebar style',('Transparent','Rings','Filled'),current,sidebar,
                    'Transparent keeps only activity, focus and hover indicators.')

    def backdrop(self):
        self.toggle('Plain purple background','plain',False,'Hide the Horizon landscape on the empty desktop.')

    def clockFormat(self):
        self.choice('Clock format',['24-hour','12-hour'],self.api.get('Today',{}).get('format','24-hour'),
                    lambda v:self.pref('Today','format',v),'Applies to Today and the desktop clock.')

    def topic(self,n):
        host=self.host
        if n in EXTRA:
            if n!='Accessibility settings':self.box.addWidget(DevicePage(self.api,n))
            if n in ('Typing','Keyboard'):
                self.jump('Keyboard shortcuts',host.shortcut_panel,'Keyboard')
            if n=='Default apps':self.dest('Browser')
            if n=='Sign-in options':self.device('Screen lock')
            if n=='Accessibility settings':
                self.toggle('Animation effects','motion',True,'Reduce decorative movement across the workspace by turning this off.')
                self.dest('Accessibility')
            if n=='Touchpad':self.card('Switch windows','Swipe with three fingers horizontally, or use Alt + Tab.')
            if n=='Language & region':self.clockFormat()
            if EXTRA[n]:
                self.section('Open in Software Center' if n=='Software updates' else 'Open in system settings')
                self.external(n,EXTRA[n])
        elif n in DEVICE_PAGES:
            self.box.addWidget(DevicePage(self.api,n))
            if n=='Display':self.red()
            elif n=='Sound':self.device('Microphone')
            elif n=='Wi-Fi':
                self.jump('Nearby networks',lambda:(host.close_panel(),host.center.open_page('Devices')),'Network & internet')
            elif n=='Storage':
                for app in ('Files','Downloads'):self.jump('Open '+app,lambda a=app:self.api.launch(a),app)
        elif n=='Notifications':self.alerts()
        elif n=='Multitasking':
            self.card('Free layout','Move and resize widgets independently.',Switch(self.api,'Free layout',host.free,host.set_free))
            self.jump('Desktop layouts',host.layouts,'layouts')
            self.jump('Keyboard shortcuts',host.shortcut_panel,'Keyboard')
        elif n=='About':
            self.card('Operating system',QSysInfo.prettyProductName())
            self.card('Kernel',QSysInfo.kernelType()+' '+QSysInfo.kernelVersion())
            self.card('Processor architecture',QSysInfo.currentCpuArchitecture())
            self.card('Desktop session',QGuiApplication.platformName())
        elif n=='Background':
            self.backdrop()
            self.toggle('Desktop clock','desktopClock',True,'Show the date and time when no widgets are open.')
            self.section('Browser')
            self.switchPref('Browser','Horizon landscape','scene')
        elif n=='Colors':
            self.card('Workspace','The purple palette is shared by the desktop and its widgets.')
            self.sidebarStyle()
            self.choice('Page colors in built-in tabs',('Dark','System'),self.api.get('Browser',{}).get('scheme','Dark'),
                        lambda v:self.pref('Browser','scheme',v))
        elif n=='Installed apps':
            self.jump('Search and launch apps',lambda:(host.close_panel(),host.center.open_page('Apps')),'Apps')
            self.jump('Edit sidebar pins',host.edit_pins,'pin')
            self.jump('App switches and startup',self.appControls,'Performance')
        elif n=='Startup apps':
            self.toggle('Start with a clean desktop','cleanStartup',False,
                        f"Restore your saved board with {host.shortcuts.get('Hide widgets')}.")
            self.jump('App switches and startup',self.appControls,'Performance')
        elif n=='Date & time':
            self.clockFormat()
            self.choice('First day of the week',['Monday','Sunday'],self.api.get('Calendar',{}).get('week','Monday'),
                        lambda v:self.pref('Calendar','week',v),'Applies to the Calendar widget.')
        elif n=='Privacy':
            self.alerts()
            self.switchPref('Browser','Resume last visit','resume')
            self.dest('Browser','Recent sites and shortcuts')
        elif n in ('Camera','Location'):
            self.card(n+' access','Review access in the app that uses it. For websites, open the site permissions in your browser.')
        advanced={'Display':'Screen layout and resolution','Sound':'Audio mixer','Microphone':'Input devices',
                  'Power & battery':'Sleep and charging','Wi-Fi':'Connection profiles','Bluetooth':'Pair a new device',
                  'Notifications':'Per-app notifications','Multitasking':'Window switching','Installed apps':'Manage installed software',
                  'Startup apps':'Other sign-in entries','Date & time':'System clock and time zone','Privacy':'Recent file history'}
        if n in advanced:
            self.section('Open in Software Center' if n=='Installed apps' else 'Open in system settings')
            self.external(n,advanced[n])

    def category(self,n):
        host=self.host
        if n=='Home':
            count=len(self.api.get('board',START))
            self.box.addWidget(label(str(count)+' widget'+('' if count==1 else 's')+' open','banner'))
            self.section('Workspace')
            self.jump('Desktop layouts',host.layouts,'layouts')
            self.jump('Keyboard shortcuts',host.shortcut_panel,'Keyboard')
            self.dest('Personalization','Background and layout')
            self.dest('Widgets','Customize widgets')
            self.jump('Edit sidebar pins',host.edit_pins,'pin')
            self.section('Quick settings')
            self.jump('Desktop controls    ·    Meta + Space',lambda:(host.close_panel(),host.center.open_page()),'controls')
            self.red()
            self.dest('Network & internet')
            self.dest('Accessibility')
        elif n=='System':
            self.jump('Sound, brightness and devices',lambda:(host.close_panel(),host.center.open_page()),'controls')
            self.red()
            self.section('Notifications')
            self.alerts()
        elif n=='Personalization':
            self.toggle('Start with a clean desktop','cleanStartup',False,
                        f"Restore your saved board with {host.shortcuts.get('Hide widgets')}.")
            self.sidebarStyle()
            self.jump('Show sidebar' if host.railHidden else 'Hide sidebar',lambda:(host.close_panel(),host.toggle_rail()),'pin')
            self.toggle('Desktop clock','desktopClock',True,'Show the date and time when no widgets are open.')
            self.backdrop()
            self.card('Free layout','Move and resize widgets independently.',Switch(self.api,'Free layout',host.free,host.set_free))
            def balance():
                host.set_free(False);host.balance();host.close_panel()
            self.jump('Balance tiles',balance,'tile')
            self.jump('Desktop layouts',host.layouts,'layouts')
            self.jump('Keyboard shortcuts',host.shortcut_panel,'Keyboard')
            self.jump('Edit sidebar pins',host.edit_pins,'pin')
        elif n=='Apps':
            self.jump('Edit sidebar pins',host.edit_pins,'pin')
            self.jump('App switches and startup',self.appControls,'Performance')
        elif n=='Widgets':
            for name in WIDGETS:self.dest(name,name+'    ·    '+APPS[name].get('design',''))
        elif n=='Accessibility':
            self.toggle('Animation effects','motion',True,'Enable transitions while navigating the workspace.')
            self.jump('Replay animation',self.display,'restore')
            self.red()
        elif n=='Privacy & security':
            self.alerts()
            self.dest('Browser','Recent sites and shortcuts')
        topics=REG['settings'].get(n,[])
        if any(t in LOCAL_PAGES for t in topics):
            self.section('Settings')
            for topic in topics:
                if topic in LOCAL_PAGES:self.device(topic)
        if any(t not in LOCAL_PAGES for t in topics):
            self.section('Open in system settings')
            for topic in topics:
                if topic not in LOCAL_PAGES:self.device(topic)

    def widgetOptions(self,n):
        self.jump('Open '+n+'    ·    '+APPS[n].get('design',''),lambda:self.api.launch(n),n)
        api=self.api
        prefix='native.tools.'+n+'.'
        def tile():
            tiles=getattr(self.host,'tiles',{})
            origin=getattr(self.host,'settings_key','')
            target=origin if origin in tiles and origin.partition('#')[0]==n else next((k for k in tiles if k.partition('#')[0]==n),n)
            return getattr(tiles.get(target),'body',None)
        if n=='Today':
            self.toggle('Desktop clock','desktopClock',True,'Click the clock on an empty desktop to open Today.')
            self.clockFormat()
            self.switchPref('Today','Show completed tasks','completed')
            self.dest('Calendar','Start of the week')
        elif n=='Focus':
            self.choice('Session length',['5 min','15 min','25 min','50 min'],str(api.get('Focus',{}).get('minutes',25))+' min',
                        lambda v:self.pref('Focus','minutes',int(v.split()[0])))
            self.card('Focus sessions','Hiding the widget keeps the timer running. Closing it cancels the session.')
            self.device('Notifications')
        elif n=='Browser':
            self.browserOptions()
        elif n=='Notes':
            self.choice('Note typeface',['Default','Serif','Monospace'],api.get('Notes',{}).get('font','Default'),
                        lambda v:self.pref('Notes','font',v))
            self.switchPref('Notes','Show edit times','meta')
            self.card('Pinboard','Notes save as you type. Drag to rearrange notes within each pinned or unpinned group.')
        elif n=='Calendar':
            self.choice('First day of the week',['Monday','Sunday'],api.get(n,{}).get('week','Monday'),
                        lambda v:self.pref('Calendar','week',v))
            self.switchPref(n,'Show event count','meta')
            self.card('Move an event','Drag to a day, or use Ctrl + Left or Right on an event.')
        elif n=='Tasks':
            self.switchPref(n,'Show quick add','quick')
            self.switchPref(n,'Show due dates in the queue','dates')
            self.card('Choose what’s next','Drag a task to the top or click its handle to feature it.')
        elif n=='Spotify':
            self.toggle('Snow','snow',True)
            self.toggle('Animation effects','motion',True,'Controls movement throughout the workspace.')
            self.toggle('Estimate BPM','media.autoTempo',True,'Use 12 seconds of Spotify output in memory while the widget is visible. No microphone or saved audio.')
            self.card('Spin speed','The can turns every 8 beats and the record every 64. Tap the BPM badge to set the tempo or reset it to the song tempo.')
        elif n=='J.A.R.V.I.S':
            self.choice('Chat assistant',['Codex','Claude Code'],api.get('assistant','Codex'),lambda v:api.set('assistant',v))
            self.toggle('Animation effects','motion',True,'Controls movement throughout the workspace.')
            self.device('Microphone')
        elif n=='GitHub':
            base=stretchLine(api.get(prefix+'base','~/Projects'),'Repository folder')
            base.setMaximumWidth(275)
            def folder():
                value=base.text().strip()
                try:
                    if not (value.startswith('~/') or Path(value).is_absolute()) or '..' in Path(value).parts:
                        raise ValueError
                    target=backend.inside(value)
                    if target.exists() and not target.is_dir():raise ValueError
                except (ValueError,OSError,RuntimeError):
                    api.toast('Use a folder inside your home directory.')
                    base.setText(api.get(prefix+'base','~/Projects'))
                    return
                if value!=api.get(prefix+'base','~/Projects'):
                    api.set(prefix+'base',value)
            base.editingFinished.connect(folder)
            self.card('Repository folder','Inside your home directory.',base)
            self.choice('New repository visibility',['private','public'],api.get(prefix+'visibility','private'),
                        lambda v:api.set(prefix+'visibility',v))
            editor=stretchLine(api.get(prefix+'editor','code'),'Editor command')
            editor.setMaximumWidth(185)
            def editorCommand():
                cmd=editor.text().strip()
                if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._+-]*',cmd):
                    api.toast('Enter the program name without arguments.')
                    editor.setText(api.get(prefix+'editor','code'));return
                api.set(prefix+'editor',cmd)
            editor.editingFinished.connect(editorCommand)
            self.card('Editor command','For example, code or zed.',editor)
        elif n in ('Files','Downloads'):
            def sort(v):
                current=tile()
                if current:current.sort_by(v)
                else:api.set(prefix+'sort',v)
            self.choice('Sort by',['Name','Newest','Size'],api.get(prefix+'sort','Name' if n=='Files' else 'Newest'),
                        sort,'Changing the order clears manual sorting for the open folder.')
            self.card('Manual order','Drag a row to place it. Your files stay in their original folders.')
        elif n=='Performance':
            def arrange(v):
                items=api.get(prefix+'charts',['CPU','RAM','GPU'])
                api.set(prefix+'charts',[v]+[a for a in items if a!=v])
                if tile():tile().arrange()
            self.choice('First chart',['CPU','RAM','GPU'],api.get(prefix+'charts',['CPU'])[0],arrange)
            self.device('Power & battery');self.device('Startup apps')
        elif n in ('Terminal','Packages'):
            if n=='Terminal':
                self.card('Command library','Use the widget menu to create a command. Copy your selection to review it before running it.')
                if tile():
                    def addCommand():
                        current=tile()
                        self.host.close_panel()
                        if current:current.edit(True)
                    self.jump('New command',addCommand,'Terminal')
            else:
                self.card('Package timeline','Changes compare the two most recent scans for one Python interpreter.')
                if tile():
                    def filter(value):
                        current=tile()
                        if current and current.changed!=value:current.toggle()
                    self.card('Changes only','For the current widget session.',Switch(api,'Changes only',tile().changed,filter))
            def reset():
                current=tile()
                if current:
                    api.set(prefix+current.order_key,[])
                    current.draw()
                else:api.set(prefix+'order',[])
                api.toast('Restored the original order.')
            if n=='Terminal' or tile():self.jump('Restore list order',reset,'restore')
        self.section('Workspace')
        self.jump('Edit sidebar pins',self.host.edit_pins,'pin')
        self.dest('Widgets','All widgets')

    def pref(self,name,field,value):
        values=dict(self.api.get(name,{}))
        values[field]=value
        self.api.set(name,values)

    def switchPref(self,n,title,field):
        s=Switch(self.api,title,self.api.get(n,{}).get(field,True),lambda v:self.pref(n,field,v))
        self.card(title,'',s)

    def browserOptions(self):
        prefs=self.api.get('Browser',{})
        def select(title,field,values,default):
            return self.choice(title,values,prefs.get(field,default),lambda v:self.pref('Browser',field,v))
        choice=prefs.get('browser') or backend.default_browser()
        if choice=='Ion tabs':choice='Built-in tabs'
        chooser=self.choice('Browser',('Built-in tabs',)+BROWSERS,choice,lambda v:self.pref('Browser','browser',v),
                            'To switch browsers, open a new Browser widget or close and reopen the current one.')
        if not backend.DEV and not backend.WIN:
            for name,program in backend.BROWSERS.items():
                idx=chooser.findText(name)
                if idx>=0 and not backend.browser_available(name):
                    item=chooser.model().item(idx)
                    item.setEnabled(False)
                    item.setToolTip(name+' is unavailable on PATH.')
        select('Page colors in built-in tabs','scheme',('Dark','System'),'Dark')
        select('Fullscreen video in Brave and built-in tabs','videoFullscreen',('Fill widget','Fill display'),'Fill widget')
        self.card('Brave','Horizon opens a new Brave window and fits it to the widget on KDE. The browser runs with its own profile and Shields.')
        self.card('Built-in tabs','Built-in tabs use a separate local Chromium profile.')
        select('Search engine','engine',ENGINES,'Brave')
        suggestions=SuggestionSwitch(self.api,lambda v:self.pref('Browser','onlineSuggestions',v))
        self.card(suggestions.accessibleName(),suggestions.accessibleDescription(),suggestions)
        self.section('Suggested sites')
        hint=label('Edit these links to replace Files, Notes, Calendar and Focus. '
                   'Remove all links to restore the four widgets.','caption')
        self.box.addWidget(hint)
        self.sites=[list(pair) for pair in prefs.get('sites',DEFAULT_SITES)][:6]
        self.siteBox=QVBoxLayout()
        self.siteBox.setSpacing(6);self.box.addLayout(self.siteBox)
        self.showSites()
        self.section('Horizon')
        shape=select('Shortcut shape','shape',['Rounded','Circle','Square'],'Rounded')
        self.switchPref('Browser','Shortcut labels','labels')
        self.switchPref('Browser','Horizon landscape','scene')
        clock=Switch(self.api,'Clock and date',prefs.get('clock',choice!='Built-in tabs'),
                     lambda v:self.pref('Browser','clock',v))
        self.card('Clock and date','',clock)
        self.switchPref('Browser','Resume last visit','resume')

        def refresh_defaults(browser):
            embedded=browser=='Built-in tabs'
            hint.setVisible(embedded)
            # Display the new widget's defaults without saving them as user overrides.
            current=self.api.get('Browser',{})
            if 'shape' not in current:
                with QSignalBlocker(shape):shape.setCurrentText('Circle' if embedded else 'Rounded')
            enabled=not embedded
            if 'clock' not in current and clock.isChecked()!=enabled:
                with QSignalBlocker(clock):clock.setChecked(enabled)
                clock.slide(enabled)
        chooser.currentTextChanged.connect(refresh_defaults)
        refresh_defaults(choice)

    def showSites(self,focus=None):
        clear(self.siteBox)
        self.siteRows=[]
        for i,(name,url) in enumerate(self.sites):
            title=stretchLine(name,'Site name')
            title.setMaxLength(40)
            addr=stretchLine(url,'Website')
            addr.setMaxLength(1500)
            for field in (title,addr):
                field.setAccessibleName(f'{field.placeholderText()} {i+1}')
                field.textEdited.connect(lambda text,idx=i:self.updateSite(idx))
            up=simple('↑',lambda j=i:self.moveSite(j))
            up.setEnabled(i>0)
            rm=simple('×',lambda j=i:self.dropSite(j))
            for b,t in [(up,'Move up'),(rm,'Remove shortcut')]:
                b.setObjectName('small');b.setFixedSize(30,30)
                b.setToolTip(t);b.setAccessibleName(t+' '+(name or str(i+1)))
            line=row(self.siteBox,title,addr,up,rm)
            line.setStretch(0,2);line.setStretch(1,4)
            self.siteRows.append((title,addr))
        buttons=row(self.siteBox)
        if len(self.sites)<6:
            def add():
                self.sites.append(['','']);self.showSites(len(self.sites)-1)
            buttons.addWidget(simple('+ Add site',add))
            if self.removed:
                def undo():
                    i,site=self.removed
                    self.removed=None
                    self.sites.insert(i,site);self.writeSites();self.showSites(i)
                buttons.addWidget(simple('Undo removal',undo))
        buttons.addStretch()
        if focus is not None and 0<=focus<len(self.siteRows):
            self.siteRows[focus][0].setFocus()

    def updateSite(self,i):
        title,addr=self.siteRows[i]
        name,url=title.text().strip(),addr.text().strip()
        # Reject an incomplete emoji at the field's UTF-16 length limit.
        if re.search(r'[\ud800-\udfff]',name):name=''
        address=Browser.address(url)
        valid=Browser.valid(address) and not any(c.isspace() for c in url)
        if valid and url!=address:
            # Keep incomplete single words out of autosave. Explicit URLs,
            # IPv6 literals and LAN hosts with a path or port are unambiguous.
            parsed=QUrl(address)
            host=parsed.host().removesuffix('.')
            valid=('.' in host or ':' in host or host=='localhost' or parsed.port()>=0
                   or bool(parsed.path()) or parsed.hasQuery())
        for field,ok,tip in [(title,name,'Enter a site name'),(addr,valid,'Enter a website such as example.com')]:
            field.setStyleSheet('' if ok else 'border-color:#ed98ad;')
            field.setToolTip('' if ok else tip)
        if name and valid:
            self.sites[i]=[name,url]
            self.writeSites()

    def writeSites(self):
        self.pref('Browser','sites',[list(pair) for pair in self.sites if all(pair)])

    def moveSite(self,i):
        if i:
            self.sites.insert(i-1,self.sites.pop(i))
            self.writeSites();self.showSites(i-1)

    def dropSite(self,i):
        data=self.sites.pop(i)
        if all(data):self.removed=(i,data)
        self.writeSites();self.showSites(min(i,len(self.sites)-1))


def create(name,api):
    return Preferences(name,api)
