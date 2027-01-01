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
# The receiving object accepts status and focus notifications from the observer.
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
const homes = new Set();
let tucked = new Set();
const dialogStates = new Map();
let switchingHome = false, shownHome = null;
function recoverHome(w) {
    // KWin can give Home focus while a fullscreen player still covers every
    // pixel. A click on exposed desktop space must leave other windows alone.
    if (!w || !homes.has(w) || w.deleted || !w.active || w.lockScreen || switchingHome) return;
    const screen = w.output?.geometry;
    if (!screen) return;
    if (workspace.stackingOrder.some(c => {
        if (!c.fullScreen || c.minimized || c.hidden || !c.minimizable || !appOnScreen(c,w)) return false;
        const frame = c.frameGeometry;
        return frame && frame.x <= screen.x && frame.y <= screen.y &&
            frame.x + frame.width >= screen.x + screen.width && frame.y + frame.height >= screen.y + screen.height;
    })) w.objectName = homeName + "-reveal";
}
function appWindow(w) {
    // Switcher and taskbar visibility say nothing about whether a floating
    // window covers Home. Horizon's fullscreen player also shares our PID.
    if (!w || w.deleted || w.specialWindow || w.popupWindow || w.lockScreen ||
        !(w.normalWindow || w.dialog) || homes.has(w)) return false;
    return w.pid !== ION_PID || w.fullScreen || String(w.caption).startsWith("Fullscreen video");
}
function appOnScreen(w, home) {
    if (!appWindow(w) || w.output !== home.output) return false;
    return (w.onAllDesktops || w.desktops.indexOf(workspace.currentDesktop) !== -1) &&
        (!w.activities.length || w.activities.indexOf(workspace.currentActivity) !== -1);
}
function syncDialogs(clients, roots, selected) {
    // KWin propagates minimization and restoration to transient descendants
    // even across outputs. Correct affected families in parent-first order.
    const affected = new Set(roots), seen = new Set();
    function sync(c) {
        if (!appWindow(c) || !c.transientFor || seen.has(c)) return;
        seen.add(c);
        const parent = c.transientFor, id = String(c.internalId);
        if (!dialogStates.has(id) || parent.deleted) return;
        sync(parent);
        if (!affected.has(String(parent.internalId))) return;
        affected.add(id);
        const hide = c !== selected && (tucked.has(id) || dialogStates.get(id));
        if (c.minimized !== hide) c.minimized = hide;
    }
    clients.forEach(sync);
}
function offerHome(w) {
    if (w.pid !== ION_PID || !w.normalWindow || !w.wantsInput || homes.has(w)) return;
    // A native child (for example a WebEngine surface) can make Qt
    // recreate the top level as an ordinary, titled Wayland window.
    const layer = w.layer === 1 && w.skipTaskbar && !w.caption;
    const regular = String(w.desktopFileName) === "ion-workspace" &&
                    w.caption === "Workspace";
    // KWin retains objectName when the observer is reloaded, but its old
    // signal connections are gone. Track connections per script instance.
    if (!layer && !regular && w.objectName !== homeName && w.objectName !== homeName + "-reveal") return;
    homes.add(w);
    w.objectName = homeName;
    if (regular) {
        w.skipTaskbar = true;
        w.keepBelow = true;
        // Match the layer surface so activating Home keeps the current desktop.
        w.onAllDesktops = true;
    }
    w.skipSwitcher = false;
    // The switcher and the fullscreen recovery path use the same marker.
    w.objectNameChanged.connect(function() {
        if (w.objectName !== homeName + "-reveal") return;
        w.objectName = homeName;
        if (!w.active || switchingHome) return;
        // Minimizing a fullscreen client or its transient can briefly move
        // focus. Don't let that event undo a reveal in the middle of the loop.
        switchingHome = true;
        try {
            // Snapshot visibility before a parent can minimize its children.
            const clients = workspace.stackingOrder;
            for (const c of clients) {
                if (!appWindow(c) || !c.transientFor) continue;
                const id = String(c.internalId);
                if (!dialogStates.has(id)) dialogStates.set(id, c.minimized);
            }
            const visible = clients.filter(c => appOnScreen(c, w) && !c.minimized);
            for (const client of visible) {
                if (!client.minimized && client.minimizable) client.minimized = true;
            }
            for (const client of visible) {
                if (client.minimized) tucked.add(String(client.internalId));
            }
            if (tucked.size) syncDialogs(clients, tucked, null);
            else dialogStates.clear();
            if (!w.deleted && workspace.activeWindow !== w) workspace.activeWindow = w;
            // A queued switcher marker can follow the fullscreen recovery.
            if (shownHome !== w || visible.length)
                callDBus(ION_BUS, ION_PATH, "org.ionworkspace.WindowObserver", "HomeShown");
            shownHome = w;
        } finally { switchingHome = false; }
    });
}
function restoreFromHome(w) {
    if (switchingHome || !tucked.size || !appWindow(w)) return;
    const ids = tucked;
    tucked = new Set();
    const clients = workspace.windowList();
    for (const id of ids) {
        const c = clients.find(item => String(item.internalId) === id);
        if (c && !c.deleted && c.minimized) c.minimized = false;
    }
    syncDialogs(clients, ids, w);
    dialogStates.clear();
    if (!w.deleted && workspace.activeWindow !== w) workspace.activeWindow = w;
}
workspace.windowActivated.connect(function(w) {
    if (!w || switchingHome) return;
    callDBus(ION_BUS, ION_PATH, "org.ionworkspace.WindowObserver", "Activation", homes.has(w));
    shownHome = null;
    recoverHome(w);
    restoreFromHome(w);
});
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
workspace.windowRemoved.connect(function(w) {homes.delete(w);output();});
workspace.windowActivated.connect(output);
workspace.windowList().forEach(watch);
recoverHome(workspace.activeWindow);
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
    # Only validated UUIDs, fixed commands and integer rectangles reach KWin.
    return 'const moves='+json.dumps(commands)+';\n'+"""
for (const w of workspace.windowList()) {
    const cmd = moves["0_"+String(w.internalId)];
    if (!cmd || w.specialWindow || w.popupWindow || w.deleted || w.skipTaskbar ||
        !(w.normalWindow || w.dialog)) continue;
    if (cmd === "close") {
        // The fallback window list may include our own desktop surface.
        if (w.pid !== ION_PID && !w.lockScreen && w.closeable) w.closeWindow();
        continue;
    }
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
""".replace('ION_PID',str(os.getpid()))


class _Receiver(QObject):
    received=pyqtSignal(str)
    activated=pyqtSignal(bool)
    homeShown=pyqtSignal()

    @pyqtSlot(str)
    def Status(self,text):
        self.received.emit(text)

    @pyqtSlot(bool)
    def Activation(self,home):
        self.activated.emit(home)

    @pyqtSlot()
    def HomeShown(self):
        self.homeShown.emit()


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
        self._walk=QTimer(self,singleShot=True,interval=25)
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
            self._receiver.activated.connect(self._activated)
            self._receiver.homeShown.connect(self._home_shown)
            self._bus.connect('org.kde.kglobalaccel','/component/kwin','org.kde.kglobalaccel.Component',
                              'globalShortcutPressed',self._shortcut)
            self._registered=self._bus.registerObject(self._path,_INTERFACE,self._receiver,
                                        self._bus.RegisterOption.ExportAllSlots)
            self._ownerWatch=QDBusServiceWatcher(_SERVICE,self._bus,parent=self)
            self._ownerWatch.serviceOwnerChanged.connect(self._owner)
            QApplication.instance().aboutToQuit.connect(self.shutdown)
            QTimer.singleShot(0,self.refresh)

    @pyqtSlot(str,str,'qlonglong')
    def _shortcut(self,component,action,stamp):
        # A quick Alt+Tab can commit before the TabBox QML is ever shown.
        # Match only KWin's window cycle and its next immediate activation.
        if component=='kwin' and action in ('Walk Through Windows','Walk Through Windows (Reverse)'):
            self._walk.start()

    def _activated(self,home):
        if not self._walk.isActive():return
        self._walk.stop()
        if home:self.reveal_home(activate=False)

    def _home_shown(self):
        # The controls panel is a separate layer, not a minimizable KWin client.
        if self.live and self.host.center.isVisible():self.host.center.dismiss()

    def reveal_home(self,activate=True):
        if not self.live or not self._watching:return False
        code="""
const home = workspace.windowList().find(w => w.pid === ION_PID && !w.deleted &&
    w.objectName === "yrn-signature-home");
if (home && !workspace.activeWindow?.lockScreen) {
    if (ACTIVATE) {
        if (home.minimized) home.minimized = false;
        workspace.activeWindow = home;
    }
    if (home.active) home.objectName = "yrn-signature-home-reveal";
}
"""
        try:
            _script(code.replace('ION_PID',str(os.getpid())).replace('ACTIVATE',json.dumps(activate)),
                    'ion-home-'+uuid.uuid4().hex)
            return True
        except Exception:
            return False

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

    def request_close(self,wid):
        # The client may cancel its save prompt. Only the observer removes it.
        if not self._known(wid):return False
        try:
            _script(_move_code({wid:'close'}),'ion-window-close-'+uuid.uuid4().hex)
            return True
        except Exception:
            self.host.toast('KWin could not request that window to close.')
            return False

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
