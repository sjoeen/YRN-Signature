"""Ion's native Qt player and assistant. No web view, network client or media daemon."""
import json
import math
import random
import shutil
import sys
import time
from html import escape
from pathlib import Path

from PyQt6 import sip
from PyQt6.QtCore import Qt, QEvent, QRectF, QPointF, QTimer, QProcess, QTemporaryDir
from PyQt6.QtGui import (QColor, QFont, QFontMetrics, QKeySequence, QPainter, QPainterPath, QPen, QPixmap,
                         QLinearGradient, QRadialGradient, QConicalGradient, QPolygonF,
                         QTextCursor, QTextCharFormat, QTextBlockFormat)
from PyQt6.QtWidgets import (QAbstractButton, QWidget, QSlider, QPushButton,
                             QVBoxLayout, QHBoxLayout, QPlainTextEdit,
                             QTextBrowser, QLabel, QDialog, QMenu, QSpinBox)

from tempo_math import tapped
from tempo_source import Probe

NO = Qt.PenStyle.NoPen
CENTER = Qt.AlignmentFlag.AlignCenter
LEFT = Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft
RIGHT = Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight
CLEAR = QColor(0, 0, 0, 0)
INK = QColor("#21162e")
LAV = QColor("#d6bcff")
WHITE = QColor("#fbf8ff")
STYLE = """
QPushButton{border:1px solid #58466f;border-radius:10px;background:#302843;color:#eee7ff;padding:2px 7px;}
QPushButton:hover{background:#463662;}
QPushButton:pressed{background:#534472;}
QPushButton:focus{border:1px solid #d7beff;}
QPushButton:disabled{color:#94869f;}
QLabel{background:transparent;color:#e1d8f5;border:none;}
"""
ACCENT = """
QPushButton{background:#d3b9ff;color:#20142f;border:1px solid #dfccff;font-weight:600;}
QPushButton:hover{background:#e5d4ff;}QPushButton:pressed{background:#bc97f2;}
QPushButton:focus{border:2px solid white;}
"""
HILLS = [
    ("#ab83d9", [0,100,171,31,225,65,253,56,394,143,502,83,529,94,660,42,731,98,893,9,1040,113,1217,60,1290,80,1440,25]),
    ("#7452a0", [0,116,171,31,114,100,182,68,251,108,290,96,395,143,490,110,660,42,613,103,682,83,744,116,893,9,849,99,940,52,1100,151,1315,91,1440,25]),
    ("#452d6b", [0,123,145,104,290,179,412,166,543,193,639,123,710,129,752,153,888,105,1177,179,1326,103,1440,85]),
    ("#261b46", [0,143,328,238,524,215,655,257,852,215,1000,198,1209,245,1440,122]),
    ("#140f29", [0,220,244,273,450,288,645,335,976,266,1199,283,1440,243]),
]


def font(px, weight=500):
    f = QFont()
    f.setPixelSize(round(px))
    f.setWeight(QFont.Weight(weight))
    return f


def text(p, rect, s, px, color=WHITE, weight=500, align=LEFT):
    p.setFont(font(px, weight))
    p.setPen(color)
    p.drawText(rect, align, p.fontMetrics().elidedText(str(s), Qt.TextElideMode.ElideRight, max(0, int(rect.width()))))


def gradient(g, *stops):
    for fraction, color in stops:
        g.setColorAt(fraction, QColor(color))
    return g


def image(p, rect, pix):
    if not pix.isNull():
        p.drawPixmap(rect, pix, QRectF(pix.rect()))


def btn(label, func, accent=False):
    b = QPushButton(label)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    b.setStyleSheet(STYLE + (ACCENT if accent else ""))
    b.clicked.connect(lambda checked=False: func())
    b.setAutoDefault(False)
    return b


class Control(QAbstractButton):
    def __init__(self, parent, key, label, func, order=None):
        super().__init__(parent)
        self.key, self.order, self.origin = key, order, None
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setText(label)
        self.setAccessibleName(label)
        self.setToolTip(label + (" · Drag or Ctrl + arrow to move" if order else ""))
        self.clicked.connect(lambda checked=False: func())

    def mousePressEvent(self, e):
        self.origin = e.globalPosition() if e.button() == Qt.MouseButton.LeftButton else None
        super().mousePressEvent(e)

    def mouseReleaseEvent(self, e):
        if self.order and self.origin is not None and (e.globalPosition()-self.origin).manhattanLength() >= 10:
            self.origin = None
            self.setDown(False)
            self.order.move(self.key, self.mapToParent(e.position().toPoint()))
            return
        self.origin = None
        super().mouseReleaseEvent(e)

    def keyPressEvent(self, e):
        steps = {Qt.Key.Key_Left:-1, Qt.Key.Key_Up:-1, Qt.Key.Key_Right:1, Qt.Key.Key_Down:1}
        if self.order and e.modifiers() & Qt.KeyboardModifier.ControlModifier and e.key() in steps:
            self.order.move(self.key, step=steps[e.key()])
        elif e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.click()
        else:
            super().keyPressEvent(e)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        w,h = self.width(), self.height()
        rect = QRectF(1,1,w-2,h-2)
        hot = self.underMouse() or self.hasFocus()
        p.setPen(QPen(WHITE, 1.6) if self.hasFocus() else NO)
        if not self.isEnabled():
            p.setOpacity(.33)
        if self.key == 'core':
            self.parentWidget().reactor(p,w,hot)
            return
        if self.key == 'tempo':
            owner = self.parentWidget()
            if hot:
                p.setBrush(QColor(242,216,255,25))
                p.drawRoundedRect(rect,8,8)
            p.setPen(NO)
            p.setBrush(LAV)
            for i,scale in enumerate([.6,.87,.43,1,.72]):
                if owner.playing() and owner.animate:
                    scale=.38+.62*abs(math.sin(owner.beat*math.pi+i*.7))
                size=scale*h*.60
                p.drawRoundedRect(QRectF(4+i*5,(h-size)/2,2.6,size),1.3,1.3)
            px=min(16,max(10,round(h*.5)))
            while px>9 and QFontMetrics(font(px,600)).horizontalAdvance(self.text())>w-35:
                px-=1
            text(p,QRectF(32,0,w-35,h),self.text(),px,LAV,600)
            return
        if self.key in ('device','codex','claude','talk'):
            primary = self.key == 'talk'
            clr = INK if primary else WHITE
            p.setBrush((QColor('#ebddff') if hot else LAV) if primary else
                       QColor('#564270') if hot else QColor(37,28,56,202))
            if not self.hasFocus():
                p.setPen(QColor('#886fba') if hot else QColor(220,188,255,47))
            radius = min(13,(h-2)/2)
            p.drawRoundedRect(rect,radius,radius)
            size = min(15, max(11, h*.39))
            if self.key in ('codex','claude'):
                size = min(size, max(11, int(w/10)))
            if self.key in ('talk','device'):
                iconx = max(7, (w-p.fontMetrics().horizontalAdvance(self.text())-24)/2)
                if self.key == 'talk':
                    iconx = max(9, (w-size*6.5-22)*.5)
                else:
                    iconx = 10 if w>=90 else (w-14)/2
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.setPen(QPen(clr,1.4))
                y = h/2
                if primary:
                    p.drawRoundedRect(QRectF(iconx+4,y-8,6,10),3,3)
                    p.drawArc(QRectF(iconx+1,y-7,12,12),180*16,180*16)
                    p.drawLine(QPointF(iconx+7,y+5), QPointF(iconx+7,y+8))
                else:
                    p.drawRoundedRect(QRectF(iconx,y-6,14,10),2,2)
                    p.drawLine(QPointF(iconx-2,y+6),QPointF(iconx+16,y+6))
                    if w<90:return
                rect.adjust(21,0,0,0)
            text(p,rect,self.text(),size,clr,600 if primary else 500,CENTER)
            return
        isplay = self.key == 'play'
        p.setBrush((WHITE if hot else LAV) if isplay else QColor(242,216,255,49 if hot else 12))
        p.drawEllipse(rect)
        p.setPen(NO)
        p.translate(w/2, h/2)
        scale = min(w,h)*(.9 if self.isDown() else 1)/44
        p.scale(scale,scale)
        p.setBrush(INK if isplay else WHITE)
        if isplay and self.parentWidget().playing():
            for x in [-7,2]:
                p.drawRoundedRect(QRectF(x,-9,5,18),1,1)
        else:
            if self.key=='previous':
                p.scale(-1,1)
            if not isplay:
                p.drawRect(QRectF(7,-8,3,16))
            offset = 3 if isplay else 0
            p.drawPolygon(QPolygonF([QPointF(-9+offset,-9),QPointF(6+offset,0),QPointF(-9+offset,9)]))


class Order:
    def __init__(self, parent, pref, keys):
        self.widget, self.key = parent, 'media.'+pref
        saved = parent.api.get(self.key, [])
        self.names = saved[:] if isinstance(saved,list) and sorted(str(x) for x in saved)==sorted(keys) else list(keys)
        self.controls = {}

    def add(self,key,label,action):
        self.controls[key] = Control(self.widget,key,label,action,self)

    def move(self,key,target=None,step=0):
        i = self.names.index(key)
        j = i + step if step else next((i for i,n in enumerate(self.names) if self.controls[n].geometry().contains(target)),i)
        if j == i or not 0 <= j < len(self.names): return
        self.names[i], self.names[j] = self.names[j], self.names[i]
        self.widget.api.set(self.key,self.names[:])
        self.widget.arrange()
        self.widget.update()


class Wave(QSlider):
    """Timeline with a straight unplayed segment and a smooth elapsed wave."""
    def __init__(self,owner):
        super().__init__(Qt.Orientation.Horizontal,owner)
        self.setRange(0,10000)
        self.setSingleStep(100)
        self.setAccessibleName('Seek')
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.drag = False
        self.valueChanged.connect(self.update_position)

    def update_position(self):
        self.update()
        self.parentWidget().update()

    def point(self,x):
        self.setValue(round((x-5)*10000/max(1,self.width()-10)))

    def mousePressEvent(self,e):
        if e.button()==Qt.MouseButton.LeftButton:
            self.drag=True
            self.parentWidget().probe.release()
            self.point(e.position().x())

    def mouseMoveEvent(self,e):
        if self.drag:self.point(e.position().x())

    def mouseReleaseEvent(self,e):
        if self.drag:
            self.drag=False
            self.point(e.position().x())
            self.seek()

    def keyPressEvent(self,e):
        old=self.value()
        super().keyPressEvent(e)
        if old!=self.value():self.seek()

    def wheelEvent(self,e):
        e.ignore()

    def seek(self):
        owner=self.parentWidget()
        if owner.length:
            owner.request("seek", self.value()*owner.length/10000)

    def paintEvent(self,e):
        p=QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        y=self.height()/2
        width=self.width()-10
        x=width*self.value()/10000
        p.translate(5,y)
        p.setPen(QPen(QColor(227,207,255,165), 3, Qt.PenStyle.SolidLine,Qt.PenCapStyle.RoundCap))
        p.drawLine(QPointF(x,0),QPointF(width,0))
        path=QPainterPath(QPointF(0,0))
        phase=self.parentWidget().beat*math.tau
        for i in range(1,int(x),2):
            path.lineTo(i,min(1,i/8,(x-i)/8)*min(5,y*.44)*math.sin(i*.26-phase))
        path.lineTo(x,0)
        p.setPen(QPen(WHITE,3))
        p.drawPath(path)
        if self.isEnabled():
            p.setPen(NO)
            p.setBrush(WHITE)
            r=5 if self.underMouse() or self.hasFocus() else 3
            p.drawEllipse(QPointF(x,0),r,r)
        if self.hasFocus():
            p.setPen(LAV)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(QRectF(-4,1-y,width+8,2*y-2),6,6)


def valid_bpm(value):
    if type(value) in (int,float) and 30<=value<=300:
        return value


class TempoDialog(QDialog):
    """Live, modeless track details. Status polls must not discard in-progress edits."""
    def __init__(self,owner):
        super().__init__(owner)
        self.setWindowTitle('Spotify · This laptop')
        self.setStyleSheet('QDialog{background:#201a31;}'+STYLE+"""
            QSpinBox{background:#302843;color:#fbf8ff;border:1px solid #776194;
                     border-radius:9px;padding:2px 7px;}
            QSpinBox:focus{border-color:#d7beff;}
        """)
        self.title=QLabel()
        self.title.setTextFormat(Qt.TextFormat.PlainText)
        self.title.setStyleSheet('font-size:17px;font-weight:600;color:#fbf8ff;')
        self.title.setMinimumWidth(320)
        self.title.setMaximumWidth(380)
        self.subtitle=QLabel()
        self.subtitle.setTextFormat(Qt.TextFormat.PlainText)
        self.info=QLabel()
        self.info.setStyleSheet('color:#d6bcff;font-weight:600;')
        self.info.setWordWrap(True)
        self.spin=QSpinBox()
        self.spin.setRange(30,300)
        self.spin.setSuffix(' BPM')
        self.spin.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
        self.spin.setAccessibleName('Beats per minute')
        self.spin.valueChanged.connect(self.edited)
        self.spin.lineEdit().textEdited.connect(self.edited)
        self.apply=btn('Set BPM',lambda:self.save(self.spin.value()),True)
        self.tap=btn('Tap tempo',self.tap_beat)
        self.reset=btn('Reset',lambda:self.save(None))
        self.reset.setToolTip('Remove the manual tempo for this track')
        self.retry=btn('Retry estimate',lambda:owner.set_tempo(retry=True))
        self.hint=QLabel()
        self.hint.setTextFormat(Qt.TextFormat.PlainText)
        self.hint.setStyleSheet('font-size:12px;color:#c5b8d8;')
        self.hint.setWordWrap(True)
        box=QVBoxLayout(self)
        box.setContentsMargins(18,18,18,18)
        box.setSpacing(10)
        box.addWidget(self.title)
        box.addWidget(self.subtitle)
        box.addWidget(self.info)
        box.addSpacing(3)
        def row(*controls):
            line=QHBoxLayout()
            for control in controls:
                control.setMinimumHeight(34)
                line.addWidget(control,1)
            box.addLayout(line)
        row(self.spin,self.apply)
        row(self.tap,self.reset)
        box.addWidget(self.hint)
        box.addWidget(self.retry)
        self.retry.setMinimumHeight(34)
        box.addSpacing(4)
        row(btn('Open Spotify',self.launch),btn('Close',self.reject))
        self.current=None

    def edited(self):
        self.dirty=True

    def launch(self):
        owner=self.parentWidget()
        self.accept()
        owner.api.rpc('app',{'name':'Spotify','action':'start'},
                      lambda _,err:owner.api.toast(err) if err and not sip.isdeleted(owner) else None)

    def save(self,bpm,*,from_tap=False):
        owner=self.parentWidget()
        if not owner.titlekey:return
        if not from_tap:owner.taps.clear()
        saved=owner.api.get('media.tempo',{})
        beats=saved.copy() if isinstance(saved,dict) else {}
        if bpm is None:
            beats.pop(owner.titlekey,None)
            beats.pop(owner.legacykey,None)
        else:
            beats[owner.titlekey]=bpm
        self.current=None
        owner.api.set('media.tempo',beats)

    def tap_beat(self):
        owner=self.parentWidget()
        now=time.monotonic()
        taps=owner.taps
        if taps and now-taps[-1]<.16:return
        if taps and now-taps[-1]>2.2:taps.clear()
        taps.append(now)
        del taps[:-9]
        bpm=tapped(taps)
        if bpm:self.save(bpm,from_tap=True)
        else:self.refresh()

    def refresh(self):
        owner=self.parentWidget()
        editable=bool(owner.titlekey)
        name=owner.data['title'] if editable else 'No track playing'
        byline=' · '.join(owner.data[k] for k in ('artist','album') if owner.data.get(k))
        self.title.setText(self.title.fontMetrics().elidedText(name,Qt.TextElideMode.ElideRight,320))
        self.subtitle.setText(self.subtitle.fontMetrics().elidedText(byline,Qt.TextElideMode.ElideRight,320))
        self.subtitle.setVisible(bool(editable and byline))
        self.info.setText(owner.tempo)
        target=(owner.titlekey,owner.bpm)
        if self.current!=target:
            if not self.current or self.current[0]!=owner.titlekey or not self.dirty:
                self.spin.setValue(round(owner.bpm or 120))
                self.dirty=False
            self.current=target
        for control in (self.spin,self.apply,self.tap):
            control.setEnabled(editable)
        count=len(owner.taps)
        self.tap.setText(f'Tap tempo · {count}/4' if 0<count<4 else 'Tap tempo')
        self.reset.setEnabled(bool(owner.override or count))
        self.retry.setVisible(owner.can_estimate and not owner.analyzing)
        if not editable:
            note=owner.error or 'Play a song in Spotify or another desktop player to connect.'
        elif count>=4:
            note='Keep tapping to refine the tempo.' if tapped(owner.taps) else 'Tap at a steady pace, once per beat.'
        else:
            note='Enter 30–300 BPM or tap at least four beats. This changes only the animation.'
        self.hint.setText(note)


def spotify_item(data):
    """Detach only the visible credits and identifiers from a player status reply."""
    item={}
    if not data.get('available'):return item
    if 'spotify' in data:item['spotify']=data['spotify'] is True
    for key in ('title','artist','album','track_id','url','album_uri'):
        value=data.get(key)
        if isinstance(value,str) and value[:1024].strip():
            item[key]=value[:1024].strip()
    for key in ('artist_names','artist_uris'):
        values=data.get(key)
        if isinstance(values,(list,tuple)) and values:
            # Keep indices aligned even when a credit lacks an identifier.
            item[key]=[v[:1024].strip() if isinstance(v,str) else '' for v in values[:32]]
    return item


class SpotifyLink(Control):
    """A single line of player metadata with a hit area matching the elided text."""
    def __init__(self,owner,kind,color):
        super().__init__(owner,kind,'',self.activate)
        self.color=color
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)

    def place(self,x,y,width,face,label,action):
        active=bool(action)
        self.setEnabled(active)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents,not active)
        self.setCursor(Qt.CursorShape.PointingHandCursor if active else Qt.CursorShape.ArrowCursor)
        self.setText(label)
        self.setShortcut(QKeySequence())  # An ampersand in a name isn't a mnemonic.
        self.setAccessibleName(f'{action} · {label}' if active else label)
        self.setToolTip('<qt>'+escape(self.accessibleName())+'</qt>' if active else '')
        self.face=face
        fm=QFontMetrics(face)
        line=' '.join(label.split())
        if self.key=='album':line=line.upper()
        self.line=fm.elidedText(line,Qt.TextElideMode.ElideRight,max(0,width-4))
        self.setGeometry(x,y,min(width,fm.horizontalAdvance(self.line)+4),fm.height())
        self.setVisible(bool(self.line))
        self.update()

    def paintEvent(self,e):
        p=QPainter(self)
        f=QFont(self.face)
        f.setUnderline(self.isEnabled() and (self.underMouse() or self.hasFocus()))
        p.setFont(f)
        p.setPen(WHITE if self.isDown() else self.color)
        p.drawText(self.rect().adjusted(2,0,0,0),LEFT,self.line)

    def cancel_press(self):
        self.origin=None
        self.setDown(False)

    def mouseMoveEvent(self,e):
        # QAbstractButton otherwise re-arms a cancelled click on pointer movement.
        if self.origin is not None:super().mouseMoveEvent(e)

    def activate(self):
        item=self.parentWidget().item
        names=item.get('artist_names',[]) if self.key=='artist' else []
        credits=[(i,name) for i,name in enumerate(names) if name]
        if len(credits)<2:
            self.open_item(item,credits[0][0] if credits and len(names)>1 else None)
            return
        menu=QMenu(self)
        menu.aboutToHide.connect(menu.deleteLater)
        menu.setToolTipsVisible(True)
        for i,name in credits:
            label=menu.fontMetrics().elidedText(' '.join(name.split()),Qt.TextElideMode.ElideRight,360)
            action=menu.addAction(label.replace('&','&&'))
            action.setToolTip('<qt>'+escape(name)+'</qt>')
            action.triggered.connect(lambda checked=False,index=i:self.open_item(item,index))
        menu.popup(self.mapToGlobal(self.rect().bottomLeft()))

    def open_item(self,item,artist_index=None):
        args={'kind':self.key,'item':item}
        if artist_index is not None:args['artist_index']=artist_index
        api=self.parentWidget().api
        def done(value,error):
            if sip.isdeleted(self):return
            if error:
                api.toast(self.tr('Could not open Spotify. Check that it is installed and try again.'))
            elif isinstance(value,dict) and value.get('search'):
                api.toast({'track':self.tr('Opened a Spotify search for this song.'),
                           'album':self.tr('Opened a Spotify search for this album.'),
                           'artist':self.tr('Opened a Spotify search for this artist.')}[self.key])
        api.rpc('openSpotify',args,done)


class Spotify(QWidget):
    def __init__(self,api):
        super().__init__()
        self.api=api
        self.can=QPixmap(api.asset('media-can.png'))
        self.phase=self.can_phase=self.beat=self.elapsed=0
        self.data={}
        self.error=''
        self.serial=self.pending=self.length=0
        self.last=self.when=time.monotonic()
        self.titlekey=None
        self.taps=[]
        self.probe=Probe()
        self.destroyed.connect(self.probe.release)
        self.panel=None
        self.bg=QPixmap()
        rng=random.Random(17)
        self.stars=[(rng.random(),rng.random(),rng.uniform(.5,1.4),rng.uniform(13,31)) for _ in range(70)]
        self.device=Control(self,'device','This laptop',self.details)
        self.badge=Control(self,'tempo','Tempo',self.details)
        self.item=None
        self.links={k:SpotifyLink(self,k,c) for k,c in
                    [('album',LAV),('track',WHITE),('artist',QColor('#e7d8ff'))]}
        self.order=Order(self,'transport',('previous','play','next'))
        self.order.add('previous','Previous track',lambda:self.request('previous'))
        self.order.add('play','Connect Spotify',self.play)
        self.order.add('next','Next track',lambda:self.request('next'))
        self.wave=Wave(self)
        self.clock=QTimer(self)
        self.clock.timeout.connect(self.tick)
        self.poll=QTimer(self)
        self.poll.timeout.connect(self.request)
        self.api.changed.connect(self.preferences)
        self.set_data({})

    def playing(self):
        return self.data.get('available') and self.data.get('playing')

    def on_screen(self):
        # Qt keeps child widgets visible after a spontaneous hide on minimize.
        # A late player reply must not resume polling, sampling or animation.
        return self.isVisible() and not self.window().isMinimized()

    def preferences(self,key=None):
        if key in ('media.tempo','media.autoTempo'):
            self.set_tempo()
            return
        if key not in (None,'motion','snow'):return
        self.animate=self.api.get('motion',True) not in (False,'Reduced','reduced')
        self.snow=self.api.get('snow',True)
        # Carry fractional beats across status polls. Only restart time after a pause.
        if not self.clock.isActive() or key=='motion':self.last=time.monotonic()
        self.clock.stop()
        self.poll.stop()
        if self.on_screen():
            if self.playing():self.clock.start(34 if self.animate else 500)
            self.poll.start(2600 if self.data.get('available') else 6000)
        self.update()

    def resume_polling(self):
        if self.poll.isActive() or not self.on_screen():return
        self.preferences()
        self.request()

    def showEvent(self,e):
        # A tile can be shown while its window is minimized. Qt may then
        # deliver only a window state change when the workspace returns.
        if self.window().isMinimized():self.window().installEventFilter(self)
        else:self.resume_polling()

    def eventFilter(self,window,e):
        if e.type()==QEvent.Type.WindowStateChange and not window.isMinimized():
            window.removeEventFilter(self)
            self.resume_polling()
        return False

    def hideEvent(self,e):
        self.poll.stop()
        self.clock.stop()
        self.wave.drag=False
        self.probe.release()
        if self.panel:self.panel.close()

    def request(self,action='status',seconds=0):
        if action=='status' and (self.pending or self.wave.drag):return
        if action!='status':self.probe.release()
        self.serial+=1
        seq=self.pending=self.serial

        def done(value,error):
            if sip.isdeleted(self) or self.serial!=seq:return
            self.pending=0
            self.error=error or ''
            if error and action!='status':
                self.api.toast(error)
            self.set_data(value if isinstance(value,dict) and not error else {})
        self.api.rpc('music',{'action':action,'seconds':seconds},done)

    def play(self):
        if self.data.get('available'):self.request('play-pause')
        else:self.details()

    def set_data(self,data):
        now=time.monotonic()
        available=bool(data.get('available'))
        metadata=tuple(data.get(k) for k in ('artist','title','album'))
        track_id=data.get('track_id')
        self.legacykey=json.dumps(metadata,ensure_ascii=False)
        self.trackkey=(track_id,*metadata) if available and track_id and data.get('title') else None
        key=json.dumps(self.trackkey or metadata,ensure_ascii=False) if available and data.get('title') else None
        if self.titlekey!=key:
            self.probe.release()
            self.taps=[]
            self.wave.drag=False
            self.titlekey=key
        elif self.playing() and data.get('position')!=self.data.get('position'):
            # Discard partial audio when another controller seeks during the sample.
            jump=(data.get('position') or 0)-(self.data.get('position') or 0)-(now-self.when)
            if abs(jump)>2:self.probe.release()
        item=spotify_item(data)
        changed=item!=self.item or available!=bool(self.data.get('available'))
        self.data=data
        if changed:
            # A release following a track change must never open the new song.
            for link in self.links.values():link.cancel_press()
            self.item=item
            if hasattr(self,'track'):self.arrange_links()
        self.when=now
        for k in ['previous','next']:
            self.order.controls[k].setEnabled(available)
        play=self.order.controls['play']
        action='Pause' if self.playing() else 'Play' if available else 'Connect Spotify'
        play.setAccessibleName(action)
        play.setToolTip(action+' · Drag or Ctrl + arrow to move')
        play.update()
        self.length=max(0,float(data.get('length') or 0)) if available else 0
        self.wave.setEnabled(self.length>0)
        self.set_tempo()
        self.preferences()
        self.tick()

    def set_tempo(self,*,retry=False):
        saved=self.api.get('media.tempo',{})
        self.override=None
        if self.titlekey and isinstance(saved,dict):
            self.override=valid_bpm(saved.get(self.titlekey,saved.get(self.legacykey)))
        metadata=valid_bpm(self.data.get('bpm')) if self.data.get('available') else None
        auto=self.api.get('media.autoTempo',True)
        eligible=(self.trackkey and self.data.get('spotify') is True and not metadata and
                  not self.override and auto is True and '--test' not in sys.argv)
        self.can_estimate=bool(eligible and self.playing() and self.on_screen()
                               and not self.wave.drag and not self.pending)
        estimate,self.analyzing=self.probe.read(self.trackkey if eligible else None,
                                                self.can_estimate,retry=retry and self.can_estimate)
        bpm=self.override or metadata or valid_bpm(estimate)
        # Finish the old tempo's fractional frame before changing the rate.
        if self.clock.isActive() and bpm!=self.bpm:
            self.advance_motion(time.monotonic())
        self.bpm=bpm
        # Vinyl turns once per 64 beats, the can once per two bars of 4/4.
        # Without a tempo, keep the original gentle 32-second spin for both.
        self.lap=60*64/(self.bpm or 120)
        self.can_lap=60*8/self.bpm if self.bpm else self.lap
        if self.bpm:
            source='Manual' if self.override else 'Track' if metadata else 'Estimated'
            badge=('≈' if source=='Estimated' else '')+f'{round(self.bpm)} BPM'
            self.tempo=(f'{source} · {badge}\n'
                        f'Can {self.can_lap:.1f} s per turn · Record {self.lap:.1f} s per turn')
        elif self.analyzing:
            badge='BPM…'
            self.tempo='Estimating BPM from 12 seconds of Spotify audio…'
        else:
            badge='— BPM'
            self.tempo='Automatic tempo is off' if not auto else 'Tempo unavailable'
        self.badge.setText(badge)
        self.badge.setAccessibleName(self.tempo+' · Edit tempo')
        self.badge.setToolTip(self.tempo+' · Edit tempo')
        self.badge.update()
        if self.panel and self.panel.isVisible():self.panel.refresh()
        self.update()

    def advance_motion(self,now):
        if self.playing() and self.animate and self.on_screen():
            dt=now-self.last
            self.elapsed+=dt
            self.phase=(self.phase+dt*360/self.lap)%360
            self.can_phase=(self.can_phase+dt*360/self.can_lap)%360
            self.beat=self.phase*64/360%1
        self.last=now

    def tick(self):
        now=time.monotonic()
        self.advance_motion(now)
        if not self.wave.drag:
            pos=(self.data.get('position') or 0)+(now-self.when if self.playing() else 0)
            self.wave.setValue(round(min(self.length,max(0,pos))*10000/self.length) if self.length else 0)
        self.wave.update()
        self.badge.update()
        self.update()

    def details(self):
        if not self.panel:self.panel=TempoDialog(self)
        self.panel.refresh()
        self.panel.show()
        self.panel.raise_()
        self.panel.activateWindow()

    def resizeEvent(self,e):
        self.arrange()

    def arrange(self):
        w,h=self.width(),self.height()
        compact=h<232 or w>h*2.75
        tall=w<h and not compact
        m=max(10,round(min(w*.059,h*.09)))
        bh=max(24,min(round(h*.074),39))
        dw=min(round(bh*1.6+72),w-2*m-94)
        if dw<90:dw=36
        self.device.setGeometry(w-m-dw,m//2,dw,bh)
        self.badge.setGeometry(m-4,m//2,min(128,w-2*m-dw),bh)
        if compact:
            size=round(min(h*.23,w*.136,60))
            wave_y=h-size-6
            self.wave.setGeometry(m+size,wave_y,w-(m+size)*2,max(8,min(round(size*.68),h-wave_y-14)))
            top=bh+m//2
            self.track=QRectF(m,top,w*.46-m,self.wave.y()-top)
            x,y=w*.64,self.track.center().y()
            # The rotating can's corners sweep a radius of 1.21 times the vinyl's.
            radius=min(w*.115,h*.19,max(0,self.track.height()/2.42))
            self.art=(x,y,radius)
            slots=[(m+size*.5,h-size*.6),(w-m-size*.5,y),(w-m-size*.5,h-size*.6)]
        else:
            size=round(min(h*.126,w*.17,82))
            button_y=h-size*.69-6
            if tall:
                radius=min(w*.315,h*.153,(h*.30-bh-m//2)/1.21)
                self.art=(w*.5,h*.30,radius)
                wave_y=int(h*.69)
                # Reserve the time labels below the wave for any button order.
                self.wave.setGeometry(m,wave_y,w-m*2,min(24,round(button_y-size*.5)-wave_y-14))
                self.track=QRectF(m,h*.50,w-2*m,self.wave.y()-h*.50)
                cx=w*.5
            else:
                radius=min(w*.206,h*.298,(h*.49-bh-m//2)/1.21)
                self.art=(w*.74,h*.49,radius)
                self.track=QRectF(m,bh+m*.6,w*.47-m,h*.60-bh-m*.6)
                self.wave.setGeometry(m,int(h*.62),round(w*.43),24)
                cx=m+w*.212
            slots=[(cx+(i-1)*size*1.14,button_y) for i in range(3)]
        for name,(x,y) in zip(self.order.names,slots):
            sz=size if name=='play' else round(size*.84)
            self.order.controls[name].setGeometry(round(x-sz*.5),round(y-sz*.5),sz,sz)
        self.arrange_links()
        self.bg=QPixmap()

    def arrange_links(self):
        tr=self.track
        width,room=int(tr.width()),int(tr.height())
        title=self.item.get('title')
        artists=[name for name in self.item.get('artist_names',[]) if name]
        artist=self.item.get('artist') or ', '.join(artists)[:1024]
        album=self.item.get('album')
        labels={'track':title or 'Spotify','album':album,
                'artist':artist or ('Unknown artist' if self.data.get('available') else 'Start a song')}
        actions={'track':title and self.tr('Open song in Spotify'),
                 'album':album and self.tr('Open album in Spotify'),
                 'artist':artist and (self.tr('Choose an artist in Spotify') if len(artists)>1
                                      else self.tr('Open artist in Spotify'))}
        # Measure with the same fonts used for drawing. Compact tiles still get
        # three distinct lines, with a larger title when the full name fits.
        px=max(16,round(min(width*.20,room*.38,96)))
        while px>max(18,room*.20) and QFontMetrics(font(px,700)).horizontalAdvance(labels['track'])>width-4:
            px-=1
        rows=['album','track','artist'] if album else ['track','artist']
        while True:
            small=min(px-4,25,max(11,round(px*.53)))
            faces={'album':font(min(px-4,16,max(11,small*.6)),600),
                   'track':font(px,700),'artist':font(small)}
            used=sum(QFontMetrics(faces[k]).height() for k in rows)
            if used<=room:break
            if px>12:px-=1
            elif 'album' in rows:rows.remove('album')
            elif rows:rows.pop()
            else:break
        gap=min(round(px*.12),(room-used)//max(1,len(rows)-1))
        y=round(tr.y()+(room-used-gap*(len(rows)-1))/2)
        for key,link in self.links.items():
            if key not in rows or width<16:
                link.hide()
                link.setEnabled(False)
                continue
            link.place(round(tr.x()),y,width,faces[key],labels[key],actions[key])
            y+=link.height()+gap

    def sky(self):
        w,h=self.width(),self.height()
        self.bg=QPixmap(self.size())
        self.bg.fill(QColor('#110c21'))
        p=QPainter(self.bg)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(),gradient(QLinearGradient(0,0,w*.24,h),(0,'#110c21'),(.53,'#43266c'),(.87,'#b083dd')))
        for cx in [.21,.53,.79,1.16]:
            g=gradient(QLinearGradient(cx*w,0,cx*w-w*.20,-h*.16),(0,CLEAR),(.45,'#4481dff5'),(.52,'#3dd8c3ff'),(1,CLEAR))
            p.fillRect(self.rect(),g)
        p.setPen(NO)
        p.save()
        p.translate(0,h*.45)
        p.scale(w/1440,h*.55/430)
        for color,coords in HILLS:
            p.setBrush(QColor(color))
            p.drawPolygon(QPolygonF([QPointF(x,y) for x,y in zip(coords[::2],coords[1::2])]+[QPointF(1440,430),QPointF(0,430)]))
        p.restore()
        p.fillRect(self.rect(),gradient(QLinearGradient(0,0,w*.78,0),(0,'#dc110b23'),(.42,'#831c0f2f'),(1,CLEAR)))
        p.fillRect(self.rect(),gradient(QLinearGradient(0,h*.48,0,h),(0,CLEAR),(1,'#cf10091c')))
        p.end()

    def paintEvent(self,e):
        if not hasattr(self,'art'):self.arrange()
        if self.bg.isNull():self.sky()
        p=QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.drawPixmap(0,0,self.bg)
        w,h=self.width(),self.height()
        if self.playing() and self.animate:
            drift=(.46+.25*math.sin(self.elapsed*.28))*w
            halo=gradient(QRadialGradient(drift,-h*.12,h*.64),(0,'#408cedff'),(.57,'#1490e9ff'),(1,CLEAR))
            p.fillRect(QRectF(0,0,w,h*.52),halo)
        if self.snow:
            p.setPen(NO)
            p.setBrush(QColor(255,250,255,140))
            for x,y,r,period in self.stars[:min(70,max(12,w//11))]:
                f=(self.elapsed/period+y)%1
                p.drawEllipse(QPointF((x-f*.1)%1*w,f*h),r,r)
        x,y,r=self.art
        p.save()
        p.translate(x,y)
        p.setPen(NO)
        p.setBrush(gradient(QRadialGradient(0,r*.09,r*1.24),(.55,'#ce0d0828'),(1,CLEAR)))
        p.drawEllipse(QPointF(0,r*.09),r*1.24,r*1.24)
        p.save()
        p.rotate(self.phase)
        p.setBrush(gradient(QConicalGradient(0,0,17),(0,'#100b1f'),(.22,'#1c142e'),(.30,'#76618b'),(.4,'#1c102f'),(.72,'#0d0915'),(.8,'#574966'),(.9,'#211830'),(1,'#100b1f')))
        p.setPen(QColor('#8a73a5'))
        p.drawEllipse(QPointF(),r,r)
        p.setBrush(Qt.BrushStyle.NoBrush)
        for i in range(int(r*.55),int(r),4):
            p.setPen(QColor(232,211,255,34))
            p.drawEllipse(QPointF(),i,i)
        p.setPen(QPen(QColor('#130c24'),r*.046))
        p.setBrush(gradient(QRadialGradient(0,0,r*.55),(0,'#d6b6ff'),(1,'#8652b7')))
        p.drawEllipse(QPointF(),r*.54,r*.54)
        p.restore()
        p.rotate(13+self.can_phase)
        image(p,QRectF(-r*.448,-r*1.12,r*.896,r*2.24),self.can)
        p.restore()
        timebox=QRectF(self.wave.x(),self.wave.y()+self.wave.height()-2,self.wave.width(),16)
        pos=self.wave.value()*self.length/10000
        def fmt(t):
            m,s=divmod(int(max(0,t)),60)
            return f'{m}:{s:02d}'
        text(p,timebox,fmt(pos),11,LAV)
        text(p,timebox,'−'+fmt(self.length-pos),11,LAV,500,RIGHT)


class Entry(QPlainTextEdit):
    def keyPressEvent(self,event):
        if event.key() in (Qt.Key.Key_Return,Qt.Key.Key_Enter) and not event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
            self.submit()
            return
        super().keyPressEvent(event)


class Jarvis(QWidget):
    def __init__(self,api):
        super().__init__()
        self.api=api
        self.pix=QPixmap(api.asset('media-reactor.png'))
        self.recorder=None
        self.audio=None
        self.setStyleSheet(STYLE)
        self.core=Control(self,'core','Open chat',self.open_chat)
        self.talk=Control(self,'talk','Press to talk',self.listen)
        self.talk.setToolTip('Local dictation · Review your words before sending')
        self.order=Order(self,'launchers',('claude','codex'))
        self.order.add('claude','Open Claude Code',lambda:self.launch('claude'))
        self.order.add('codex','Open Codex',lambda:self.launch('codex'))
        self.timer=QTimer(self)
        self.timer.timeout.connect(self.core.update)
        self.chat=QWidget(self)
        self.chat.setObjectName('jarvisChat')
        self.chat.setStyleSheet('#jarvisChat{background:#191625;border-radius:12px;}')
        box=QVBoxLayout(self.chat)
        box.setContentsMargins(7,7,7,7)
        box.setSpacing(5)
        row=QHBoxLayout()
        self.engine=QLabel()
        self.engine.setStyleSheet('color:#dfc9ff;font-weight:600;font-size:12px;')
        row.addWidget(self.engine,1)
        row.addWidget(btn('New chat',self.new_chat))
        row.addWidget(btn('Back',self.close_chat))
        box.addLayout(row)
        self.log=QTextBrowser()
        self.log.setOpenExternalLinks(False)
        self.log.setOpenLinks(False)
        self.log.setMinimumSize(0,0)
        self.log.setStyleSheet('background:#211b32;color:#f8f4ff;border:none;border-radius:9px;padding:5px;font-size:13px')
        self.log.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.log.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        box.addWidget(self.log,1)
        row=QHBoxLayout()
        self.entry=Entry()
        self.entry.setPlaceholderText('Ask J.A.R.V.I.S…')
        self.entry.setAccessibleName('Message')
        self.entry.setStyleSheet('background:#30273e;border:1px solid #644889;border-radius:9px;padding:3px;color:white')
        self.entry.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.entry.submit=self.send
        self.entry.setMinimumWidth(0)
        self.send_button=btn('Send',self.send,True)
        self.send_button.setFixedSize(55,32)
        row.addWidget(self.entry,1)
        row.addWidget(self.send_button)
        box.addLayout(row)
        self.chat.hide()
        self.turn=0
        self.provider=None
        self.api.changed.connect(self.preferences)
        self.preferences()

    def launch(self,provider):
        button=self.order.controls[provider]
        button.setEnabled(False)
        def done(value,error):
            if sip.isdeleted(self):return
            button.setEnabled(True)
            self.api.toast(error or value or 'Opened')
        self.api.rpc('assistant',{'provider':provider},done)

    def preferences(self,key=None):
        if key not in (None,'assistant','motion'):return
        provider='claude' if self.api.get('assistant','Codex') in ('Claude Code','claude') else 'codex'
        if self.provider!=provider:
            self.provider=provider
            self.new_chat()
        self.motion=self.api.get('motion',True) not in (False,'Reduced','reduced')
        self.sync_timer()
        self.update()

    def sync_timer(self):
        if self.isVisible() and self.chat.isHidden() and self.motion:self.timer.start(50)
        else:self.timer.stop()

    def showEvent(self,e):
        self.sync_timer()

    def hideEvent(self,e):
        self.timer.stop()
        self.stop_voice()

    def open_chat(self):
        if self.recorder:self.stop_voice()
        self.chat.show()
        self.chat.raise_()
        self.sync_timer()
        self.entry.setFocus()

    def close_chat(self):
        self.stop_voice()
        self.chat.hide()
        self.sync_timer()
        self.core.setFocus()

    def listen(self):
        import backend
        if self.recorder:
            self.stop_voice()
            return
        if backend.DEV:
            self.api.toast('Microphone access is off in test mode.')
            return
        if any(d.isVisible() for d in self.findChildren(QDialog,'voiceConfirmation')):return
        record=shutil.which('arecord')
        decode=shutil.which('whisper-cli')
        model=Path.home()/'.local/share/ion/voice-model.bin'
        if not record or not decode or not model.is_file():
            self.open_chat()
            self.api.toast('No local dictation configured. Type in chat instead.')
            self.entry.setToolTip('Offline dictation needs arecord, whisper-cli and a local voice model.')
            return
        # Only start a bounded local recording after an explicit choice. No automatic send.
        dialog=QDialog(self)
        dialog.setObjectName('voiceConfirmation')
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dialog.setWindowTitle('Local dictation')
        dialog.setStyleSheet('QDialog{background:#201a31;}'+STYLE)
        box=QVBoxLayout(dialog)
        note=QLabel('Record up to 10 seconds on this laptop. Review the text in chat before sending it. Temporary audio is deleted when finished or cancelled.')
        note.setWordWrap(True)
        note.setMaximumWidth(320)
        box.addWidget(note)
        box.addWidget(btn('Record 10 seconds',dialog.accept,True))
        box.addWidget(btn('Cancel',dialog.reject))
        def start():
            if not self.isVisible() or self.recorder:return
            self.audio=QTemporaryDir()
            if not self.audio.isValid():
                self.api.toast('No temporary storage available.')
                self.audio=None
                return
            path=self.audio.filePath('voice.wav')
            self.voice_step(record,['-q','-t','wav','-r','16000','-c','1','-f','S16_LE','-d','10',path],
                            'Listening…',15000,
                            lambda unused:self.voice_step(decode,['-m',str(model),'-np','-nt','-f',path],
                                                          'Transcribing…',60000,self.transcribed))
        dialog.accepted.connect(start)
        dialog.open()

    def voice_step(self,app,args,label,timeout,callback):
        proc=QProcess(self)
        self.recorder=proc
        self.talk.setText('Cancel')
        self.talk.setAccessibleName('Cancel dictation')
        self.voice_label=label
        self.update()
        def fail(*_):
            if sip.isdeleted(self) or proc is not self.recorder:return
            self.stop_voice()
            self.api.toast('Dictation stopped. Check microphone access and the local model.')
        def done(code,status):
            if sip.isdeleted(self) or proc is not self.recorder:return
            if status!=QProcess.ExitStatus.NormalExit or code:
                fail()
                return
            self.recorder=None
            value=bytes(proc.readAllStandardOutput()).decode('utf8','replace').strip()
            proc.deleteLater()
            callback(value)
        proc.finished.connect(done)
        proc.errorOccurred.connect(fail)
        timer=QTimer(proc)
        timer.setSingleShot(True)
        timer.timeout.connect(fail)
        timer.start(timeout)
        proc.start(app,args)

    def transcribed(self,words):
        self.stop_voice()
        self.open_chat()
        if words:
            self.entry.moveCursor(QTextCursor.MoveOperation.End)
            self.entry.insertPlainText((' ' if self.entry.toPlainText() else '')+words)
        else:self.api.toast('No speech recognized.')

    def stop_voice(self):
        for dialog in self.findChildren(QDialog,'voiceConfirmation'):
            if dialog.isVisible():dialog.reject()
        proc,self.recorder=self.recorder,None
        if proc:
            if proc.state()!=QProcess.ProcessState.NotRunning:
                proc.kill()
                proc.waitForFinished(250)
            proc.deleteLater()
        if self.audio:
            self.audio.remove()
            self.audio=None
        self.talk.setText('Press to talk')
        self.talk.setAccessibleName('Press to talk')
        self.update()

    def append(self,s,mine=False):
        c=QTextCursor(self.log.document())
        c.movePosition(QTextCursor.MoveOperation.End)
        b=QTextBlockFormat()
        b.setAlignment(Qt.AlignmentFlag.AlignRight if mine else Qt.AlignmentFlag.AlignLeft)
        b.setBottomMargin(9)
        if not self.log.document().isEmpty():c.insertBlock(b)
        else:c.setBlockFormat(b)
        f=QTextCharFormat()
        f.setForeground(LAV if mine else WHITE)
        c.insertText(str(s),f)
        self.log.setTextCursor(c)
        self.log.ensureCursorVisible()

    def new_chat(self):
        self.stop_voice()
        self.turn+=1
        self.history=[]
        self.log.clear()
        self.entry.clear()
        self.reply='Tap the reactor to open chat'
        self.append('How can I help?')
        self.busy(False)

    def busy(self,state):
        self.waiting=state
        self.send_button.setEnabled(not state)
        self.engine.setText('Thinking…' if state else 'Claude Code' if self.provider=='claude' else 'Codex')
        self.update()

    def send(self):
        query=self.entry.toPlainText().strip()
        if self.waiting or not query:return
        if len(query)>5000:
            self.api.toast('Limit each message to 5,000 characters.')
            return
        self.entry.clear()
        self.append(query,True)
        self.busy(True)
        user={'role':'user','text':query}
        turn=self.turn
        def done(result,error):
            if sip.isdeleted(self) or turn!=self.turn:return
            self.busy(False)
            if error or not result:
                self.reply=error or 'No reply. Check the selected assistant and sign-in.'
                if not self.entry.toPlainText():self.entry.setPlainText(query)
            else:
                self.reply=str(result)
                self.history=(self.history+[user,{'role':'assistant','text':self.reply[:5000]}])[-12:]
            self.append(self.reply)
            self.update()
        self.api.rpc('chat',{'provider':self.provider,'messages':self.history+[user]},done)

    def arrange(self):
        w,h=self.width(),self.height()
        margin=min(22,max(6,h//35))
        bh=max(25,min(44,int(h*.12)))
        fw=min(385,w-2*margin)
        for i,key in enumerate(self.order.names):
            self.order.controls[key].setGeometry((w-fw)//2+((fw+6)//2)*i,h-margin-bh,(fw-6)//2,bh)
        tw=min(w-margin*2, max(162, min(224,w//2)))
        if h<162:
            end=h-2*margin-bh
            size=max(20,min(end-25,w//4))
            self.core.setGeometry(margin+5,(end+25-size)//2,size,size)
            offset=size+2*margin+8
            free=w-offset-margin
            tw=min(tw,free)
            y=(end+25-bh-24)//2
            self.talk.setGeometry(offset+(free-tw)//2,y,tw,bh+4)
            self.caption=QRectF(offset,y+bh+6,free,18)
        else:
            self.talk.setGeometry((w-tw)//2,h-2*margin-bh*2-4,tw,bh+4)
            cap_y=self.talk.y()-margin-18
            self.caption=QRectF(10,cap_y,w-20,18)
            start=margin+18
            size=max(12,min(cap_y-start-4,int(w*.65),int(h*.5),446))
            self.core.setGeometry((w-size)//2,start+(cap_y-start-size)//2,size,size)
        width=min(w-8,760)
        height=min(h-8,800)
        self.chat.setGeometry((w-width)//2,(h-height)//2,width,height)
        self.entry.setFixedHeight(max(34,min(56,h//7)))

    def resizeEvent(self,e):
        self.arrange()

    def reactor(self,p,size,hot):
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        radius=size/2
        p.translate(radius,radius)
        if hot:
            p.setBrush(QColor('#7f5aa8'))
            p.setPen(NO)
            p.drawEllipse(QPointF(),radius*.985,radius*.985)
        clip=QPainterPath()
        clip.addEllipse(QPointF(),radius*.88,radius*.88)
        p.save()
        p.setClipPath(clip)
        image(p,QRectF(-size*.444,-size*.444,size*.888,size*.888),self.pix)
        p.restore()
        p.setBrush(Qt.BrushStyle.NoBrush)
        for speed,ratio in [(12,.91),(-20,.98)]:
            gradient_ring=gradient(QConicalGradient(0,0,time.monotonic()*360/speed%360 if self.motion else 35),
                                   (0,CLEAR),(.18,'#ddcbff'),(.19,CLEAR),(.62,CLEAR),(.71,'#c197ff'),(.72,CLEAR),(1,CLEAR))
            p.setPen(QPen(gradient_ring,max(1,size*.009)))
            p.drawEllipse(QPointF(),radius*ratio,radius*ratio)

    def paintEvent(self,e):
        p=QPainter(self)
        w,h=self.width(),self.height()
        p.fillRect(self.rect(),gradient(QRadialGradient(w*.5,h*.38,max(w,h)*.61),(0,'#412a60'),(.55,'#241c35'),(1,'#15131f')))
        size=11 if h<280 else 13
        line=QRectF(13,4,w-26,22)
        text(p,line,'J.A.R.V.I.S',size,LAV,600)
        state=self.voice_label.upper() if self.recorder else 'THINKING' if self.waiting else 'READY'
        text(p,line,state,size,LAV,600,RIGHT)
        text(p,self.caption,' '.join(self.reply.split()),size,QColor('#d5c7ed'),500,CENTER)


def create(name,api):
    return Spotify(api) if name=='Spotify' else Jarvis(api)

