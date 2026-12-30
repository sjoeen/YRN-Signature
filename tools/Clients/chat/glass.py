#!/usr/bin/python3
"""Glass faces for the packaged ChatGPT XWayland title buttons.

The three round surfaces are X11 children of the client, with empty input
regions. The app still paints its own frame and owns every input event. Only
the resizable primary window layout is supported. No keyboard, pointer,
window text or screen capture is needed by this service.
"""
import ctypes as c
import functools
import math
import os
from pathlib import Path
import signal
import sys

from PyQt6.QtCore import QCoreApplication, QTimer, QSocketNotifier, QRectF, QPointF, Qt
from PyQt6.QtGui import QPainter, QImage, QColor, QPen

I,U,L,P,S = c.c_int,c.c_uint,c.c_ulong,c.c_void_p,c.c_char_p
X=c.CDLL('libX11.so.6')
Ext=c.CDLL('libXext.so.6')
class Rect(c.Structure):
    _fields_=[('x',c.c_short),('y',c.c_short),('width',c.c_ushort),('height',c.c_ushort)]

def bind(lib,name,result,*args):
    fn=getattr(lib,name)
    fn.restype=result
    fn.argtypes=args
    return fn

display=bind(X,'XOpenDisplay',P,S)(None)
if not display:raise SystemExit('X11 display unavailable.')
def api(name,result,*args,lib=X):
    return functools.partial(bind(lib,name,result,P,*args),display)
root=api('XDefaultRootWindow',L)()
sync=api('XSync',I,I)
flush=api('XFlush',I)
free=bind(X,'XFree',I,P)
geometry=api('XGetGeometry',I,L,P,P,P,P,P,P,P)
get=api('XGetWindowProperty',I,L,L,L,L,I,L,P,P,P,P,P)
lookup=api('XInternAtom',L,S,I)
select=api('XSelectInput',I,L,L)
make=api('XCreateSimpleWindow',L,L,I,I,U,U,U,L,L)
move=api('XMoveWindow',I,L,I,I)
destroy=api('XDestroyWindow',I,L)
show=api('XMapRaised',I,L)
shape=api('XShapeCombineRectangles',None,L,I,I,I,P,I,I,I,lib=Ext)
newpix=api('XCreatePixmap',L,L,U,U,U)
release=api('XFreePixmap',I,L)
newgc=api('XCreateGC',P,L,L,P)
freegc=api('XFreeGC',I,P)
color=api('XSetForeground',I,P,L)
line=api('XDrawLine',I,L,P,I,I,I,I)
background=api('XSetWindowBackgroundPixmap',I,L,L)
pending=api('XPending',I)
nextevent=api('XNextEvent',I,P)
PROPERTY=1<<22
STRUCTURE=1<<17

@c.CFUNCTYPE(I,P,P)
def xerror(d,e):
    # Window destruction and property reads may cross in flight.
    return 0

@functools.lru_cache(None)
def atom(name):return lookup(name.encode('ascii'),0)

def prop(w,key):
    fmt=I();typ=L();count=L();rest=L();pointer=P()
    result=get(w,atom(key),0,4096,0,0,c.byref(typ),c.byref(fmt),c.byref(count),c.byref(rest),c.byref(pointer))
    try:
        if result or not pointer or rest.value:return ()
        if fmt.value==8:return c.string_at(pointer,count.value)
        if fmt.value==32:return tuple(c.cast(pointer,c.POINTER(L))[:count.value])
        return ()
    finally:
        if pointer:free(pointer)

def bounds(w):
    parent=L();x=I();y=I();width=U();height=U();border=U();depth=U()
    if geometry(w,*(c.byref(v) for v in (parent,x,y,width,height,border,depth))):
        return width.value,height.value,depth.value
    return 0,0,0

def client(w):
    name=prop(w,'WM_CLASS')
    if not isinstance(name,bytes) or name.rstrip(b'\0').split(b'\0')[-1].lower()!=b'chatgpt':return False
    pid=prop(w,'_NET_WM_PID')
    if not isinstance(pid,tuple) or len(pid)!=1:return False
    try:return os.readlink('/proc/%d/exe'%pid[0])=='/usr/lib/chatgpt/ChatGPT'
    except OSError:return False

def layout(w):
    if prop(w,'WM_TRANSIENT_FOR') or atom('_NET_WM_WINDOW_TYPE_NORMAL') not in prop(w,'_NET_WM_WINDOW_TYPE'):return
    hints=prop(w,'WM_NORMAL_HINTS')
    if not isinstance(hints,tuple) or len(hints)<7 or not hints[0]&16:return
    # The signed-in main window has a 480 x 600 DIP minimum. A login or
    # pop-out has different controls. Never guess dimensions for those.
    factor=hints[5]/480
    if not 0.9<=factor<=3.5 or abs(hints[6]-factor*600)>1:return
    state=prop(w,'_NET_WM_STATE')
    if any(atom('_NET_WM_STATE_'+n) in state for n in ('FULLSCREEN','HIDDEN','SHADED')):return
    if any(prop(w,'_NET_FRAME_EXTENTS')):return
    allowed=prop(w,'_NET_WM_ALLOWED_ACTIONS')
    if not all(atom('_NET_WM_ACTION_'+n) in allowed for n in ('MINIMIZE','MAXIMIZE_HORZ','MAXIMIZE_VERT','CLOSE')):return
    width,height,depth=bounds(w)
    if width<hints[5] or height<hints[6] or depth not in (24,32):return
    unit=round(32*factor)
    return width,unit,depth,all(atom('_NET_WM_STATE_MAXIMIZED_'+side) in state for side in ('VERT','HORZ'))

def artwork(n,role,active,maximized):
    im=QImage(n,n,QImage.Format.Format_RGB32)
    im.fill(QColor(('#664a70' if role==0 else '#4c3b63') if active else ('#503a54' if role==0 else '#3d304e')))
    p=QPainter(im);p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.scale(n/30,n/30)
    pen=QPen(QColor('#f5efff' if active else '#c5b8d9'),1.45)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap);pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    def stroke(x,y,u,v):p.drawLine(QPointF(x,y),QPointF(u,v))
    if role==0:
        stroke(10,10,20,20);stroke(20,10,10,20)
    elif role==2:stroke(9.5,15,20.5,15)
    elif maximized:
        p.drawRect(QRectF(9,12,9,9))
        stroke(12,10,12,9);stroke(12,9,21,9);stroke(21,9,21,18);stroke(21,18,20,18)
    else:
        stroke(9,21,21,9)
        for a,b,u,v in [(9,21,9,15),(9,21,15,21),(21,9,15,9),(21,9,21,15)]:stroke(a,b,u,v)
    p.end()
    return im

def face(w,x,y,n,depth,role,active,maximized):
    im=artwork(n,role,active,maximized)
    child=make(w,x,y,n,n,0,0,0)
    # Never map until input transparency has been set.
    shape(child,2,0,0,None,0,0,0)
    half=n/2
    rows=(Rect*n)()
    pix=newpix(w,n,n,depth);gc=newgc(pix,0,None)
    for j in range(n):
        inset=round(half-math.sqrt(half**2-(j+.5-half)**2))
        rows[j]=Rect(inset,j,n-2*inset,1)
        i=inset
        while i<n-inset:
            pixel=im.pixel(i,j)
            end=i+1
            while end<n-inset and im.pixel(end,j)==pixel:end+=1
            color(gc,pixel);line(pix,gc,i,j,end-1,j)
            i=end
    shape(child,0,0,0,rows,n,0,0)
    background(child,pix)
    freegc(gc);release(pix)
    show(child)
    return child

class Faces:
    def __init__(self):
        self.children={}
        self.known=set()
        version,minor=I(),I()
        if not api('XShapeQueryVersion',I,P,P,lib=Ext)(c.byref(version),c.byref(minor)) or (version.value,minor.value)<(1,1):
            raise RuntimeError('Input transparency unavailable.')
        select(root,PROPERTY)
        self.refresh()

    def drop(self,w):
        record=self.children.pop(w,None)
        if record:
            for x in record[-1]:destroy(x)

    def update(self,w):
        details=layout(w)
        if not details:
            self.drop(w);return
        width,unit,depth,maximized=details
        active=prop(root,'_NET_ACTIVE_WINDOW')==(w,)
        n=round(unit*.83)
        y=round(unit*23/32-n/2)
        xs=[width-round((i+.5)*unit+n/2) for i in range(3)]
        signature=unit,depth,maximized,active
        old=self.children.get(w)
        if old and old[0]==signature:
            if old[1]!=width:
                for child,x in zip(old[-1],xs):move(child,x,y)
            children=old[-1]
        else:
            self.drop(w)
            children=[face(w,x,y,n,depth,i,active,maximized) for i,x in enumerate(xs)]
        self.children[w]=(signature,width,children)

    def refresh(self):
        clients={w for w in prop(root,'_NET_CLIENT_LIST') if client(w)}
        for w in self.known-clients:
            self.drop(w);select(w,0)
        for w in clients-self.known:select(w,PROPERTY|STRUCTURE)
        self.known=clients
        for w in clients:self.update(w)
        flush()

    def stop(self):
        for w in list(self.children):self.drop(w)
        sync(0)

    def drain(self,*_):
        event=(L*24)()
        again=False
        while pending():
            nextevent(c.byref(event))
            if event[0]==28:
                if event[5] in tracked:again=True
            elif event[0] in (17,18,19,22):again=True
        if again:self.refresh()

tracked={atom(k) for k in ('_NET_CLIENT_LIST','_NET_ACTIVE_WINDOW','_NET_WM_STATE','_NET_WM_ALLOWED_ACTIONS','WM_NORMAL_HINTS','_NET_FRAME_EXTENTS','_NET_WM_WINDOW_TYPE','WM_TRANSIENT_FOR','WM_CLASS','_NET_WM_PID')}
def main():
    app=QCoreApplication(['Glass window buttons'])
    bind(X,'XSetErrorHandler',P,P)(xerror)
    faces=Faces()
    fd=api('XConnectionNumber',I)()
    watch=QSocketNotifier(fd,QSocketNotifier.Type.Read)
    watch.activated.connect(faces.drain)
    tick=QTimer()
    tick.timeout.connect(faces.drain);tick.start(750)
    signal.signal(signal.SIGTERM,lambda *_:app.quit())
    signal.signal(signal.SIGINT,lambda *_:app.quit())
    faces.drain()
    print('Glass ready. Matched primary windows',len(faces.children),flush=True)
    try:return app.exec()
    finally:
        watch.setEnabled(False);tick.stop();faces.stop()
        api('XCloseDisplay',I)()
if __name__=='__main__':sys.exit(main())
