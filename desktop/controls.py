"""Ion's keyboard-accessible control surface, shared by the desktop and global shortcut."""
import ctypes
import time
from PyQt6 import sip
from PyQt6.QtCore import Qt, QSize, QRect, QRectF, QTimer, QDateTime, QLocale, QPoint, QEvent, QSignalBlocker
from PyQt6.QtGui import QAction, QKeySequence, QPainter, QColor, QPen, QIcon, QPixmap, QImage, QCursor, QRegion, QPainterPath
from PyQt6.QtWidgets import (QApplication, QAbstractButton, QFrame, QLabel, QVBoxLayout, QWidget,
    QHBoxLayout, QSlider, QMenu, QLineEdit, QSizePolicy, QScrollArea, QListWidget, QListWidgetItem,
    QGraphicsOpacityEffect, QGridLayout)
from common import simple, label, row, tool, animate, clear, Key, MOD, level_writes, power_choices

CENTER_STYLE = """
QFrame#controlCard,QFrame#energy {background:qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 rgba(73,56,98,245),stop:1 rgba(34,26,53,248));border:1px solid #817194;border-radius:26px}
QLabel#energyTitle {font-size:23px;font-weight:600}
QFrame#energy QPushButton#cancel {background:#f3dfff;color:#251b33;border-radius:18px;min-height:22px}
QFrame#energy QPushButton#cancel:focus {border:2px solid #bb8eef}
QFrame#energy QPushButton#cancel:hover {background:white}
QFrame#energy QToolButton {border-radius:26px;background:rgba(236,215,255,35);padding:0}
QFrame#energy QToolButton:hover {background:#775c99}
QFrame#energy QToolButton:focus {border:1px solid #efdfff}
QFrame#energy QToolButton#stop:hover {background:#8a426b}
QFrame#energy QPushButton#sub {font-size:13px}
QScrollArea>QWidget {background:transparent}
QSlider::groove:horizontal {height:20px;background:#574766;border-radius:10px}
QSlider::sub-page:horizontal {background:#f0dafe;border-radius:10px}
QSlider::handle:horizontal {background:#513466;border:2px solid #f0dafe;width:5px;margin:1px 0;border-radius:4px}
QSlider::groove:horizontal:focus {border:1px solid #d4bfff}
QSlider::groove:horizontal:disabled {background:#493c59}
QSlider::sub-page:horizontal:disabled {background:#807688}
QFrame#surface {background:rgba(23,15,41,132); border:1px solid #403552; border-radius:14px}
QPushButton {background:#312942; border:1px solid #463b5b; border-radius:11px; padding:8px 10px}
QPushButton:hover {background:#45385d; border-color:#796992}
QPushButton:checked {background:#584574; border-color:#a98ed4}
QPushButton:focus {border-color:#ccafff}
QPushButton#tab {background:transparent;border:none;border-radius:9px;color:#beb2d3;font-size:13px;padding:8px 5px}
QPushButton#tab:checked {background:#56446f; color:#f6efff;font-weight:600}
QPushButton#tab:hover {background:#44385b}
QPushButton#tab:focus {border:1px solid #cab5ef}
QPushButton#radio {text-align:center;padding:9px 4px;font-size:14px;border-radius:18px;min-height:43px;background:rgba(219,196,247,40);border:1px solid transparent}
QPushButton#radio:checked {background:#674b91}
QPushButton#radio:focus,QPushButton#radio:hover {border-color:#deccff}
QPushButton#item:checked:disabled {color:#eee3ff}
QPushButton#item {text-align:left;padding:9px 12px}
QPushButton#sub {background:transparent;border:none;color:#ddc5ff;font-size:12px;padding:5px}
QPushButton#sub:hover {background:#423755}
QPushButton#danger:hover {background:#683957}
QLabel#group {color:#d3bfee;font-weight:600;font-size:13px}
QLabel#time {font-size:32px;font-weight:600;color:#eee2ff}
QLabel#percent {font-size:13px;font-weight:600;color:#e6d5ff}
QListWidget {background:transparent; outline:none}
QListWidget::item {padding:9px 6px; border-radius:8px}
QListWidget::item:hover {background:#362c49}
QScrollBar:vertical {width:5px; background:transparent}
QScrollBar::handle:vertical {background:#55486b; min-height:22px; border-radius:2px}
QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical {height:0px}
"""

def one(text, style='quiet'):
    w=label(text,style)
    w.setWordWrap(False)
    return w


def button(title, fn, icon=None, kind='', tip=''):
    w=simple(title,fn,icon)
    if kind:w.setObjectName(kind)
    w.setAccessibleName(tip or title)
    if tip:w.setToolTip(tip)
    w.setIconSize(QSize(18,18))
    return w


def card(box):
    frame=QFrame()
    frame.setObjectName('surface')
    inside=QVBoxLayout(frame)
    inside.setContentsMargins(11,10,11,10)
    inside.setSpacing(8)
    box.addWidget(frame)
    return inside


def register_shortcut(host):
    # Same native Qt ABI as the LayerShellQt bridge in ion_native.
    action=QAction('Open desktop controls',host)
    action.setObjectName('ion-controls')
    action.setProperty('componentName','ion-workspace')
    action.setProperty('componentDisplayName','Workspace')
    action.triggered.connect(lambda:host.center.toggle())
    try:
        lib=ctypes.CDLL('libKF6GlobalAccel.so.6')
        register=lib._ZN12KGlobalAccel17setGlobalShortcutEP7QActionRK12QKeySequence
        register.argtypes=[ctypes.c_void_p,ctypes.c_void_p]
        register.restype=ctypes.c_bool
        key=QKeySequence('Meta+Space')
        if register(sip.unwrapinstance(action),sip.unwrapinstance(key)):
            host.shortcut=(lib,action)
            return True
    except (AttributeError,OSError,TypeError):
        pass
    return False


class RailStatus(QAbstractButton):
    """A clock, radio and battery at the foot of the existing pin rail."""
    def __init__(self,host):
        super().__init__(host.rail)
        self.host=host
        self.setAccessibleName('Desktop controls')
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.clicked.connect(lambda:host.center.toggle())
        self.data={}
        self.busy=False
        self.timer=QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(20000)
        QTimer.singleShot(120,self.refresh)
        self.clock=QTimer(self)
        self.clock.timeout.connect(self.update)
        self.clock.start(2000)

    def refresh(self):
        if self.busy:return
        self.busy=True
        def done(data,error):
            self.busy=False
            if data:self.display(data)
        self.host.api.rpc('systemStatus',dict(page='rail'),done)

    def display(self,data):
        self.data={k:data.get(k) for k in ('wifi','battery')}
        detail=['Desktop controls   Meta + Space']
        if data.get('battery'):
            n,state=data['battery']
            detail.append(f'{n}%  ·  {state}')
        if data.get('wifi'):
            on,name,*_=data['wifi']
            detail.append(name or ('Wi-Fi on' if on else 'Wi-Fi off'))
        self.setToolTip('\n'.join(detail))
        self.update()

    def paintEvent(self,event):
        p=QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(QColor('#c3a3ef' if self.hasFocus() else '#695585'),1))
        p.setBrush(QColor('#594475' if self.underMouse() else '#30253f'))
        if not self.host.api.get('floatingRail',True) or self.hasFocus() or self.underMouse():
            p.drawRoundedRect(QRectF(2,2,self.width()-4,self.height()-4),14,14)
        p.setPen(QColor('#f0e4ff'))
        f=p.font();f.setPixelSize(13);f.setBold(True);p.setFont(f)
        p.drawText(QRect(0,6,self.width(),20),Qt.AlignmentFlag.AlignCenter,QDateTime.currentDateTime().toString('HH:mm'))
        y=self.height()-16
        wifi=self.data.get('wifi')
        if not wifi or not wifi[1]:p.setOpacity(.45)
        self.host.api.icon('Network & internet').paint(p,QRect(9,y-8,16,16))
        p.setOpacity(1)
        bat=self.data.get('battery')
        if bat:
            n,state=bat
            col=QColor('#fba5ba' if n<16 else '#b5f5dc' if state=='Charging' else '#e5d5ff')
            p.setPen(QPen(col,1.2))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(QRectF(30,y-4.5,15,9),2,2)
            p.drawLine(47,y-1,47,y+1)
            p.fillRect(QRectF(32,y-2.5,11*n/100,5),col)
        else:self.host.api.icon('settings').paint(p,QRect(30,y-7,15,15))


class AppsScrollArea(QScrollArea):
    _sizes=None

    def ensureWidgetVisible(self,widget,xmargin=50,ymargin=50):
        if isinstance(widget,QListWidget):
            if widget.currentItem() is not None:widget.scrollToItem(widget.currentItem())
            # Qt targets the list's cursor rectangle. Reveal the entire viewport
            # when it fits so the next keyboard selection is visible too.
            if widget.height()<=self.viewport().height():
                return super().ensureWidgetVisible(widget.viewport(),0,0)
        return super().ensureWidgetVisible(widget,xmargin,ymargin)

    def reveal_result(self,item):
        if item is None:return
        results=item.listWidget()
        if results is not None and results.hasFocus():self.ensureWidgetVisible(results,0,12)

    def event(self,event):
        handled=super().event(event)
        if event.type() not in (QEvent.Type.Resize,QEvent.Type.LayoutRequest):return handled
        if sip.isdeleted(self) or not self.isVisible():return handled
        # Wrapping desktops can move the focused row after the viewport resizes.
        # Leave manual scrolling alone when a refresh keeps the same geometry.
        pane=self.widget()
        if pane is None:return handled
        sizes=pane.size(),self.viewport().size()
        if sizes==self._sizes:return handled
        self._sizes=sizes
        current=QApplication.focusWidget()
        if current is not None and current.isVisible() and pane.isAncestorOf(current):
            self.ensureWidgetVisible(current,0,12)
        return handled


class ControlCenter(QWidget):
    pages=('Controls','Devices','Apps','Alerts')
    def __init__(self,host):
        super().__init__(host)
        self.host=host
        self.api=host.api
        self.setWindowTitle('Desktop controls')
        self.setObjectName('ionCenter')
        self.setStyleSheet(CENTER_STYLE)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.shell=False
        self.rev=0
        self.page=''
        self.data={}
        self.pending=set()
        self.sliders={}
        self.levels=level_writes(self.api)
        self.levels.settled.connect(self.level_settled)
        self.requested_levels=set()
        self.last_change=0
        self.card=QFrame(self);self.card.setObjectName('controlCard')
        outer=QVBoxLayout(self.card);outer.setContentsMargins(17,13,17,16);outer.setSpacing(10)
        head=QHBoxLayout()
        self.time=one('','time')
        head.addWidget(self.time)
        dates=QVBoxLayout();dates.setSpacing(0)
        self.date=one('','group')
        self.battery=one('')
        dates.addWidget(self.date);dates.addWidget(self.battery)
        head.addSpacing(5);head.addLayout(dates);head.addStretch()
        head.addWidget(tool(self.api,'close','Close controls',self.dismiss))
        outer.addLayout(head)
        tabs=QHBoxLayout();tabs.setSpacing(3);outer.addLayout(tabs)
        self.tabs={}
        for name in self.pages:
            b=button(name,lambda n=name:self.select(n),kind='tab')
            b.setCheckable(True)
            self.tabs[name]=b
            tabs.addWidget(b,1)
        self.body=QVBoxLayout();self.body.setContentsMargins(0,0,0,0)
        outer.addLayout(self.body,1)
        self.error=label('');self.error.setStyleSheet('color:#ffc1d2')
        self.error.hide();outer.addWidget(self.error)
        self.errorTimer=QTimer(self);self.errorTimer.setSingleShot(True)
        self.errorTimer.timeout.connect(self.error.hide)
        footer=row(outer,button('Lock',lambda:self.run('lock',leave=True),self.api.icon('lock')),
            button('Sleep',self.sleep,self.api.icon('sleep')),
            button('Power',self.show_power,self.api.icon('power'),'danger','Log out, restart or shut down…'))
        for i in range(3):footer.setStretch(i,1)
        self.energy=QFrame(self);self.energy.setObjectName('energy');self.energy.hide()
        self.energy_box=QVBoxLayout(self.energy)
        self.energy_box.setContentsMargins(19,15,19,16)
        self.energy_box.setSpacing(10)
        self.poll=QTimer(self);self.poll.timeout.connect(self.refresh)
        self.tick=QTimer(self);self.tick.timeout.connect(self.clock)
        QApplication.instance().focusChanged.connect(self.keep_focus_visible)
        self.hide()

    def keep_focus_visible(self,previous,current):
        """Reveal rows reached by keyboard on short screens, including nested controls."""
        if not current or not self.isAncestorOf(current):return
        for area in self.findChildren(QScrollArea):
            if area.widget() and area.widget().isAncestorOf(current):
                area.ensureWidgetVisible(current,0,12)
                break

    def make_layer(self,attach):
        self.setParent(None,Qt.WindowType.Tool|Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_QuitOnClose,False)
        self.resize(self.host.screen().size())
        attach(self,layer=2,keyboard=2)
        self.shell=True

    def toggle(self,name='Controls'):
        if self.isVisible():
            self.dismiss()
        else:
            self.open_page(name)

    def open_page(self,name='Controls'):
        if not self.isVisible():self.return_focus=QApplication.focusWidget()
        if not self.shell:
            self.setGeometry(self.host.rect())
            self.raise_()
        self.clock()
        self.error.hide()
        self.energy.hide();self.card.show()
        self.place()
        self.show()
        self.tick.start(2000)
        self.select(name)
        self.poll.start(4200)

    def clear_page(self):
        # A real keyboard, wheel or drag adjustment is a user request even if
        # the page disappears inside the debounce interval. Ignore programmatic
        # changes on teardown and never send a completed adjustment twice.
        active,self.sliders=self.sliders,{}
        for key,(slider,_,_,delay) in active.items():
            if delay.isActive():
                delay.stop()
                if slider.property('userAdjusted') and slider.isEnabled():
                    self.run(key,slider.value())
        clear(self.body)

    def show_power(self,action=None):
        if not self.isVisible():self.return_focus=QApplication.focusWidget()
        if not self.shell:
            self.setGeometry(self.host.rect());self.raise_()
        self.poll.stop();self.tick.stop();self.rev+=1;self.page=''
        self.card.hide();self.clear_page()
        box=self.energy_box;clear(box)
        self.energy.show();self.place();self.show()
        row(box,one('Power','group'),None,one('Alt + F4'))
        options={'suspend':('Sleep','sleep'),'restart':('Restart','restart'),
                 'shutdown':('Shut down','power'),'logout':('Log out','lock')}
        question=options[action][0]+' now?' if action else 'Power options'
        title=one(question,'energyTitle');title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        box.addWidget(title)
        cancel=button('Cancel',self.dismiss,kind='cancel')
        if action:
            message=label('You can resume your session later.' if action=='suspend' else
                          'Save your work before closing all apps.')
            message.setAlignment(Qt.AlignmentFlag.AlignCenter);box.addWidget(message)
            submit=button(options[action][0],lambda:self.run(action,'confirmed',leave=True),kind='danger')
            row(box,cancel,submit)
        else:
            choices=QHBoxLayout();box.addLayout(choices,1)
            for code,(name,icon) in list(options.items())[:3]:
                col=QVBoxLayout();choices.addLayout(col,1)
                pick=tool(self.api,icon,name,lambda k=code:self.show_power(k))
                pick.setFixedSize(54,54);pick.setIconSize(QSize(24,24))
                pick.setObjectName('stop' if code=='shutdown' else 'option')
                pick.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
                col.addWidget(pick,0,Qt.AlignmentFlag.AlignCenter)
                caption=one(name,'group')
                if code=='shutdown':caption.setStyleSheet('color:#ffc8de')
                col.addWidget(caption,0,Qt.AlignmentFlag.AlignCenter)
            box.addWidget(button('Log out',lambda:self.show_power('logout'),kind='sub'))
            box.addWidget(cancel)
        # A new layout child may still be hidden when the independent layer
        # gains focus. Make Cancel focusable before Qt picks the first action.
        cancel.show()
        cancel.setFocus()
    def clock(self):
        now=QDateTime.currentDateTime()
        self.time.setText(now.toString('HH:mm'))
        self.date.setText(QLocale().toString(now.date(),'ddd, d MMM'))
        bat=self.host.indicator.data.get('battery')
        self.battery.setText(f'{bat[0]}%  ·  {bat[1]}' if bat else 'Workspace')

    def place(self):
        margin=12
        x=68 if self.width()>560 else margin
        w=min(442,self.width()-x-margin)
        h=min(686,self.height()-2*margin)
        changed=w!=self.card.width()
        self.card.setGeometry(x,self.height()-h-margin,w,h)
        ew=min(364,self.width()-2*margin);eh=min(304,self.height()-2*margin)
        self.energy.setGeometry((self.width()-ew)//2,(self.height()-eh)//2,ew,eh)
        # Restrict both child hit testing and the Wayland surface input region.
        # Outside clicks go directly to the window underneath, even at the corners.
        region=QPainterPath()
        region.addRoundedRect(QRectF((self.card if self.energy.isHidden() else self.energy).geometry()),26,26)
        self.setMask(QRegion(region.toFillPolygon().toPolygon()))
        if changed and self.page=='Apps':self.arrange_app_controls()

    def resizeEvent(self,event):
        if hasattr(self,'card'):self.place()

    def mousePressEvent(self,event):
        # Never dismiss on outside clicks in ordinary use. The input region skips
        # this surface. Cancel any pending confirmation on a stray outside press.
        if not self.page and not self.mask().contains(event.position().toPoint()):
            self.dismiss()
        else:super().mousePressEvent(event)

    def keyPressEvent(self,event):
        if event.key()==Key.Key_Escape:self.dismiss()
        elif self.page in self.pages and event.key()==Key.Key_Tab and event.modifiers() & MOD.ControlModifier:
            self.select(self.pages[(self.pages.index(self.page)+1)%len(self.pages)])
        else:super().keyPressEvent(event)

    def dismiss(self):
        self.rev+=1
        self.poll.stop();self.tick.stop()
        for menu in self.findChildren(QMenu):
            if menu.isVisible():menu.close()
        self.hide()
        self.clear_page()
        self.page=''
        self.data={}
        self.host.indicator.refresh()
        old=getattr(self,'return_focus',None)
        self.return_focus=None
        # Home tracks focus independently of a separate layer. Prefer its
        # newer editor, then a replacement supplied by a panel like Settings.
        if self.shell:
            home=self.host
            panel=home.panel
            if not home._restore_control(home.focusWidget(),panel) and not home._restore_control(old,panel):
                (panel if panel is not None else home.area).setFocus()
            return
        focused=QApplication.focusWidget()
        if (focused is None or focused is old or self.isAncestorOf(focused)) and old is not None and not sip.isdeleted(old) and old.isVisible():
            old.setFocus()

    def closeEvent(self,event):
        self.dismiss()
        event.accept()

    def warn(self,error):
        self.error.setText(str(error).split(': ')[-1][:154]);self.error.show()
        self.errorTimer.start(5500)

    def select(self,name):
        self.rev+=1;self.page=name
        self.error.hide()
        for k,b in self.tabs.items():b.setChecked(k==name)
        self.clear_page()
        self.tabs[name].setFocus()
        if name=='Alerts':
            self.body.addWidget(self.host.alerts_widget())
            return
        scroll=AppsScrollArea() if name=='Apps' else QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        pane=QWidget()
        self.box=QVBoxLayout(pane);self.box.setContentsMargins(1,1,4,1)
        self.box.setSpacing(10);self.box.setAlignment(Qt.AlignmentFlag.AlignTop)
        scroll.setWidget(pane);self.body.addWidget(scroll)
        if self.host.motion:
            fx=QGraphicsOpacityEffect(scroll)
            scroll.setGraphicsEffect(fx)
            animate(fx,b'opacity',0.45,1.,160)
            # Release outside the animation's finished signal. Its effect
            # owns the animation and a page switch can destroy both early.
            def release_fade():
                if not sip.isdeleted(scroll) and scroll.graphicsEffect() is fx:
                    scroll.setGraphicsEffect(None)
            QTimer.singleShot(190,release_fade)
        self.signature=None
        if name=='Controls':self.build_controls()
        if name=='Devices':self.build_devices()
        if name=='Apps':
            self.build_apps()
            self.results.currentItemChanged.connect(scroll.reveal_result)
        self.refresh()

    def refresh(self):
        rev=self.rev
        if not self.isVisible() or self.page in ('Alerts','') or rev in self.pending:return
        page={'Controls':'main','Devices':'devices','Apps':'windows'}[self.page]
        self.pending.add(rev)
        stamp=time.monotonic()
        def done(data,error):
            self.pending.discard(rev)
            if rev!=self.rev or not self.isVisible():return
            if error:self.warn(error);return
            if stamp<self.last_change:
                QTimer.singleShot(120,self.refresh)
                return
            if page=='windows':
                self.show_windows(data);return
            self.data=data;self.host.indicator.display(data);self.clock()
            if page=='main':self.update_controls(data)
            else:self.update_devices(data)
        self.api.rpc('systemStatus',dict(page=page),done)

    def level_settled(self,key,error):
        self.last_change=time.monotonic()
        if key in self.requested_levels:
            self.requested_levels.discard(key)
            if error:
                if self.isVisible():self.warn(error)
                else:self.host.toast(error)
        if self.isVisible() and self.page=='Controls':QTimer.singleShot(180,self.refresh)

    def run(self,action,value=None,leave=False):
        if leave:self.dismiss()
        self.last_change=time.monotonic()
        if action in ('light','volume'):
            self.requested_levels.add(action)
            self.levels.set(action,value)
            return
        def done(result,error):
            self.last_change=time.monotonic()
            if error:
                if self.isVisible():self.warn(error)
                else:self.host.toast(error)
            if self.isVisible():QTimer.singleShot(180,self.refresh)
            else:self.host.indicator.refresh()
        self.api.rpc('systemAction',dict(action=action,value=value),done)

    def settings(self,topic):
        self.dismiss()
        from preferences import LOCAL_PAGES
        if topic=='Home' or topic in LOCAL_PAGES:self.host.settings(topic)
        else:self.api.rpc('systemSettings',dict(topic=topic))

    def sleep(self):
        self.confirm('Suspend this laptop now?', 'Sleep now', lambda:self.run('suspend',leave=True))

    def confirm(self,question,title,accept):
        if self.page not in self.pages:return
        self.rev+=1
        previous=self.page
        self.page=''
        self.clear_page()
        self.body.addStretch()
        self.body.addWidget(label(question,'group'))
        cancel=button('Cancel',lambda:self.select(previous))
        row(self.body,cancel,button(title,accept))
        self.body.addStretch()
        cancel.setFocus()

    def build_controls(self):
        self.radios={}
        bar=QHBoxLayout();self.box.addLayout(bar)
        for key,name,icon in [('wifi','Wi-Fi','Network & internet'),('bt','Bluetooth','bluetooth')]:
            b=button(name+'\n…',lambda k=key:self.radio(k),self.api.icon(icon),'radio')
            b.setIconSize(QSize(23,23));b.setCheckable(True);b.setEnabled(False)
            b.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Fixed)
            self.radios[key]=b;bar.addWidget(b,1)
        self.microphone=button('Mic',lambda:self.run('mic'),self.api.icon('mic'),'radio')
        self.microphone.setEnabled(False);self.microphone.setCheckable(True)
        self.night=button('Red light',None,self.api.icon('sleep'),'radio')
        self.night.setEnabled(False);self.night.setCheckable(True)
        for tile in (self.night,self.microphone):
            tile.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Fixed)
            tile.setIconSize(QSize(23,23))
        pair=row(self.box,self.night,self.microphone)
        pair.setStretch(0,1);pair.setStretch(1,1)
        from night_control import bind_tile
        bind_tile(self.api,self.night)
        block=card(self.box)
        row(block,one('Speakers','group'),None,button('Output  ›',lambda:self.select('Devices'),kind='sub'))
        self.sliders={}
        for key,title,icon,fn in [('volume','Volume','sound',lambda:self.run('mute')),
                                   ('light','Brightness','sun',lambda:self.settings('Display'))]:
            mark=tool(self.api,icon,'Display settings' if key=='light' else 'Mute or unmute',fn)
            mark.setIconSize(QSize(19,19))
            if key=='volume':mark.setEnabled(False)
            bar=QSlider(Qt.Orientation.Horizontal)
            bar.setRange(2 if key=='light' else 0,100)
            bar.setAccessibleName(title)
            bar.setEnabled(False);bar.setMinimumHeight(26)
            val=one('—','percent');val.setFixedWidth(46);val.setAlignment(Qt.AlignmentFlag.AlignCenter)
            row(block,mark,bar,val)
            delay=QTimer(bar);delay.setSingleShot(True)
            def commit(k=key,w=bar):
                w.setProperty('userAdjusted',False)
                if w.isEnabled():self.run(k,w.value())
            def requested(_,w=bar):
                w.setProperty('userAdjusted',True)
            bar.actionTriggered.connect(requested)
            bar.sliderMoved.connect(requested)
            delay.timeout.connect(commit)
            def change(v,w=val,t=delay):
                w.setText(f'{v}%')
                t.start(160)
            bar.valueChanged.connect(change)
            bar.sliderReleased.connect(lambda t=delay:t.start(0) if t.isActive() else None)
            self.sliders[key]=(bar,val,mark,delay)
        self.profiles=button('Power mode',self.profile_menu,self.api.icon('battery'))
        self.profiles.setEnabled(False)
        row(self.box,one('Power mode','group'),None,self.profiles)
        self.music=card(self.box)
        self.track=one('','group');self.artist=one('')
        self.transport={}
        names=QVBoxLayout();names.setSpacing(1)
        for w in (self.track,self.artist):
            w.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Preferred)
            names.addWidget(w)
        m=QHBoxLayout();self.music.addLayout(m);m.addLayout(names,1)
        for k,tip in [('previous','Previous'),('play-pause','Play or pause'),('next','Next')]:
            b=tool(self.api,k,tip,lambda action=k:self.media(action))
            m.addWidget(b);self.transport[k]=b
        self.music.parentWidget().hide()
        quick=QHBoxLayout();self.box.addLayout(quick)
        for title,icon,action in [('Overview','tile','overview'),('Clipboard','clipboard','clipboard'),('Quiet','quiet','dnd')]:
            b=button(title,lambda k=action:self.run(k,leave=True),self.api.icon(icon),
                     tip='Toggle KDE Do Not Disturb' if action=='dnd' else title)
            b.setStyleSheet("padding:8px 3px")
            quick.addWidget(b,1)
        row(self.box,one('System tray','group'),None,button('Sound settings',lambda:self.settings('Sound'),kind='sub'))
        self.tray=QGridLayout();self.tray.setAlignment(Qt.AlignmentFlag.AlignLeft)
        self.box.addLayout(self.tray)
        self.box.addWidget(one('Pinned apps','group'))
        pinned=QHBoxLayout();self.box.addLayout(pinned)
        for app,name,icon in [('workspace','Settings','settings'),('org.kubuntu.manage-software','Manage Software','Packages'),
                              ('org.kde.dolphin','Dolphin','Files'),('org.kde.konsole','Konsole','Terminal'),('','Default browser','Browser')]:
            fn=lambda uid=app:self.run('launch',uid+'.desktop',leave=True) if uid else self.run('browser',leave=True)
            b=button('',(lambda:self.settings('Home')) if app=='workspace' else fn,self.api.icon(icon),tip=name)
            b.setIconSize(QSize(21,21));pinned.addWidget(b,1)

    def radio(self,key):
        b=self.radios[key]
        b.setEnabled(False)
        self.run(key,b.isChecked())

    def media(self,action):
        def done(data,error):
            if error:self.warn(error)
            else:self.refresh()
        self.api.rpc('music',dict(action=action),done)

    def profile_menu(self):
        rev=self.rev
        self.profiles.setEnabled(False)
        def ready(data,error):
            if sip.isdeleted(self) or self.rev!=rev or not self.isVisible():return
            self.profiles.setEnabled(True)
            choices=power_choices(data)
            if error or not choices:
                self.warn(error or 'Power profiles unavailable.')
                return
            menu=QMenu(self)
            for choice,name in choices:
                a=menu.addAction(name)
                a.setCheckable(True);a.setChecked(choice==data['profile'])
                a.triggered.connect(lambda _,v=choice:self.run('profile',v) if self.rev==rev and self.isVisible() else None)
            menu.exec(self.profiles.mapToGlobal(self.profiles.rect().bottomLeft()))
            if not sip.isdeleted(menu):menu.deleteLater()
        self.api.rpc('systemStatus',dict(page='settings/Power & battery'),ready)

    def update_controls(self,d):
        if hasattr(self.api,'night_control'):self.api.night_control.refresh()
        for key,b in self.radios.items():
            data=d.get(key);enabled=False;detail='Unavailable'
            b.setEnabled(bool(data))
            if data and key=='wifi':
                enabled,name,_,hardware=data
                if not hardware:b.setEnabled(False)
                detail=(name or 'On') if enabled else ('Off' if hardware else 'Airplane mode')
            if data and key=='bt':
                _,enabled,devices=data
                linked=[n for _,n,c in devices if c]
                detail=(linked[0] if linked else 'On') if enabled else 'Off'
            b.setChecked(enabled)
            title='Wi-Fi' if key=='wifi' else 'Bluetooth'
            b.setText(title+'\n'+b.fontMetrics().elidedText(detail,Qt.TextElideMode.ElideRight,123).replace('&','&&'))
            b.setToolTip(title+'  ·  '+detail+'\nClick to switch '+('off' if enabled else 'on'))
        for key,(bar,val,mark,delay) in self.sliders.items():
            if bar.isSliderDown() or delay.isActive() or key in self.levels.active:continue
            data=d.get(key);bar.setEnabled(bool(data))
            if key=='volume':mark.setEnabled(bool(data))
            if not data:val.setText('—');continue
            n=data[2] if key=='light' else data[0]
            bar.blockSignals(True);bar.setValue(n);bar.blockSignals(False)
            val.setText(f'{n}%')
            if key=='volume':
                mark.setIcon(self.api.icon('muted' if data[1] else 'sound'))
                mark.setToolTip('Unmute' if data[1] else 'Mute')
        mic=d.get('mic')
        self.microphone.setEnabled(bool(mic));self.microphone.setChecked(bool(mic and mic[1]))
        self.microphone.setText('Mic muted' if mic and mic[1] else 'Mic on' if mic else 'No mic')
        profile=d.get('profile')
        self.profiles.setEnabled(bool(profile))
        self.profiles.setText((profile or 'No profile').replace('-',' ').capitalize()+'  ⌄')
        music=d.get('music') or {}
        self.music.parentWidget().setVisible(bool(music.get('available')))
        if music.get('available'):
            self.track.setText(self.track.fontMetrics().elidedText(music.get('title') or 'Now playing',Qt.TextElideMode.ElideRight,230))
            self.artist.setText(music.get('artist') or 'Media')
            self.transport['play-pause'].setIcon(self.api.icon('pause' if music.get('playing') else 'play-pause'))
        self.update_tray(d.get('tray',[]))

    def update_tray(self,items):
        sig=[t[:4] for t in items]
        if sig==self.signature:return
        self.signature=sig;clear(self.tray)
        if not items:self.tray.addWidget(one('No active tray apps'))
        for index,(target,title,icon,only_menu,pix) in enumerate(items):
            emblem=QIcon.fromTheme(icon) if icon else QIcon()
            if emblem.isNull() and pix:
                w,h,raw=min(pix,key=lambda x:abs(x[0]-32))
                if 0<w<=512 and 0<h<=512 and len(raw)==w*h*4:
                    rgba=bytearray(raw)
                    rgba[0::4],rgba[1::4],rgba[2::4],rgba[3::4]=rgba[1::4],rgba[2::4],rgba[3::4],rgba[0::4]
                    image=QImage(bytes(rgba),w,h,QImage.Format.Format_RGBA8888)
                    emblem=QIcon(QPixmap.fromImage(image))
            if emblem.isNull():emblem=self.api.icon('Apps')
            def show(t=target):self.show_menu(t)
            def activate(t=target):
                pt=QCursor.pos()
                self.run('tray',(t,pt.x(),pt.y()),leave=True)
            b=button('',show if only_menu and target[2] else activate,emblem,tip=title)
            b.setFixedSize(40,38);b.setIconSize(QSize(22,22))
            if target[2]:
                b.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
                b.customContextMenuRequested.connect(lambda _,f=show:f())
            self.tray.addWidget(b,index//7,index%7)
            if len(items)==1:
                self.tray.addWidget(button(title[:24].replace('&','&&')+'  ›',show if target[2] else activate,kind='sub'),0,1)

    def show_menu(self,target):
        rev=self.rev
        def ready(tree,error):
            if self.rev!=rev:return
            if error:self.warn(error);return
            def fill(menu,nodes):
                for idx,d,children in nodes:
                    if not d.get('visible',True):continue
                    if d.get('type')=='separator':menu.addSeparator();continue
                    title=str(d.get('label','')).replace('_','')
                    if children:
                        sub=menu.addMenu(title);fill(sub,children);a=sub.menuAction()
                    else:
                        a=menu.addAction(title)
                        a.triggered.connect(lambda _,n=int(idx):self.run('menuClick',(target,n),leave=True) if self.rev==rev and self.isVisible() else None)
                    a.setEnabled(bool(d.get('enabled',True)))
                    if d.get('toggle-state',-1)>=0:
                        a.setCheckable(True);a.setChecked(bool(d['toggle-state']))
            menu=QMenu(self);fill(menu,tree)
            menu.exec(QCursor.pos());menu.deleteLater()
        self.api.rpc('systemAction',dict(action='menu',value=target),ready)

    def build_devices(self):
        self.groups={}
        for key,title,topic,more in [('wifi','Saved networks','Wi-Fi','Manage Wi-Fi'),('nearby','Nearby networks','Wi-Fi','Refresh'),('bt','Paired devices','Bluetooth','Bluetooth'),
                                     ('outputs','Audio output','Sound','Sound')]:
            row(self.box,one(title,'group'),None,button(more,self.refresh if key=='nearby' else lambda t=topic:self.settings(t),kind='sub'))
            g=QVBoxLayout();g.setSpacing(5);self.groups[key]=g;self.box.addLayout(g)
        row(self.box,button('Touchpad ↗',lambda:self.settings('Touchpad'),tip='Open touchpad in system settings'),button('Display',lambda:self.settings('Display')),
            button('Battery',lambda:self.settings('Power & battery')))

    def update_devices(self,d):
        sig=[d.get(k) for k in self.groups]
        if self.signature==sig:return
        self.signature=sig
        for k,box in self.groups.items():
            clear(box)
            data=d.get(k)
            if k=='nearby':
                if not data:
                    box.addWidget(one('No other networks in range' if d.get('wifi') and d['wifi'][0] else 'Turn Wi-Fi on to see networks'))
                for uid,name,pct,protected in (data or []):
                    display=one_line(name)
                    b=button('',lambda key=uid,n=name:self.confirm_join(key,n),
                             self.api.icon('lock' if protected else 'Network & internet'),'item',tip=display)
                    b.setText(b.fontMetrics().elidedText(display,Qt.TextElideMode.ElideRight,240).replace('&','&&')+'    '+str(pct)+'%')
                    b.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Fixed);box.addWidget(b)
                continue
            if k=='outputs':entries=data
            else:entries=data[2] if data else []
            action={'wifi':'connect','bt':'pair','outputs':'output'}[k]
            for uid,name,selected in entries:
                prefix='✓   ' if selected else '     '
                caption=one_line(name)
                b=button('',lambda a=action,u=uid:self.run(a,u),kind='item',tip=caption)
                b.setText(prefix+b.fontMetrics().elidedText(caption,Qt.TextElideMode.ElideRight,320).replace('&','&&'))
                b.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Fixed)
                b.setCheckable(True);b.setChecked(selected)
                if k=='bt':
                    b.setEnabled(data[1])
                    b.setToolTip(('Disconnect ' if selected else 'Connect ')+caption)
                elif selected or (k=='wifi' and not data[0]):b.setEnabled(False)
                box.addWidget(b)
            if not entries:box.addWidget(one({'wifi':'No saved Wi-Fi networks','bt':'No paired devices','outputs':'No audio outputs'}[k]))

    def confirm_join(self,uid,name):
        self.confirm('Join '+one_line(name)+'?  KDE will handle sign-in.', 'Join',lambda:self.run('join',(uid,name),leave=True))

    def build_apps(self):
        self.join_target=None
        self.query=QLineEdit();self.query.setPlaceholderText('Search windows and installed apps')
        self.query.setClearButtonEnabled(True);self.box.addWidget(self.query)
        self.pagesHolder=QWidget()
        self.pagesRow=QGridLayout(self.pagesHolder)
        self.pagesRow.setContentsMargins(0,0,0,0)
        self.pagesRow.setSpacing(5)
        self.page_buttons=[]
        self.joinRow=None
        self.box.addWidget(self.pagesHolder)
        self.fit_mode=button('Fit window to widget',None,self.api.icon('tile'),tip='Select an open window to place it on the board')
        self.fit_mode.setCheckable(True)
        self.fit_mode.toggled.connect(lambda _:self.filter_apps())
        if hasattr(self.host,'add_group_controls'):self.host.add_group_controls(self)
        else:self.box.addWidget(self.fit_mode)
        # Showing an unparented button opens a window and takes focus from search.
        self.fit_mode.setVisible(self.host.links.live)
        self.arrange_app_controls()
        self.results=QListWidget()
        self.results.setMinimumHeight(210);self.results.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.results.setIconSize(QSize(20,20));self.results.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.box.setAlignment(Qt.AlignmentFlag(0));self.box.addWidget(self.results,1)
        self.windows=[];self.installed=[]
        self.query.textChanged.connect(self.filter_apps)
        self.query.returnPressed.connect(lambda:self.pick(self.results.currentItem()))
        self.results.itemClicked.connect(self.pick)
        self.results.itemActivated.connect(self.pick)
        self.query.setFocus()
        rev=self.rev
        def done(data,error):
            if self.rev!=rev:return
            if error:self.warn(error);return
            self.installed=data;self.filter_apps()
        self.api.rpc('installedApps',{},done)

    def arrange_app_controls(self):
        if self.joinRow:
            direction=QHBoxLayout.Direction
            self.joinRow.setDirection(direction.TopToBottom if self.card.width()<395 else direction.LeftToRight)
        if not self.page_buttons:return
        # Allow room for the card margins and the scroll bar on narrow screens.
        available=max(120,self.card.width()-51)
        width=max(b.sizeHint().width() for b in self.page_buttons)
        columns=max(1,(available+5)//(width+5))
        for b in self.page_buttons:self.pagesRow.removeWidget(b)
        for i,b in enumerate(self.page_buttons):self.pagesRow.addWidget(b,i//columns,i%columns)

    def show_windows(self,data):
        linked=self.host.links.windows
        if linked:
            data=([(w['id'],w['title'],w['app'],w['icon']) for w in linked],data[1])
        if self.signature==data:return
        self.signature=data
        self.windows,pages=data
        clear(self.pagesRow)
        self.page_buttons=[]
        for uid,name,selected in pages:
            b=button(name[:16].replace('&','&&'),lambda u=uid:self.run('desktop',u,leave=True))
            b.setCheckable(True);b.setChecked(selected)
            self.page_buttons.append(b)
        self.page_buttons.append(button('Overview',lambda:self.run('overview',leave=True),kind='sub'))
        self.page_buttons.append(button('Show desktop',lambda:self.run('peek',leave=True),kind='sub'))
        self.arrange_app_controls()
        self.filter_apps()

    def filter_apps(self):
        text=self.query.text().strip().casefold()
        current=self.results.currentItem()
        selected=current.data(Qt.ItemDataRole.UserRole) if current else None
        self.results.clear()
        for action,heading,entries in [('activate','Open windows',self.windows),('launch','Installed apps',self.installed)]:
            if self.fit_mode.isChecked() and action=='launch':continue
            header=False
            for uid,name,*extra in entries:
                if text not in name.casefold():continue
                if not header:
                    h=QListWidgetItem(heading,self.results);h.setFlags(Qt.ItemFlag.NoItemFlags)
                    h.setForeground(QColor('#c8addf'));header=True
                icon=QIcon.fromTheme(extra[-1]) if extra[-1] else QIcon()
                if icon.isNull():icon=self.api.icon('desk' if action=='activate' else 'Apps')
                item=QListWidgetItem(icon,one_line(name),self.results)
                item.setData(Qt.ItemDataRole.UserRole,(action,uid))
                item.setToolTip(name)
                if self.results.currentRow()<0 or selected==(action,uid):
                    # Restoring selection during refresh must respect manual scrolling.
                    with QSignalBlocker(self.results):self.results.setCurrentItem(item)
        if self.results.count()==0:
            item=QListWidgetItem('No matches',self.results);item.setFlags(Qt.ItemFlag.NoItemFlags)

    def pick(self,item):
        if not self.isVisible() or not item:return
        pair=item.data(Qt.ItemDataRole.UserRole)
        if pair and self.fit_mode.isChecked():
            record=next((w for w in self.host.links.windows if w['id']==pair[1]),None)
            if record:self.host.join_window(record,target=self.join_target)
            else:self.warn('Window is no longer available.')
        elif pair:
            if pair[0]=='activate' and self.host.links.live and not self.host.present_window(pair[1]):
                self.warn('Window is no longer available.');self.refresh()
            elif pair[0]=='activate' and self.host.links.live:self.dismiss()
            else:self.run(*pair,leave=True)


def one_line(s):
    return ' '.join(str(s).split())[:150]
