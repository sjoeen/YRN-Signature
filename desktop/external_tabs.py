"""Cycle accessible native tabs on a direct user gesture, scoped to one KWin ID.

The accessibility bus is queried only for the app owning the requested window.
No keyboard injection, global mouse hook, web document traversal or saved data.
"""
import os,re,time
from collections import deque
import dbus

_NOT_SUPPORTED='No accessible tabs for this window. Use its own tab bar.'
_CHANGED='The selected window changed. Try again.'
_ACC='org.a11y.atspi.Accessible'
_A11Y='org.a11y.atspi.'
_PROPS='org.freedesktop.DBus.Properties'
_ID=re.compile(r'0_\{[a-fA-F0-9]{8}-(?:[a-fA-F0-9]{4}-){3}[a-fA-F0-9]{12}\}')
# AT-SPI Role and StateType, using the native D-Bus API.
_TABLIST,_TAB=38,37
_VISIBLE,_SHOWING,_SELECTED,_ENABLED=30,25,23,8
# Traverse only chrome containers. In particular skip text, documents and web views.
_CONTAINERS={16,20,23,30,39,46,49,53,63,67,69,75,78,85,86,99}
def _name(s):
    return ' '.join(str(s).replace('\u200e','').replace('\u200f','').strip().split())
def _match(a,b):
    a,b=_name(a),_name(b)
    return bool(a and b and (a==b or any(a.startswith(b+sep) or b.startswith(a+sep) for sep in (' — ',' – ',' - '))))

class Selector:
    def __init__(self,session,wid):
        self.session=session
        self.wid=wid
        self.end=time.monotonic()+2.0
        self.bus=None
        self.owner=None
    def call(self,bus,dest,path,interface,op,*args):
        left=self.end-time.monotonic()
        if left<=0:raise ValueError('This app took too long to respond.')
        meth=bus.get_object(dest,path,introspect=False).get_dbus_method(op,interface)
        return meth(*args,timeout=min(.65,left))
    def info(self):
        row=self.call(self.session,'org.kde.KWin','/KWin','org.kde.KWin','getWindowInfo',self.wid[2:])
        pid=int(row.get('pid',0))
        title=_name(row.get('caption',''))
        if pid<=1 or pid==os.getpid() or not title:raise ValueError(_CHANGED)
        return pid,title
    def request(self,node,interface,op,*args):
        if node[0]!=self.owner:raise ValueError(_CHANGED)
        return self.call(self.bus,node[0],node[1],interface,op,*args)
    def children(self,node):
        return [tuple(c) for c in self.request(node,_ACC,'GetChildren') if c[0]==self.owner]
    def role(self,node):return int(self.request(node,_ACC,'GetRole'))
    def state(self,node):
        return int(self.request(node,_ACC,'GetState')[0])
    def name(self,node):
        return str(self.request(node,_PROPS,'Get',_ACC,'Name'))
    def frame(self):
        roots=self.call(self.bus,'org.a11y.atspi.Registry','/org/a11y/atspi/accessible/root',_ACC,'GetChildren')
        frames=[]
        for dest,path in roots:
            if not dest.startswith(':'):continue
            try:
                pid=int(self.call(self.bus,'org.freedesktop.DBus','/org/freedesktop/DBus',
                                  'org.freedesktop.DBus','GetConnectionUnixProcessID',dest))
            except dbus.DBusException:continue
            if pid!=self.pid:continue
            self.owner=dest
            for frame in self.children((dest,path)):
                if _match(self.name(frame),self.caption):frames.append(frame)
        if len(frames)!=1:raise ValueError(_NOT_SUPPORTED)
        self.owner=frames[0][0]
        return frames[0]
    def tabs(self,node):
        tabs=[];selected=[]
        # SelectChild indexes the original list, including embedded processes.
        # Do not inspect foreign nodes or renumber the remaining children.
        for index,child in enumerate(self.request(node,_ACC,'GetChildren')):
            if child[0]!=self.owner:continue
            tab=tuple(child)
            if self.role(tab)!=_TAB:continue
            state=self.state(tab)
            if not state & (1<<_ENABLED):continue
            if state & (1<<_SELECTED):selected.append(len(tabs))
            tabs.append((index,tab))
        if len(tabs)>=2 and len(selected)==1:return tabs,selected[0]
    def find(self,root):
        queue=deque([(root,0)]);seen=set();bars=[]
        while queue:
            node,level=queue.popleft()
            if node in seen:continue
            if len(seen)>=180:raise ValueError(_NOT_SUPPORTED)
            seen.add(node)
            role=self.role(node)
            if role==_TABLIST:
                state=self.state(node)
                if state & (1<<_VISIBLE) and state & (1<<_SHOWING):
                    result=self.tabs(node)
                    if result:bars.append((node,result))
                if len(bars)>1:raise ValueError('Several tab bars are available. Use the one you want inside the app.')
            elif (node==root or role in _CONTAINERS) and level<10:
                queue.extend((c,level+1) for c in self.children(node))
        if not bars:raise ValueError(_NOT_SUPPORTED)
        return bars[0]
    def run(self,step):
        self.pid,self.caption=self.info()
        address=self.call(self.session,'org.a11y.Bus','/org/a11y/bus','org.a11y.Bus','GetAddress')
        self.bus=dbus.bus.BusConnection(str(address))
        frame=self.frame()
        bar,(tabs,current)=self.find(frame)
        target=(current+step)%len(tabs)
        index,node=tabs[target]
        if self.info()!=(self.pid,self.caption) or self.tabs(bar)!=(tabs,current):raise ValueError(_CHANGED)
        interfaces=self.request(bar,_ACC,'GetInterfaces')
        if _A11Y+'Selection' in interfaces:
            try:
                if self.request(bar,_A11Y+'Selection','SelectChild',dbus.Int32(index)):
                    return target+1,len(tabs)
            except dbus.DBusException as exc:
                if exc.get_dbus_name()!='org.freedesktop.DBus.Error.UnknownMethod':raise
        # Only allow explicit tab activation actions on the same tab node.
        if _A11Y+'Action' in self.request(node,_ACC,'GetInterfaces'):
            for i,action in enumerate(self.request(node,_A11Y+'Action','GetActions')):
                if str(action[0]).casefold() not in ('activate','press','select','click','switch'):continue
                if self.tabs(bar)!=(tabs,current) or self.info()!=(self.pid,self.caption):raise ValueError(_CHANGED)
                if self.request(node,_A11Y+'Action','DoAction',dbus.Int32(i)):return target+1,len(tabs)
                break
        raise ValueError(_NOT_SUPPORTED)

def cycle(wid,step):
    if not isinstance(wid,str) or not _ID.fullmatch(wid) or type(step)!=int or step not in (-1,1):
        raise ValueError('Choose a running window and a tab direction.')
    session=dbus.SessionBus(private=True)
    selector=Selector(session,wid)
    try:
        return selector.run(step)
    except dbus.DBusException:
        raise ValueError(_NOT_SUPPORTED) from None
    finally:
        if selector.bus is not None:selector.bus.close()
        session.close()
