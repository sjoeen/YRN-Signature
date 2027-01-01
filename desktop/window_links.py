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
from PyQt6.QtDBus import QDBusConnection, QDBusMessage, QDBusServiceWatcher
from PyQt6.QtGui import QIcon
from PyQt6.QtWidgets import QApplication

import backend

_SERVICE='org.kde.KWin'
_LOCKER='org.freedesktop.ScreenSaver'
_INTERFACE='org.ionworkspace.WindowObserver'
_PLUGIN='ion-workspace-window-list-v1'
_ID=re.compile(r'0_\{[a-fA-F0-9]{8}-(?:[a-fA-F0-9]{4}-){3}[a-fA-F0-9]{12}\}')
_BRAVE=('brave','brave-browser','brave-browser-stable','com.brave.browser')
_ALIASES={
    'Browser':('firefox','firefox_firefox','firefox-esr',*_BRAVE,'chromium','chromium-browser',
               'google-chrome','chrome','vivaldi','microsoft-edge','floorp','librewolf','zen','zen-browser',
               'org.mozilla.firefox','org.chromium.chromium','com.google.chrome'),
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


def is_brave(record):
    """Use the app's desktop ID or window class, never the page title."""
    return bool(record) and any(_key(record.get(key,'')) in _BRAVE for key in ('desktop','wmclass'))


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
    wid,title,desktop,wmclass,active,minimized=item[:6]
    normal=len(item)==6 or item[6] is True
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
                active=bool(active),minimized=bool(minimized),wmclass=wmclass,normal=normal,
                tucked=len(item)>7 and item[7] is True)


# Use the tile's output before expanding to Brave's minimum client size. A new
# window may still be on another monitor. Client-side shadows are not borders.
_BRAVE_FRAME="""
function normalBraveFrame(w, rect) {
    const center = {x:rect.x + rect.width/2, y:rect.y + rect.height/2};
    const screen = workspace.screenAt?.(center)?.geometry || w.output?.geometry;
    const min = w.minSize, frame = w.frameGeometry, client = w.clientGeometry;
    if (min) {
        const border = axis => frame && client ? Math.max(0, frame[axis] - client[axis]) : 0;
        rect.width = Math.max(rect.width, Math.ceil(min.width + border("width")));
        rect.height = Math.max(rect.height, Math.ceil(min.height + border("height")));
    }
    if (screen) {
        rect.width = Math.min(rect.width, screen.width);
        rect.height = Math.min(rect.height, screen.height);
        rect.x = Math.max(screen.x, Math.min(rect.x, screen.x + screen.width - rect.width));
        rect.y = Math.max(screen.y, Math.min(rect.y, screen.y + screen.height - rect.height));
    }
    return rect;
}
"""

# A newly mapped lock surface may be visible before KWin gives it focus.
_HOME_LOCK="""
function lockerWindow(w) {
    if (!w || w.deleted) return false;
    if (w.lockScreen) return true;
    // KWin 6.7 exposes lockScreen on EffectWindow only. The Wayland
    // locker is a compositor-owned, untitled layer covering one output.
    if (!w.normalWindow || !w.wantsInput || w.minimizable || !w.skipSwitcher || !w.skipTaskbar ||
        w.layer !== 3 || w.caption || w.desktopFileName || String(w.resourceClass) !== "kwin_wayland")
        return false;
    const frame = w.frameGeometry, screen = w.output?.geometry;
    return frame && screen && frame.x === screen.x && frame.y === screen.y &&
        frame.width === screen.width && frame.height === screen.height;
}
function homeLocked() {
    return lockerWindow(workspace.activeWindow) || workspace.stackingOrder.some(w =>
        !w.deleted && !w.hidden && !w.minimized && lockerWindow(w));
}
function homeModal(home) {
    // A Wayland layer's window-modal editor can lack transientFor. Match
    // both switchers, including portals that do have a parent but another PID.
    return home.modal || workspace.stackingOrder.some(w =>
        !w.deleted && !w.hidden && !w.minimized && w.modal &&
        (w.pid === home.pid || w.transientFor === home));
}
function interruptedFocus(before, target) {
    // KWin can briefly focus another app or the Plasma desktop during a
    // minimize. Leave any other handoff (including an unnamed locker) alone.
    const w = workspace.activeWindow;
    return w && w !== before && w !== target && !w.desktopWindow &&
        (w.specialWindow || w.popupWindow || !(w.normalWindow || w.dialog));
}
"""

# KWin delivers updates directly to this process's unique session-bus name.
# The receiving object accepts status and focus notifications from the observer.
_OBSERVE=_HOME_LOCK+_BRAVE_FRAME+'const braveIds='+json.dumps(_BRAVE)+';\n'+"""
let tucked = new Set();
let switchingHome = false, shownHome = null;
const output = function() {
    // Home records ownership after minimizing all visible windows. Publish
    // the finished snapshot so a parked tile sees one consistent state.
    if (switchingHome) return;
    const rows = [];
    for (const w of workspace.windowList()) {
        if (w.deleted || lockerWindow(w) || w.specialWindow || w.popupWindow ||
            !(w.normalWindow || w.dialog) || w.pid === ION_PID) continue;
        const id = "0_"+String(w.internalId);
        // A window can rejoin the taskbar while Horizon is launching Brave.
        // Reserve its ID without exposing any labels or sidebar actions.
        if (w.skipTaskbar) {
            rows.push([id]);
            continue;
        }
        rows.push([id, String(w.caption || "").slice(0,512),
                   String(w.desktopFileName || ""), String(w.resourceClass || ""),
                   !!w.active, !!w.minimized, !!(w.normalWindow && !w.dialog && !w.transientFor),
                   tucked.has(String(w.internalId))]);
    }
    callDBus(ION_BUS, ION_PATH, "org.ionworkspace.WindowObserver", "Status", JSON.stringify(rows));
};
// Only the workspace process may contribute a Home tile. Its interactive
// bottom layer is distinct from its top-level controls and regular clients.
const homeName = "yrn-signature-home";
const homes = new Set();
const dialogStates = new Map();
const interruptedFamilies = new Set();
const parkedDialogs = new Map();
let dialogChange = 0;
function ancestor(c, matches) {
    const seen = new Set();
    for (let p = c.transientFor; p && !seen.has(p); p = p.transientFor) {
        if (matches(String(p.internalId), p.minimized)) return p;
        seen.add(p);
    }
    return null;
}
function dialogSnapshot(c) {
    // A second reveal may cover a different desktop or output. Only reuse
    // the state of families still affected by an earlier reveal.
    const id = String(c.internalId);
    const held = p => tucked.has(p) || interruptedFamilies.has(p);
    if (dialogStates.has(id) && (held(id) || ancestor(c, held))) return dialogStates.get(id);
    return {minimized:c.minimized, change:0};
}
function rememberDialog(w, owned, states) {
    const id = String(w.internalId);
    // Another family may still be tucked while a parked tab is restored.
    if (owned.has(id) || !states.has(id) || !ancestor(w, p => owned.has(p))) return;
    // KWin updates descendants before emitting their parent's signal.
    // A change is independent only if the nearest hidden ancestor was
    // already minimized and is still minimized.
    const hidden = p => owned.has(p) || states.get(p)?.minimized;
    const parent = ancestor(w, (p, minimized) => hidden(p) || minimized);
    if (parent?.minimized && hidden(String(parent.internalId)))
        states.set(id, {minimized:w.minimized, change:++dialogChange});
}
function recoverHome(w) {
    // KWin can give Home focus while a fullscreen player still covers every
    // pixel. A click on exposed desktop space must leave other windows alone.
    if (!w || !homes.has(w) || w.deleted || !w.active || switchingHome || homeLocked() || homeModal(w)) return;
    const screen = w.output?.geometry;
    if (!screen) return;
    if (workspace.stackingOrder.some(c => {
        if (!c.fullScreen || c.minimized || !c.minimizable || !appOnScreen(c,w)) return false;
        const frame = c.frameGeometry;
        return frame && frame.x <= screen.x && frame.y <= screen.y &&
            frame.x + frame.width >= screen.x + screen.width && frame.y + frame.height >= screen.y + screen.height;
    })) w.objectName = homeName + "-reveal";
}
function appWindow(w) {
    // Switcher and taskbar visibility say nothing about whether a floating
    // window covers Home. Horizon's fullscreen player also shares our PID.
    if (!w || w.deleted || w.specialWindow || w.popupWindow || lockerWindow(w) ||
        !(w.normalWindow || w.dialog) || homes.has(w)) return false;
    return w.pid !== ION_PID || w.fullScreen || String(w.caption).startsWith("Fullscreen video");
}
function appOnScreen(w, home) {
    // Check hidden only when deciding what to tuck. Restoration and transient
    // correction still need the windows whose visibility has since changed.
    if (!appWindow(w) || w.hidden || w.output !== home.output) return false;
    return (w.onAllDesktops || w.desktops.indexOf(workspace.currentDesktop) !== -1) &&
        (!w.activities.length || w.activities.indexOf(workspace.currentActivity) !== -1);
}
function syncDialogs(clients, roots, selected) {
    // KWin propagates minimization and restoration to transient descendants
    // even across outputs. Correct affected families in parent-first order.
    const affected = new Set(roots), seen = new Set(), manualHides = new Map();
    for (const id of interruptedFamilies) affected.add(id);
    interruptedFamilies.clear();
    function sync(c) {
        if (!appWindow(c) || !c.transientFor || seen.has(c)) return;
        seen.add(c);
        const parent = c.transientFor, id = String(c.internalId);
        if (!dialogStates.has(id) || parent.deleted) return;
        sync(parent);
        if (!affected.has(String(parent.internalId))) return;
        affected.add(id);
        // A deliberate parent minimize hides its descendants until undone.
        // Preserve pre-existing exceptions and later individual restores.
        const inherited = manualHides.get(parent), own = dialogStates.get(id);
        const state = inherited?.change > own.change ? inherited : own;
        const hide = c !== selected && (tucked.has(id) || state.minimized);
        if (hide && state.minimized && state.change) manualHides.set(c, state);
        if (c.minimized === hide) return;
        // A parent can already have cascaded when the locker appears.
        // Keep its original child states for the next unlocked activation.
        if (homeLocked()) interruptedFamilies.add(String(parent.internalId));
        else c.minimized = hide;
    }
    clients.forEach(sync);
}
function refocus(w) {
    // Changing a client's minimized state may have activated the locker.
    const active = workspace.activeWindow;
    if (w.deleted || homeLocked() || interruptedFocus(null, w)) return false;
    if (active !== w) workspace.activeWindow = w;
    return w.active;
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
        // When a tile explicitly parks a window Home has already minimized,
        // leave that window and its attached dialogs out of Home's restore.
        const park = homeName + "-park-";
        if (w.objectName.startsWith(park)) {
            const id = w.objectName.slice(park.length);
            w.objectName = homeName;
            const transfer = tucked.has(id), clients = workspace.windowList();
            // A later tab switch can park the same parent without Home.
            // Snapshot only before that hide, never after the cascade.
            if (!transfer && !clients.some(c => String(c.internalId) === id && !c.minimized)) return;
            // A parent on another output can be visible even though Home
            // tucked its children. Snapshot the entire family before moving IDs.
            const states = new Map(), owned = new Set();
            if (transfer) owned.add(id);
            for (const c of clients) {
                if (!c.transientFor || !ancestor(c, parent => parent === id)) continue;
                const child = String(c.internalId);
                if (tucked.has(child)) owned.add(child);
                states.set(child, dialogSnapshot(c));
            }
            if (states.size) parkedDialogs.set(id, {states, owned});
            if (!owned.size) return;
            for (const member of owned) tucked.delete(member);
            interruptedFamilies.delete(id);
            for (const child of states.keys()) interruptedFamilies.delete(child);
            if (!tucked.size && !interruptedFamilies.size) dialogStates.clear();
            if (transfer) output();
            return;
        }
        if (w.objectName !== homeName + "-reveal") return;
        w.objectName = homeName;
        if (!w.active || switchingHome || homeLocked() || homeModal(w)) return;
        // Minimizing a fullscreen client or its transient can briefly move
        // focus. Don't let that event undo a reveal in the middle of the loop.
        switchingHome = true;
        try {
            // Snapshot visibility before a parent can minimize its children.
            const clients = workspace.stackingOrder;
            for (const c of clients) {
                if (!appWindow(c) || !c.transientFor) continue;
                dialogStates.set(String(c.internalId), dialogSnapshot(c));
            }
            const visible = clients.filter(c => appOnScreen(c, w) && !c.minimized);
            for (const client of visible) {
                if (client.minimized || !client.minimizable) continue;
                if (homeLocked()) break;
                client.minimized = true;
            }
            for (const client of visible) {
                if (client.minimized) tucked.add(String(client.internalId));
            }
            if (tucked.size || interruptedFamilies.size) syncDialogs(clients, tucked, null);
            if (!tucked.size && !interruptedFamilies.size) dialogStates.clear();
            if (!refocus(w)) return;
            // A queued switcher marker can follow the fullscreen recovery.
            if (shownHome !== w || visible.length)
                callDBus(ION_BUS, ION_PATH, "org.ionworkspace.WindowObserver", "HomeShown");
            shownHome = w;
        } finally { switchingHome = false; output(); }
    });
    // The observer can start before Wayland maps the surface, or before a
    // regular window receives its caption. Only now can a launch reveal it.
    callDBus(ION_BUS, ION_PATH, "org.ionworkspace.WindowObserver", "HomeReady", true);
}
function restoreFromHome(w) {
    if (switchingHome || (!tucked.size && !interruptedFamilies.size)) return;
    const restore = appWindow(w);
    // Unlock can return to Home itself. Repair off-screen and previously
    // hidden dialogs then, but keep Home's windows tucked until an app is active.
    if (!restore && (!homes.has(w) || !interruptedFamilies.size)) return;
    switchingHome = true;
    try {
        const clients = workspace.windowList(), ids = tucked;
        if (restore) {
            tucked = new Set();
            for (const id of ids) {
                const c = clients.find(item => String(item.internalId) === id);
                if (!c || c.deleted || !c.minimized) continue;
                if (homeLocked()) tucked.add(id);
                else c.minimized = false;
            }
        } else {
            // A swipe can unminimize its target before the locker cuts off
            // activation. Only put back clients that Home still owns.
            for (const c of clients) {
                if (c.minimized || !c.minimizable || !tucked.has(String(c.internalId)) ||
                    !appOnScreen(c, w)) continue;
                if (homeLocked()) return;
                c.minimized = true;
            }
        }
        syncDialogs(clients, ids, w);
        if (!tucked.size && !interruptedFamilies.size) dialogStates.clear();
        refocus(w);
    } finally { switchingHome = false; }
}
workspace.windowActivated.connect(function(w) {
    if (!w || switchingHome) return;
    shownHome = null;
    // A visible switcher checks the final focus and context itself. Neither
    // shortcut hints nor fullscreen recovery can bypass that decision.
    const locked = homeLocked();
    if (locked || (homes.has(w) && (w.objectName === homeName + "-cancel" || homeModal(w)))) {
        // Native restoration can already have cascaded outside this observer.
        if (locked) for (const id of tucked) interruptedFamilies.add(id);
        callDBus(ION_BUS, ION_PATH, "org.ionworkspace.WindowObserver", "Activation", false);
        return;
    }
    callDBus(ION_BUS, ION_PATH, "org.ionworkspace.WindowObserver", "Activation", homes.has(w));
    recoverHome(w);
    restoreFromHome(w);
});
function watchFullscreen(w) {
    if (w.pid === ION_PID || !w.normalWindow || !w.fullScreenChanged) return;
    // Ask the desktop for a fresh, explicitly linked tile. Do not retain
    // destinations in KWin after a tab switch, detach or desktop shutdown.
    let request = 0, restoreBody = false;
    const eligible = () => w && !w.deleted && !w.minimized && !w.specialWindow &&
        !w.popupWindow && !w.skipTaskbar && !w.lockScreen && w.normalWindow && !w.dialog && !w.transientFor &&
        [w.desktopFileName,w.resourceClass].some(value =>
            braveIds.includes(String(value || "").toLowerCase().split("/").pop().replace(/\\.desktop$/, "")));
    function adjust() {
        const current = ++request;
        if (!eligible()) return;
        const full = w.fullScreen;
        callDBus(ION_BUS, ION_PATH, "org.ionworkspace.WindowObserver", "FullscreenArea",
                 "0_"+String(w.internalId), full, function(area) {
            if (current !== request || !eligible() || w.fullScreen !== full) return;
            restoreBody = false;
            if (!area) return;
            const [x,y,width,height] = JSON.parse(area);
            // Fullscreen Wayland clients report moveable and resizeable as
            // false, but KWin can still configure their real content size.
            const rect = {x,y,width,height};
            w.frameGeometry = full ? rect : normalBraveFrame(w,rect);
        });
    }
    w.fullScreenChanged.connect(function() {
        // A minimize can occur either before exit or while its reply is in flight.
        restoreBody = !w.fullScreen;
        adjust();
    });
    w.minimizedChanged.connect(function() {
        // Invalidate the old reply on every hide. Only a current reply
        // while visible can complete a pending fullscreen exit.
        if (w.fullScreen || restoreBody) adjust();
    });
}
const watch = function(w) {
    offerHome(w);
    watchFullscreen(w);
    if (w.pid === ION_PID) {
        w.desktopFileNameChanged.connect(function() { offerHome(w); });
        w.captionChanged.connect(function() { offerHome(w); });
    }
    if (!w.normalWindow && !w.dialog) return;
    if (w.minimizedChanged) w.minimizedChanged.connect(function() {
        if (!parkedDialogs.size && !tucked.size) return;
        const id = String(w.internalId);
        // Dialogs on another output can still be used on Home or after a transfer.
        if (w.transientFor && !switchingHome) {
            rememberDialog(w, tucked, dialogStates);
            for (const {owned, states} of parkedDialogs.values()) {
                if (owned.size) rememberDialog(w, owned, states);
            }
        }
        const parked = parkedDialogs.get(id);
        if (w.minimized || !parked) return;
        // KWin restores children before notifying the parent, but a dialog
        // already visible on another output can interrupt that cascade.
        parkedDialogs.delete(id);
        for (const [child, hidden] of parked.states) dialogStates.set(child, hidden);
        syncDialogs(workspace.windowList(), [id], workspace.activeWindow);
        if (!tucked.size && !interruptedFamilies.size) dialogStates.clear();
    });
    for (const signal of [w.captionChanged,w.minimizedChanged,w.desktopFileNameChanged,
                          w.windowClassChanged,w.skipTaskbarChanged,w.transientChanged]) {
        if (signal && signal.connect) signal.connect(output);
    }
};
workspace.windowAdded.connect(function(w) {watch(w);output();});
workspace.windowRemoved.connect(function(w) {
    parkedDialogs.delete(String(w.internalId));
    if (homes.delete(w) && !homes.size)
        callDBus(ION_BUS, ION_PATH, "org.ionworkspace.WindowObserver", "HomeReady", false);
    output();
});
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


def _move_code(commands,fullscreen=None):
    # Only validated UUIDs, fixed commands and integer rectangles reach KWin.
    targets='const moves='+json.dumps(commands)+';\nconst braveTiles='+json.dumps(fullscreen or {})+';\n'
    return targets+(_BRAVE_FRAME if fullscreen else '')+"""
const moveTargets = new Map();
for (const w of workspace.windowList()) moveTargets.set("0_"+String(w.internalId), w);
for (const [id,cmd] of Object.entries(moves)) {
    const w = moveTargets.get(id);
    if (!w || !cmd || w.specialWindow || w.popupWindow || w.deleted || w.skipTaskbar ||
        !(w.normalWindow || w.dialog)) continue;
    if (cmd === "close") {
        // The fallback window list may include our own desktop surface.
        if (w.pid !== ION_PID && !w.lockScreen && w.closeable) w.closeWindow();
        continue;
    }
    if (cmd === "minimize") {
        if (w.minimized || (w.minimizable && workspace.windowList().some(c => c.transientFor === w))) {
            const home = workspace.windowList().find(c => c.pid === ION_PID && !c.deleted &&
                c.objectName === "yrn-signature-home");
            if (home) {
                home.objectName = "yrn-signature-home-park-" + String(w.internalId);
                home.objectName = "yrn-signature-home";
            }
        }
        if (!w.minimized && w.minimizable) w.minimized=true;
        continue;
    }
    if (cmd === "restore") {
        if (w.minimized) w.minimized=false;
        continue;
    }
    const [x,y,width,height,focus]=cmd;
    // A closing tab can leave focus vacant. Home and other clients may
    // have acquired it after the last status, or during the restore itself.
    const canFocus = () => focus && !w.deleted &&
        (focus !== "resume" || !workspace.activeWindow || workspace.activeWindow === w);
    if (focus && !canFocus()) continue;
    if (w.fullScreen && id in braveTiles) {
        if (w.pid === ION_PID || w.lockScreen || !w.normalWindow || w.dialog || w.transientFor) continue;
        if (focus) w.minimized=false;
        if (w.minimized) continue;
        if (braveTiles[id]) {
            const [x,y,width,height]=braveTiles[id];
            w.frameGeometry={x,y,width,height};
        }
        if (canFocus()) workspace.activeWindow=w;
        continue;
    }
    // A normal Brave window may have minimized after the layout snapshot.
    // Finish that resize without changing its visibility or focus.
    if (focus) {
        if (w.fullScreen) w.fullScreen=false;
        w.setMaximize(false,false);
        w.minimized=false;
    } else if (w.fullScreen || (w.minimized && !(id in braveTiles))) continue;
    if (w.moveable) {
        const g = w.resizeable ? {width,height} : w.frameGeometry;
        const rect = {x,y,width:g.width,height:g.height};
        w.frameGeometry = id in braveTiles ? normalBraveFrame(w,rect) : rect;
    }
    if (canFocus()) workspace.activeWindow=w;
}
""".replace('ION_PID',str(os.getpid()))


class _Receiver(QObject):
    received=pyqtSignal(str)
    activated=pyqtSignal(bool)
    homeReady=pyqtSignal(bool)
    homeShown=pyqtSignal()

    @pyqtSlot(str)
    def Status(self,text):
        self.received.emit(text)

    @pyqtSlot(str,bool,result=str)
    def FullscreenArea(self,wid,full):
        area=self.parent()._fullscreen_area(wid,full)
        return json.dumps(area) if area else ''

    @pyqtSlot(bool)
    def Activation(self,home):
        self.activated.emit(home)

    @pyqtSlot(bool)
    def HomeReady(self,ready):
        self.homeReady.emit(ready)

    @pyqtSlot()
    def HomeShown(self):
        self.homeShown.emit()


class WindowLinks(QObject):
    changed=pyqtSignal()
    groups_changed=pyqtSignal()

    def __init__(self,host):
        super().__init__(host)
        self.host=host
        self.windows=[]
        self.live=os.environ.get('ION_LIVE')=='1' and not backend.DEV
        self._bound=weakref.WeakKeyDictionary()
        self._last={}
        self._parked=set()
        self._pending_hide=set()
        self.parking_window=None
        self._pending_fit=weakref.WeakKeyDictionary()
        self._latest=""
        self._batch_active={}
        self._batch_parked=set()
        self._groups_dirty=False
        self._unlisted=set()
        self._path='/IonWindowLinks/w'+uuid.uuid4().hex
        self._registered=False
        self._watching=False
        self._home_ready=False
        self._launch_wait=QTimer(self,singleShot=True,interval=5000)
        self._pending=None
        self._walk=QTimer(self,singleShot=True,interval=25)
        self._walk_action=None
        self._waiting_release=False
        self._events=QTimer(self)
        self._events.setSingleShot(True)
        self._events.timeout.connect(self._update)
        self._settle=QTimer(self)
        self._settle.setSingleShot(True)
        self._settle.timeout.connect(self._follow)
        self._health=QTimer(self)
        self._health.timeout.connect(self.refresh)
        # A previous KWin owner's deadline must never unload its replacement.
        self._listener_wait=QTimer(self,singleShot=True,interval=1500)
        self._listener_wait.timeout.connect(self._check_listener)
        if self.live:
            self._bus=QDBusConnection.sessionBus()
            self._receiver=_Receiver(self)
            self._receiver.received.connect(self._receive)
            self._receiver.activated.connect(self._activated)
            self._receiver.homeReady.connect(self._home_available)
            self._receiver.homeShown.connect(self._home_shown)
            self._bus.connect(_LOCKER,'/ScreenSaver',_LOCKER,'ActiveChanged',self._lock_changed)
            self._bus.connect('org.kde.kglobalaccel','/component/kwin','org.kde.kglobalaccel.Component',
                              'globalShortcutPressed',self._shortcut)
            self._bus.connect('org.kde.kglobalaccel','/component/kwin','org.kde.kglobalaccel.Component',
                              'globalShortcutReleased',self._walk_released)
            self._registered=self._bus.registerObject(self._path,_INTERFACE,self._receiver,
                                        self._bus.RegisterOption.ExportAllSlots)
            self._ownerWatch=QDBusServiceWatcher(_SERVICE,self._bus,parent=self)
            self._ownerWatch.serviceOwnerChanged.connect(self._owner)
            QApplication.instance().aboutToQuit.connect(self.shutdown)
            QTimer.singleShot(0,self.refresh)

    @pyqtSlot(str,str,'qlonglong')
    def _shortcut(self,component,action,stamp):
        # A quick Alt+Tab can commit before the TabBox QML is ever shown.
        if component=='kwin' and action in ('Walk Through Windows','Walk Through Windows (Reverse)'):
            self._walk_action=action
            self._waiting_release=False
            self._walk.start()

    def _clear_walk(self):
        self._walk.stop()
        self._walk_action=None
        self._waiting_release=False

    @pyqtSlot(str,str,'qlonglong')
    def _walk_released(self,component,action,stamp):
        if component!='kwin' or action!=self._walk_action:return
        if self._waiting_release:
            matched=self._walk.isActive()
            self._clear_walk()
            if matched:self.reveal_home(activate=False)
            return
        # A tap processed in a single KWin input batch sends press and release
        # back-to-back, then activates. A later release without activation can
        # be Escape. Disarm before a click on an exposed part of Home.
        self._walk_action=None
        if self._walk.remainingTime()<self._walk.interval()-3:self._walk.stop()

    def _activated(self,home):
        if not home or self._waiting_release:
            self._clear_walk()
        elif self._walk.isActive():
            self._clear_walk()
            self.reveal_home(activate=False)
        elif self._walk_action:
            # A delayed TabBox can still be invisible after the initial timer
            # expires. KWin activates the selection just before releasing the
            # shortcut, so require the matching release to follow promptly.
            self._waiting_release=True
            self._walk.start()

    def _home_shown(self):
        self._clear_walk()
        self._launch_wait.stop()
        # The controls panel is a separate layer, not a minimizable KWin client.
        if self.live and self.host.center.isVisible():self.host.center.dismiss()

    @pyqtSlot(bool)
    def _lock_changed(self,locked):
        if locked:
            self._clear_walk()
            self._launch_wait.stop()

    def _home_available(self,ready):
        self._home_ready=ready
        # Only a fresh, explicit relaunch can request focus. Login, unrelated
        # activations and surface recreation alone never start this timer.
        if ready and self._watching and self._launch_wait.remainingTime()>0:
            self._launch_wait.stop()
            if not self.reveal_home():
                self.host.toast('KWin could not reveal the workspace.')

    def _screen_locked(self):
        # Never start a service or wait on a slow locker during desktop startup.
        msg=QDBusMessage.createMethodCall(_LOCKER,'/ScreenSaver',_LOCKER,'GetActive')
        msg.setAutoStartService(False)
        reply=self._bus.call(msg,timeout=100)
        if reply.errorName() in ('org.freedesktop.DBus.Error.ServiceUnknown',
                                 'org.freedesktop.DBus.Error.NameHasNoOwner'):return False
        return reply.arguments()!=[False]

    def reveal_home(self,activate=True):
        if not self.live:return False
        if activate:
            self._launch_wait.stop()
            if not self._registered or self._screen_locked():return False
            if not self._watching or not self._home_ready:
                # A duplicate launch can arrive before either the KWin script
                # or the Home window. Coalesce it in this process only.
                self._launch_wait.start()
                return True
        elif not self._watching:return False
        code=_HOME_LOCK+"""
const home = workspace.windowList().find(w => w.pid === ION_PID && !w.deleted &&
    w.objectName === "yrn-signature-home");
if (ACTIVATE && home && !homeLocked() && !homeModal(home)) {
    const before = workspace.activeWindow;
    if (home.minimized) home.minimized = false;
    // Restoring a regular Workspace can also uncover a modal child.
    if (!homeLocked() && !homeModal(home) && !interruptedFocus(before, home)) workspace.activeWindow = home;
}
if (home && home.active && !homeLocked() && !homeModal(home)) home.objectName = "yrn-signature-home-reveal";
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
        self._clear_walk()
        self._launch_wait.stop()
        self._listener_wait.stop()
        self._pending=None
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
                self._home_ready=False  # Ignore any late reply from the previous observer.
                _script(script,_PLUGIN,True)
                self._watching=True
                self._pending=None
                self._home_available(self._home_ready)
                self._health.stop()
                self._listener_wait.start()
                return
            except Exception:
                self._watching=False
        self._poll_windows()

    def _poll_windows(self):
        self._health.start(3500)
        if self._pending is not None:return
        token=self._pending=object()
        def fallback(data,error):
            # A late poll must never replace a new owner's list or clear its request.
            if self._pending is not token:return
            self._pending=None
            if not self.live or self._watching or error:return
            self._set([dict(id=k,title=t,icon=i,app=i or t,desktop='',active=False,
                            minimized=False,wmclass=i,normal=False) for k,t,_,i in data[0] if _ID.fullmatch(k)])
        self.host.api.rpc('systemStatus',{'page':'windows'},fallback)

    def _check_listener(self):
        # A status may still be waiting in the 50 ms event batch.
        self.flush_status()
        if self.live and self._watching and not self._latest:
            try:_script(None,_PLUGIN)
            except Exception:pass
            self._watching=False
            self._home_ready=False
            # Keep the receiver for a replacement owner or the next health poll.
            self._poll_windows()

    def _owner(self,name,old,new):
        if name==_SERVICE:
            self._listener_wait.stop()
            self._events.stop()
            self._pending=None
            self._clear_walk()
            if old:self._launch_wait.stop()
            self._home_ready=False
            self._watching=False
            self._latest=""
            self._batch_active.clear()
            self._batch_parked.clear()
            self._groups_dirty=False
            self._unlisted.clear()
            if new:QTimer.singleShot(750,self.refresh)

    def _rows(self):
        rows=json.loads(self._latest)
        if not isinstance(rows,list):raise ValueError('Invalid window list')
        for item in rows:
            if isinstance(item,list) and len(item) in (1,6,7,8) and all(isinstance(x,str) for x in item[:4]):
                yield item

    def _receive(self,text):
        if not self.live or (self._registered and not self._watching) or len(text)>4_000_000:return
        if self._events.isActive():
            # Remember activation order without applying an obsolete snapshot
            # that could minimize the user's final choice in a quick switch.
            members={wid for group in self._bound if not sip.isdeleted(group)
                     for wid in getattr(group,'members',())}
            if members:
                hidden={w['id'] for w in self.windows if w['minimized'] and w['id'] in self._parked}
                try:
                    for row in self._rows():
                        wid=row[0]
                        if len(row)==1 or row[5] or wid not in members:continue
                        # A restore followed by a manual minimize can leave
                        # the last snapshot unchanged, even without focus.
                        if wid in hidden:self._parked.discard(wid)
                        if row[4]:
                            self._batch_active.pop(wid,None)
                            self._batch_active[wid]=None
                except (ValueError,TypeError,RecursionError,RuntimeError):
                    pass
            # Brave needs every launch candidate. A quick native restore can
            # also overwrite the status that acknowledged a park. Apply those
            # updates now, but wait for the final status to switch group tabs.
            if getattr(self,'_brave_launch',None) is not None or (
                    self._parked and any(w['id'] in self._parked and not w['minimized'] for w in self.windows)):
                self._batch_parked.update(self._pending_hide & members)
                self._events.stop()
                self._update(intermediate=True)
        self._latest=text
        if not self._events.isActive():self._events.start(50)

    def _update(self,*,intermediate=False):
        try:
            result=[]
            unlisted=set()
            for item in self._rows():
                entry=None if len(item)==1 else _record(item)
                if entry:result.append(entry)
                elif _ID.fullmatch(item[0]):unlisted.add(item[0])
        except (ValueError,TypeError,RecursionError,RuntimeError):
            self._latest=""
            self._batch_active.clear()
            self._batch_parked.clear()
            return
        self._listener_wait.stop()
        # A surface can join the taskbar or acquire its app ID after mapping.
        # Count it as pre-existing even before the sidebar can display it.
        self._unlisted=unlisted
        if not intermediate:
            # A user restore and minimize releases our claim, unless the tab
            # is hidden by a newer click whose status is in the same batch.
            self._parked.update(w['id'] for w in result if w['minimized'] and w['id'] in self._batch_parked)
        self._set(result,intermediate=intermediate)
        if not intermediate:
            self._batch_active.clear()
            self._batch_parked.clear()

    def flush_status(self):
        """Apply any queued KWin changes before acting on a window or tab."""
        if self.live and self._watching and self._events.isActive():
            self._events.stop()
            self._update()

    def snapshot_ids(self):
        """Return the latest IDs, or None until the observer has supplied a valid list."""
        if not self.live or not self._watching:return None
        self.flush_status()
        if not self._latest:return None
        return self._unlisted.union(w['id'] for w in self.windows)

    def _set(self,items,*,intermediate=False):
        items=list({record["id"]:record for record in items}.values())
        if items!=self.windows:
            self._groups_dirty=True
            self._apply(items)
        if not intermediate and (self._groups_dirty or self._batch_active):
            self._groups_dirty=False
            self.groups_changed.emit()

    def _apply(self,items):
        visible={w['id'] for w in items if not w['minimized']}
        self._pending_hide.intersection_update(visible)
        restored=visible.intersection(w['id'] for w in self.windows if w['minimized'])
        self._parked.difference_update(restored)
        self.windows=items
        ids={w['id'] for w in items}
        self._parked.intersection_update(ids)
        for widget,wid in list(self._bound.items()):
            if wid not in ids:self.unbind(widget)
            # Home can restore a client in the background after its tile moved.
            # Recheck the current binding and geometry after the change handlers.
            elif wid in restored and not self._settle.isActive():self._settle.start(0)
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
        self.flush_status()
        if not self._known(wid):return False
        try:
            _script(_move_code({wid:'close'}),'ion-window-close-'+uuid.uuid4().hex)
            return True
        except Exception:
            self.host.toast('KWin could not request that window to close.')
            return False

    def _restored(self,ids):
        # A second tab switch can arrive before the next coalesced KWin event.
        self._pending_hide.difference_update(ids)
        self._parked.difference_update(ids)
        self.windows=[dict(w,minimized=False) if w['id'] in ids and w['minimized'] else w for w in self.windows]

    def park(self,wid,*,background=False):
        if self._events.isActive():
            # Observe Home's latest ownership before parking. The pending
            # activation predates this hide and must not undo it synchronously.
            self.parking_window=wid
            try:self.flush_status()
            finally:self.parking_window=None
        if not self._known(wid):return
        record=next(w for w in self.windows if w['id']==wid)
        if record['minimized'] and not record.get('tucked'):return
        if wid not in self._parked and self._move({wid:'minimize'}):self._parked.add(wid)
        # Ignore transient focus until KWin acknowledges an explicit hide.
        # Home-tucked windows are already minimized. A background restore
        # may still be followed by a real activation.
        if not background and not record['minimized'] and wid in self._parked:
            self._pending_hide.add(wid)

    def release_parked(self,ids):
        # Only undo minimizations explicitly made by this window group.
        owned={w for w in ids if w in self._parked and self._known(w)}
        if owned and self._move({w:'restore' for w in owned}):
            self._restored(owned)

    def bound_id(self,widget):
        return self._bound.get(widget)

    def bind(self,widget,wid,*,activate=True):
        if sip.isdeleted(widget) or not self._known(wid):return False
        for other,linked in list(self._bound.items()):
            if linked==wid or other is widget:self.unbind(other)
        self._bound[widget]=wid
        parent=widget
        while parent is not None:
            parent.installEventFilter(self)
            if parent is self.host:break
            parent=parent.parentWidget()
        if not activate:
            # KWin already chose this client. Follow its geometry without
            # claiming focus or blocking a second Alt+Tab while it settles.
            if not self._settle.isActive():self._settle.start(80)
            return True
        token=object()
        self._pending_fit[widget]=token
        def initial_fit():
            if self._pending_fit.get(widget) is not token:return
            self._pending_fit.pop(widget,None)
            if sip.isdeleted(widget) or self._bound.get(widget)!=wid:return
            # Only a newly launched Brave tile needs its focus rechecked.
            # Group/tab selections explicitly request activation.
            if getattr(widget,'window_id',None)==wid:
                if self.snapshot_ids() is None or sip.isdeleted(widget) or self._bound.get(widget)!=wid:return
                if not self._brave(wid):return
                if not any(w['id']==wid and w['active'] and not w['minimized'] for w in self.windows):
                    self._settle.start(185)
                    return
            self.fit(widget)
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
        placement=self._placement(widget,active)
        if not placement:return False
        # Activating the selected client releases Home's remaining windows.
        # Transfer the inactive clients first, regardless of KWin list order.
        commands={wid:'minimize' for wid in park}
        commands[active]=placement[0]+[True]
        if not self._move(commands):return False
        self._last[active]=placement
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

    def _placement(self,widget,wid):
        # Compare settled bounds so a temporary animation offset does not
        # undo a manual move. Fullscreen Brave also covers the tile's header,
        # which can change size without changing the body.
        body=self._box(widget)
        if not body:return None
        tile=widget.parentWidget()
        outer=self._box(tile) if tile and tile.objectName()=='tile' and self._brave(wid) else None
        return body,outer

    def _brave(self,wid):
        return self._known(wid) and any(w['id']==wid and w.get('normal',True) and is_brave(w) for w in self.windows)

    def _fullscreen_area(self,wid,full):
        if not self._brave(wid):return None
        settings=self.host.api.get('Browser',{})
        if full and isinstance(settings,dict) and settings.get('videoFullscreen')=='Fill display':return None
        for widget,linked in self._bound.items():
            if linked!=wid or sip.isdeleted(widget):continue
            tile=widget.parentWidget()
            outer=full and tile is not None and tile.objectName()=='tile'
            area=self._box(tile if outer else widget) if widget.isVisible() else None
            # A native restore can request a frame before the tile appears or
            # during its entrance animation. Retry once that geometry settles.
            cached=self._last.get(wid)
            if cached and area!=(cached[1] if outer else cached[0]):self._last.pop(wid)
            return area

    def fit(self,widget,*,resume=False):
        wid=self._bound.get(widget)
        self.flush_status()
        if sip.isdeleted(widget) or self._bound.get(widget)!=wid or not self._known(wid):return False
        placement=self._placement(widget,wid)
        if not placement:return False
        if resume:
            if QApplication.activeWindow() or any(w['active'] and not w['minimized'] for w in self.windows):
                return False
            # KWin can decline the handoff. Only a subsequent status may
            # remove this tab from the group's parked windows.
            return self._move({wid:placement[0]+['resume']})
        placed=self._move({wid:placement[0]+[True]})
        if placed:
            self._last[wid]=placement
            self._restored({wid})
        return placed

    def _follow(self):
        # Defer moves for clients already known to be minimized. Leave the
        # previous frame cached so restoration can apply the latest layout.
        if self._events.isActive():self.snapshot_ids()
        minimized={w['id'] for w in self.windows if w['minimized']}
        changed={}
        for widget,wid in list(self._bound.items()):
            if wid in minimized or not self._known(wid):continue
            placement=self._placement(widget,wid)
            if placement and self._last.get(wid)!=placement:changed[wid]=placement
        if changed and self._move({wid:body+[False] for wid,(body,_) in changed.items()}):
            self._last.update(changed)

    def _move(self,commands):
        try:
            fullscreen={wid:self._fullscreen_area(wid,True) for wid,cmd in commands.items()
                        if isinstance(cmd,list) and self._brave(wid)}
            _script(_move_code(commands,fullscreen),'ion-window-place-'+uuid.uuid4().hex)
            return True
        except Exception:
            self.host.toast('KWin could not place that window. Open it from the sidebar.')
            return False
