"""Orbit output levels. A display-only layer with no input or keyboard focus."""
import ctypes as C
import math
import os
import signal
import sys
import time
from pathlib import Path
from PyQt6 import sip
from PyQt6.QtCore import QProcess,QProcessEnvironment,QTimer,Qt,QRectF,QPointF
from PyQt6.QtGui import QPainter,QPen,QColor,QFont,QLinearGradient,QPainterPath
from PyQt6.QtWidgets import QApplication,QWidget

def attach(view):
    lib=C.CDLL('libLayerShellQtInterface.so.6')
    ptr=C.c_void_p
    def method(symbol,ret,*args):
        fn=getattr(lib,'_ZN12LayerShellQt6Window'+symbol)
        fn.argtypes=args;fn.restype=ret
        return fn
    view.winId()
    obj=method('3getEP7QWindow',ptr,ptr)(sip.unwrapinstance(view.windowHandle()))
    if not obj:raise RuntimeError('Layer shell unavailable')
    for fn,value in [('8setLayerENS0_5LayerE',3),('10setAnchorsE6QFlagsINS0_6AnchorEE',2),
                     ('16setExclusiveZoneEi',-1),('24setKeyboardInteractivityENS0_21KeyboardInteractivityE',0)]:
        method(fn,None,ptr,C.c_int)(obj,value)
    view.lib=lib


class Capsule(QWidget):
    def __init__(self,live=False):
        W=Qt.WindowType
        super().__init__(None,W.Tool|W.FramelessWindowHint|W.WindowDoesNotAcceptFocus|W.WindowTransparentForInput|W.WindowStaysOnTopHint)
        for a in ('WA_TranslucentBackground','WA_ShowWithoutActivating','WA_TransparentForMouseEvents'):
            self.setAttribute(getattr(Qt.WidgetAttribute,a))
        self.setWindowTitle('Output levels')
        self.setFixedSize(340,132)
        self.label='Volume'
        self.level=0
        self.muted=False
        self.start=self.deadline=0
        self.opacity=1.
        self.animation=QTimer(self)
        self.animation.timeout.connect(self.frame)
        if live:attach(self)

    def show_level(self,label,value,muted=False):
        now=time.monotonic()
        if not self.isVisible():self.start=now
        elif self.opacity<1:self.start=now-.12*self.opacity
        self.label,self.level,self.muted=label,max(0,min(200,int(value))),muted
        self.setAccessibleName(self.caption()+' '+str(self.level)+' percent')
        self.deadline=now+1.48
        self.show()
        self.frame()
        if os.getenv('YRN_VERIFY_LEVELS'):print(label,self.level,'muted' if muted else 'normal',flush=True)

    def caption(self):
        if self.label=='Microphone':return 'Microphone muted' if self.muted else 'Microphone on'
        return 'Muted' if self.muted else self.label

    def frame(self):
        now=time.monotonic()
        if now>=self.deadline:
            self.animation.stop()
            self.hide()
            return
        self.opacity=min(1.,max(0.,(now-self.start)/.115),max(0.,(self.deadline-now)/.22))
        self.update()
        self.animation.start(16 if self.opacity<1 else max(16,int((self.deadline-now-.22)*1000)))

    def paintEvent(self,_):
        p=QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setOpacity(self.opacity)
        p.translate(0,6*(1-self.opacity))
        box=QRectF(10,9,320,70)
        no=Qt.PenStyle.NoPen
        p.setPen(no)
        for j in (9,6,3):
            p.setBrush(QColor(10,6,24,18));p.drawRoundedRect(box.adjusted(-j,-j/2,j,j),26+j,26+j)
        g=QLinearGradient(10,0,325,80)
        g.setColorAt(0,QColor(51,39,75,251));g.setColorAt(.52,QColor(33,28,48,251));g.setColorAt(1,QColor(25,21,38,251))
        p.setPen(QPen(QColor('#6b568d'),1));p.setBrush(g);p.drawRoundedRect(box,24,24)
        lavender=QColor('#d4bfff');white=QColor('#f5efff')
        p.setPen(no);p.setBrush(QColor('#48385e'));p.drawEllipse(QPointF(47,44),22,22)
        p.save();p.translate(47,44)
        p.setPen(QPen(lavender,2,Qt.PenStyle.SolidLine,Qt.PenCapStyle.RoundCap,Qt.PenJoinStyle.RoundJoin))
        p.setBrush(Qt.BrushStyle.NoBrush)
        def line(x,y,x2,y2):p.drawLine(QPointF(x,y),QPointF(x2,y2))
        if self.label=='Brightness':
            p.drawEllipse(QPointF(),5.6,5.6)
            for _ in range(8):line(0,-9,0,-12);p.rotate(45)
        elif self.label=='Microphone':
            p.drawRoundedRect(QRectF(-4,-11,8,14),4,4)
            p.drawArc(QRectF(-8,-10,16,17),180*16,180*16)
            line(0,7,0,11);line(-4,11,4,11)
            if self.muted:line(-10,-10,10,10)
        else:
            path=QPainterPath()
            path.moveTo(-11,-4)
            for x,y in [(-6,-4),(0,-9),(0,9),(-6,4),(-11,4)]:path.lineTo(x,y)
            path.closeSubpath();p.drawPath(path)
            if self.muted or not self.level:line(5,-3,11,3);line(5,3,11,-3)
            else:
                for radius in ([6,11] if self.level>=40 else [6]):
                    p.drawArc(QRectF(-radius,-radius,2*radius,2*radius),-46*16,92*16)
        p.restore()
        font=QFont();font.setPixelSize(15);font.setWeight(QFont.Weight.DemiBold);p.setFont(font)
        A=Qt.AlignmentFlag
        p.setPen(white)
        p.drawText(QRectF(82,20,172,24),A.AlignVCenter|A.AlignLeft,self.caption())
        p.setPen(lavender);p.drawText(QRectF(253,20,54,24),A.AlignVCenter|A.AlignRight,f'{self.level}%')
        p.setPen(no);p.setBrush(QColor('#504263'))
        p.drawRoundedRect(QRectF(82,52,225,7),3.5,3.5)
        bar=QLinearGradient(82,52,307,52)
        bar.setColorAt(0,QColor('#a984ef'));bar.setColorAt(1,QColor('#ebdcff'))
        p.setBrush(QColor('#9b86ab') if self.muted else bar)
        if self.level:p.drawRoundedRect(QRectF(82,52,2.25*min(100,self.level),7),3.5,3.5)
        p.end()

from PyQt6.QtDBus import QDBusConnection
from PyQt6.QtCore import QObject,pyqtSlot

class Sources(QObject):
    def __init__(self,view):
        import dbus
        super().__init__(view)
        self.view=view
        self.bus=dbus.SessionBus(private=True)
        self.qtbus=QDBusConnection.sessionBus()
        self.light='org.kde.ScreenBrightness'
        self.root='/org/kde/ScreenBrightness'
        self.name=None
        self.maximum=0
        self.current={}
        self.displays()
        for event,slot in [('BrightnessChanged',self.brightness),('DisplayAdded',self.displays),
                           ('DisplayRemoved',self.displays),('BrightnessRangeChanged',self.displays)]:
            if not self.qtbus.connect(self.light,self.root,self.light,event,slot):
                raise RuntimeError('Cannot observe '+event)
        self.env=QProcessEnvironment.systemEnvironment();self.env.insert('LC_ALL','C')
        self.watch=QProcess(view)
        self.watch.setProcessEnvironment(self.env)
        self.watch.readyReadStandardOutput.connect(self.events)
        self.watch.finished.connect(lambda *_:self.reconnect())
        self.watch.errorOccurred.connect(lambda *_:self.reconnect())
        self.reconnect_timer=QTimer(view);self.reconnect_timer.setSingleShot(True)
        self.reconnect_timer.timeout.connect(self.start)
        self.queries={}
        self.dirty=set()
        self.stopping=False
        for key in ('sink','source'):
            p=QProcess(view);p.setProcessEnvironment(self.env)
            p.finished.connect(lambda code,_,key=key:self.read(key,code))
            self.queries[key]=p
        self.start()

    @pyqtSlot()
    def displays(self,*_):
        import dbus
        def properties(path):
            return dbus.Interface(self.bus.get_object(self.light,path,introspect=False),
                                  'org.freedesktop.DBus.Properties')
        self.name=None
        try:
            for name in properties(self.root).Get(self.light,'DisplaysDBusNames',timeout=1):
                info=properties(self.root+'/'+name).GetAll(self.light+'.Display',timeout=1)
                if info.get('IsInternal') and info.get('MaxBrightness',0)>0:
                    self.name=str(name);self.maximum=int(info['MaxBrightness'])
                    return
        except dbus.DBusException:pass

    @pyqtSlot(str,int,str,str)
    def brightness(self,name,raw,*_):
        if not self.name:self.displays()
        if self.name==str(name) and self.maximum>0:
            self.view.show_level('Brightness',min(100,round(100*int(raw)/self.maximum)))

    def start(self):
        if self.stopping:return
        self.current.clear()
        self.watch.start('/usr/bin/pactl',['subscribe'])
        for key in self.queries:self.query(key)

    def reconnect(self):
        if not self.stopping:self.reconnect_timer.start(3500)

    def events(self):
        while self.watch.canReadLine():
            line=bytes(self.watch.readLine())
            for key in ('sink','source'):
                if b' on '+key.encode()+b' #' in line or b' on server ' in line:self.query(key)

    def query(self,key):
        p=self.queries[key]
        if p.state()!=QProcess.ProcessState.NotRunning:
            self.dirty.add(key)
        else:
            p.start('/usr/bin/wpctl',['get-volume','@DEFAULT_AUDIO_'+key.upper()+'@'])

    def read(self,key,code):
        if self.stopping:return
        raw=bytes(self.queries[key].readAllStandardOutput()).split()
        if code==0 and len(raw)>1 and raw[0]==b'Volume:':
            try:value=round(float(raw[1])*100)
            except (ValueError,OverflowError):value=None
            if value is not None:
                mute=b'[MUTED]' in raw
                previous=self.current.get(key)
                self.current[key]=(value,mute)
                if previous and previous!=self.current[key]:
                    if key=='sink':self.view.show_level('Volume',value,mute)
                    elif previous[1]!=mute:self.view.show_level('Microphone',value,mute)
        if key in self.dirty:
            self.dirty.remove(key)
            self.query(key)

    def stop(self):
        self.stopping=True
        self.reconnect_timer.stop()
        for p in (self.watch,*self.queries.values()):
            if p.state()!=QProcess.ProcessState.NotRunning:
                p.terminate()
                if not p.waitForFinished(600):p.kill();p.waitForFinished(600)
        self.bus.close()


def main():
    app=QApplication(['Output levels'])
    app.setQuitOnLastWindowClosed(False)
    app.setDesktopFileName('yrn-levels')
    if not app.platformName().startswith('wayland'):raise SystemExit('Wayland required')
    view=Capsule(True)
    sources=Sources(view)
    app.aboutToQuit.connect(sources.stop)
    timer=QTimer(app);timer.timeout.connect(lambda:None);timer.start(800)
    signal.signal(signal.SIGTERM,lambda *_:app.quit())
    signal.signal(signal.SIGINT,lambda *_:app.quit())
    print('Orbit ready, internal display',bool(sources.name),flush=True)
    return app.exec()

if __name__=='__main__':sys.exit(main())
