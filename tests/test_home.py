"""Run the KWin Home observer and both switcher entry points on a private JS model."""
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from PyQt6 import sip
from PyQt6.QtCore import QCoreApplication, QObject
from PyQt6.QtQml import QJSEngine
from PyQt6.QtTest import QTest

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / 'desktop'))
from ion_native import watch_requests
import window_links as wl

app = QCoreApplication(['Home tests'])
keyboard = (root / 'tools/native/kwin/tabbox/yrn-glass-home/contents/ui/main.qml').read_text()
swipe = (root / 'tools/yrn-window-swipe/contents/ui/main.qml').read_text()
# QML owns the visual surfaces. Execute its real dispatch code, including the
# deferred Alt+Tab handler and the gesture preview / cancellation branches.
home_helpers = keyboard[keyboard.index('    function availableHome('):keyboard.index('    onAboutToHide: {')]
on_hiding = keyboard.split('onAboutToHide: {', 1)[1].split('\n    }', 1)[0]
on_visible = keyboard.split('onVisibleChanged: {', 1)[1].split('\n    }', 1)[0]
gestures = (swipe[swipe.index('function dismiss('):swipe.index('    Timer {', swipe.index('function dismiss('))]
            + swipe.split('target: Workspace', 1)[1].split('\n    }', 1)[0]
            + swipe[swipe.index('function eligible('):swipe.index('    SwipeGestureHandler {')])

model = """
function expect(ok, message) { if (!ok) throw new Error(message) }
function signal() {
    const slots = [];
    return {connect: f => slots.push(f), fire: arg => slots.forEach(f => f(arg))}
}
const ION_PID = 100, ION_BUS = 'test', ION_PATH = '/test';
const activations = [], readiness = [];
let shown = 0;
function callDBus(destination, path, iface, method, value) {
    expect(destination === ION_BUS && path === ION_PATH &&
           iface === 'org.ionworkspace.WindowObserver', 'untargeted notification');
    if (method === 'Activation') activations.push(value);
    if (method === 'HomeReady') readiness.push(value);
    if (method === 'HomeShown') {
        expect(arguments.length === 4, 'unexpected Home payload');
        ++shown;
    }
}
let focus = null, clients = [], onMinimize = () => {};
const workspace = {
    windowAdded: signal(), windowActivated: signal(), windowRemoved: signal(),
    currentActivity: 'work', desktops: [1], currentDesktop: 1,
    activeScreen: {geometry: {x:0,y:0,width:1280,height:800}},
    isEffectActive: () => false,
    windowList: () => clients.slice(),
    get stackingOrder() { return clients.slice() },
    get activeWindow() { return focus },
    set activeWindow(w) {
        if (focus === w) return;
        focus = w;
        workspace.windowActivated.fire(w);
    }
};
function client(name, properties = {}) {
    let marker = properties.objectName || '', hidden = !!properties.minimized;
    const w = Object.assign({
        pid: 200, internalId: name, caption: name, desktopFileName:'example',
        normalWindow:true, wantsInput:true, output:1, desktops:[1], activities:[],
        minimizable:true, layer:2, changes:0,
        minimizedChanged:signal(), objectNameChanged:signal(),
        desktopFileNameChanged:signal(), captionChanged:signal()
    }, properties);
    Object.defineProperties(w, {
        active: {get() { return focus === w }},
        minimized: {get() { return hidden }, set(value) {
            if (!w.minimizable || hidden === value) return;
            hidden = value;
            w.changes++;
            w.minimizedChanged.fire();
            onMinimize(w);
        }},
        objectName: {get() { return marker }, set(value) {
            if (value === marker) return;
            marker = value;
            w.objectNameChanged.fire();
        }}
    });
    clients.push(w);
    workspace.windowAdded.fire(w);
    return w;
}
function cascadeMinimizes() {
    // KWin changes the parent's flag, updates its children, then notifies the parent.
    for (const w of clients) {
        const notify = w.minimizedChanged.fire;
        w.minimizedChanged.fire = () => {
            for (const c of clients) if (c.transientFor === w) c.minimized = w.minimized;
            notify();
        };
    }
}
const marker = 'yrn-signature-home';
const home = client('desktop', {pid:ION_PID, desktopFileName:'ion-workspace', caption:'',
    layer:1, skipTaskbar:true, skipSwitcher:true, minimizable:false});
const editor = client('editor');
workspace.activeWindow = editor;

// Observed on KWin 6.7 Wayland. A Window lacks EffectWindow.lockScreen,
// even when the compositor has already activated the locker.
function plasmaLocker(properties = {}) {
    const output = {geometry:{x:1280,y:0,width:1152,height:720}};
    return client('locker-'+clients.length, Object.assign({
        output, frameGeometry:output.geometry, caption:'', desktopFileName:'',
        resourceClass:'kwin_wayland', layer:3, normalWindow:true, wantsInput:true,
        minimizable:false, skipTaskbar:true, skipSwitcher:true
    }, properties));
}

const Workspace = workspace, KWin = {Workspace};
const switcher = {visible:false, cycle:0, selectedHomeId:'', previewHome:null, pendingHome:null,
                  guardedHome:null, noModifierGrab:false};
const loader = {object:{homeSelected:false}};
let later = [], visible = false, homeId = '', startedOn = '';
const Qt = {callLater: f => later.push(f), rect: () => ({})};
function showSwitcher() {
    visible = switcher.visible = true;
    visibilityChanged();
}
function hideSwitcher(target, highlighted = target) {
    // Escape dismisses the same highlighted tile without committing it.
    loader.object.homeSelected = highlighted?.objectName === marker;
    aboutToHide();
    // The dialog is destroyed before the deferred focus check.
    loader.object.homeSelected = false;
    visible = switcher.visible = false;
    visibilityChanged();
    if (target) workspace.activeWindow = target;
}
function flushCallbacks() { later.splice(0).forEach(f => f()) }
function altTab(target, highlighted = target) {
    showSwitcher();
    hideSwitcher(target, highlighted);
    flushCallbacks();
}
function timer() { return {running:false, restart(){this.running=true}, stop(){this.running=false}} }
const fade = timer(), hide = timer(), reset = timer(), logo = '', qsTr = s => s;
let leaving = false, origin = -1, resetting = false, travel = 0, previewDirection = 0, pendingSwipe = null,
    expectedFocus = '', selection = -1, tiles = [], area, cycleIds = [], previous = '';
const root = {get tiles() { return tiles }, get expectedFocus() { return expectedFocus }, dismiss};
workspace.windowRemoved.connect(onWindowRemoved);
workspace.windowActivated.connect(onWindowActivated);
"""


class Home(unittest.TestCase):
    def check(self, scenario):
        engine = QJSEngine()
        source = '\n'.join([model, 'function install() {', wl._OBSERVE, '}',
                            home_helpers, 'function aboutToHide() {', on_hiding, '}',
                            'function visibilityChanged() {', on_visible, '}',
                            gestures, scenario, ';activations;'])
        result = engine.evaluate(source, self.id())
        if result.isError():
            self.fail(result.toString() + '\n' + result.property('stack').toString())
        return result.toVariant()

    def test_cancel_and_ordinary_focus(self):
        self.check("""
            install();
            expect(home.objectName === marker && !home.skipSwitcher, 'Home missing');
            altTab(null);
            drag(-1, 0.4);
            expect(tiles[selection].title === 'Home', 'wrong tile');
            cancel(-1);
            workspace.activeWindow = home;  // Click an exposed widget.
            altTab(null);
            expect(!editor.changes && !shown, 'cancellation or ordinary focus triggered Home');
            expect(activations.length === 1 && activations[0] === true, 'missing focus notification');
        """)

    def test_reselect_focused_home_or_cancel(self):
        self.check("""
            const pin = client('pin', {keepAbove:true, skipTaskbar:true, skipSwitcher:true});
            const hidden = client('hidden', {minimized:true});
            install();
            workspace.activeWindow = home;  // A click on an exposed widget.
            let restoredAs = '';
            workspace.windowActivated.connect(w => { if (w === home) restoredAs = w.objectName });
            altTab(null, home);
            expect(restoredAs === marker + '-cancel' && home.active && home.objectName === marker,
                   'Escape failed to restore ordinary focus');
            expect(activations.pop() === false, 'Escape could still trigger a quick Home switch');
            expect(!shown && !editor.changes && !pin.changes, 'Escape revealed Home');
            altTab(home);
            expect(shown === 1 && home.active && editor.minimized && pin.minimized,
                   'explicitly reselected Home remained covered');
            altTab(null, home);
            expect(shown === 1, 'Escape dismissed the controls layer');
            altTab(home);
            expect(shown === 2, 'new Home selection omitted the controls notification');
            altTab(editor);
            expect(editor.active && !editor.minimized && !pin.minimized && pin.keepAbove &&
                   !hidden.changes, 'wrong windows restored');
        """)

    def test_widget_click_after_dismissing_other_tile(self):
        self.check("""
            const peer = client('peer');
            install();
            // A prior Home selection must not carry over to the next grid.
            altTab(home);
            altTab(editor);
            for (const target of [null, peer]) {
                showSwitcher();
                hideSwitcher(target, peer);
                workspace.activeWindow = home;
                flushCallbacks();
                expect(home.active && shown === 1 && editor.changes === 2 && peer.changes === 2,
                       'widget click after Escape or a different selection revealed Home');
                workspace.activeWindow = editor;
            }
        """)

    def test_reselection_leaves_blocked_home_and_previews_alone(self):
        self.check("""
            install();
            workspace.activeWindow = home;
            let changes = 0;
            workspace.windowActivated.connect(() => ++changes);
            switcher.noModifierGrab = true;
            altTab(null, home);
            switcher.noModifierGrab = false;
            const lock = client('lock', {lockScreen:true});
            altTab(null, home);
            lock.hidden = true;
            client('modal', {dialog:true, modal:true, transientFor:home});
            altTab(null, home);
            expect(!changes && home.active && !editor.changes && !shown,
                   'temporarily unfocused a blocked Home or a preview');
        """)

    def test_selection_stays_on_the_previewed_output_desktop_and_activity(self):
        for change in (
            'home.output = 2', 'workspace.currentDesktop = 2',
            'workspace.currentActivity = "play"', 'home.hidden = true',
            'client("locker", {lockScreen:true})',
            'client("modal", {pid:ION_PID, dialog:true, modal:true})',
        ):
            for before_hide in (True, False):
                with self.subTest(change=change, before_hide=before_hide):
                    self.check("""
                        install();
                        const other = client('other output', {output:2});
                        const away = client('other desktop', {desktops:[2]});
                        const off = client('other activity', {activities:['play']});
                        showSwitcher();
                    """ + (change + ';' if before_hide else '') + """
                        hideSwitcher(home);
                    """ + ('' if before_hide else change + ';') + """
                        flushCallbacks();
                        expect(!shown && !editor.changes && !other.changes &&
                               !away.changes && !off.changes, 'stale selection hid windows');
                    """)

    def test_visible_switcher_owns_fullscreen_and_shortcut_recovery(self):
        links, script = self.links()
        action = 'Walk Through Windows'
        for change, scope in (
            ('home.output = second', 'output:second, frameGeometry:second.geometry'),
            ('workspace.currentDesktop = 2', 'desktops:[2]'),
            ('workspace.currentActivity = "play"', 'activities:["play"]'),
        ):
            for full in (False, True):
                with self.subTest(change=change, fullscreen=full):
                    script.reset_mock()
                    activations = self.check("""
                        const first = workspace.activeScreen;
                        const second = {geometry:{x:1280,y:0,width:1600,height:900}};
                        home.output = editor.output = first;
                        editor.activities = ["work"];
                        const away = client("other", Object.assign({
                            output:first, frameGeometry:first.geometry, fullScreen:""" +
                            ('true' if full else 'false') + """
                        }, {""" + scope + """}));
                        install();
                        showSwitcher();
                        """ + change + """;
                        hideSwitcher(home);
                        flushCallbacks();
                        expect(home.objectName === marker && !away.changes && !shown,
                               'fullscreen recovery bypassed the switcher');
                    """)
                    # Replay the actual activation sent to the desktop. An
                    # active or expired tap timer must not trigger a second
                    # reveal after the grid has rejected this preview.
                    self.assertEqual(len(activations), 1)
                    for expired in (True, False):
                        for release_first in (False, True):
                            links._shortcut('kwin', action, 1)
                            if expired: links._walk.stop()
                            if release_first: links._walk_released('kwin', action, 2)
                            links.receiver.Activation(activations[0])
                            if not release_first: links._walk_released('kwin', action, 2)
                            script.assert_not_called()

    def test_visible_switcher_checks_blockers_after_activation(self):
        self.check("""
            const screen = workspace.activeScreen;
            home.output = editor.output = screen;
            const player = client('video', {output:screen, fullScreen:true, frameGeometry:screen.geometry});
            install();
            showSwitcher();
            hideSwitcher(home);
            const locker = client('locker', {lockScreen:true});
            flushCallbacks();
            expect(home.objectName === marker && !player.changes && !editor.changes && !shown,
                   'revealed before the deferred lock check');
            locker.hidden = true;
            workspace.activeWindow = editor;
            altTab(home);
            expect(player.minimized && editor.minimized && shown === 1, 'missed valid Home');
            altTab(editor);
            expect(!editor.minimized && !player.minimized, 'failed to return');
        """)

    def test_cancel_does_not_reactivate_stale_or_blocked_home(self):
        for change in (
            'home.deleted = true', 'clients.splice(clients.indexOf(home), 1)',
            'home.hidden = true', 'home.wantsInput = false', 'home.output = 2',
            'home.objectName = "other"', 'workspace.currentDesktop = 2',
            'workspace.currentActivity = "play"', 'workspace.activeWindow = editor',
            'client("locker", {lockScreen:true})',
            'workspace.activeWindow = client("locker", {lockScreen:true})',
            'client("modal", {pid:ION_PID, dialog:true, modal:true})',
            'client("portal", {dialog:true, modal:true, transientFor:home})',
        ):
            with self.subTest(change=change):
                self.check("""
                    install();
                    workspace.activeWindow = home;
                    showSwitcher();
                    hideSwitcher(null, home);
                    expect(!workspace.activeWindow, 'expected a pending cancellation');
                """ + change + """;
                    const before = workspace.activeWindow;
                    flushCallbacks();
                    expect(workspace.activeWindow === before && !shown && !editor.changes,
                           'late cancellation changed focus or visibility');
                """)

    def test_reselection_during_overlapping_switchers(self):
        self.check("""
            install();
            workspace.activeWindow = home;
            showSwitcher();
            hideSwitcher(null, home);
            showSwitcher();
            flushCallbacks();
            expect(!workspace.activeWindow && !shown, 'reactivated Home during next preview');
            hideSwitcher(null, editor);
            flushCallbacks();
            expect(home.active && !shown && !editor.changes, 'second Escape lost original focus');

            showSwitcher();
            hideSwitcher(null, home);
            showSwitcher();
            hideSwitcher(editor);
            flushCallbacks();
            expect(editor.active && !shown && !editor.changes, 'stole the next selection');
            workspace.activeWindow = home;
            showSwitcher();
            hideSwitcher(null, home);
            showSwitcher();
            hideSwitcher(home);
            flushCallbacks();
            expect(home.active && shown === 1 && editor.minimized, 'missed the next selection');
        """)

    def test_swipe_from_horizon_and_back(self):
        self.check("""
            install();
            const video = client('video', {pid:ION_PID, caption:'Fullscreen video',
                desktopFileName:'ion-workspace', fullScreen:true});
            const hidden = client('hidden', {minimized:true, skipSwitcher:true});
            workspace.activeWindow = video;
            drag(-1, 0.7);
            expect(!video.changes && !editor.changes, 'preview took effect early');
            step(-1);
            expect(home.active && video.minimized && editor.minimized, 'video covers Home');
            expect(home.objectName === marker && video.fullScreen, 'lost Home or fullscreen state');
            expect(shown === 1, 'missing or duplicate Home signal');
            step(1);
            expect(video.active && !video.minimized && video.fullScreen, 'video did not resume');
            expect(!editor.minimized && !hidden.changes, 'wrong windows restored');
            expect(shown === 1 && activations.pop() === false, 'wrong return signal');
        """)

    def test_closing_a_swipe_target_does_not_select_home(self):
        self.check("""
            install();
            const peer = client('peer');
            clients.splice(clients.indexOf(editor), 1);
            clients.push(editor);
            drag(1, 0.9);
            expect(tiles[selection].id === 'peer', 'wrong preview');
            clients.splice(clients.indexOf(peer), 1);
            workspace.windowRemoved.fire(peer);
            drag(1, 1);  // KWin can still report progress after dismissing the preview.
            expect(!tiles.length, 'stale preview returned');
            step(1);
            expect(editor.active && !editor.changes && !shown, 'closed target became Home');
            drag(1, 0.8);
            step(1);
            expect(home.active && editor.minimized && shown === 1, 'lost the next swipe');
        """)

    def test_swipe_cannot_retarget_another_context(self):
        for change in (
            "workspace.currentActivity = 'play'; onCurrentActivityChanged()",
            "workspace.currentDesktop = 2; workspace.desktops = [2]; onCurrentDesktopChanged()",
            "home.output = 2; onScreensChanged()",
            "home.output = 2",  # A window can migrate without a screen being removed.
            "workspace.activeWindow = client('peer')",
        ):
            with self.subTest(change=change):
                self.check("""
                    editor.onAllDesktops = home.onAllDesktops = true;
                    const movie = client('movie', {activities:['play'], fullScreen:true});
                    const away = client('away', {desktops:[2]});
                    const other = client('other', {output:2, keepAbove:true});
                    clients.splice(clients.indexOf(editor), 1);
                    clients.push(editor);
                    install();
                    drag(-1, 0.9);
                    expect(tiles[selection].id === home.internalId, 'wrong preview');
                """ + change + """;
                    const before = workspace.activeWindow;
                    drag(-1, 1);
                    step(-1);
                    expect(workspace.activeWindow === before && !shown && !tiles.length &&
                           !editor.changes && !movie.changes && !away.changes && !other.changes,
                           'committed a stale swipe');
                """)

    def test_swipe_cannot_activate_home_behind_a_modal_dialog(self):
        for owner in ('pid:ION_PID', 'transientFor:home'):
            with self.subTest(owner=owner):
                self.check("""
                    const modal = client('modal', {dialog:true, modal:true, skipSwitcher:true,
                        """ + owner + """});
                    install();
                    drag(-1, 0.8);
                    expect(tiles[selection].id === home.internalId, 'wrong preview');
                    step(-1);
                    expect(editor.active && !shown && !activations.length && !editor.changes &&
                           !modal.changes, 'swipe activated a blocked Home');
                    modal.hidden = true;
                    drag(-1, 0.8);
                    step(-1);
                    expect(home.active && editor.minimized && !modal.changes && shown === 1,
                           'swipe ignored Home after the dialog was hidden');
                """)

    def test_visible_locker_before_focus_blocks_home_and_restore(self):
        self.check("""
            const screen = workspace.activeScreen;
            home.output = editor.output = screen;
            const player = client('player', {pid:ION_PID, caption:'Fullscreen video',
                fullScreen:true, output:screen, frameGeometry:screen.geometry});
            const locker = client('locker', {lockScreen:true});
            workspace.activeWindow = home;
            install();
            expect(!shown && !player.changes && !editor.changes, 'recovered Home through a visible lock');
            workspace.activeWindow = editor;
            workspace.activeWindow = home;
            home.objectName = marker + '-reveal';
            expect(activations.pop() === false && home.objectName === marker &&
                   !shown && !player.changes && !editor.changes, 'revealed under a visible lock');
            locker.hidden = true;
            altTab(home);
            expect(player.minimized && editor.minimized && shown === 1, 'missed unlocked Home');
            locker.hidden = false;
            workspace.activeWindow = editor;
            expect(player.minimized && editor.minimized, 'restored under a visible lock');
            workspace.activeWindow = locker;
            locker.hidden = true;
            workspace.activeWindow = editor;
            expect(!player.minimized && !editor.minimized, 'lost restoration after unlocking');
        """)

    def test_native_wayland_locker_without_effect_flag(self):
        self.check("""
            install();
            const player = client('video', {pid:ION_PID, caption:'Fullscreen video', fullScreen:true});
            const locker = plasmaLocker();
            // A locker on the other output must also block a swipe or Alt+Tab.
            drag(-1, 0.8);
            step(-1);
            expect(editor.active && !tiles.length, 'swipe took focus while locking');
            workspace.activeWindow = home;
            let changes = 0;
            workspace.windowActivated.connect(() => ++changes);
            altTab(null, home);
            expect(home.active && !changes, 'reselection released focus under lock');
            home.objectName = marker + '-reveal';
            expect(!shown && !player.changes && !editor.changes, 'observer missed surface before focus');
            locker.hidden = true;
            altTab(home);
            expect(shown === 1 && player.minimized && editor.minimized, 'blocked unlocked reveal');
            locker.hidden = false;
            workspace.activeWindow = locker;
            expect(locker.active && player.minimized && editor.minimized, 'treated locker like an app');
            locker.hidden = true;
            workspace.activeWindow = editor;
            expect(editor.active && !player.minimized && !editor.minimized, 'lost tucked windows');
        """)

    def test_home_ignores_lock_lookalikes(self):
        self.check("""
            install();
            // Controls also cover the output. The other surfaces each miss
            // one characteristic of the native lock window.
            const controls = plasmaLocker({pid:ION_PID, resourceClass:'ion-workspace'});
            const overlays = [controls, plasmaLocker({wantsInput:false}),
                plasmaLocker({caption:'Overlay'}), plasmaLocker({desktopFileName:'example'}),
                plasmaLocker({layer:2}), plasmaLocker({skipSwitcher:false}),
                plasmaLocker({skipTaskbar:false}), plasmaLocker({normalWindow:false}),
                plasmaLocker({frameGeometry:{x:1280,y:0,width:1152,height:719}})];
            const pinned = plasmaLocker({minimizable:true});
            home.output = editor.output = pinned.output;
            expect(!screenLocked() && !overlays.some(switcherLocker),
                   'an ordinary overlay blocked switching');
            altTab(home);
            expect(shown === 1 && home.active && editor.minimized && pinned.minimized,
                   'an ordinary overlay blocked the observer');
            altTab(editor);
            expect(!editor.minimized && !pinned.minimized && !overlays.some(w=>w.changes),
                   'unrelated overlay was moved');
        """)

    def test_swipe_rechecks_context_after_unminimize(self):
        self.check("""
            install();
            const other = client('other', {activities:['play']});
            home.minimizable = true;
            home.minimized = true;
            drag(-1, 0.8);
            expect(tiles[selection].id === home.internalId, 'wrong preview');
            onMinimize = w => {
                if (w !== home) return;
                workspace.currentActivity = 'play';
                onCurrentActivityChanged();
            };
            step(-1);
            expect(editor.active && !shown && !other.changes && !tiles.length,
                   'focused Home after the restore changed activity');
        """)

    def test_repeated_fullscreen_returns(self):
        self.check("""
            const screen = workspace.activeScreen;
            home.output = editor.output = screen;
            const hidden = client('hidden', {minimized:true, output:screen});
            const pin = client('pinned', {output:screen, keepAbove:true, skipSwitcher:true});
            const player = client('player', {pid:ION_PID, caption:'Fullscreen video',
                fullScreen:true, output:screen, frameGeometry:screen.geometry, transientFor:home});
            workspace.activeWindow = player;
            install();
            for (let i = 1; i <= 30; ++i) {
                if (i % 3 === 0) altTab(home);
                else if (i % 3 === 1) { drag(-1, 0.8); step(-1); }
                else workspace.activeWindow = home;
                expect(home.active && shown === i && player.minimized && editor.minimized &&
                       pin.minimized && !hidden.changes, 'failed to reveal Home on return ' + i);
                if (i % 3 === 1) { drag(1, 0.8); step(1); }
                else altTab(player);
                expect(player.active && player.fullScreen && !player.minimized && !editor.minimized &&
                       !pin.minimized && !hidden.changes, 'failed fullscreen return ' + i);
            }
        """)

    def test_swipe_does_not_steal_focus_from_locker_during_restore(self):
        for returning in (False, True):
            with self.subTest(returning=returning):
                self.check("""
                    install();
                    const returning = """ + ('true' if returning else 'false') + """;
                    const locker = client('locker', {lockScreen:true, hidden:true});
                    if (returning) altTab(home);
                    else {
                        home.minimizable = true;
                        home.minimized = true;
                    }
                    const target = returning ? editor : home;
                    const direction = returning ? 1 : -1;
                    drag(direction, 0.75);
                    expect(tiles[selection].id === target.internalId, 'wrong preview');
                    onMinimize = w => {
                        if (w === target) {
                            // A KWin window can lack the EffectWindow lockScreen flag.
                            if (returning) delete locker.lockScreen;
                            locker.hidden = false;
                            workspace.activeWindow = locker;
                        }
                    };
                    step(direction);
                    expect(locker.active && !tiles.length && !hide.running, 'swipe overrode locker');
                    expect(shown === Number(returning), 'revealed Home after locking');
                """)

    def test_focused_home_behind_fullscreen_player(self):
        self.check("""
            const screen = {geometry: {x:1440, y:80, width:1280, height:800}};
            home.output = editor.output = screen;
            const player = client('player', {pid:ION_PID, caption:'Fullscreen video — Workspace',
                fullScreen:true, output:screen, frameGeometry:screen.geometry, transientFor:home});
            const hidden = client('untouched', {minimized:true, output:screen});
            workspace.activeWindow = home;
            install();
            expect(home.active && shown === 1 && player.minimized && editor.minimized, 'Home behind video');
            home.objectName = marker+'-reveal';
            expect(shown === 1, 'duplicate Home notification');
            workspace.activeWindow = player;
            expect(player.fullScreen && !player.minimized && !editor.minimized, 'video failed to return');
            workspace.activeWindow = home;
            expect(player.minimized && editor.minimized && shown === 2, 'missed focus recovery');
            expect(!hidden.changes, 'previously minimized client moved');
        """)

    def test_exposed_home_click_with_partial_or_hidden_fullscreen(self):
        self.check("""
            const screen = workspace.activeScreen;
            home.output = editor.output = screen;
            const partial = client('partial', {fullScreen:true, output:screen,
                frameGeometry:{x:0,y:0,width:1280,height:780}});
            const hidden = client('hidden', {fullScreen:true, output:screen, hidden:true,
                frameGeometry:screen.geometry});
            const second = client('other output', {fullScreen:true, output:2, frameGeometry:screen.geometry});
            install();
            workspace.activeWindow = home;
            expect(!shown && !editor.changes && !partial.changes && !hidden.changes && !second.changes,
                   'ordinary focus hid apps');
        """)

    def test_hidden_clients_and_visibility_changes_during_restore(self):
        self.check("""
            const hidden = client('hidden', {hidden:true});
            const hiddenDialog = client('hidden dialog', {hidden:true, transientFor:editor});
            const prior = client('already minimized', {hidden:true, minimized:true});
            const video = client('fullscreen', {fullScreen:true});
            install();
            onMinimize = w => {
                if (w === editor) hiddenDialog.minimized = w.minimized;
                if (w === video) video.hidden = video.minimized;
            };
            altTab(home);
            expect(editor.minimized && video.minimized && video.hidden, 'visible client missed');
            expect(!hidden.changes && !hiddenDialog.minimized && !prior.changes, 'tucked a hidden client');
            altTab(editor);
            expect(!editor.minimized && !video.minimized && !video.hidden, 'failed to restore');
            expect(!hidden.changes && !hiddenDialog.minimized && !prior.changes, 'changed prior state');
        """)

    def test_transient_dialog_cascade(self):
        self.check("""
            const sibling = client('sibling', {dialog:true, transientFor:editor});
            const hidden = client('hidden', {dialog:true, transientFor:editor, minimized:true});
            const nested = client('nested', {dialog:true, transientFor:sibling, minimized:true});
            const peer = client('peer');
            install();
            // KWin propagates the parent's visibility to its transient children.
            onMinimize = w => {
                if (w === editor) sibling.minimized = hidden.minimized = editor.minimized;
                if (w === sibling) nested.minimized = sibling.minimized;
            };
            altTab(home);
            expect(editor.minimized && sibling.minimized && hidden.minimized, 'transient still visible');
            altTab(peer);
            expect(!editor.minimized && !sibling.minimized && hidden.minimized, 'lost prior dialog state');
            expect(nested.minimized && peer.active, 'restored a pre-minimized nested dialog');
            altTab(home);
            altTab(hidden);
            expect(!hidden.minimized && hidden.active && nested.minimized, 'wrong dialog restored');
        """)

    def test_transient_dialog_scope(self):
        self.check("""
            const other = client('other monitor', {output:2, transientFor:editor});
            const hidden = client('hidden on other monitor', {output:2, transientFor:editor, minimized:true});
            const nested = client('hidden nested', {output:2, transientFor:other, minimized:true});
            const local = client('local nested', {transientFor:other});
            const away = client('other desktop', {desktops:[2], transientFor:editor});
            const idle = client('other activity', {activities:['play'], transientFor:editor});
            const peer = client('peer', {output:2});
            const unrelated = client('unrelated', {output:2, transientFor:peer, minimized:true});
            // Children need not appear after their parents in the window list.
            clients.reverse();
            install();
            onMinimize = w => {
                for (const c of clients) if (c.transientFor === w) c.minimized = w.minimized;
            };
            altTab(home);
            expect(home.active && editor.minimized && local.minimized, 'local app still visible');
            expect(!other.minimized && !away.minimized && !idle.minimized, 'hid off-screen transient');
            expect(hidden.minimized && nested.minimized, 'opened hidden transient on reveal');
            // KWin may unminimize the selected parent before windowActivated.
            editor.minimized = false;
            altTab(editor);
            expect(editor.active && !local.minimized && !other.minimized, 'lost visible descendant');
            expect(hidden.minimized && nested.minimized, 'opened hidden transient on return');
            expect(!unrelated.changes && !peer.changes, 'changed an unrelated family');
            altTab(home);
            altTab(nested);
            expect(nested.active && !nested.minimized && hidden.minimized, 'ignored explicit selection');
        """)

    def test_recreated_workspace_and_foreign_lookalike(self):
        self.check("""
            // A new native WebEngine surface can recreate the regular top-level
            // window and deliver its caption after windowAdded.
            install();
            clients.splice(clients.indexOf(home), 1);
            workspace.windowRemoved.fire(home);
            const other = client('other', {desktopFileName:'ion-workspace', caption:'Workspace'});
            const replacement = client('new surface', {pid:ION_PID, desktopFileName:'ion-workspace'});
            replacement.caption = 'Workspace';
            replacement.captionChanged.fire();
            expect(!other.objectName && replacement.objectName === marker, 'incorrect Home identity');
            expect(replacement.skipTaskbar && replacement.keepBelow && !replacement.skipSwitcher,
                   'regular Home surface flags');
            altTab(replacement);
            expect(other.minimized && editor.minimized && !replacement.minimized, 'new Home obscured');
            altTab(editor);
            expect(!other.minimized && !editor.minimized, 'new Home failed to restore');
            workspace.desktops = [1, 2];
            workspace.currentDesktop = 2;
            const second = client('second desktop', {desktops:[2]});
            workspace.activeWindow = second;
            expect(replacement.onAllDesktops && eligible(replacement), 'Home missing on second desktop');
            altTab(replacement);
            expect(second.minimized && !editor.minimized && !other.minimized, 'wrong desktop tucked');
            altTab(second);
            expect(!second.minimized && second.active, 'second desktop failed to restore');
        """)

    def test_alt_tab_scope_and_restoration(self):
        self.check("""
            const covers = [editor, client('fullscreen', {fullScreen:true}),
                client('pinned', {keepAbove:true, skipTaskbar:true, skipSwitcher:true}),
                client('dialog', {normalWindow:false, dialog:true}),
                client('sticky', {onAllDesktops:true, desktops:[]})];
            const untouched = [client('already minimized', {minimized:true}),
                client('different output', {output:2}), client('different desktop', {desktops:[2]}),
                client('other activity', {activities:['play']}), client('locked', {lockScreen:true, hidden:true}),
                client('special', {specialWindow:true}), client('popup', {popupWindow:true}),
                client('dead', {deleted:true}), client('controls', {pid:ION_PID, caption:'Desktop controls'})];
            install();
            altTab(home);
            for (const w of covers) expect(w.minimized, 'still visible: ' + w.caption);
            const closed = covers.pop();
            clients.splice(clients.indexOf(closed), 1);
            workspace.windowRemoved.fire(closed);
            altTab(editor);
            expect(editor.active && closed.changes === 1, 'wrong target after closure');
            for (const w of covers) expect(!w.minimized && w.changes === 2, 'restore: ' + w.caption);
            for (const w of untouched) expect(!w.changes, 'unrelated client: ' + w.caption);
        """)

    def test_reconnect_and_reentrant_focus(self):
        self.check("""
            // A previous observer left its marker on the layer surface.
            home.objectName = marker;
            home.skipSwitcher = false;
            const parked = client('parked', {minimized:true});
            const second = client('second');
            const last = client('last');
            install();
            onMinimize = w => {
                if (w === second && w.minimized) {
                    workspace.activeWindow = last;
                } else if (!w.minimized) workspace.activeWindow = w;
            };
            altTab(home);
            expect(home.active && home.objectName === marker, 'observer did not reconnect');
            for (const w of [editor, second, last]) expect(w.minimized, 'focus churn restored ' + w.caption);
            altTab(editor);
            expect(editor.active && !parked.changes, 'restoration stole focus');
            for (const w of [editor, second, last]) expect(!w.minimized, 'left minimized: ' + w.caption);
        """)

    def test_lock_takes_focus_during_reveal_or_restore(self):
        for restoring in (False, True):
            for surface in ("client('locker', {lockScreen:true, hidden:true})",
                            "plasmaLocker({hidden:true})",
                            "client('special', {normalWindow:false, specialWindow:true, hidden:true})"):
                with self.subTest(restoring=restoring, surface=surface):
                    self.check("""
                        install();
                        const restoring = """ + ('true' if restoring else 'false') + """;
                        if (restoring) altTab(home);
                        const locker = """ + surface + """;
                        onMinimize = w => {
                            if (w !== editor) return;
                            locker.hidden = false;
                            workspace.activeWindow = locker;
                        };
                        altTab(restoring ? editor : home);
                        expect(locker.active && shown === Number(restoring), 'overrode the screen locker');
                        onMinimize = () => {};
                        locker.hidden = true;
                        workspace.activeWindow = editor;
                        expect(editor.active && !editor.minimized, 'failed to restore after unlocking');
                    """)

    def test_plasma_desktop_fallback_does_not_interrupt_home(self):
        for restoring in (False, True):
            with self.subTest(restoring=restoring):
                self.check("""
                    install();
                    const restoring = """ + ('true' if restoring else 'false') + """;
                    if (restoring) altTab(home);
                    const desktop = client('Plasma', {desktopWindow:true, normalWindow:false, specialWindow:true});
                    onMinimize = w => {
                        if (w === editor) workspace.activeWindow = desktop;
                    };
                    altTab(restoring ? editor : home);
                    expect(shown === 1 && (restoring ? editor : home).active &&
                           editor.minimized !== restoring, 'lost focus to the fallback desktop');
                """)

    def test_locker_stops_remaining_windows_and_preserves_their_state(self):
        for restoring in (False, True):
            for swipe in (False, True):
                with self.subTest(restoring=restoring, swipe=swipe):
                    self.check("""
                        const restoring = """ + ('true' if restoring else 'false') + """;
                        const swipe = """ + ('true' if swipe else 'false') + """;
                        const player = client('player', {pid:ION_PID, caption:'Fullscreen video',
                            fullScreen:true});
                        const peer = client('other monitor', {output:2});
                        const prior = client('prior', {minimized:true, skipSwitcher:true});
                        const locker = plasmaLocker({hidden:true});
                        workspace.activeWindow = peer;
                        install();
                        if (restoring) altTab(home);
                        onMinimize = w => {
                            if (w !== editor) return;
                            locker.hidden = false;
                            workspace.activeWindow = locker;
                        };
                        const target = restoring ? peer : home;
                        if (swipe) {
                            const direction = restoring ? 1 : -1;
                            drag(direction, 0.8);
                            expect(tiles[selection].id === target.internalId, 'wrong preview');
                            step(direction);
                        } else altTab(target);
                        expect(locker.active && shown === Number(restoring), 'overrode the locker');
                        expect(player.minimized === restoring, 'changed the player after locking');
                        onMinimize = () => {};
                        locker.hidden = true;
                        workspace.activeWindow = peer;
                        expect(!editor.minimized && !player.minimized && peer.active,
                               'interrupted Home operation lost a window');
                        expect(!prior.changes && !peer.changes, 'changed an unrelated window');
                    """)

    def test_unlock_repairs_interrupted_transient_cascades(self):
        for restoring in (False, True):
            with self.subTest(restoring=restoring):
                self.check("""
                    const restoring = """ + ('true' if restoring else 'false') + """;
                    const other = client('other monitor', {output:2, transientFor:editor});
                    const prior = client('already minimized', {minimized:true, transientFor:editor});
                    const local = client('local', {transientFor:editor});
                    const peer = client('peer', {output:2});
                    const locker = plasmaLocker({hidden:true});
                    install();
                    onMinimize = w => {
                        if (w !== editor) return;
                        other.minimized = prior.minimized = local.minimized = w.minimized;
                        if (w.minimized === restoring) return;
                        // The native locker can become visible before it takes focus.
                        locker.hidden = false;
                    };
                    altTab(home);
                    if (restoring) altTab(peer);
                    expect(!locker.hidden && prior.minimized !== restoring &&
                           other.minimized !== restoring, 'corrected a dialog under lock');
                    workspace.activeWindow = locker;
                    locker.hidden = true;
                    workspace.activeWindow = home;
                    expect(!other.minimized && prior.minimized && local.minimized !== restoring &&
                           editor.minimized !== restoring, 'wrong family state on returning to Home');
                    workspace.activeWindow = peer;
                    expect(peer.active && !editor.minimized && !other.minimized && prior.minimized &&
                           !local.minimized, 'lost a dialog state after unlocking');
                """)

    def test_lock_during_swipe_before_the_target_activates(self):
        for unlock_to in ('home', 'editor', 'prior'):
            for accepted in (False, True):
                with self.subTest(unlock_to=unlock_to, accepted=accepted):
                    self.check("""
                        const accepted = """ + ('true' if accepted else 'false') + """;
                        const prior = client('prior', {dialog:true, transientFor:editor,
                            minimized:true, skipSwitcher:true});
                        const other = client('other', {output:2, transientFor:editor, skipSwitcher:true});
                        const locker = plasmaLocker({hidden:true});
                        const target = """ + unlock_to + """;
                        install();
                        let locking = true;
                        onMinimize = w => {
                            if (w !== editor) return;
                            other.minimized = prior.minimized = w.minimized;
                            if (w.minimized || !locking) return;
                            locking = false;
                            if (accepted) workspace.activeWindow = editor;
                            locker.hidden = false;
                            workspace.activeWindow = locker;
                        };
                        altTab(home);
                        drag(1, 0.8);
                        expect(tiles[selection].id === editor.internalId, 'wrong preview');
                        step(1);
                        expect(locker.active && !editor.minimized, 'overrode the lock');
                        locker.hidden = true;
                        if (target.minimized) target.minimized = false;
                        workspace.activeWindow = target;
                        expect(target.active && !other.minimized, 'lost focus or hid another output');
                        expect(prior.minimized === (target !== prior), 'wrong dialog on unlock');
                        expect(editor.minimized === (target === home && !accepted),
                               'lost the interrupted or completed selection');
                        if (target === home) {
                            workspace.activeWindow = editor;
                            expect(editor.active && !editor.minimized && prior.minimized && !other.minimized,
                                   'lost a dialog state on the next app activation');
                        }
                    """)

    def test_home_preserves_later_dialog_changes_on_another_output(self):
        self.check("""
            const other = client('other', {dialog:true, output:2, transientFor:editor});
            const nested = client('nested', {dialog:true, output:2, transientFor:other});
            const sibling = client('visible', {dialog:true, output:2, transientFor:other});
            const direct = client('direct', {dialog:true, output:2, transientFor:editor});
            const undo = client('undo', {dialog:true, output:2, transientFor:editor});
            const peer = client('peer', {output:2});
            cascadeMinimizes();
            install();
            altTab(home);
            expect(editor.minimized && !other.minimized && !nested.minimized &&
                   !sibling.minimized && !direct.minimized && !undo.minimized, 'hid the other output');
            direct.minimized = nested.minimized = undo.minimized = true;
            other.minimized = true;
            undo.minimized = other.minimized = false;
            workspace.activeWindow = peer;
            expect(peer.active && !editor.minimized && !other.minimized && nested.minimized &&
                   direct.minimized && !undo.minimized && !sibling.minimized,
                   'lost independent dialog changes');
        """)

    def test_activating_a_dialog_preserves_its_minimized_child(self):
        for hidden in ('true', 'false'):
            with self.subTest(hidden=hidden):
                self.check("""
                    const local = client('local', {dialog:true, transientFor:editor, minimized:""" + hidden + """});
                    const prior = client('prior', {dialog:true, minimized:true, transientFor:local});
                    cascadeMinimizes();
                    install();
                    altTab(home);
                    expect(editor.minimized && local.minimized && prior.minimized, 'bad initial state');
                    editor.skipSwitcher = prior.skipSwitcher = true;
                    drag(1, 0.8);
                    step(1);
                    expect(local.active && !local.minimized && !editor.minimized && prior.minimized,
                           'mistook nested activation for an independent change');
                """)

    def test_next_reveal_snapshots_new_families_without_forgetting_tucked_ones(self):
        for hidden in ('true', 'false'):
            with self.subTest(hidden=hidden):
                self.check("""
                    const alreadyHidden = """ + hidden + """;
                    const prior = client('prior', {dialog:true, transientFor:editor, minimized:true});
                    const peer = client('peer', {desktops:[2]});
                    const child = client('child', {desktops:[2], dialog:true, transientFor:peer,
                                                   minimized:!alreadyHidden});
                    home.onAllDesktops = true;
                    workspace.desktops = [1, 2];
                    cascadeMinimizes();
                    install();
                    altTab(home);
                    workspace.currentDesktop = 2;
                    onCurrentDesktopChanged();
                    child.minimized = alreadyHidden;
                    altTab(home);
                    expect(editor.minimized && peer.minimized && child.minimized, 'missed second reveal');
                    altTab(peer);
                    expect(!editor.minimized && prior.minimized && !peer.minimized &&
                           child.minimized === alreadyHidden, 'restored a stale family snapshot');
                """)

    @staticmethod
    def editor_action(action):
        with patch.object(wl.os, 'getpid', return_value=100):
            return '(function(){' + wl._move_code({'0_editor': action}) + '})();'

    def test_manual_parent_minimize_keeps_its_descendants_hidden(self):
        park = self.editor_action('minimize')
        for when in ('home', 'before park', 'after park'):
            with self.subTest(when=when):
                self.check("""
                    const other = client('other', {dialog:true, output:2, transientFor:editor});
                    const local = client('local', {dialog:true, transientFor:other});
                    const sibling = client('sibling', {dialog:true, output:2, transientFor:other});
                    const restored = client('restored', {dialog:true, output:2, transientFor:other});
                    const hidden = client('hidden', {dialog:true, output:2, minimized:true, transientFor:editor});
                    const untouched = client('visible', {dialog:true, output:2, transientFor:hidden});
                    const peer = client('peer');
                    cascadeMinimizes();
                    install();
                    altTab(home);
                    expect(local.minimized && !other.minimized && !sibling.minimized, 'wrong Home scope');
                """ + (park if when == 'after park' else '') + """
                    other.minimized = true;
                    restored.minimized = false;
                """ + (park if when == 'before park' else '') + """
                    // The unrelated app is still tucked while the parked family returns.
                """ + (self.editor_action('restore') if when != 'home' else '') + """
                    workspace.activeWindow = peer;
                    expect(peer.active && !editor.minimized && other.minimized && local.minimized &&
                           sibling.minimized, 'reopened children of a manually minimized dialog');
                    expect(!restored.minimized && hidden.minimized && !untouched.minimized,
                           'lost individual restores or pre-existing exceptions');
                """)

    def test_park_transfers_only_the_tucked_children_of_a_visible_parent(self):
        for reverse in (False, True):
            with self.subTest(reverse=reverse):
                self.check("""
                    editor.output = 2;
                    const other = client('other', {dialog:true, output:2, transientFor:editor});
                    const local = client('local', {dialog:true, transientFor:editor});
                    const nested = client('nested', {dialog:true, transientFor:other});
                    const prior = client('prior', {dialog:true, minimized:true, transientFor:editor});
                    const peer = client('peer');
                    if (""" + ('true' if reverse else 'false') + """) clients.reverse();
                    cascadeMinimizes();
                    install();
                    altTab(home);
                    expect(!editor.minimized && !other.minimized && local.minimized && nested.minimized &&
                           prior.minimized, 'wrong initial tuck');
                """ + self.editor_action('minimize') + """
                    workspace.activeWindow = peer;
                    expect(editor.minimized && other.minimized && local.minimized && nested.minimized &&
                           prior.minimized, 'Home exposed a child of a parked parent');
                """ + self.editor_action('restore') + """
                    expect(peer.active && !editor.minimized && !other.minimized && !local.minimized &&
                           !nested.minimized && prior.minimized, 'lost the transferred child states');
                """)

    def test_park_restores_nested_dialogs_across_outputs(self):
        for transfer in (False, True):
            for reverse in (False, True):
                with self.subTest(transfer=transfer, reverse=reverse):
                    self.check("""
                        const transfer = """ + ('true' if transfer else 'false') + """;
                        const other = client('other output', {dialog:true, output:2, transientFor:editor});
                        const local = client('local', {dialog:true, transientFor:other});
                        const prior = client('prior', {dialog:true, minimized:true, transientFor:other});
                        const remote = client('remote', {dialog:true, output:2, transientFor:other});
                        const before = client('before', {dialog:true, output:2, transientFor:editor});
                        const after = client('after', {dialog:true, output:2, transientFor:editor});
                        const undo = client('undo', {dialog:true, output:2, transientFor:editor});
                        const peer = client('peer', {output:2});
                        if (""" + ('true' if reverse else 'false') + """) clients.reverse();
                        cascadeMinimizes();
                        install();
                        if (transfer) {
                            altTab(home);
                            before.minimized = true;
                        }
                    """ + self.editor_action('minimize') + """
                        workspace.activeWindow = peer;
                        expect(editor.minimized && local.minimized && prior.minimized &&
                               other.minimized !== transfer && remote.minimized !== transfer,
                               'lost ownership while parked');
                        if (transfer) {
                            remote.minimized = after.minimized = undo.minimized = true;
                            other.minimized = true;
                            undo.minimized = other.minimized = false;
                        }
                    """ + self.editor_action('restore') + """
                        expect(!editor.minimized && !other.minimized && !local.minimized &&
                               prior.minimized && remote.minimized === transfer && peer.active,
                               'wrong family state on restore');
                        expect(before.minimized === transfer && after.minimized === transfer &&
                               !undo.minimized, 'lost an independent change on the other output');
                    """)

    def links(self):
        # Invoke the real receiver and generated script, never the session bus.
        host = QObject()
        self.addCleanup(sip.delete, host)
        with patch.object(wl.backend, 'DEV', True):
            links = wl.WindowLinks(host)
        links.live = links._registered = links._watching = True
        links._bus = Mock()
        links._bus.baseService.return_value = ':1.1'
        links._bus.call.return_value.arguments.return_value = [False]
        links.receiver = wl._Receiver(links)
        links.receiver.activated.connect(links._activated)
        links.receiver.homeReady.connect(links._home_available)
        script = self.enterContext(patch.object(wl, '_script'))
        self.enterContext(patch.object(wl.os, 'getpid', return_value=100))
        return links, script

    def test_quick_window_cycle(self):
        links, script = self.links()
        for component, action in [('kwin', 'Overview'), ('other', 'Walk Through Windows')]:
            links._shortcut(component, action, 1)
            links.receiver.Activation(True)
        links._shortcut('kwin', 'Walk Through Windows', 2)
        links.receiver.Activation(False)
        links.receiver.Activation(True)  # A later click on Home is unrelated.
        links._shortcut('kwin', 'Walk Through Windows', 3)
        QTest.qWait(links._walk.interval() + 60)
        links.receiver.Activation(True)
        script.assert_not_called()
        for reverse in ('', ' (Reverse)'):
            links._shortcut('kwin', 'Walk Through Windows' + reverse, 4)
            links.receiver.Activation(True)
            links.receiver.Activation(True)
            script.assert_called_once()
            self.check("""
                install();
                function quick() {
            """ + script.call_args.args[0] + """
                }
                quick();
                expect(editor.active && !shown, 'late action stole focus');
                const locker = client('locker', {lockScreen:true});
                workspace.activeWindow = locker;
                quick();
                expect(locker.active && !editor.changes && !shown, 'quick switch overrode the lock');
                locker.hidden = true;
                workspace.activeWindow = home;
                quick();
                expect(home.active && editor.minimized && shown === 1, 'quick switch missed Home');
            """)
            script.reset_mock()

    def test_workspace_modal_blocks_quick_switch_and_fullscreen_recovery(self):
        links, script = self.links()
        links._shortcut('kwin', 'Walk Through Windows (Reverse)', 1)
        links.receiver.Activation(True)
        script.assert_called_once()
        for owner in ('pid:ION_PID', 'transientFor:home'):
            with self.subTest(owner=owner):
                self.check("""
                    function quick() {
                """ + script.call_args.args[0] + """
                    }
                    const modal = client('edit note', {dialog:true, modal:true, """ + owner + """});
                    home.output = editor.output = workspace.activeScreen;
                    editor.fullScreen = true;
                    editor.frameGeometry = home.output.geometry;
                    workspace.activeWindow = home;
                    let attempts = 0;
                    home.objectNameChanged.connect(() => {
                        if (home.objectName === marker + '-reveal') ++attempts;
                    });
                    install();
                    workspace.activeWindow = editor;
                    workspace.activeWindow = home;
                    expect(activations.pop() === false, 'blocked Home armed a quick switch');
                    quick();  // A request can already be queued when the dialog opens.
                    expect(!attempts, 'quick switch or recovery requested a blocked Home');
                    home.objectName = marker + '-reveal';
                    expect(!editor.changes && !modal.changes && !shown && home.objectName === marker,
                           'observer accepted a stale reveal through a modal');
                    modal.hidden = true;
                    quick();
                    expect(editor.minimized && shown === 1, 'hidden dialog blocked Home');
                """)

    def test_launcher_respects_workspace_modal_before_and_after_restore(self):
        links, script = self.links()
        links.receiver.HomeReady(True)
        self.assertTrue(links.reveal_home())
        script.assert_called_once()
        launch = 'function launch() {\n' + script.call_args.args[0] + '\n}'
        self.check(launch + """
            const modal = client('edit note', {pid:ION_PID, dialog:true, modal:true});
            install();
            launch();
            expect(editor.active && !editor.changes && !shown, 'launcher activated a blocked layer');
            workspace.activeWindow = modal;
            launch();
            expect(modal.active && !editor.changes && !shown, 'launcher took focus from a dialog');
            workspace.activeWindow = editor;
            modal.minimized = true;
            const other = client('unrelated', {dialog:true, modal:true});
            launch();
            expect(home.active && editor.minimized && shown === 1 && modal.minimized && other.minimized,
                   'unrelated or minimized modal blocked Home');
            workspace.activeWindow = editor;
            expect(modal.minimized && !other.minimized, 'restored the wrong dialog');
        """)
        self.check(launch + """
            Object.assign(home, {layer:2, caption:'Workspace', minimizable:true, skipTaskbar:false});
            const modal = client('portal', {transientFor:home, dialog:true, modal:true});
            home.minimized = modal.minimized = true;
            cascadeMinimizes();
            install();
            launch();
            expect(!home.minimized && !modal.minimized && editor.active && !editor.changes && !shown,
                   'launcher activated Home after restoring its modal');
            modal.hidden = true;
            launch();
            expect(home.active && editor.minimized && shown === 1, 'dismissed modal blocked relaunch');
        """)

    def test_window_cycle_release_before_activation(self):
        links, script = self.links()
        action = 'Walk Through Windows'
        # KWin can process both keys in one batch, then deliver the focus event.
        links._shortcut('kwin', action, 0)
        links._walk_released('kwin', action, 0)
        links.receiver.Activation(True)
        script.assert_called_once()
        script.reset_mock()
        # An Escape followed by a desktop click can fit inside the original
        # 25 ms timer. The release ends this cycle before the click arrives.
        links._shortcut('kwin', action, 0)
        QTest.qWait(10)
        links._walk_released('kwin', action, 0)
        links.receiver.Activation(True)
        script.assert_not_called()
        links._shortcut('kwin', action, 0)
        links._walk_released('kwin', action, 0)
        links._lock_changed(True)
        links.receiver.Activation(True)
        script.assert_not_called()

    def test_delayed_window_cycle(self):
        links, script = self.links()
        forward = 'Walk Through Windows'
        reverse = forward + ' (Reverse)'
        for action, wrong in ((forward, reverse), (reverse, forward)):
            links._shortcut('kwin', action, 0)
            QTest.qWait(links._walk.interval() + 15)
            links.receiver.Activation(True)
            links._walk_released('kwin', wrong, 0)
            links._walk_released('other', action, 0)
            script.assert_not_called()
            with patch.object(links, 'reveal_home', wraps=links.reveal_home) as reveal:
                links._walk_released('kwin', action, 0)
                links._walk_released('kwin', action, 0)
                reveal.assert_called_once_with(activate=False)
            script.assert_called_once()
            script.reset_mock()

    def test_delayed_window_cycle_interrupted(self):
        links, script = self.links()
        action = 'Walk Through Windows'
        for interrupt in (lambda: links.receiver.Activation(False),
                          lambda: links._lock_changed(True),
                          lambda: links._owner(wl._SERVICE, ':1.2', ''),
                          lambda: QTest.qWait(links._walk.interval() + 15)):
            links._shortcut('kwin', action, 0)
            links._walk.stop()  # Simulate expiry before the switcher appears.
            links.receiver.Activation(True)
            interrupt()
            links._watching = True  # The observer may have reconnected.
            links._walk_released('kwin', action, 0)
            links.receiver.Activation(True)
            script.assert_not_called()

    def test_launcher_reveal_and_lock(self):
        links, script = self.links()
        links.receiver.HomeReady(True)
        surface = Mock(links=links)
        state = Path(self.enterContext(TemporaryDirectory()))
        (state / 'reveal').touch()
        watch_requests(links, surface, state, False)
        app.processEvents()
        script.assert_called_once()
        surface.toast.assert_not_called()
        self.assertFalse((state / 'reveal').exists())
        self.check("""
            install();
            function launch() {
        """ + script.call_args.args[0] + """
            }
            const locked = client('locker', {lockScreen:true});
            workspace.activeWindow = locked;
            launch();
            expect(locked.active && !editor.changes && !shown, 'launcher activated during lock');
            workspace.activeWindow = editor;
            home.minimizable = true;
            home.minimized = true;
            launch();
            expect(editor.active && home.minimized && !shown, 'launcher restored behind a visible lock');
            // A regular Workspace can be minimized. The locker can take
            // focus synchronously while KWin restores that window.
            locked.hidden = true;
            onMinimize = w => { if (w === home) locked.hidden = false };
            launch();
            expect(editor.active && !shown, 'launcher took focus before the visible locker');
            locked.hidden = true;
            const nativeLock = plasmaLocker({hidden:true});
            home.minimized = true;
            onMinimize = w => { if (w === home) nativeLock.hidden = false };
            launch();
            expect(editor.active && !shown, 'launcher missed native locker before focus');
            nativeLock.hidden = true;
            home.minimized = true;
            locked.hidden = true;
            onMinimize = w => {
                if (w !== home) return;
                locked.hidden = false;
                workspace.activeWindow = locked;
            };
            launch();
            expect(locked.active && !editor.changes && !shown, 'launcher overrode a new lock');
            onMinimize = () => {};
            locked.hidden = true;
            workspace.activeWindow = editor;
            launch();
            expect(home.active && editor.minimized && shown === 1, 'launcher did not uncover Home');
        """)
        script.reset_mock()
        for links.live, links._registered in [(False, True), (True, False)]:
            self.assertFalse(links.reveal_home())
        script.assert_not_called()

    def test_explicit_launch_before_observer_and_home(self):
        links, script = self.links()
        links._watching = False
        state = Path(self.enterContext(TemporaryDirectory()))
        surface = Mock(links=links)
        (state / 'reveal').touch()
        watch_requests(links, surface, state, False)
        app.processEvents()
        self.assertFalse((state / 'reveal').exists())
        surface.toast.assert_not_called()
        script.assert_not_called()
        # KWin can first appear during login, and activate an unrelated app
        # while our own Wayland surface is still waiting for its caption.
        links._owner(wl._SERVICE, '', ':1.2')
        links.refresh()
        self.assertEqual(script.call_count, 1)
        self.assertEqual(script.call_args.args[1:], (wl._PLUGIN, True))
        script.reset_mock()
        links.receiver.Activation(False)
        links.receiver.HomeReady(False)
        script.assert_not_called()
        links.receiver.HomeReady(True)
        script.assert_called_once()
        self.check("""
            clients.splice(clients.indexOf(home), 1);
            install();
            expect(!readiness.length && editor.active && !shown, 'revealed before mapping');
            const regular = client('surface', {pid:ION_PID, desktopFileName:'ion-workspace'});
            expect(!readiness.length, 'premature ready signal');
            regular.caption = 'Workspace';
            regular.captionChanged.fire();
            expect(readiness.length === 1 && readiness[0] && editor.active && !shown, 'wrong readiness');
            function launch() {
        """ + script.call_args.args[0] + """
            }
            launch();
            expect(regular.active && editor.minimized && shown === 1, 'startup request was lost');
            workspace.windowRemoved.fire(regular);
            expect(readiness.length === 2 && !readiness[1], 'stale Home registration');
        """)
        links.receiver.HomeReady(False)
        links.receiver.HomeReady(True)
        script.assert_called_once()

    def test_premap_expiry_lock_and_ordinary_startup(self):
        links, script = self.links()
        links.receiver.HomeReady(True)
        links.receiver.HomeReady(False)
        links._bus.call.assert_not_called()
        script.assert_not_called()
        links._launch_wait.setInterval(30)
        self.assertTrue(links.reveal_home())
        QTest.qWait(70)
        links.receiver.HomeReady(True)
        links.receiver.HomeReady(False)
        self.assertTrue(links.reveal_home())
        links._lock_changed(True)
        links._lock_changed(False)
        links.receiver.HomeReady(True)
        script.assert_not_called()
        links._bus.call.return_value.arguments.return_value = [True]
        self.assertFalse(links.reveal_home())
        msg, = links._bus.call.call_args.args
        self.assertFalse(msg.autoStartService())
        self.assertEqual(msg.member(), 'GetActive')
        script.assert_not_called()
        # A private compositor can run without a locker service.
        links._bus.call.return_value.errorName.return_value = 'org.freedesktop.DBus.Error.ServiceUnknown'
        self.assertTrue(links.reveal_home())
        script.assert_called_once()


if __name__ == '__main__':
    unittest.main(verbosity=2)
