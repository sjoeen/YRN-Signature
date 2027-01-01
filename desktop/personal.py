"""Ion personal widgets. Native Qt controls and hand-painted Horizon artwork."""
from datetime import date, datetime, timedelta
import math
import re
import uuid
from urllib.parse import quote, urlsplit

from PyQt6.QtCore import Qt, QRectF, QPointF, QTimer, QDate, QTime, QSize, QMimeData, QUrl
from PyQt6.QtGui import (QPainter, QPen, QColor, QBrush, QPixmap, QIcon, QPolygonF,
                         QLinearGradient, QRadialGradient, QPainterPath, QDrag, QShortcut, QKeySequence)
from PyQt6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QGridLayout, QLabel, QPushButton,
                             QLineEdit, QPlainTextEdit, QComboBox, QScrollArea, QSizePolicy,
                             QDialog, QDateEdit, QTimeEdit, QCheckBox, QApplication, QLayout)

DEFAULT_SITES = [['GitHub','github.com'],['Claude','claude.ai'],['YouTube','www.youtube.com'],
                 ['Outlook','outlook.office.com'],['Spotify','open.spotify.com'],['Drive','drive.google.com']]
ENGINES = {'Brave':'https://search.brave.com/search?q=', 'Google':'https://www.google.com/search?q=',
           'DuckDuckGo':'https://duckduckgo.com/?q='}
BROWSERS = ('System default','Firefox','Chrome','Brave','Chromium','Vivaldi','Zen','Edge','Opera','LibreWolf')
_URI = re.compile(r'https?//|[a-z][a-z0-9+.-]*\s*(?:[:;]\s*//|:[/\\?#])|'
                  r'(?:https?|file|ftps?|sftp|ssh|mailto|tel|sms|geo|javascript|data|blob|'
                  r'about|brave|chrome|view-source|urn|magnet|spotify):', re.I)
NOTE_COLORS = ['#d7c2ff','#c6ccfa','#edd0eb','#bcb1ea','#d9d3ed']
KINDS = {'Personal':'#c6aaff','Study':'#90e1cc','Projects':'#ffcc99'}
LAV, FG, DIM, DARK = '#d1baff','#f7f5ff','#b9b1ce','#241936'
ALIGN, KEY, POLICY = Qt.AlignmentFlag, Qt.Key, QSizePolicy.Policy
NO = Qt.ScrollBarPolicy.ScrollBarAlwaysOff


def layout(parent=None, horizontal=False, pad=0, gap=6):
    box = (QHBoxLayout if horizontal else QVBoxLayout)(parent)
    box.setContentsMargins(pad,pad,pad,pad)
    box.setSpacing(gap)
    return box


def row(parent, gap=6):
    line = layout(horizontal=True,gap=gap)
    parent.addLayout(line)
    return line


def label(s, px=12, color=FG, bold=False):
    w = QLabel(str(s))
    w.setTextFormat(Qt.TextFormat.PlainText)
    w.setStyleSheet(f'background:transparent;border:0;padding:0;font-size:{px}px;color:{color};font-weight:{600 if bold else 400};')
    w.setMinimumWidth(0)
    return w


def entry(placeholder):
    w = QLineEdit()
    w.setPlaceholderText(placeholder)
    w.setAccessibleName(placeholder)
    w.setClearButtonEnabled(True)
    w.setMinimumWidth(0)
    w.setSizePolicy(POLICY.Ignored,POLICY.Fixed)
    w.setFixedHeight(33)
    return w


def key(parent, keyseq, cb):
    shortcut=QShortcut(QKeySequence(keyseq),parent)
    shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
    shortcut.activated.connect(cb)
    return shortcut


class Button(QPushButton):
    """Draggable buttons use an instance-specific format. No external drops."""
    def __init__(self, text, action, tip='', primary=False, h=30, w=0):
        super().__init__(text)
        self.setAutoDefault(False)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(tip or text)
        self.setAccessibleName(tip or text)
        self.setProperty('accent', primary)
        if h: self.setFixedHeight(h)
        if w: self.setFixedWidth(w)
        self.clicked.connect(lambda _=False: action())
        self.press=None
        self.canDrag=False
        self.arrows=None
        self.hasdots=False

    def moveable(self, owner, ident, callback, arrows=None, drag=True):
        self.mime='application/x-ion-'+str(id(owner))
        self.ident=str(ident)
        self.dropAction=callback
        self.canDrag=drag
        self.arrows=arrows
        self.setAcceptDrops(True)
        return self

    def mousePressEvent(self,e):
        if e.button()==Qt.MouseButton.LeftButton: self.press=e.position()
        super().mousePressEvent(e)

    def mouseReleaseEvent(self,e):
        self.press=None
        super().mouseReleaseEvent(e)

    def mouseMoveEvent(self,e):
        if self.canDrag and self.press is not None and e.buttons() & Qt.MouseButton.LeftButton and (
                e.position()-self.press).manhattanLength() > QApplication.startDragDistance():
            self.press=None
            self.setDown(False)
            mime=QMimeData()
            mime.setData(self.mime,self.ident.encode())
            drag=QDrag(self)
            drag.setMimeData(mime)
            art=self.grab()
            drag.setPixmap(art if art.width()<250 else art.scaledToWidth(250,Qt.TransformationMode.SmoothTransformation))
            drag.exec(Qt.DropAction.MoveAction)
            return
        super().mouseMoveEvent(e)

    def dragEnterEvent(self,e):
        if e.mimeData().hasFormat(self.mime):
            e.acceptProposedAction()
            self.setDown(True)

    def dragLeaveEvent(self,e):
        self.setDown(False)

    def dropEvent(self,e):
        self.setDown(False)
        if e.mimeData().hasFormat(self.mime):
            value=bytes(e.mimeData().data(self.mime)).decode()
            e.acceptProposedAction()
            self.dropAction(value)

    def keyPressEvent(self,e):
        if e.key() in (KEY.Key_Enter,KEY.Key_Return):
            self.click()
        elif self.arrows and e.key() in (KEY.Key_Down,KEY.Key_Up,KEY.Key_Right,KEY.Key_Left,KEY.Key_Home,KEY.Key_End) and (
                e.modifiers() & Qt.KeyboardModifier.ControlModifier or self.property('grip')):
            self.arrows(e.key())
        else:
            super().keyPressEvent(e)

    def paintEvent(self,e):
        super().paintEvent(e)
        if self.hasdots:
            p=QPainter(self)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setPen(Qt.PenStyle.NoPen)
            for i,tone in enumerate(self.hasdots):
                p.setBrush(QColor(tone))
                p.drawEllipse(QPointF(self.width()/2+(i-(len(self.hasdots)-1)/2)*6,self.height()-6),2,2)


STYLE = """
QLabel{background:transparent;color:#f7f5ff;border:none;padding:0;}
QScrollArea,QWidget#paper,QWidget#paperViewport{border:none;padding:0;background:transparent;}
QLineEdit,QPlainTextEdit,QComboBox,QDateEdit,QTimeEdit{background:#252130;color:#faf6ff;border:1px solid #403750;border-radius:10px;padding:5px 8px;font-size:13px;selection-background-color:#704da0;}
QLineEdit:focus,QPlainTextEdit:focus,QComboBox:focus,QDateEdit:focus,QTimeEdit:focus{border-color:#c4a4f2;}
QPushButton{background:#242132;color:#eeeaff;border:1px solid transparent;border-radius:8px;padding:0 8px;font-size:12px;min-width:0;}
QPushButton:hover{background:#3f3852;color:white;} QPushButton:focus{border-color:#b8a3ed;}
QPushButton:checked{background:#493961;color:white;}
QPushButton[accent=true]{background:#d1baff;color:#231936;font-weight:600;}
QPushButton[accent=true]:hover{background:#e3d5ff;}
QPushButton[accent=true]:focus{border-color:#8065ae;}
QPushButton:pressed{background:#714fa4;}
QDialog{background:#201d2e;color:#f7f5ff;}
QCheckBox{color:#eadfff;background:transparent;}
QComboBox QAbstractItemView{background:#242133;color:white;selection-background-color:#59417a;}
"""


def scroll(parent):
    area = QScrollArea()
    area.setWidgetResizable(True)
    area.setVerticalScrollBarPolicy(NO)
    area.setHorizontalScrollBarPolicy(NO)
    area.viewport().setObjectName('paperViewport')
    area.setMinimumSize(0,0)
    area.setSizePolicy(POLICY.Ignored,POLICY.Ignored)
    area.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
    parent.addWidget(area,1)
    return area


def paper(area):
    y=area.verticalScrollBar().value()
    old=area.takeWidget()
    if old:
        old.hide()
        old.deleteLater()
    body=QWidget()
    body.setObjectName('paper')
    area.setWidget(body)
    box=layout(body,gap=7)
    box.setAlignment(ALIGN.AlignTop)
    box.setSizeConstraint(QLayout.SizeConstraint.SetMinAndMaxSize)
    body.setProperty('scrollRestore',y)
    return box


def finish(area):
    body=area.widget()
    body.adjustSize()
    area.verticalScrollBar().setValue(body.property('scrollRestore') or 0)


def dialog(parent,title,width=396,height=270):
    d=QDialog(parent)
    d.setWindowTitle(title)
    d.setStyleSheet(STYLE)
    d.resize(width,height)
    d.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
    d.setWindowModality(Qt.WindowModality.WindowModal)
    return d,layout(d,pad=16,gap=10)


def slideIndex(current,n,k):
    if k==KEY.Key_Home: return 0
    if k==KEY.Key_End: return n-1
    return max(0,min(n-1,current+(-1 if k in (KEY.Key_Up,KEY.Key_Left) else 1)))


def uid():
    return uuid.uuid4().hex


def horizon():
    """Same mountain silhouettes, moon and seeded pine forest as the original."""
    canvas=QPixmap(2160,1215)
    p=QPainter(canvas)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.scale(1.5,1.5)
    p.setPen(Qt.PenStyle.NoPen)
    def poly(path,color=None):
        if color: p.setBrush(QColor(color))
        nums=[float(v) for v in path.split()]
        p.drawPolygon(QPolygonF([QPointF(x,y) for x,y in zip(nums[::2],nums[1::2])]))
    seed=85
    def rnd():
        nonlocal seed
        seed=seed*16807%2147483647
        return seed/2147483647
    sky=QLinearGradient(0,0,0,810)
    for x,c in [(0,'#181731'),(.54,'#735398'),(.73,'#c597cd'),(1,'#504072')]:
        sky.setColorAt(x,QColor(c))
    p.fillRect(0,0,1440,810,sky)
    for _ in range(330):
        x,y,r=rnd()*1440,rnd()*437,rnd()+.3
        p.setBrush(QColor(255,255,255,int(255*rnd())))
        p.drawEllipse(QPointF(x,y),r,r)
    poly('0 389 118 358 286 451 410 392 524 467 653 439 884 502 994 422 1076 442 1231 350 1308 367 1440 287 1440 660 0 660','#8d6cae')
    poly('0 444 120 469 179 440 215 454 351 353 546 480 614 461 719 531 806 518 910 552 1010 480 1040 490 1214 365 1440 501 1440 640 0 640','#664e90')
    poly('1080 461 1214 365 1334 437 1240 398 1254 421 1208 395 1165 447 1181 409','#bd9fd0')
    poly('270 414 351 353 426 403 365 375 376 399 344 375')
    poly('0 298 120 380 260 454 353 466 452 496 532 531 693 549 805 576 1040 550 1160 482 1280 452 1440 383 1440 623 0 623','#493d76')
    lake=QLinearGradient(0,583,0,810)
    lake.setColorAt(0,QColor('#8a70b2'));lake.setColorAt(1,QColor('#171630'))
    p.fillRect(0,583,1440,227,lake)
    for _ in range(160):
        rect=QRectF(140+1120*rnd(),583+190*rnd(),2+90*rnd(),1.4)
        p.fillRect(rect,QColor(226,205,255,int(61*rnd())))
    for layer,(n,base,slope,end,color) in enumerate([(630,425,.28,610,'#39335f'),(565,543,.27,751,'#272443'),(610,640,.32,865,'#141429')]):
        for flip in (0,1):
            p.save()
            if flip: p.translate(1440,0);p.scale(-1,1)
            p.setBrush(QColor(color))
            pts=[QPointF(0,810)]
            for x in range(0,n,4):
                y=base+x*slope+math.sin(x*.02+flip)*18+math.cos(x*.012)*12+flip*19
                pts.append(QPointF(x,y))
                h=(layer+1)*(8+24*rnd())*(1-x/n)+3
                if layer==2 and x<140 and rnd()<.055:h*=2.4
                p.save();p.translate(x,y);p.scale(h/100,h/100)
                poly('0 -100 -10 -66 -5 -68 -16 -44 -8 -48 -23 -18 -11 -22 -25 6 25 6 11 -22 23 -18 8 -48 16 -44 5 -68 10 -66')
                p.restore()
            p.drawPolygon(QPolygonF(pts+[QPointF(n+120,end),QPointF(n+90,810)]))
            p.restore()
    p.end()
    return canvas


def icon(kind,color=LAV):
    pm=QPixmap(48,48);pm.fill(Qt.GlobalColor.transparent)
    p=QPainter(pm);p.scale(2,2)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(QPen(QColor(color),1.7,Qt.PenStyle.SolidLine,Qt.PenCapStyle.RoundCap,Qt.PenJoinStyle.RoundJoin))
    def line(*coords):
        p.drawPolyline(QPolygonF([QPointF(x,y) for x,y in zip(coords[::2],coords[1::2])]))
    if kind=='GitHub':
        for x,y in [(6,5),(6,19),(18,5)]:p.drawEllipse(QPointF(x,y),3,3)
        line(6,8,6,16);line(6,12,13,12,17,10,18,8)
    elif kind=='Claude':line(4,4,20,4,20,17,10,17,5,21,5,17,4,17,4,4);line(8,9,16,9);line(8,13,13,13)
    elif kind=='YouTube':p.drawRect(3,5,18,14);line(10,9,15,12,10,15,10,9)
    elif kind=='Outlook':p.drawRect(2,5,20,14);line(2,5,12,13,22,5)
    elif kind=='Spotify':
        for x,y in [(3,7),(4,12),(6,17)]:
            c=QPainterPath(QPointF(x,y));c.quadTo(12,y-4,24-x,y+1);p.drawPath(c)
    elif kind=='Drive':line(9,4,15,4,22,16,19,21,5,21,2,16,9,4,16,16);line(15,4,5,21);line(2,16,22,16)
    elif kind=='Horizon':p.drawArc(5,5,14,14,0,2880);line(2,15,22,15);line(4,19,20,19);line(12,2,12,4)
    elif kind=='Downloads':line(12,3,12,16);line(7,11,12,16,17,11);line(3,16,3,21,21,21,21,16)
    elif kind=='Search':p.drawEllipse(QPointF(10,10),7,7);line(15,15,21,21)
    elif kind=='Recent':p.drawRoundedRect(QRectF(3,6,15,15),3,3);line(7,3,19,3,21,5,21,17)
    elif kind=='Go':line(4,12,20,12);line(14,6,20,12,14,18)
    elif kind=='Pin':line(6,3,18,3,15,6,15,11,19,15,5,15,9,11,9,6,6,3);line(12,15,12,22)
    p.end()
    return QIcon(pm)


class Browser(QWidget):
    def minimumSizeHint(self):
        return QSize(180,108)

    def __init__(self,api,*,default_app='System default'):
        super().__init__()
        self.api=api
        self.default_app=default_app
        self.setStyleSheet(STYLE)
        self.setMinimumSize(0,0)
        self.sky=horizon()
        self.visits=[s for s in api.get('horizon.visits',[]) if self.valid(s)][:18]
        self.prefs={}
        self.top=layout(self,pad=10,gap=0)
        self.top.setSizeConstraint(QLayout.SizeConstraint.SetNoConstraint)
        bar=row(self.top,5)
        sun=label('')
        sun.setPixmap(icon('Horizon').pixmap(19,19));bar.addWidget(sun)
        bar.addWidget(label('H O R I Z O N',10,FG,True),1)
        self.recent=Button('',self.history,'Recent sites',h=34)
        self.dl=Button('',lambda:api.launch('Downloads'),'Downloads',h=34)
        for b,pic in [(self.recent,'Recent'),(self.dl,'Downloads')]:
            b.setIcon(icon(pic,FG))
            b.setStyleSheet('QPushButton{background:rgba(34,28,52,175);border:1px solid #39324d;border-radius:10px;padding:0 7px;}QPushButton:hover,QPushButton:focus{background:#584473;}')
            bar.addWidget(b)
        self.top.addStretch()
        self.center=QWidget();self.center.setStyleSheet('QWidget#horizon{background:transparent;}')
        self.center.setObjectName('horizon')
        self.top.addWidget(self.center,0,ALIGN.AlignHCenter)
        stack=layout(self.center,gap=0)
        self.clock=label('');self.day=label('',11,'#ece2ff')
        for t in [self.clock,self.day]:
            stack.addWidget(t,0,ALIGN.AlignCenter)
        self.day.setContentsMargins(0,0,0,13)
        self.search=QWidget()
        self.search.setObjectName('query')
        self.search.setStyleSheet("""
          QWidget#query{border-radius:13px;background:rgba(25,22,40,244);}
          QLineEdit{border:none;background:transparent;padding:0 4px;}
          QLineEdit:focus{background:#27213a;}
          QComboBox{border:none;border-radius:8px;background:#332a47;padding:2px 4px;font-size:12px;}
          QPushButton{padding:0;}
        """)
        tools=layout(self.search,True,5,4)
        self.engine=QComboBox()
        self.engine.setAccessibleName('Search provider')
        self.engine.addItems(list(ENGINES))
        self.engine.activated.connect(lambda: self.setting('engine',self.engine.currentText()))
        tools.addWidget(self.engine)
        self.q=entry('Search or enter a URL')
        self.attach_suggestions(self.q,api,lambda url:self.visit(url),self.search)
        self.q.returnPressed.connect(self.submit)
        tools.addWidget(self.q,1)
        go=Button('',self.submit,'Search or open address',True,32,32)
        go.setIcon(icon('Go',DARK))
        tools.addWidget(go)
        stack.addWidget(self.search)
        self.quick=row(stack,0)
        self.quick.setContentsMargins(0,10,0,6)
        self.resume=Button('',self.openLatest,'Resume last visit',h=24)
        stack.addWidget(self.resume,0,ALIGN.AlignCenter)
        self.top.addStretch()
        self.timer=QTimer(self);self.timer.timeout.connect(self.tick);self.timer.start(10000)
        self.tick()
        self.refresh()
        api.changed.connect(self.changed)
        self._slash=key(self,'/',self.focusQuery)
        self.q.installEventFilter(self)

    def eventFilter(self,w,e):
        if w is self.q and e.type() in (e.Type.FocusIn,e.Type.FocusOut):
            self._slash.setEnabled(e.type()==e.Type.FocusOut)
        return super().eventFilter(w,e)

    @staticmethod
    def attach_suggestions(field,api,navigate,anchor=None):
        from browser_suggestions import Suggestions
        field.suggestions=Suggestions(field,api,navigate,anchor)

    def focusQuery(self):
        self.q.suggestions.dismiss()
        self.q.setFocus()
        self.q.selectAll()

    def tick(self):
        now=datetime.now()
        self.clock.setText(now.strftime('%H:%M'))
        self.day.setText(f"{now:%A} {now.day} {now:%B}")

    def paintEvent(self,e):
        p=QPainter(self)
        if self.prefs.get('scene',True):
            scale=max(self.width()/self.sky.width(),self.height()/self.sky.height())
            w,h=self.width()/scale,self.height()/scale
            p.drawPixmap(QRectF(self.rect()),self.sky,QRectF((self.sky.width()-w)/2,(self.sky.height()-h)/2,w,h))
            # Keep the crescent within the visible sky, independent of the landscape crop.
            radius=min(self.width()*.081,self.height()*.062)
            cx=self.width()*(.78 if self.height()<self.width() else .80)
            cy=max(self.height()*.256,44+radius)
            if self.height()<198:
                cx=self.width()*.58
                cy=22
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            glow=QRadialGradient(cx,cy,3.7*radius)
            glow.setColorAt(0,QColor(239,212,255,121))
            glow.setColorAt(1,QColor(229,170,255,0))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QBrush(glow))
            p.drawEllipse(QPointF(cx,cy),3.7*radius,3.7*radius)
            moon,mask=QPainterPath(),QPainterPath()
            moon.addEllipse(QPointF(cx,cy),radius,radius)
            mask.addEllipse(QPointF(cx+.42*radius,cy-.24*radius),.92*radius,.92*radius)
            p.fillPath(moon.subtracted(mask),QColor('#f4e4ff'))
        else: p.fillRect(self.rect(),QColor('#161620'))

    def setting(self,k,v):
        self.prefs=dict(self.prefs,**{k:v})
        self.api.set('Browser',self.prefs.copy())
        self.refresh()

    def changed(self,k):
        if k=='Browser': self.refresh()
        if k=='horizon.visits':
            self.visits=[s for s in self.api.get(k,[]) if self.valid(s)][:18]
            self.sizeContents()

    def refresh(self):
        self.prefs=self.api.get('Browser',{}) or {}
        self.engine.setCurrentText(self.prefs.get('engine','Brave'))
        self.engine.setToolTip(self.engine.currentText())
        while self.quick.count():
            item=self.quick.takeAt(0)
            if item.widget():
                item.widget().hide()
                item.widget().deleteLater()
        self.sites=[list(s) for s in self.prefs.get('sites',DEFAULT_SITES) if isinstance(s,(list,tuple)) and len(s)==2
                    and all(isinstance(v,str) and v for v in s)][:6]
        self.buttons=[]
        for i,(name,url) in enumerate(self.sites):
            holder=QWidget()
            holder.setStyleSheet('background:transparent;')
            v=layout(holder,gap=4)
            b=Button('',lambda addr=url:self.visit(addr),f'{name} · Drag to reorder or press Ctrl + arrows',h=33,w=33)
            b.moveable(self,i,lambda src,idx=i:self.moveSite(int(src),idx),
                       lambda k,idx=i:self.moveSite(idx,slideIndex(idx,len(self.sites),k)))
            parsed=self.address(url)
            hostname=urlsplit(parsed).hostname if self.valid(parsed) else ''
            ident=next((nm for nm,host in DEFAULT_SITES if host==hostname),None)
            if ident:b.setIcon(icon(ident,'#e1d2ff'));b.setIconSize(QSize(18,18))
            else:b.setText(name[:1].upper())
            r={'Circle':16,'Square':5}.get(self.prefs.get('shape'),10)
            b.setStyleSheet('QPushButton{background:#29233f;color:white;padding:0;border-radius:%dpx;}QPushButton:hover,QPushButton:focus{background:#534275;border:1px solid #bda2e8;}'%r)
            title=label(name,10);title.setAlignment(ALIGN.AlignCenter)
            title.setSizePolicy(POLICY.Ignored,POLICY.Fixed)
            v.addWidget(b,0,ALIGN.AlignCenter)
            v.addWidget(title)
            self.buttons.append((b,title))
            self.quick.addWidget(holder,1)
        self.sizeContents()
        self.update()

    def sizeContents(self):
        w,h=self.width(),self.height()
        large=w>720 and h>510
        self.center.setFixedWidth(max(95,min(w-24,754 if large else 506)))
        self.engine.setFixedWidth(135 if large else 110 if w>=390 else max(72,int(w*.27)))
        self.q.setPlaceholderText('Search or URL' if w<340 else 'Search or enter a URL')
        self.dl.setText('Downloads' if large else '')
        self.recent.setText(str(len(self.visits))+(' recent' if large else ''))
        for button in (self.recent,self.dl):button.setFixedHeight(28 if h<240 else 34)
        size=max(28,min(128,int(.088*w))) if large else max(24,min(64,int(h*.13)))
        self.clock.setStyleSheet('background:transparent;color:white;font-size:%dpx;font-weight:400;border:none;'%size)
        self.clock.setVisible(h>=190 and self.prefs.get('clock',True))
        self.day.setVisible(h>=240 and self.prefs.get('clock',True))
        for b,title in self.buttons:
            side=28 if h<230 or w<330 else 46 if large else 33
            b.setFixedSize(side,side)
            title.setVisible(h>=(270 if self.visits else 235) and self.prefs.get('labels',True))
            title.setText(title.fontMetrics().elidedText(b.toolTip().split(' · ')[0],Qt.TextElideMode.ElideRight,max(20,self.center.width()//max(1,len(self.buttons))-4)))
        self.quick.setContentsMargins(0,5 if h<240 else 14,0,2 if h<240 else 10)
        self.resume.setVisible(bool(self.visits) and self.prefs.get('resume',True) and h>=155)
        if self.visits:
            name=urlsplit(self.visits[0]).hostname or ''
            self.resume.setText(self.resume.fontMetrics().elidedText('Resume  ·  '+name+' ↗',Qt.TextElideMode.ElideMiddle,max(w-70,55)))

    def resizeEvent(self,e):
        super().resizeEvent(e)
        self.sizeContents()

    def moveSite(self,i,j):
        if not (0<=i<len(self.sites) and 0<=j<len(self.sites)) or i==j:return
        sites=list(self.sites)
        sites.insert(j,sites.pop(i))
        self.setting('sites',sites)
        self.buttons[j][0].setFocus()

    @staticmethod
    def address(text):
        # A redirect target in the query is not the address's own scheme.
        return text if _URI.match(text) else 'https://'+text

    @staticmethod
    def valid(url):
        if not isinstance(url,str) or not url.isprintable() or url!=url.strip():return False
        try:
            u=urlsplit(url)
            _=u.port  # Reject malformed or out-of-range ports before navigation.
            return bool(u.scheme in ('http','https') and u.hostname and u.username is None
                        and '\\' not in u.netloc and not any(c.isspace() for c in u.netloc)
                        and QUrl(url).isValid())
        except ValueError:
            return False

    @staticmethod
    def _bare_address(authority,suffix):
        """Recognize an address without a scheme, before validating its URL."""
        has_path=suffix.startswith(('/', '\\')) or (len(suffix)>1 and not suffix[1].isspace())
        # An assignment after a URL delimiter distinguishes a LAN link
        # from prose such as 'AC/DC' and 'weather? city=Oslo'.
        host,colon,port=authority.partition(':')
        host=host.strip()
        if not any(c.isspace() for c in host):
            if re.search(r'[?#&][^\s=/?#&]+=',suffix):return True
        # A lone email can be a search. A path or server port makes this
        # an address even with a stray space next to the password or host.
        if '@' in authority:
            login,_,server=authority.rpartition('@')
            if has_path or ':' in server:
                return not any(c.isspace() for c in login.partition(':')[0].strip())
            return ':' in authority and not any(c.isspace() for c in authority)
        if authority.endswith(' ') and suffix.startswith('/ '):return False
        # Keep incomplete IPv6 literals and private URI paths out of search.
        if authority.startswith('[') and ':' in authority:return True
        if has_path and authority.count(':')>1 and re.fullmatch(r'[a-f0-9:.]+',authority,re.I):return True
        parts=host.split()
        if len(parts)>1:
            # Treat a space by a domain separator as a typo only if that
            # accounts for *all* spaces. "How to edit .git/config" is prose.
            if re.search(r"(?<=\w)['’](?=\w)",host):return False
            dots='.\u3002\uff0e\uff61'
            return has_path and all(a[-1] in dots or b[0] in dots for a,b in zip(parts,parts[1:]))
        if any(c.isspace() for c in port) and not port.strip().isdecimal():
            # Keep a mistyped port on a local link private, but still
            # accept a search such as 'node.js: fs/promises'.
            if not has_path:return False
            if host.casefold().removesuffix('.')=='localhost' or port.lstrip()[:1].isdecimal():return True
            return '.' in host and (not port[0].isspace() or host.replace('.','').isdecimal()
                                    or host.casefold().startswith('www.') or host.count('.')>1)
        # A clock time like 12:30 is a search. Require a letter in a LAN name.
        if colon and has_path and re.fullmatch(r'[a-z][a-z0-9+.-]*',host,re.I):return True
        if port.isdecimal() and re.fullmatch(r'(?=[\w-]*[a-z])[\w-]+',host,re.I):return True
        if host.casefold().removesuffix('.')=='localhost':return True
        # QUrl handles IDNs, encoded dots and the optional DNS root dot.
        # Check for a separator first because Qt expands integers to IPv4.
        if not re.search(r'[.\u3002\uff0e\uff61]|%2e',host,re.I):return False
        return bool(has_path or colon or '.' in QUrl('https://'+host).host().removesuffix('.'))

    @staticmethod
    def _search_topic(text):
        # A label like "Spotify:" or "HTTP:" can introduce a question.
        # Require a space after the colon and words, not an opaque URI.
        label,_,phrase=text.partition(':')
        label=label.casefold()
        if label not in ('http','https','javascript','data','spotify','chrome','brave'):return False
        if not phrase[:1].isspace():return False
        from unicodedata import normalize
        phrase=normalize('NFKC',phrase.lstrip()).lstrip('¿¡')
        phrase=re.sub(r"(?<=\w)['’](?=\w)",'',phrase)
        if label in ('http','https') and re.fullmatch(r'[1-5]\d\d',phrase):return True
        if re.fullmatch(r'[^\W\d_][\w?!-]*',phrase):return True
        words=phrase.split()
        if not re.match(r'\w',phrase) or not any(re.search(r'\w',w) for w in words[1:]):return False
        # Allow punctuation and compounds such as Play/Pause. Keep URI
        # payloads, credentials, script expressions and data URLs private.
        if re.search(r'[@\\=:<>]|//|%[\da-fA-F]{2}|\S#|#(?!\d+\b)|\?\S|(?:^|\s)[.~]*/\S',phrase):return False
        # Even a single-label host can be the target of a local HTTP link.
        if '/' in words[0] and (label in ('http','https','data') or words[0].count('/')>1):return False
        if label=='javascript':
            # A spaced invocation or property access can be a script too.
            target=r'[\w$]+(?:\s*\.\s*[\w$]+)*'
            if re.fullmatch(target,phrase) or re.match(target+r'\s*\((?!\))',phrase):return False
            if re.match(r'void\s|new\s+[\w$.]+\s*\(',phrase):return False
            if re.search(r"['\"`;+*{}|\[\]]|&&|\w\((?!\))",phrase):return False
        host,slash,path=phrase.partition('/')
        return not slash or not Browser._bare_address(host,slash+path)

    @staticmethod
    def submit_input(api,text,navigate):
        """Resolve Horizon and address bar input without searching rejected addresses."""
        text=text.strip()
        if not text:return
        # Pasting can include controls or split a surrogate at the editor's
        # UTF-16 length limit. Never quote or transmit that incomplete input.
        if re.search(r'[\x00-\x1f\x7f-\x9f\ud800-\udfff]',text):
            api.toast('Check the pasted text for unexpected characters.')
            return
        # Only text before the path, query or fragment can contain credentials
        # or a port. A link like host:8080?to=a@b has no user information.
        authority=re.split(r'[/\\#?]',text,maxsplit=1)[0]
        suffix=text[len(authority):]
        # Search operators take precedence over ambiguous forms like host:port.
        search=(re.match(r'(?:site|before|after|filetype|(?:all)?in(?:url|title|text)):',text,re.I) or
                Browser._search_topic(text))
        if (text.startswith(('/', '\\', './', '../', '~/')) or
                (not search and re.match(r'[^:\s@]+:(?:[^\s@][^@]*)?@',authority))):
            url=text
        elif not search and (_URI.match(text) or Browser._bare_address(authority,suffix)):
            url=Browser.address(text)
        else:
            engine=api.get('Browser',{}).get('engine','Brave')
            url=ENGINES.get(engine,ENGINES['Brave'])+quote(text,safe='')
        if not Browser.valid(url):
            api.toast('Use an HTTP or HTTPS address without a username or password.')
            return
        navigate(url)

    def submit(self):
        self.submit_input(self.api,self.q.text(),self.visit)

    def openLatest(self):
        if self.visits:self.visit(self.visits[0])

    def visit(self,url):
        url=self.address(url)
        if not self.valid(url):
            self.api.toast('Choose an HTTP or HTTPS website.')
            return
        def done(result,err):
            if err:self.api.toast(str(err));return
            self.visits=[url]+[x for x in self.visits if x!=url][:17]
            self.api.set('horizon.visits',list(self.visits))
            self.sizeContents()
        app=self.default_app
        self.api.rpc('web',{'url':url,'app':app if app in BROWSERS else 'System default'},done)

    def history(self):
        d,box=dialog(self,'Recent sites',440,380)
        box.addWidget(label('Recent sites',20,FG,True))
        box.addWidget(label('Links opened from Horizon on this device',12,DIM))
        area=scroll(box)
        footer=row(box)
        prior=[]
        def change(values):
            prior[:]=self.visits
            self.visits=values
            self.api.set('horizon.visits',list(values))
            self.sizeContents()
            draw()
        def undo():
            change(prior[:]);prior.clear();un.hide()
        def reopen(url):
            d.accept();self.visit(url)
        clear=Button('Clear history',lambda:change([]))
        un=Button('Undo',undo)
        footer.addWidget(clear);footer.addWidget(un);footer.addStretch();footer.addWidget(Button('Close',d.accept,primary=True))
        def draw():
            col=paper(area)
            for url in self.visits:
                line=row(col)
                b=Button(urlsplit(url).hostname,lambda u=url:reopen(u),url)
                b.setSizePolicy(POLICY.Ignored,POLICY.Fixed)
                line.addWidget(b,1)
                line.addWidget(Button('Dismiss',lambda u=url:change([x for x in self.visits if x!=u])))
            if not self.visits:col.addWidget(label('No recent sites yet.',13,DIM))
            clear.setVisible(bool(self.visits));un.setVisible(bool(prior))
            finish(area)
        draw()
        d.open()


class Collection(QWidget):
    def minimumSizeHint(self):
        return QSize(180,108)

    def __init__(self,api,storage,title):
        super().__init__()
        self.api,self.storage,self.kind=api,storage,title
        self.setMinimumSize(0,0)
        self.setStyleSheet(STYLE)
        self.base=layout(self,pad=12,gap=7)
        self.base.setSizeConstraint(QLayout.SizeConstraint.SetNoConstraint)
        self.head=row(self.base)
        self.title=label(title,19,FG,True)
        self.removed=None
        self.compact=None
        self.saving=False
        self.load()
        self.api.changed.connect(self.changed)

    def load(self):
        data=self.api.get(self.storage,[])
        if isinstance(data,dict):data=data.get('events',[])
        self.items=[dict(x) for x in data if isinstance(x,dict) and 'id' in x]

    def changed(self,k):
        if self.saving:return
        if k==self.storage:self.load();self.render()
        elif k==self.kind:self.render()

    def content(self):
        self.area=scroll(self.base)
        self.undoBtn=Button(self.kind.rstrip('s')+' removed  ·  Undo',self.undo,h=26)
        self.undoBtn.hide()
        self.base.addWidget(self.undoBtn,0,ALIGN.AlignCenter)
        key(self,'Ctrl+N',lambda:self.edit())
        self.render()

    def find(self,ident):
        return next((x for x in self.items if str(x['id'])==str(ident)),None)

    def save(self):
        output=[dict(x) for x in self.items]
        self.saving=True
        try:self.api.set(self.storage,dict(events=output,show=False) if self.kind=='Calendar' else output)
        finally:self.saving=False
        self.render()

    def delete(self,item):
        if item not in self.items:return
        self.removed=self.items.index(item),dict(item)
        self.items.remove(item)
        self.undoBtn.show()
        self.save()

    def undo(self):
        if not self.removed:return
        i,item=self.removed
        self.removed=None
        if not self.find(item['id']):self.items.insert(i,item)
        if self.kind=='Calendar':self.selected=date.fromisoformat(item['day'])
        self.undoBtn.hide()
        self.save()

    def resizeEvent(self,e):
        super().resizeEvent(e)
        if not hasattr(self,'area'):return
        w,h=self.width(),self.height()
        state=(w<360,w<310,w<470,w>=760,w>=850,w>=1350,h<225,h<300,h>500,h>550)
        if state==self.compact:return
        self.compact=state
        pad=7 if w<350 or h<225 else 12 if w<760 or h<=550 else 28
        self.base.setContentsMargins(pad,pad,pad,pad)
        self.base.setSpacing(5 if h<260 else 8)
        self.head.setSpacing(3 if w<360 else 6)
        self.add.setText('+' if w<360 else '+  '+{'Notes':'New','Calendar':'Event','Tasks':'New task'}[self.kind])
        self.add.setFixedHeight(28 if h<225 else 33)
        px=14 if w<360 else 17 if self.kind=='Calendar' else 19
        if w>=760 and h>550:px=28
        self.title.setStyleSheet(f'border:none;background:transparent;color:white;font-weight:600;font-size:{px}px;padding:0;')
        self.render()

    def paintEvent(self,e):
        p=QPainter(self)
        p.fillRect(self.rect(),QColor('#191722' if self.kind=='Notes' else '#161621'))
        if self.kind=='Notes':
            p.setPen(QColor(193,166,255,43))
            for y in range(8,self.height(),15):
                for x in range(8,self.width(),15):p.drawPoint(x,y)
        else:
            g=QRadialGradient(self.width()*.75,-28,self.width()*.54)
            g.setColorAt(0,QColor('#352744'));g.setColorAt(1,QColor(42,34,60,0))
            p.fillRect(self.rect(),g)

    def restoreFocus(self,ident):
        for b in self.area.findChildren(Button):
            if getattr(b,'ident',None)==str(ident):
                b.setFocus(); self.area.ensureWidgetVisible(b,3,3);break

    def edit(self,item=None,when=None):
        iscal=self.kind=='Calendar'
        title=('Edit ' if item else 'New ')+('event' if iscal else 'task')
        d,box=dialog(self,title,390,260)
        self.editor=d
        box.addWidget(label(title,20,FG,True))
        base=dict(item or {})
        name=entry('Event title' if iscal else 'Task title')
        name.setMaxLength(140 if iscal else 200)
        name.setText(base.get('name',''))
        box.addWidget(name)
        fields=row(box)
        day=base.get('day' if iscal else 'due',(when or (self.selected if iscal else date.today())).isoformat())
        dt=QDateEdit(QDate.fromString(day,'yyyy-MM-dd'))
        dt.setAccessibleName('Date' if iscal else 'Due date')
        dt.setCalendarPopup(True);dt.setDisplayFormat('ddd d MMM yyyy')
        fields.addWidget(label('Date' if iscal else 'Due',13,DIM))
        fields.addWidget(dt,1)
        select=QComboBox()
        choices=row(box)
        if iscal:
            tm=QTimeEdit(QTime.fromString(base.get('time','09:00'),'HH:mm'))
            tm.setAccessibleName('Time');tm.setDisplayFormat('HH:mm')
            fields.addWidget(tm)
            select.addItems(list(KINDS))
            select.setCurrentText(base.get('kind','Personal'))
            choices.addWidget(label('Calendar',13,DIM))
        else:
            select.addItems(['To do','Doing','Done'])
            select.setCurrentIndex(base.get('state',0))
            star=QCheckBox('Important')
            star.setChecked(base.get('star',False))
            choices.addWidget(star)
        select.setAccessibleName('Calendar' if iscal else 'Status')
        choices.addWidget(select,1)
        box.addStretch()
        actions=row(box)
        def commit():
            value=name.text().strip()
            if not value:
                name.setFocus();name.setPlaceholderText('Enter a title first');return
            current=self.find(base.get('id'))
            if item and current!=base:
                self.api.toast('This item changed. Your edit is saved as a copy.')
                current=None
            if current is None:
                current={'id':uid()};self.items.append(current)
            when=dt.date().toString('yyyy-MM-dd')
            current['name']=value
            if iscal:
                if current.get('day')!=when:current.pop('rank',None)
                current.update(day=when,time=tm.time().toString('HH:mm'),kind=select.currentText())
                self.selected=date.fromisoformat(when)
            else:current.update(due=when,star=star.isChecked(),state=select.currentIndex())
            d.accept();self.save()
        def remove():
            current=self.find(base.get('id'))
            if current==base:self.delete(current);d.accept()
            else:self.api.toast('This item changed. Reopen it before removing it.')
        if item:actions.addWidget(Button('Remove',remove))
        actions.addStretch()
        actions.addWidget(Button('Cancel',d.reject))
        actions.addWidget(Button('Save event' if iscal else 'Save task',commit,primary=True))
        name.returnPressed.connect(commit)
        key(d,'Ctrl+Return',commit)
        d.open();name.setFocus()


class NoteCard(Button):
    def __init__(self,owner,item):
        super().__init__('',lambda:owner.edit(item),item.get('name','')+' · Drag to reorder or press Ctrl + arrows',h=0)
        self.setSizePolicy(POLICY.Ignored,POLICY.Fixed)
        self.tone=NOTE_COLORS[item.get('color',0)%5]
        self.setStyleSheet('QPushButton{background:'+self.tone+';border:1px solid transparent;padding:0;border-radius:10px;}QPushButton:focus,QPushButton:hover{border-color:#fff;}QPushButton:pressed{background:#e8deff;}')
        self.moveable(owner,item['id'],lambda src:owner.reorder(src,item['id']),
                      lambda k:owner.reorder(item['id'],arrow=k))
        self.item=item
        self.prefs=owner.api.get('Notes',{})
        self.setFixedHeight(102 if owner.height()<320 else 136 if owner.width()<850 else 176)
        self.pin=Button('',lambda:owner.pin(item),'Unpin note' if item.get('pinned') else 'Pin note',h=26,w=26)
        self.pin.setParent(self)
        self.pin.setIcon(icon('Pin',DARK))
        self.pin.setStyleSheet('QPushButton{background:'+('rgba(50,20,88,45)' if item.get('pinned') else 'transparent')+';padding:0;border-radius:8px;}QPushButton:hover,QPushButton:focus{background:#ab91db;}')

    def resizeEvent(self,e):
        self.pin.move(self.width()-32,5)
        super().resizeEvent(e)

    def paintEvent(self,e):
        super().paintEvent(e)
        p=QPainter(self)
        p.setPen(QColor('#302344'))
        f=p.font();f.setPixelSize(14);f.setBold(True);p.setFont(f)
        if self.prefs.get('font') in ('Serif','Monospace'):
            f.setFamily('serif' if self.prefs['font']=='Serif' else 'monospace')
            p.setFont(f)
        title=self.item.get('name','').strip() or 'Untitled'
        p.drawText(12,23,p.fontMetrics().elidedText(title,Qt.TextElideMode.ElideRight,max(self.width()-49,1)))
        f.setBold(False);f.setPixelSize(12);p.setFont(f)
        body=self.item.get('body','').strip() or 'Write something…'
        p.save()
        p.setClipRect(12,32,self.width()-24,self.height()-59)
        p.drawText(QRectF(12,32,self.width()-24,self.height()-55),int(Qt.TextFlag.TextWrapAnywhere)|int(ALIGN.AlignTop),body[:600])
        p.restore()
        f.setPixelSize(10);p.setFont(f)
        t=datetime.fromtimestamp(self.item.get('date',0)/1000)
        if self.prefs.get('meta',True):p.drawText(12,self.height()-11,t.strftime('%H:%M' if t.date()==date.today() else '%d %b'))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(255,255,255,120))
        p.drawPolygon(QPolygonF([QPointF(self.width()-18,self.height()),QPointF(self.width()-18,self.height()-18),QPointF(self.width(),self.height()-18)]))


class Notes(Collection):
    def __init__(self,api):
        super().__init__(api,'ion.notebook','Notes')
        self.title.setText('Pinboard')
        self.head.addWidget(self.title,1)
        self.query=entry('Find notes')
        self.query.addAction(icon('Search',DIM),QLineEdit.ActionPosition.LeadingPosition)
        self.head.addWidget(self.query,1)
        self.add=Button('+  New',self.edit,'New note',True,33)
        self.head.addWidget(self.add)
        self.only=False
        nav=row(self.base,5)
        self.all=Button('All notes',lambda:self.choose(False),h=25)
        self.pins=Button('Pinned',lambda:self.choose(True),h=25)
        for b in (self.all,self.pins):
            b.setCheckable(True);b.setStyleSheet('QPushButton{border-radius:12px;}');nav.addWidget(b)
        nav.addStretch()
        self.count=label('',11,DIM);nav.addWidget(self.count)
        self.content()
        self.query.textChanged.connect(self.render)
        key(self,'Ctrl+F',self.query.setFocus)

    def choose(self,only):
        self.only=only;self.render()

    def pin(self,n):
        n['pinned']=not n.get('pinned',False)
        self.save()

    def reorder(self,src,dest=None,arrow=None):
        note=self.find(src)
        if note is None:return
        group=[i for i in self.visible if i.get('pinned')==note.get('pinned')]
        if note not in group:return
        other=self.find(dest)
        if arrow is not None:other=group[slideIndex(group.index(note),len(group),arrow)]
        if other not in group:
            self.api.toast('Pinned notes stay together.');return
        self.items.insert(self.items.index(other),self.items.pop(self.items.index(note)))
        for i,n in enumerate(self.items):n['rank']=i
        self.save();self.restoreFocus(src)

    def render(self):
        self.query.setMaximumWidth(340 if self.width()>760 else 230)
        self.query.setPlaceholderText('Find' if self.width()<330 else 'Find notes')
        self.all.setChecked(not self.only);self.pins.setChecked(self.only)
        box=paper(self.area)
        self.items.sort(key=lambda n:(not n.get('pinned',False),n.get('rank',-1),-n.get('date',0)))
        term=self.query.text().strip().casefold()
        self.visible=[n for n in self.items if (not self.only or n.get('pinned')) and term in (n.get('name','')+' '+n.get('body','')).casefold()]
        self.count.setText(str(len(self.visible))+(' note' if len(self.visible)==1 else ' notes'))
        if not self.visible:
            empty=label('No matching notes.' if term else 'Pin a note to keep it here.' if self.only else 'Create your first note.',13,'#e4ddfa')
            empty.setAlignment(ALIGN.AlignCenter);empty.setFixedHeight(39)
            box.addWidget(empty)
        else:
            grid=QGridLayout();grid.setSpacing(10);box.addLayout(grid)
            cols=1 if self.width()<360 else 2 if self.width()<850 else 3 if self.width()<1350 else 4
            for i in range(cols):grid.setColumnStretch(i,1)
            for i,n in enumerate(self.visible):grid.addWidget(NoteCard(self,n),i//cols,i%cols)
        finish(self.area)

    def edit(self,item=None):
        if item is None:self.query.clear()
        n=item or dict(id=uid(),name='',body='',pinned=self.only,color=len(self.items)%5)
        d,box=dialog(self,'Edit note' if item else 'New note',475,372)
        self.editor=d
        head=row(box)
        title=entry('Untitled');title.setText(n.get('name',''))
        head.addWidget(title,1)
        text=QPlainTextEdit(n.get('body',''));text.setPlaceholderText('Write something…')
        text.setAccessibleName('Note text')
        text.setVerticalScrollBarPolicy(NO)
        box.addWidget(text,1)
        foot=row(box,4)
        status=label('',10,'#5b4678')
        def persist():
            n.update(name=title.text(),body=text.toPlainText(),date=int(datetime.now().timestamp()*1000))
            if n not in self.items:
                if not n['name'].strip() and not n['body'].strip():return
                self.items.insert(0,n)
            self.save();status.setText('Saved')
            remove.setVisible(True)
        def tone(i,save=True):
            n['color']=i
            d.setStyleSheet('QDialog{background:'+NOTE_COLORS[i]+';}QLineEdit,QPlainTextEdit,QPushButton{border:none;color:#2c2144;background:transparent;padding:4px;font-size:14px;selection-background-color:#8768b6;}QLineEdit{font-size:20px;font-weight:600;}QPushButton:hover,QPushButton:focus{background:rgba(50,20,80,25);}')
            for a,c in enumerate(colors):
                c.setStyleSheet('background:'+NOTE_COLORS[a]+';border-radius:10px;padding:0;border:'+('2px solid #422c5b;' if i==a else '1px solid #937fab;'))
            if save:persist()
        def toggle():
            n['pinned']=not n['pinned']
            pin.setText('Unpin' if n['pinned'] else 'Pin')
            persist()
        def delete():
            self.delete(n);d.accept()
        pin=Button('Unpin' if n.get('pinned') else 'Pin',toggle)
        head.addWidget(pin)
        colors=[]
        for i,name in enumerate(['Lilac','Periwinkle','Rose','Iris','Mist']):
            b=Button('',lambda idx=i:tone(idx),name,h=21,w=21)
            colors.append(b);foot.addWidget(b)
        foot.addStretch();foot.addWidget(status)
        remove=Button('Delete',delete,'Delete note')
        remove.setVisible(item is not None);foot.addWidget(remove)
        foot.addWidget(Button('Done',d.accept,'Close note (Ctrl + Enter)'))
        tone(n.get('color',0)%5,False)
        title.textEdited.connect(persist);text.textChanged.connect(persist)
        title.returnPressed.connect(text.setFocus)
        key(d,'Ctrl+Return',d.accept)
        d.open();title.setFocus()


def shift_day(day,offset):
    return date.fromordinal(max(1,min(date.max.toordinal(),day.toordinal()+offset)))


def week_begin(day,offset):
    return min(shift_day(day,-offset),date.max-timedelta(days=6))


class Calendar(Collection):
    def __init__(self,api):
        super().__init__(api,'ion.calendar.personal.v1','Calendar')
        self.selected=date.today()
        self.head.addWidget(self.title,1)
        self.prev=Button('‹',lambda:self.step(-7),'Previous week',h=29,w=25)
        self.today=Button('Today',lambda:self.select(date.today()),'Go to today',h=29)
        self.next=Button('›',lambda:self.step(7),'Next week',h=29,w=25)
        self.add=Button('+  Event',self.edit,'New event',True,33)
        for b in (self.prev,self.today,self.next,self.add):self.head.addWidget(b)
        for b in (self.prev,self.next):b.setStyleSheet('QPushButton{font-size:20px;padding:0;}')
        self.days=row(self.base,4)
        self.strip=[]
        for i in range(7):
            b=Button('',lambda idx=i:self.select(self.week[idx]),h=65)
            b.setSizePolicy(POLICY.Ignored,POLICY.Fixed)
            b.setMinimumWidth(0)
            b.moveable(self,'day'+str(i),lambda src,idx=i:self.reschedule(src,self.week[idx]),drag=False)
            self.days.addWidget(b,1)
            self.strip.append(b)
        self.content()
        self.undoBtn.setText('Event removed  ·  Undo')
        self.foot=row(self.base)
        self.count=label('',11,DIM);self.foot.addWidget(self.count,1)
        self.local=label('Local calendar',11,DIM);self.foot.addWidget(self.local)
        key(self,'PgUp',lambda:self.step(-7))
        key(self,'PgDown',lambda:self.step(7))
        key(self,'Ctrl+T',lambda:self.select(date.today()))
        self.render()

    def step(self,n):
        self.select(shift_day(self.selected,n))

    def select(self,new):
        self.selected=new
        self.render()
        self.area.verticalScrollBar().setValue(0)
        self.strip[self.week.index(new)].setFocus()

    def on(self,day):
        return sorted([i for i in self.items if i.get('day')==day.isoformat()],
                      key=lambda n:(n.get('rank',1e8),n.get('time','')))

    def reschedule(self,ident,day):
        item=self.find(ident)
        if not item:return
        item['day']=day.isoformat()
        item.pop('rank',None);self.selected=day
        self.save();self.restoreFocus(ident)

    def arrange(self,ident,dest=None,arrow=None):
        item=self.find(ident)
        if not item:return
        when=date.fromisoformat(item['day'])
        if arrow in (KEY.Key_Right,KEY.Key_Left):
            self.reschedule(ident,shift_day(when,1 if arrow==KEY.Key_Right else -1))
            return
        other=self.find(dest)
        target=date.fromisoformat(other['day']) if other else when
        group=self.on(target)
        if arrow is not None:pos=slideIndex(group.index(item),len(group),arrow)
        elif other in group:pos=group.index(other)
        else:return
        if item in group:group.remove(item)
        item['day']=target.isoformat()
        group.insert(pos,item)
        for i,n in enumerate(group):n['rank']=i
        self.selected=target
        self.save();self.restoreFocus(ident)

    def chip(self,item,wide):
        name=item['name']
        when=item['time']
        kind=item['kind']
        tone=KINDS.get(kind,LAV)
        txt=when+'  '+name+'  ·  '+kind+'\nDrag to an event or day. Ctrl + arrows to move.'
        b=Button('',lambda:self.edit(item),txt,h=57 if wide else 28)
        b.setSizePolicy(POLICY.Ignored,POLICY.Fixed)
        b.setStyleSheet('QPushButton{background:#302a42;border-left:3px solid '+tone+';text-align:left;padding:0 6px;}QPushButton:hover,QPushButton:focus{background:#443958;}')
        available=(self.width()-124)//7-20 if wide else self.width()-72
        suffix='' if self.width()<390 else '    '+kind
        text=when+'\n'+b.fontMetrics().elidedText(name,Qt.TextElideMode.ElideRight,max(22,available)) if wide else b.fontMetrics().elidedText(
            when+'    '+name+suffix,Qt.TextElideMode.ElideRight,max(30,available))
        b.setText(text.replace('&','&&'))
        b.moveable(self,item['id'],lambda src:self.arrange(src,item['id']),lambda k:self.arrange(item['id'],arrow=k))
        return b

    def render(self):
        w,h=self.width(),self.height()
        wide=w>=760 and h>500
        self.title.setText(self.selected.strftime('%b %Y' if w<470 else '%B %Y'))
        if hasattr(self,'count'):
            self.count.setText(str(len(self.items))+(' event' if len(self.items)==1 else ' events'))
            self.count.setVisible(h>=225 and self.api.get('Calendar',{}).get('meta',True)); self.local.setVisible(h>=225)
        self.days.setSpacing(2 if w<360 else 7 if wide else 4)
        offset=(self.selected.weekday()+(1 if self.api.get('Calendar',{}).get('week')=='Sunday' else 0))%7
        start=week_begin(self.selected,offset)
        self.week=[start+timedelta(days=i) for i in range(7)]
        box=paper(self.area)
        if wide:lanes=row(box,7)
        for day,b in zip(self.week,self.strip):
            chosen=day==self.selected
            events=self.on(day)
            b.setText(day.strftime('%a')+'\n'+str(day.day))
            b.setToolTip(day.strftime('%A %d %B')+'  ·  '+str(len(events))+' events')
            b.setAccessibleName(b.toolTip())
            b.setFixedHeight(46 if h<225 else 54 if h<300 else 74 if wide else 65)
            b.hasdots=[DARK if chosen else KINDS.get(it['kind'],LAV) for it in events[:3]]
            bg='#cfb8ff' if chosen else '#232132'
            color=DARK if chosen else FG
            border='#9e82c9' if day==date.today() else 'transparent'
            size=10 if w<310 else 13 if not wide else 15
            b.setStyleSheet(f'QPushButton{{background:{bg};border:1px solid {border};padding:0 0 4px;border-radius:8px;color:{color};font-size:{size}px;}}QPushButton:hover,QPushButton:focus{{border-color:#997ace;}}QPushButton:pressed{{background:#9179ca;}}')
            if wide:
                pane=layout(gap=6)
                lanes.addLayout(pane,1)
                for event in events:pane.addWidget(self.chip(event,True))
                add=Button('+',lambda dt=day:self.edit(when=dt),'Add on '+day.strftime('%A %d %B'),h=42)
                add.moveable(self,'add'+day.isoformat(),lambda src,dt=day:self.reschedule(src,dt),drag=False)
                pane.addWidget(add)
                pane.addStretch()
        if not wide:
            frame=QWidget()
            frame.setObjectName('agenda')
            frame.setStyleSheet('QWidget#agenda{background:#22202e;border:1px solid #39344a;border-radius:12px;}')
            box.addWidget(frame)
            side=layout(frame,pad=4 if h<225 else 9,gap=3)
            if h>=225:side.addWidget(label(f"{self.selected:%a} {self.selected.day} {self.selected:%b}",13,LAV,True))
            events=self.on(self.selected)
            for item in events:side.addWidget(self.chip(item,False))
            if not events:
                add=Button('+ Add an event',self.edit,h=24)
                add.setStyleSheet('QPushButton{text-align:left;padding:0 2px;color:#d8c5fc;background:transparent;}QPushButton:hover{background:#372f4c;}')
                side.addWidget(add)
        finish(self.area)


class Progress(QWidget):
    def __init__(self):
        super().__init__();self.setFixedSize(46,46)
        self.value=self.total=0

    def paintEvent(self,e):
        p=QPainter(self);p.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect=QRectF(3,3,self.width()-6,self.height()-6)
        p.setPen(QPen(QColor('#413652'),4));p.drawEllipse(rect)
        p.setPen(QPen(QColor(LAV),4));p.drawArc(rect,1440,-round(5760*self.value/max(self.total,1)))
        p.setPen(QColor(FG))
        font=p.font();font.setPixelSize(10);p.setFont(font)
        p.drawText(self.rect(),ALIGN.AlignCenter,str(self.value)+'/'+str(self.total))


class Spotlight(QWidget):
    def paintEvent(self,e):
        p=QPainter(self);p.setRenderHint(QPainter.RenderHint.Antialiasing)
        g=QLinearGradient(0,0,self.width(),self.height())
        g.setColorAt(0,QColor('#413069'));g.setColorAt(1,QColor('#251d3c'))
        path=QPainterPath()
        path.addRoundedRect(QRectF(self.rect()).adjusted(1,1,-1,-1),16,16)
        p.setClipPath(path);p.fillPath(path,g)
        p.setPen(QPen(QColor('#695189'),1));p.drawPath(path)
        p.setPen(QColor(221,204,255,57));p.setBrush(QColor(187,156,255,24))
        for r,x in [(32,.89),(51,1.0)]:
            p.save();p.translate(self.width()*x,self.height()*.65);p.rotate(r)
            p.drawRoundedRect(QRectF(-112,-117,240,240),36,36);p.restore()


class Tasks(Collection):
    def __init__(self,api,instance='Tasks'):
        super().__init__(api,'ion.tasks.v2','Tasks')
        self.doneVisible=False
        self.ring=Progress();self.head.addWidget(self.ring)
        self.title.setText('One at a time')
        titles=layout(gap=2)
        self.head.addLayout(titles,1)
        titles.addWidget(self.title)
        self.counter=label('',11,DIM);titles.addWidget(self.counter)
        self.add=Button('+ New task',self.edit,'New task',True,33)
        self.head.addWidget(self.add)
        self.content()
        quick=row(self.base,4)
        self.quick=entry('Add a task…');self.quick.returnPressed.connect(self.quickAdd)
        quick.addWidget(self.quick,1)
        self.go=Button('+',self.quickAdd,'Add task',h=33,w=35);quick.addWidget(self.go)
        self.render()

    def quickAdd(self):
        title=self.quick.text().strip()
        if not title:return
        self.items.append(dict(id=uid(),name=title,due=date.today().isoformat(),state=0,star=False))
        self.quick.clear();self.save()

    def toggle(self,item):
        item['state']=0 if item['state']==2 else 2
        self.save()

    def favourite(self,item):
        item['star']=not item.get('star',False)
        self.save()

    def active(self):
        return [i for i in self.items if i['state']!=2]

    def move(self,ident,dest=None,k=None):
        group=self.active()
        n=self.find(ident)
        if n not in group:return
        i=group.index(n)
        if k is not None:j=slideIndex(i,len(group),k)
        elif dest is not None and self.find(dest) in group:j=group.index(self.find(dest))
        else:j=0 if i else len(group)-1
        group.insert(j,group.pop(i))
        self.items=group+[n for n in self.items if n['state']==2]
        self.save();self.restoreFocus(ident)

    def drag(self,b,item):
        ident=item['id']
        return b.moveable(self,ident,lambda src:self.move(src,ident),lambda k:self.move(ident,k=k))

    def grip(self,item):
        b=Button('≡',lambda:self.move(item['id']),'Drag to reorder. Arrow keys move. Enter changes the featured task.',h=23,w=22)
        b.setStyleSheet('QPushButton{padding:0;color:#c0addc;background:transparent;font-size:18px;}QPushButton:hover{background:#675182;}')
        b.setProperty('grip',True)
        return self.drag(b,item)

    def due(self,item):
        dt=date.fromisoformat(item['due'])
        if dt==date.today():return 'Today'
        if dt==date.today()+timedelta(days=1):return 'Tomorrow'
        return f'{dt.day} {dt:%b}'

    def queueItem(self,box,item):
        line=row(box,gap=4)
        done=item['state']==2
        if not done:line.addWidget(self.grip(item))
        check=Button('✓' if done else '',lambda:self.toggle(item),'Reopen task' if done else 'Complete task',done,20,20)
        check.setStyleSheet('QPushButton{border:1px solid #9b86ba;border-radius:10px;padding:0;}')
        line.addWidget(check)
        txt=item['name']
        if item['state']==1:txt='Doing  ·  '+txt
        b=Button('',lambda:self.edit(item),item['name']+' · '+self.due(item),h=36)
        b.setSizePolicy(POLICY.Ignored,POLICY.Fixed)
        b.setStyleSheet('QPushButton{text-align:left;color:'+('#aba4c3' if done else FG)+';}')
        b.setText(b.fontMetrics().elidedText(txt,Qt.TextElideMode.ElideRight,max(70,self.width()-202)).replace('&','&&'))
        if not done:self.drag(b,item)
        line.addWidget(b,1)
        if self.width()>350 and self.api.get('Tasks',{}).get('dates',True):line.addWidget(label(self.due(item),11,DIM))
        star=Button('★' if item.get('star') else '☆',lambda:self.favourite(item),'Important',h=27,w=28)
        star.setStyleSheet('QPushButton{padding:0;color:#e5cdff;font-size:18px;}')
        line.addWidget(star)

    def expand(self):
        self.doneVisible=not self.doneVisible
        self.render()

    def render(self):
        done=[n for n in self.items if n['state']==2]
        group=self.active()
        tiny=self.height()<225
        if hasattr(self,'quick'):
            for c in [self.quick,self.go]:c.setVisible(not tiny and self.api.get('Tasks',{}).get('quick',True))
        self.ring.value=len(done);self.ring.total=len(self.items)
        self.ring.setVisible(not tiny or self.width()>360)
        self.ring.update()
        self.counter.setText(f'{len(done)} of {len(self.items)} complete')
        root=paper(self.area)
        if group:
            item=group[0]
            spot=Spotlight()
            root.addWidget(spot)
            box=layout(spot,pad=7 if tiny else 15,gap=3 if tiny else 8)
            top=row(box)
            top.addWidget(label('UP NEXT   /   '+self.due(item).upper(),10,'#dfcfff',True),1)
            if len(group)>1:top.addWidget(self.grip(item))
            title=Button('',lambda:self.edit(item),item['name'],h=25 if tiny else 41)
            title.setSizePolicy(POLICY.Ignored,POLICY.Fixed)
            px=15 if tiny else 20 if self.width()<760 else 30
            title.setStyleSheet('QPushButton{padding:0;text-align:left;background:transparent;color:white;font-weight:600;font-size:%dpx;}'%px)
            title.ensurePolished()
            title.setText(title.fontMetrics().elidedText(item['name'],Qt.TextElideMode.ElideRight,max(80,self.width()-76)).replace('&','&&'))
            self.drag(title,item);box.addWidget(title)
            buttons=row(box,4)
            buttons.addWidget(Button('Complete',lambda:self.toggle(item),'Complete task',True,h=27 if tiny else 33))
            buttons.addWidget(Button('Edit',lambda:self.edit(item),h=27 if tiny else 33))
            if len(group)>1:
                buttons.addWidget(Button('Skip →',lambda:self.move(item['id']),h=27 if tiny else 33))
            buttons.addStretch()
            if len(group)>1:
                queue=row(root)
                queue.addWidget(label('Queue  ·  '+str(len(group)-1),13,FG,True),1)
                if self.width()>330:queue.addWidget(label('Drag ↑ to feature',11,DIM))
                for other in group[1:]:self.queueItem(root,other)
        else:
            empty=label('All caught up',14,DIM);empty.setAlignment(ALIGN.AlignCenter)
            empty.setFixedHeight(40);root.addWidget(empty)
        if done:
            root.addWidget(Button(('⌄' if self.doneVisible else '›')+'   Completed  ·  '+str(len(done)),self.expand))
            if self.doneVisible:
                for task in done:self.queueItem(root,task)
        finish(self.area)


def create(name,api):
    return {'Browser':Browser,'Notes':Notes,'Calendar':Calendar,'Tasks':Tasks}[name](api)
