"""Session-only links between real KWin windows and Ion widget geometry.

Window metadata stays in memory. Window placement runs only for UUIDs selected
by the user. No screen capture, compositing tricks or persistent KWin rules.
"""
import json
import os
import re
import tempfile
import uuid
import weakref
from functools import lru_cache

from PyQt6 import sip
from PyQt6.QtCore import QObject, QPoint, QEvent, QTimer, pyqtSignal, pyqtSlot
from PyQt6.QtDBus import QDBusConnection, QDBusServiceWatcher
from PyQt6.QtGui import QIcon
from PyQt6.QtWidgets import QApplication

import backend

_SERVICE='org.kde.KWin'
_INTERFACE='org.ionworkspace.WindowObserver'
_PLUGIN='ion-workspace-window-list-v1'
_ID=re.compile(r'0_\{[a-fA-F0-9]{8}-(?:[a-fA-F0-9]{4}-){3}[a-fA-F0-9]{12}\}')
_ALIASES={
    'Browser':('firefox','firefox_firefox','firefox-esr','brave','brave-browser','chromium','chromium-browser',
               'google-chrome','chrome','vivaldi','microsoft-edge','floorp','librewolf','zen','zen-browser',
               'org.mozilla.firefox','com.brave.browser','org.chromium.chromium','com.google.chrome'),
    'Files':('org.kde.dolphin','dolphin','org.gnome.nautilus','nautilus','thunar','nemo'),
    'Terminal':('org.kde.konsole','konsole','org.kde.yakuake','alacritty','kitty','gnome-terminal','org.gnome.console'),
    'GitHub':('github-desktop','io.github.shiftey.desktop'),
    'VS Code':('code','code-oss','code-insiders','codium','com.visualstudio.code'),
    'Spotify':('spotify','com.spotify.client'),
    'Teams':('teams','ms-teams','teams-for-linux','com.github.ismaelmartinez.teams_for_linux'),
    'Discord':('discord','com.discordapp.discord','vesktop','dev.vencord.vesktop'),
    'Steam':('steam','com.valvesoftware.steam'),
    'Obsidian':('obsidian','md.obsidian.obsidian'),
    'Performance':('org.kde.plasma-systemmonitor','plasma-systemmonitor'),
    'settings':('systemsettings','org.kde.systemsettings'),
}


def _key(s):
    return str(s).rsplit('/',1)[-1].casefold().removesuffix('.desktop')


@lru_cache(maxsize=1)
def _catalog():
    from gi.repository import Gio
    catalog={}
    for app in Gio.AppInfo.get_all():
        ident=app.get_id()
        if not ident or not app.should_show():continue
        icon=app.get_icon()
        entry=(ident,app.get_display_name(),icon.to_string() if icon else '')
        catalog[_key(ident)]=entry
        for key in (app.get_startup_wm_class(),app.get_executable(),app.get_display_name()):
            if key and _key(key) not in ('env','flatpak','snap','python3','electron','sh','bash'):
                catalog.setdefault(_key(key),entry)
    return catalog


def _record(item):
    wid,title,desktop,wmclass,active,minimized=item
    if not _ID.fullmatch(wid):return None
    key=_key(desktop or wmclass)
    if key in ('ion-workspace','ion workspace','plasmashell','org.kde.plasmashell','kwin_wayland'):return None
    if not title and not desktop:return None
    try:
        catalog=_catalog()
    except (ImportError,AttributeError,RuntimeError,OSError):
        catalog={}
    entry=catalog.get(key) or catalog.get(_key(wmclass))
    if entry:
        desktop,app,icon=entry
    else:
        desktop=key+'.desktop' if key else ''
        app=wmclass or key or title
        icon=key
    return dict(id=wid,title=title or app,desktop=desktop,app=app,icon=icon,
                active=bool(active),minimized=bool(minimized),wmclass=wmclass)


# KWin delivers updates directly to this process's unique session-bus name.
# The receiving object exposes only a metadata callback, never a command API.
_OBSERVE="""
const output = function() {
    const rows = [];
    for (const w of workspace.windowList()) {
        if (w.deleted || w.skipTaskbar || w.specialWindow || w.popupWindow ||
            !(w.normalWindow || w.dialog) || w.pid === ION_PID) continue;
        rows.push(["0_"+String(w.internalId), String(w.caption || "").slice(0,512),
                   String(w.desktopFileName || ""), String(w.resourceClass || ""),
                   !!w.active, !!w.minimized]);
    }
    callDBus(ION_BUS, ION_PATH, "org.ionworkspace.WindowObserver", "Status", JSON.stringify(rows));
};
// Only the workspace process may contribute a Home tile. Its interactive
// bottom layer is distinct from its top-level controls and regular clients.
const homeName = "yrn-signature-home";
let tucked = [];
function appOnScreen(w, home) {
    if (!w || w.deleted || w.specialWindow || w.popupWindow || w.skipTaskbar ||
        w.skipSwitcher || !w.normalWindow || w.pid === ION_PID || !w.wantsInput ||
        w.output !== home.output) return false;
    return (w.onAllDesktops || w.desktops.indexOf(workspace.currentDesktop) !== -1) &&
        (!w.activities.length || w.activities.indexOf(workspace.currentActivity) !== -1);
}
function offerHome(w) {
    if (w.pid !== ION_PID || !w.normalWindow || !w.wantsInput ||
        w.objectName === homeName) return;
    // A native child (for example a WebEngine surface) can make Qt
    // recreate the top level as an ordinary, titled Wayland window.
    const layer = w.layer === 1 && w.skipTaskbar && !w.caption;
    const regular = String(w.desktopFileName) === "ion-workspace" &&
                    w.caption === "Workspace";
    if (!layer && !regular) return;
    w.objectName = homeName;
    if (regular) {
        w.skipTaskbar = true;
        w.keepBelow = true;
    }
    w.skipSwitcher = false;
    // Clicking an exposed widget must never minimize the user's applications.
    // Only explicit switcher selections request a reveal on our own surface.
    w.objectNameChanged.connect(function() {
        if (w.objectName !== homeName + "-reveal") return;
        w.objectName = homeName;
        if (!w.active) return;
        for (const client of workspace.stackingOrder) {
            if (!appOnScreen(client, w) || client.minimized || !client.minimizable) continue;
            client.minimized = true;
            if (client.minimized) tucked.push(String(client.internalId));
        }
    });
}
function restoreFromHome(w) {
    if (!tucked.length || !w || w.specialWindow || w.skipTaskbar ||
        w.skipSwitcher || !w.normalWindow || w.pid === ION_PID) return;
    const ids = tucked;
    tucked = [];
    const clients = workspace.windowList();
    for (const id of ids) {
        const c = clients.find(item => String(item.internalId) === id);
        if (c && !c.deleted && c.minimized) c.minimized = false;
    }
    if (!w.deleted && workspace.activeWindow !== w) workspace.activeWindow = w;
}
workspace.windowActivated.connect(restoreFromHome);
const watch = function(w) {
    offerHome(w);
    if (w.pid === ION_PID) {
        w.desktopFileNameChanged.connect(function() { offerHome(w); });
        w.captionChanged.connect(function() { offerHome(w); });
    }
    if (!w.normalWindow && !w.dialog) return;
    for (const signal of [w.captionChanged,w.minimizedChanged,w.desktopFileNameChanged,
                          w.windowClassChanged,w.skipTaskbarChanged]) {
        if (signal && signal.connect) signal.connect(output);
    }
};
workspace.windowAdded.connect(function(w) {watch(w);output();});
workspace.windowRemoved.connect(output);
workspace.windowActivated.connect(output);
workspace.windowList().forEach(watch);
output();
"""


def _script(code,name,keep=False):
    """Run a temporary script via the session API and remove its source."""
    import dbus
    from system_native import method
    bus=dbus.SessionBus(private=True)
    def manager(op,*args):
        return method(bus,_SERVICE,'/Scripting','org.kde.kwin.Scripting',op,*args)
    try:
        if manager('isScriptLoaded',name):
            if code is None or keep:manager('unloadScript',name)
            else:raise ValueError('A window request is already in progress.')
        if code is None:return
        # This directory is writable only by the desktop user.
        with tempfile.NamedTemporaryFile('w',suffix='.js',dir=os.environ.get('XDG_RUNTIME_DIR')) as f:
            f.write(code);f.flush()
            index=manager('loadScript',f.name,name)
            if index<0:raise RuntimeError('KWin did not accept the window script.')
            done=False
            try:
                method(bus,_SERVICE,'/Scripting/Script'+str(index),'org.kde.kwin.Script','run')
                done=True
            finally:
                if not keep or not done:manager('unloadScript',name)
    finally:
        bus.close()


def _move_code(commands):
    # Only validated UUIDs, booleans and integer rectangles reach KWin.
    return 'const moves='+json.dumps(commands)+';\n'+"""
for (const w of workspace.windowList()) {
    const cmd = moves["0_"+String(w.internalId)];
    if (!cmd || w.specialWindow || w.popupWindow || w.deleted || w.skipTaskbar ||
        !(w.normalWindow || w.dialog)) continue;
    if (cmd === "minimize") {
        if (w.minimizable) w.minimized=true;
        continue;
    }
    if (cmd === "restore") {
        if (w.minimized) w.minimized=false;
        continue;
    }
    const [x,y,width,height,focus]=cmd;
    if (focus) {
        if (w.fullScreen) w.fullScreen=false;
        w.setMaximize(false,false);
        w.minimized=false;
    } else if (w.fullScreen || w.minimized) continue;
    if (w.moveable && w.resizeable) w.frameGeometry={x:x,y:y,width:width,height:height};
    else if (w.moveable) {
        const g=w.frameGeometry;
        w.frameGeometry={x:x,y:y,width:g.width,height:g.height};
    }
    if (focus) workspace.activeWindow=w;
}
"""


class _Receiver(QObject):
    received=pyqtSignal(str)

    @pyqtSlot(str)
    def Status(self,text):
        self.received.emit(text)


class WindowLinks(QObject):
    changed=pyqtSignal()

    def __init__(self,host):
        super().__init__(host)
        self.host=host
        self.windows=[]
        self.live=os.environ.get('ION_LIVE')=='1' and not backend.DEV
        self._bound=weakref.WeakKeyDictionary()
        self._last={}
        self._parked=set()
        self._pending_fit=weakref.WeakKeyDictionary()
        self._latest=""
        self._path='/IonWindowLinks/w'+uuid.uuid4().hex
        self._watching=False
        self._pending=False
        self._events=QTimer(self)
        self._events.setSingleShot(True)
        self._events.timeout.connect(self._update)
        self._settle=QTimer(self)
        self._settle.setSingleShot(True)
        self._settle.timeout.connect(self._follow)
        self._health=QTimer(self)
        self._health.timeout.connect(self.refresh)
        if self.live:
            self._bus=QDBusConnection.sessionBus()
            self._receiver=_Receiver(self)
            self._receiver.received.connect(self._receive)
            self._registered=self._bus.registerObject(self._path,_INTERFACE,self._receiver,
                                        self._bus.RegisterOption.ExportAllSlots)
            self._ownerWatch=QDBusServiceWatcher(_SERVICE,self._bus,parent=self)
            self._ownerWatch.serviceOwnerChanged.connect(self._owner)
            QApplication.instance().aboutToQuit.connect(self.shutdown)
            QTimer.singleShot(0,self.refresh)

    def shutdown(self):
        if not self.live:return
        self.release_parked(self._parked)
        self.live=False
        self._health.stop();self._settle.stop();self._events.stop()
        if self._registered:self._bus.unregisterObject(self._path)
        if self._watching:
            try:_script(None,_PLUGIN)
            except Exception:pass
        self._watching=False

    def refresh(self):
        if not self.live:return
        if self._registered:
            try:
                if self._watching:return
                script=_OBSERVE.replace('ION_BUS',json.dumps(self._bus.baseService()))
                script=script.replace('ION_PATH',json.dumps(self._path)).replace('ION_PID',str(os.getpid()))
                _script(script,_PLUGIN,True)
                self._watching=True
                self._health.stop()
                QTimer.singleShot(1500,self._check_listener)
                return
            except Exception:
                self._watching=False
        self._health.start(3500)
        if self._pending:return
        self._pending=True
        def fallback(data,error):
            self._pending=False
            if not self.live or self._watching or error:return
            self._set([dict(id=k,title=t,icon=i,app=i or t,desktop='',active=False,
                            minimized=False,wmclass=i) for k,t,_,i in data[0] if _ID.fullmatch(k)])
        self.host.api.rpc('systemStatus',{'page':'windows'},fallback)

    def _check_listener(self):
        if self.live and self._watching and not self._latest:
            try:_script(None,_PLUGIN)
            except Exception:pass
            self._watching=False
            self._registered=False
            self._bus.unregisterObject(self._path)
            self.refresh()

    def _owner(self,name,old,new):
        if name==_SERVICE:
            self._watching=False
            self._latest=""
            if new:QTimer.singleShot(750,self.refresh)

    def _receive(self,text):
        if not self.live or len(text)>4_000_000:return
        self._latest=text
        if not self._events.isActive():self._events.start(50)

    def _update(self):
        try:
            result=[]
            for item in json.loads(self._latest):
                if not isinstance(item,list) or len(item)!=6 or not all(isinstance(x,str) for x in item[:4]):continue
                entry=_record(item)
                if entry:result.append(entry)
        except (ValueError,TypeError,RecursionError,RuntimeError):return
        self._set(result)

    def _set(self,items):
        items=list({record["id"]:record for record in items}.values())
        if items==self.windows:return
        self.windows=items
        ids={w['id'] for w in items}
        self._parked.intersection_update(ids)
        for widget,wid in list(self._bound.items()):
            if wid not in ids:self.unbind(widget)
        self.changed.emit()

    def for_app(self,name):
        ids=set(_ALIASES.get(name,()))|{_key(name)}
        return [w for w in self.windows if ids.intersection(
            _key(w.get(k,'')) for k in ('desktop','app','wmclass'))]

    def icon(self,record):
        key=record.get('icon','')
        icon=QIcon(key) if os.path.isabs(key) else QIcon.fromTheme(key)
        if icon.isNull():icon=self.host.api.icon('Apps')
        return icon

    def _known(self,wid):
        return self.live and isinstance(wid,str) and _ID.fullmatch(wid) and any(w['id']==wid for w in self.windows)

    def activate(self,wid):
        if not self._known(wid):return False
        self.host.api.rpc('systemAction',dict(action='activate',value=wid))
        return True

    def toggle(self,wid):
        if not self._known(wid):return False
        if any(w['id']==wid and w['active'] for w in self.windows):
            return self._move({wid:'minimize'})
        return self.activate(wid)

    def _restored(self,ids):
        # A second tab switch can arrive before the next coalesced KWin event.
        self._parked.difference_update(ids)
        self.windows=[dict(w,minimized=False) if w['id'] in ids and w['minimized'] else w for w in self.windows]

    def park(self,wid):
        if (self._known(wid) and wid not in self._parked and
                any(w['id']==wid and not w['minimized'] for w in self.windows)):
            if self._move({wid:'minimize'}):self._parked.add(wid)

    def release_parked(self,ids):
        # Only undo minimizations explicitly made by this window group.
        owned={w for w in ids if w in self._parked and self._known(w)}
        if owned and self._move({w:'restore' for w in owned}):
            self._restored(owned)

    def bind(self,widget,wid):
        if not self._known(wid):return False
        for other,linked in list(self._bound.items()):
            if linked==wid or other is widget:self.unbind(other)
        self._bound[widget]=wid
        parent=widget
        while parent is not None:
            parent.installEventFilter(self)
            if parent is self.host:break
            parent=parent.parentWidget()
        token=object()
        self._pending_fit[widget]=token
        def initial_fit():
            if self._pending_fit.get(widget) is not token:return
            self._pending_fit.pop(widget,None)
            if not sip.isdeleted(widget) and self._bound.get(widget)==wid:self.fit(widget)
        QTimer.singleShot(80,initial_fit)
        return True

    def unbind(self,widget):
        self._pending_fit.pop(widget,None)
        wid=self._bound.pop(widget,None)
        if wid:self._last.pop(wid,None)

    def place_group(self,widget,active,park):
        """Request the initial fit and inactive minimizations in one KWin call."""
        if self._bound.get(widget)!=active or not all(self._known(i) for i in [active,*park]):
            return False
        self._pending_fit.pop(widget,None)
        rect=self._box(widget)
        if not rect:return False
        commands={active:rect+[True]}
        commands.update({wid:'minimize' for wid in park})
        if not self._move(commands):return False
        self._last[active]=rect
        self._restored({active})
        self._parked.update(park)
        return True

    def eventFilter(self,obj,event):
        if self._bound and event.type() in (QEvent.Type.Resize,QEvent.Type.Move,QEvent.Type.Show):
            self._settle.start(185)
        return False

    def _box(self,widget):
        if sip.isdeleted(widget) or not widget.isVisible():return None
        p=widget.mapTo(self.host,QPoint())+self.host.screen().geometry().topLeft()
        w,h=widget.width(),widget.height()
        if w<100 or h<75:return None
        return [p.x(),p.y(),w,h]

    def fit(self,widget):
        wid=self._bound.get(widget)
        if not self._known(wid):return False
        rect=self._box(widget)
        if not rect:return False
        self._last[wid]=rect
        placed=self._move({wid:rect+[True]})
        if placed:self._restored({wid})
        return placed

    def _follow(self):
        commands={}
        for widget,wid in list(self._bound.items()):
            rect=self._box(widget)
            if rect and self._known(wid) and self._last.get(wid)!=rect:
                commands[wid]=rect+[False]
                self._last[wid]=rect
        if commands:self._move(commands)

    def _move(self,commands):
        try:
            _script(_move_code(commands),'ion-window-place-'+uuid.uuid4().hex)
            return True
        except Exception:
            self.host.toast('KWin could not place that window. Open it from the sidebar.')
            return False
