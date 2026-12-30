"""A minute of local performance readings. One column per second, with gaps."""
from math import isfinite
from time import monotonic

from PyQt6.QtCore import Qt, QRectF, QPointF
from PyQt6.QtGui import QColor, QFont, QFontMetrics, QPen, QPainter
from PyQt6.QtWidgets import QPushButton, QApplication, QWidget, QSizePolicy, QToolTip, QComboBox, QStylePainter, QStyle, QStyleOptionComboBox


TILE = """
QFrame#tile {background:qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 rgba(53,35,61,240),stop:1 rgba(36,24,43,247));
             border:1px solid #59405c;border-radius:24px}
QFrame#tile[active="true"] {border-color:#ae80a8}
"""
ROSE = '#ffc0dc'
VIOLET = '#cca1ff'
INK = '#f7eefe'
MUTED = '#dec2df'
LEFT = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter


def finite(value):
    return type(value) in (float,int) and isfinite(value)


def number(m, key, unit, digits=0):
    n=m.get(key)
    return f'{n:.{digits}f}'+unit if finite(n) else '—'


def font(p, size, bold=False, display=False):
    f=QFont('Space Grotesk') if display else QFont('Noto Sans')
    f.setPixelSize(size)
    f.setBold(bold)
    p.setFont(f)
    return QFontMetrics(f)


def fitted(p, text, width, size, bold=False):
    while True:
        fm=font(p,size,bold,True)
        if fm.horizontalAdvance(text)<=width or size<=11:
            return fm
        size-=1


class ViewChoice(QComboBox):
    """Keep full item and accessible names, abbreviate only the painted label."""
    def __init__(self):
        super().__init__()
        self.addItems(['Last minute','Applications','Power'])
        self.setToolTip('Performance view')
        self.setAccessibleName('Performance view')
        self.setFixedHeight(29)
        self.setSizePolicy(QSizePolicy.Policy.Fixed,QSizePolicy.Policy.Fixed)
        self.setStyleSheet('QComboBox {padding:1px 4px;font-size:13px;border:1px solid transparent;'
                           'background:transparent;color:#dec2df} QComboBox:hover,QComboBox:focus {border-color:#ffc0dc}')

    def paintEvent(self,event):
        style=QStylePainter(self)
        opt=QStyleOptionComboBox()
        self.initStyleOption(opt)
        if self.width()<110:
            opt.currentText=('1 min','Apps','Power')[self.currentIndex()]
        style.drawComplexControl(QStyle.ComplexControl.CC_ComboBox,opt)
        style.drawControl(QStyle.ControlElement.CE_ComboBoxLabel,opt)
        style.end()


class Headline(QWidget):
    def __init__(self):
        super().__init__()
        self.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Preferred)
        self.value,self.title='—','CPU'

    def display(self, graph):
        self.value,self.title=graph.latest(),graph.title
        self.setAccessibleName(self.title+' '+self.value)
        self.setToolTip(graph.detail)
        self.update()

    def paintEvent(self, event):
        p=QPainter(self)
        w,h=self.width(),self.height()
        if w<=0:return
        heading=font(p,19 if w>=180 else 13)
        title=self.title if w>=170 else {'GPU clock':'GPU','Memory':'RAM'}.get(self.title,self.title)
        reserve=heading.horizontalAdvance(title)+8
        fm=fitted(p,self.value,w-reserve,min(38,max(16,int(.79*h))))
        p.setPen(QColor(INK))
        p.drawText(self.rect(),LEFT,fm.elidedText(self.value,Qt.TextElideMode.ElideRight,w))
        x=fm.horizontalAdvance(self.value)+7
        if x+heading.horizontalAdvance(title)<=w:
            p.setPen(QColor(MUTED))
            font(p,19 if w>=180 else 13)
            p.drawText(QRectF(x,max(0,h*.17),w-x,h*.83),LEFT,title)
        p.end()


class History(QWidget):
    def __init__(self):
        super().__init__()
        self.graph=None
        self.setMouseTracking(True)
        self.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Ignored)

    def display(self, graph):
        self.graph=graph
        self.setAccessibleName(graph.title+' over the last minute')
        vals=[v for v in graph.samples if v is not None]
        self.setAccessibleDescription(
            'Current '+graph.latest()+', minimum '+graph.format(min(vals))+', maximum '+graph.format(max(vals))+
            ', '+str(len(vals))+' readings' if vals else 'Waiting for readings')
        self.update()

    def mouseMoveEvent(self, event):
        if not self.graph:return
        i=max(0,min(59,int(60*event.position().x()/max(1,self.width()))))
        v=self.graph.samples[i]
        when=f'{59-i} s ago' if i<59 else 'Now'
        text=when+'  ·  '+(self.graph.format(v) if v is not None else 'No reading')
        QToolTip.showText(event.globalPosition().toPoint(),text,self)

    def paintEvent(self, event):
        g=self.graph
        if not g:return
        p=QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w,h=self.width(),self.height()-2
        p.setPen(QPen(QColor('#55405e'),.9,Qt.PenStyle.DashLine))
        for k in (0,.25,.50,.75):
            y=1+k*h
            p.drawLine(QPointF(0,y),QPointF(w,y))
        unit=w/60
        width=max(.9,unit*.70)
        top=100 if g.unit=='%' else max([1,g.ceiling]+[s for s in g.samples if s is not None])
        p.setPen(Qt.PenStyle.NoPen)
        for i,v in enumerate(g.samples):
            if v is None:continue
            second=g.second+i-59
            tint=QColor(ROSE if second%7<4 else VIOLET)
            tint.setAlpha((185,218,202,162,153,193,233)[second%7])
            p.setBrush(tint)
            height=max(1.5,min(1,v/top)*h)
            x=(i+.5)*unit
            p.drawRoundedRect(QRectF(x-width/2,1+h-height,width,height),width/2,width/2)
        if self.width()>152 and not any(v is not None for v in g.samples):
            p.setPen(QColor(MUTED))
            font(p,13)
            p.drawText(self.rect(),Qt.AlignmentFlag.AlignCenter,g.message)
        p.end()


class Reading(QPushButton):
    """A keyboard- and pointer-selectable value with its own rolling series."""
    def __init__(self, name, host):
        super().__init__()
        self.host,self.name=host,name
        self.title=name
        self.caption={'RAM':'Memory','GPU':'GPU clock','CPU':'CPU temp'}[name]
        self.number='—'
        self.unit='%'
        self.detail=''
        self.ceiling=0
        self.samples=[None]*60
        self.second=None
        self.message='Measuring…'
        self.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Ignored)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.origin=None
        self.clicked.connect(lambda:host.select_graph(self.name))

    def sample(self,m,stamp,error=''):
        self.message='Sensor unavailable'
        if self.name=='CPU':
            key='cpu'
            self.number=number(m,'temp','°C')
            self.detail=(m.get('cpuName') or 'CPU')+'   ·   '+str(m.get('cores','—'))+' threads'
            if self.second is None:self.message='Measuring…'
        elif self.name=='RAM':
            key='ram'
            self.title='Memory'
            # /proc/meminfo values have already been converted to bytes.
            self.number=f"{m['used']/1e9:.1f} GB" if finite(m.get('used')) else number(m,'ram','%')
            self.detail=self.number
            if finite(m.get('total')):self.detail+=f" of {m['total']/1e9:.1f} GB"
        else:
            clock=not finite(m.get('gpu')) and finite(m.get('gpuMHz'))
            if self.second is not None and not clock and not finite(m.get('gpu')):
                clock=self.unit==' MHz'
            key='gpuMHz' if clock else 'gpu'
            unit=' MHz' if clock else '%'
            if self.unit!=unit:self.samples=[None]*60
            self.unit=unit
            self.caption=self.title='GPU clock' if clock else 'GPU'
            self.number=number(m,key,unit)
            self.detail=m.get('gpuName') or self.title
            self.ceiling=m['gpuMaxMHz'] if clock and finite(m.get('gpuMaxMHz')) else 0
        if error:
            self.detail=error
            self.message='Readings unavailable'
        value=m.get(key)
        if not finite(value) or value<0 or (self.unit=='%' and value>100):value=None
        second=int(stamp)
        if self.second is None or second<self.second:self.samples=[None]*60
        else:
            delta=min(60,second-self.second)
            self.samples=self.samples[delta:]+[None]*delta
        self.samples[-1]=value
        self.second=second
        note=self.caption+' '+self.number+'   ·   '+self.title+' '+self.latest()
        self.setAccessibleName(note)
        self.setAccessibleDescription(self.detail+'. Select to show history. Ctrl and arrow keys reorder readings.')
        self.setToolTip(note+'\n'+self.detail+'\nSelect to view  ·  Drag or Ctrl+←/→ to reorder')
        self.update()

    def format(self, value):
        return f'{value:.0f}'+self.unit if value is not None else '—'

    def latest(self):
        return self.format(self.samples[-1])

    def mousePressEvent(self,event):
        if event.button()==Qt.MouseButton.LeftButton:
            self.origin=event.globalPosition().toPoint()
        super().mousePressEvent(event)

    def mouseReleaseEvent(self,event):
        origin,self.origin=self.origin,None
        end=event.globalPosition().toPoint()
        if origin is not None and (end-origin).manhattanLength()>=QApplication.startDragDistance():
            self.setDown(False)
            for other in self.host.graphs.values():
                if other.rect().contains(other.mapFromGlobal(end)):
                    self.host.move_chart(self.name,self.host.charts.indexOf(other))
                    break
            return
        super().mouseReleaseEvent(event)

    def keyPressEvent(self,event):
        k=Qt.Key
        if event.modifiers()&Qt.KeyboardModifier.ControlModifier and event.key() in (k.Key_Left,k.Key_Right):
            self.host.move_chart(self.name,self.host.charts.indexOf(self)+(-1 if event.key()==k.Key_Left else 1))
        elif event.key() in (k.Key_Return,k.Key_Enter):self.click()
        else:super().keyPressEvent(event)

    def paintEvent(self,event):
        p=QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w,h=self.width(),self.height()
        p.setPen(QPen(QColor(ROSE),1.4) if self.hasFocus() else Qt.PenStyle.NoPen)
        p.setBrush(QColor(255,201,248,40 if self.underMouse() or self.isDown() else 19))
        r=min(17,h/4)
        p.drawRoundedRect(QRectF(1,1,w-2,h-2),r,r)
        inset=12 if w>104 else 5
        space=max(0,w-2*inset)
        fm=font(p,13 if w>=100 else 11)
        title=self.caption if w>=83 else {'CPU temp':'Temp','GPU clock':'GPU','Memory':'RAM'}.get(self.caption,self.caption)
        value=self.number
        if w<83 and self.caption=='GPU clock':
            title='GPU MHz' if space>=fm.horizontalAdvance('GPU MHz') else 'MHz'
            value=value.removesuffix(' MHz')
        p.setPen(QColor(MUTED))
        p.drawText(QRectF(inset,0,space,h*.60),LEFT,fm.elidedText(title,Qt.TextElideMode.ElideRight,space))
        fm=fitted(p,value,space,min(20,max(12,int(h*.30))),True)
        p.setPen(QColor(INK))
        p.drawText(QRectF(inset,h*.39,space,h*.56),LEFT,fm.elidedText(value,Qt.TextElideMode.ElideRight,space))
        p.end()


def sample_stamp(m):
    stamp=m.get('sampleTime')
    return stamp if finite(stamp) else monotonic()
