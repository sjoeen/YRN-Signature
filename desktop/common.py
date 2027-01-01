"""Shared controls and local state for Ion on Plasma."""
import json, os, traceback, threading, time
from pathlib import Path
from PyQt6.QtCore import *
from PyQt6.QtGui import *
from PyQt6.QtWidgets import *
from PyQt6 import sip
import backend

def wheel_delta(widget, event):
    """Accumulate fine scrolling into one signed tab step per notch or 48 pixels."""
    phase = event.phase()
    if phase in (Qt.ScrollPhase.ScrollEnd, Qt.ScrollPhase.ScrollMomentum):
        widget._wheel_scroll = None
        return 0
    pixels = event.pixelDelta()
    precise = not pixels.isNull() and phase != Qt.ScrollPhase.NoScrollPhase
    if not precise and event.angleDelta().isNull():
        precise = True
    vector = pixels if precise else event.angleDelta()
    horizontal = abs(vector.x()) > abs(vector.y())
    value = vector.x() if horizontal else vector.y()
    signature = (horizontal, precise, event.modifiers())
    now = time.monotonic()
    previous = getattr(widget, '_wheel_scroll', None)
    if phase == Qt.ScrollPhase.ScrollBegin:
        previous = widget._wheel_scroll = None
    if not value:
        return 0
    if previous:
        stamp, source, remainder = previous
        if source == signature and now - stamp <= 0.25 and value * remainder > 0:
            value += remainder
    unit = 48 if precise else 120
    sign = 1 if value > 0 else -1
    widget._wheel_scroll = (now, signature, sign * (abs(value) % unit))
    return sign if abs(value) >= unit else 0


ROOT=Path(__file__).resolve().parent
REG=json.loads((ROOT/'registry.json').read_text(encoding='utf8'))
APPS=REG['apps']
DIRECT={k for k,v in APPS.items() if v.get('direct')}
INBOX=('Discord','Gmail','Outlook','Teams')
TILES=[k for k in APPS if k not in DIRECT or k in INBOX[:3]]
PINS=['Browser','Files','Notes','Calendar','GitHub','Spotify','J.A.R.V.I.S','Discord','Outlook','Gmail','Teams','Terminal']
START=['Browser','Notes','Calendar']
STARTERS=[dict(name=k,board=b) for k,b in [('Everyday',START),('Coding',['GitHub','Terminal','Files']),('Personal',['Tasks','Calendar','Spotify','J.A.R.V.I.S']),('Side by side',['Browser','J.A.R.V.I.S'])]]
L=Qt.AlignmentFlag.AlignLeft
C=Qt.AlignmentFlag.AlignCenter
V=Qt.AlignmentFlag.AlignVCenter
MOD=Qt.KeyboardModifier
Key=Qt.Key
def trim(v,a,b):return min(max(v,a),max(a,b))

def clean(items,allowed,n):
    if not isinstance(items,list):return []
    return list(dict.fromkeys(x for x in items if isinstance(x,str) and x in allowed))[:n]

STYLE="""
QWidget { color:#f3efff; font-size:14px; selection-background-color:#665585; selection-color:white; }
QLabel {background:transparent; border:none}
QLabel#quiet {color:#c1bad3;font-size:12px}
QLabel#heading {font-size:21px;font-weight:600}
QPushButton,QToolButton,QComboBox,QLineEdit,QSpinBox,QPlainTextEdit,QTextEdit {
  background:#282338;border:1px solid #3e364e;border-radius:9px;padding:7px 11px;
}
QPushButton:hover,QToolButton:hover,QComboBox:hover {background:#423755;border-color:#66597e}
QPushButton:pressed,QToolButton:pressed,QPushButton:checked {background:#58466e;}
QPushButton#primary {background:#d4bfff;color:#211733;border-color:#decfff;font-weight:600}
QPushButton#primary:hover {background:#eadfff}
QPushButton:disabled,QToolButton:disabled {color:#948ba8}
QLineEdit:focus,QPlainTextEdit:focus,QTextEdit:focus,QPushButton:focus,QToolButton:focus {border-color:#c1a3ff}
QToolButton#hdr {background:transparent;border:none;padding:3px;border-radius:7px}
QToolButton#hdr:hover {background:#45385c}
QToolButton#close:hover {background:#963958}
QToolButton#close {background:transparent;border:none;padding:3px;border-radius:7px}
QMenu,QToolTip {color:#f1ebff;background:#2b243d;border:1px solid #59486f;padding:5px}
QMenu::item {padding:7px 14px;border-radius:6px}
QMenu::item:selected {background:#594a72}
QDialog,QMessageBox {background:#211d2e}
QFrame#panel {background:#211c30;border:1px solid #524760;border-radius:19px}
QFrame#tile {background:#171521;border:1px solid #39334a;border-radius:15px}
QFrame#tile[active="true"] {border-color:#8772a7}
QScrollArea,QScrollArea>QWidget>QWidget {background:transparent;border:none}
QAbstractItemView {background:#211d30;border:none;outline:none;alternate-background-color:#272236}
QAbstractItemView::item {padding:5px}
QAbstractItemView::item:selected {color:#f5ebff;background:#463b5c;border-radius:7px}
QScrollBar:vertical {width:0px}
QScrollBar:horizontal {height:0px}
QSlider::groove:horizontal {height:4px;background:#514661;border-radius:2px}
QSlider::sub-page:horizontal {background:#c7a7ff}
QSlider::handle:horizontal {background:#e0ceff;width:15px;margin:-6px 0;border-radius:7px}
QCheckBox {spacing:10px;padding:6px}
QCheckBox::indicator {height:17px;width:17px;border:1px solid #706382;border-radius:6px;background:#332b44}
QCheckBox::indicator:checked {background:#cbaffe;border:4px solid #594877;width:11px;height:11px}
"""
def simple(text,fn=None,icon=None,primary=False):
    b=QPushButton(text)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    if fn:b.clicked.connect(lambda checked=False:fn())
    if icon:b.setIcon(icon)
    if primary:b.setObjectName('primary')
    return b

def tool(api,name,tip,fn):
    b=QToolButton()
    b.setIcon(api.icon(name)); b.setIconSize(QSize(15,15));b.setFixedSize(27,27)
    b.setObjectName('close' if name=='close' else 'hdr')
    b.setToolTip(tip);b.setAccessibleName(tip)
    b.clicked.connect(lambda:fn())
    return b

def label(text,name='quiet'):
    w=QLabel(text);w.setObjectName(name);w.setTextFormat(Qt.TextFormat.PlainText)
    w.setWordWrap(True)
    return w

def row(layout,*widgets):
    h=QHBoxLayout();h.setSpacing(8)
    for w in widgets:
        if w is None:h.addStretch()
        elif isinstance(w,int):h.addSpacing(w)
        else:h.addWidget(w)
    layout.addLayout(h);return h

def scrollbox(layout):
    scroll=QScrollArea();scroll.setWidgetResizable(True);scroll.setFrameShape(QFrame.Shape.NoFrame)
    scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    w=QWidget();scroll.setWidget(w);box=QVBoxLayout(w)
    box.setSpacing(9);box.setContentsMargins(3,4,3,4);box.setAlignment(Qt.AlignmentFlag.AlignTop)
    layout.addWidget(scroll,1);return box

def clear(box):
    while box.count():
        item=box.takeAt(0)
        if item.layout():clear(item.layout())
        if item.widget():item.widget().hide();item.widget().deleteLater()

def animate(w,prop,start,end,ms=190):
    old=getattr(w,'_fadeAnim',None)
    if old:old.stop();old.deleteLater()
    anim=QPropertyAnimation(w,prop,w);anim.setStartValue(start);anim.setEndValue(end)
    anim.setDuration(ms);anim.setEasingCurve(QEasingCurve.Type.OutCubic);w._fadeAnim=anim;anim.start()

class LevelWrites(QObject):
    """Keep the last requested value per device, even after a page closes."""
    started=pyqtSignal(str)
    settled=pyqtSignal(str,str)

    def __init__(self,api):
        super().__init__(api if isinstance(api,QObject) else None)
        self.api=api
        self.active={}
        self.pending={}

    def set(self,key,value):
        if key not in ('volume','light'):raise ValueError('Unknown device level')
        if key in self.active:
            self.pending[key]=value
            return
        self.active[key]=value
        self.started.emit(key)
        def done(_,error):
            self.active.pop(key)
            queued=self.pending.pop(key,None)
            if queued is not None and (queued!=value or error):
                self.set(key,queued)
            else:
                self.settled.emit(key,error or '')
        self.api.rpc('systemAction',dict(action=key,value=value),done)

def level_writes(api):
    if not hasattr(api,'level_writes'):api.level_writes=LevelWrites(api)
    return api.level_writes

def power_choices(status):
    """Use the profiles reported by Power & battery, including on two-mode laptops."""
    if not status or not status.get('profile'):return []
    # Older status responses reported only the current mode. Require explicit
    # support for Performance and honor an empty list from a failed probe.
    modes=status.get('modes',('power-saver','balanced'))
    return [(key,title) for key,title in (('power-saver','Power saver'),('balanced','Balanced'),
                                         ('performance','Performance')) if key in modes]

class Api(QObject):
    changed=pyqtSignal(str)
    delivered=pyqtSignal(object,object,str)
    def __init__(self,base):
        super().__init__()
        self.path=base/'state.json'
        self.icons={};self.data={}
        if self.path.exists():
            self.data=json.loads(self.path.read_text(encoding='utf8'))
            if not isinstance(self.data,dict):raise ValueError('Unexpected settings format')
        self.delivered.connect(self.finish,Qt.ConnectionType.QueuedConnection)
        self.saver=QTimer(self);self.saver.setSingleShot(True);self.saver.timeout.connect(self.save)
        self.host=None
    def get(self,k,default=None):return self.data.get(k,default)
    def set(self,k,v):
        self.data[k]=v;self.saver.start(180);self.changed.emit(k)
    def save(self):
        try:
            # Qt counts UTF-16 units and can truncate between emoji halves.
            # Escape only lone surrogates as JSON so other settings still save.
            raw=json.dumps(self.data,ensure_ascii=False).encode('utf-8','backslashreplace')
            f=QSaveFile(str(self.path))
            if not f.open(QIODevice.OpenModeFlag.WriteOnly) or f.write(raw)!=len(raw) or not f.commit():
                raise OSError(f.errorString())
        except Exception:
            self.toast('Could not save changes. Check free space and folder permissions.')
    def asset(self,filename):return str(ROOT/'assets'/filename)
    def icon(self,name):
        if name not in self.icons:
            path=self.asset({'J.A.R.V.I.S':'media-reactor.png','workspace':'workspace.png'}.get(name,name+'.svg'))
            # Deployments include a small rail icon to avoid decoding the full
            # medallion on first paint. A checkout still uses the original.
            if name=='workspace':
                small=self.asset('workspace-128.png')
                if Path(small).is_file():path=small
            self.icons[name]=QIcon(path) if Path(path).exists() else QIcon.fromTheme(name)
        return self.icons[name]
    def toast(self,msg):
        if self.host:self.host.toast(str(msg))
    def launch(self,name):self.host.open(name)
    def settings(self,name='Home'):self.host.settings(name)
    def rpc(self,method,data,callback=None):
        def execute():
            try:answer,err=backend.rpc(method,data),''
            except Exception as exc:answer,err=None,str(exc)[:210] or 'Command unavailable'
            try:self.delivered.emit(callback,answer,err)
            except RuntimeError:pass
        threading.Thread(target=execute,daemon=True).start()
    @pyqtSlot(object,object,str)
    def finish(self,cb,value,err):
        if cb:
            try:cb(value,err)
            except RuntimeError as exc:
                if 'deleted' not in str(exc):raise
        elif err:self.toast(err)
    def direct(self,name):
        if APPS[name].get('url'):self.rpc('web',{'url':APPS[name]['url']})
        else:self.rpc('app',dict(name=name,action='start'))

