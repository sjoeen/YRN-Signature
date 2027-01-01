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
on_visible = keyboard.split('onVisibleChanged: {', 1)[1].split('\n    }', 1)[0]
gestures = (swipe[swipe.index('function dismiss('):swipe.index('    Timer {', swipe.index('function dismiss('))]
            + swipe[swipe.index('function eligible('):swipe.index('    SwipeGestureHandler {')])

model = """
function expect(ok, message) { if (!ok) throw new Error(message) }
function signal() {
    const slots = [];
    return {connect: f => slots.push(f), fire: arg => slots.forEach(f => f(arg))}
}
const ION_PID = 100, ION_BUS = 'test', ION_PATH = '/test';
const activations = [];
let shown = 0;
function callDBus(destination, path, iface, method, value) {
    expect(destination === ION_BUS && path === ION_PATH &&
           iface === 'org.ionworkspace.WindowObserver', 'untargeted notification');
    if (method === 'Activation') activations.push(value);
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
const marker = 'yrn-signature-home';
const home = client('desktop', {pid:ION_PID, desktopFileName:'ion-workspace', caption:'',
    layer:1, skipTaskbar:true, skipSwitcher:true, minimizable:false});
const editor = client('editor');
workspace.activeWindow = editor;

const Workspace = workspace, KWin = {Workspace}, switcher = {visible:false};
let later = [], visible = false, homeId = '', startedOn = '';
const Qt = {callLater: f => later.push(f), rect: () => ({})};
function altTab(target) {
    visible = switcher.visible = true;
    visibilityChanged();
    visible = switcher.visible = false;
    visibilityChanged();
    if (target) workspace.activeWindow = target;
    later.splice(0).forEach(f => f());
}
function timer() { return {running:false, restart(){this.running=true}, stop(){this.running=false}} }
const fade = timer(), hide = timer(), reset = timer(), logo = '', qsTr = s => s;
let leaving = false, origin = -1, resetting = false, travel = 0, previewDirection = 0,
    expectedFocus = '', selection = -1, tiles = [], area, cycleIds = [], previous = '';
"""


class Home(unittest.TestCase):
    def check(self, scenario):
        engine = QJSEngine()
        source = '\n'.join([model, 'function install() {', wl._OBSERVE, '}',
                            'function visibilityChanged() {', on_visible, '}',
                            gestures, scenario])
        result = engine.evaluate(source, self.id())
        if result.isError():
            self.fail(result.toString() + '\n' + result.property('stack').toString())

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
                client('other activity', {activities:['play']}), client('locked', {lockScreen:true}),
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

    def links(self):
        # Invoke the real receiver and generated script, never the session bus.
        host = QObject()
        self.addCleanup(sip.delete, host)
        with patch.object(wl.backend, 'DEV', True):
            links = wl.WindowLinks(host)
        links.live = links._watching = True
        links.receiver = wl._Receiver(links)
        links.receiver.activated.connect(links._activated)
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
                workspace.activeWindow = home;
                quick();
                expect(home.active && editor.minimized && shown === 1, 'quick switch missed Home');
            """)
            script.reset_mock()

    def test_launcher_reveal_and_lock(self):
        links, script = self.links()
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
            launch();
            expect(home.active && editor.minimized && shown === 1, 'launcher did not uncover Home');
        """)
        script.reset_mock()
        for links.live, links._watching in [(False, True), (True, False)]:
            self.assertFalse(links.reveal_home())
        script.assert_not_called()


if __name__ == '__main__':
    unittest.main(verbosity=2)
