"""Exercise the actual KWin observer and move scripts with an offline Qt tile."""
import json
import os
from pathlib import Path
import sys
from unittest import TestCase, main
from unittest.mock import patch

os.environ.update(QT_QPA_PLATFORM='offscreen', DBUS_SESSION_BUS_ADDRESS='unix:path=/nonexistent',
                  DBUS_SYSTEM_BUS_ADDRESS='unix:path=/nonexistent')
os.environ.pop('ION_LIVE', None)
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'desktop'))
from PyQt6.QtQml import QJSEngine
from PyQt6.QtWidgets import QApplication, QWidget
import window_links as wl

app = QApplication([])
ONE = '0_{00000000-1111-2222-3333-444444444444}'
TWO = '0_{00000000-1111-2222-3333-444444444445}'
TILE = [20, 50, 600, 400]
BODY = [23, 126, 594, 320]
MODEL = """
const ION_BUS='test', ION_PATH='/test';
function signal() {
    const slots=[];
    return {connect: f=>slots.push(f), fire: arg=>slots.forEach(f=>f(arg))};
}
function client(id) {
    return {internalId:id.slice(2), pid:99, normalWindow:true, desktopFileName:'brave-browser',
            fullScreen:false, minimized:false, fullScreenChanged:signal(), minimizedChanged:signal(),
            transientChanged:signal(), moveable:false, resizeable:false, setMaximize(){}};
}
var a=client(one), b=client(two);
var workspace={windowList:()=>[a,b], windowAdded:signal(), windowRemoved:signal(),
               windowActivated:signal(), activeWindow:b};
var pending=[], rows=[];
function callDBus(bus,path,iface,method,value,full,reply) {
    if (method==='Status') rows=JSON.parse(value);
    if (method==='FullscreenArea') pending.push(()=>reply(receiver.FullscreenArea(value,full)));
}
function change(w,full) { w.fullScreen=full; w.fullScreenChanged.fire(); }
function flush() { pending.splice(0).forEach(f=>f()); }
function rect(w) {
    const g=w.frameGeometry;
    return g ? [g.x,g.y,g.width,g.height] : [];
}
"""


class LinkedFullscreen(TestCase):
    def setUp(self):
        self.enterContext(patch.object(wl, '_catalog', return_value={}))
        self.script = self.enterContext(patch.object(wl, '_script'))
        self.host = QWidget()
        self.host.api = {'Browser': {}}
        self.host.resize(800, 600)
        self.tile = QWidget(self.host)
        self.tile.setObjectName('tile')
        self.tile.setGeometry(*TILE)
        self.body = QWidget(self.tile)
        self.body.setGeometry(3, 76, 594, 320)
        self.host.show()
        self.links = wl.WindowLinks(self.host)
        self.links.live = True
        self.engine = QJSEngine()
        self.receiver = wl._Receiver(self.links)
        self.engine.globalObject().setProperty('receiver', self.engine.newQObject(self.receiver))
        self.js(f"var one='{ONE}', two='{TWO}', ION_PID={os.getpid()};" + MODEL + wl._OBSERVE)
        self.links._latest = self.js('JSON.stringify(rows)')
        self.links._update()
        self.assertTrue(self.links.bind(self.body, ONE))

    def tearDown(self):
        self.links.live = False
        self.links.unbind(self.body)
        self.host.close()
        self.host.deleteLater()

    def js(self, source):
        result = self.engine.evaluate(source)
        self.assertFalse(result.isError(), result.toString())
        return result.toVariant()

    def move(self):
        self.js('(function(){' + self.script.call_args.args[0] + '})()')

    def test_enter_restore_and_exit_without_focus_changes(self):
        self.js('change(a,true); change(b,true); flush()')
        self.assertEqual(self.js('[rect(a),rect(b),a.fullScreen,workspace.activeWindow===b]'),
                         [TILE, [], True, True])
        self.tile.move(50, 70)
        self.js('a.minimized=true; a.minimizedChanged.fire(); flush()')
        self.assertEqual(self.js('rect(a)'), TILE)
        self.js('a.minimized=false; a.minimizedChanged.fire(); flush()')
        self.assertEqual(self.js('rect(a)'), [50, 70, 600, 400])
        self.js('change(a,false); flush()')
        self.assertEqual(self.js('rect(a)'), [53, 146, 594, 320])
        self.script.assert_not_called()

    def test_fit_and_follow_existing_fullscreen(self):
        self.js('a.fullScreen=true; a.minimized=true')
        self.assertTrue(self.links.fit(self.body))
        self.move()
        self.assertEqual(self.js('[rect(a),a.fullScreen,a.minimized,workspace.activeWindow===a]'),
                         [TILE, True, False, True])
        self.js('workspace.activeWindow=b')
        self.tile.move(54, 63)
        self.links._follow()
        self.move()
        self.assertEqual(self.js('[rect(a),a.fullScreen,workspace.activeWindow===b]'),
                         [[54, 63, 600, 400], True, True])
        self.tile.resize(640, 400)
        self.links._follow()
        self.move()
        self.assertEqual(self.js('rect(a)'), [54, 63, 640, 400])

    def test_normal_window_follows_tile_moved_while_minimized(self):
        self.links._watching = True
        self.js('a.moveable=a.resizeable=true')
        self.assertTrue(self.links.fit(self.body))
        self.move()
        self.assertEqual(self.js('rect(a)'), BODY)
        self.script.reset_mock()
        # Home minimizes the client but leaves its tile available for editing.
        # The status can still be in the 50 ms batch when the layout settles.
        self.js('workspace.activeWindow=b; a.minimized=true; a.minimizedChanged.fire()')
        self.links._receive(self.js('JSON.stringify(rows)'))
        self.tile.move(100, 150)
        self.body.resize(560, 260)
        self.links._settle.stop()
        self.links._settle.timeout.emit()
        self.script.assert_not_called()
        self.assertEqual(self.js('[rect(a),a.minimized]'), [BODY, True])
        # Switching to another app restores Brave in the background. Its new
        # frame must be applied without focusing it or requiring another move.
        self.js('a.minimized=false; a.minimizedChanged.fire(); flush()')
        self.links._receive(self.js('JSON.stringify(rows)'))
        self.links.snapshot_ids()
        self.assertTrue(self.links._settle.isActive())
        self.links._settle.stop()
        self.links._settle.timeout.emit()
        self.move()
        self.assertEqual(self.js('[rect(a),workspace.activeWindow===b]'), [[103, 226, 560, 260], True])
        self.links._follow()
        self.script.assert_called_once()

    def test_minimize_between_layout_snapshot_and_kwin_move(self):
        self.links._watching = True
        self.js('a.moveable=a.resizeable=true')
        self.assertTrue(self.links.fit(self.body))
        self.move()
        self.script.reset_mock()
        self.tile.move(100, 150)
        self.links._follow()
        # KWin sees the minimize after the desktop sent the new bounds.
        # The cached rectangle already matches this layout on restoration.
        self.js('workspace.activeWindow=b; a.minimized=true; a.minimizedChanged.fire()')
        self.move()
        self.assertEqual(self.js('[a.minimized,workspace.activeWindow===b]'), [True, True])
        self.links._receive(self.js('JSON.stringify(rows)'))
        self.links.flush_status()
        self.js('a.minimized=false; a.minimizedChanged.fire(); flush()')
        self.links._receive(self.js('JSON.stringify(rows)'))
        self.links._follow()
        self.script.assert_called_once()
        self.assertEqual(self.js('[rect(a),workspace.activeWindow===b]'), [[103, 226, 594, 320], True])

    def test_unchanged_tile_keeps_manual_frame_on_restore(self):
        self.links._watching = True
        self.js('a.moveable=a.resizeable=true')
        self.assertTrue(self.links.fit(self.body))
        self.move()
        self.script.reset_mock()
        self.js('a.frameGeometry={x:90,y:60,width:640,height:500}; workspace.activeWindow=b')
        self.js('a.minimized=true; a.minimizedChanged.fire()')
        self.links._receive(self.js('JSON.stringify(rows)'))
        self.links.flush_status()
        self.tile.hide()
        self.tile.show()
        # The entrance animation offsets the tile by 14 pixels before
        # returning it to its original position. No lasting bounds changed.
        self.tile.move(TILE[0], TILE[1] + 14)
        self.tile.move(*TILE[:2])
        self.js('a.minimized=false; a.minimizedChanged.fire(); flush()')
        self.links._receive(self.js('JSON.stringify(rows)'))
        self.links._follow()
        self.script.assert_not_called()
        self.assertEqual(self.js('[rect(a),workspace.activeWindow===b]'), [[90, 60, 640, 500], True])

    def test_fullscreen_restore_during_entrance_animation(self):
        self.js('a.fullScreen=true')
        self.assertTrue(self.links.fit(self.body))
        self.move()
        self.script.reset_mock()
        self.tile.hide()
        self.js('workspace.activeWindow=b; a.minimized=true; a.minimizedChanged.fire()')
        self.tile.show()
        self.js('a.minimized=false; a.minimizedChanged.fire()')
        self.tile.move(TILE[0], TILE[1] + 14)
        self.js('flush()')
        self.assertEqual(self.js('rect(a)'), self.links._box(self.tile))
        self.tile.move(*TILE[:2])
        self.links._follow()
        self.script.assert_called_once()
        self.move()
        self.assertEqual(self.js('[rect(a),workspace.activeWindow===b]'), [TILE, True])

    def test_fullscreen_exit_before_native_activation_shows_tile(self):
        self.links._watching = True
        self.js('a.moveable=a.resizeable=true')
        self.assertTrue(self.links.fit(self.body))
        self.move()
        self.js('var original=a.frameGeometry; change(a,true); flush()')
        self.tile.move(100, 150)
        self.links._follow()
        self.move()
        self.assertEqual(self.js('rect(a)'), [100, 150, 600, 400])
        self.script.reset_mock()
        self.tile.hide()
        self.js('a.minimized=true; a.minimizedChanged.fire()')
        self.links._receive(self.js('JSON.stringify(rows)'))
        self.links.flush_status()
        # KWin restores the old normal frame. Its request for the new one
        # arrives before the batched activation makes the tile visible.
        self.js('change(a,false); a.frameGeometry=original')
        self.js('a.active=true; a.minimized=false; a.minimizedChanged.fire(); flush()')
        self.assertEqual(self.js('rect(a)'), BODY)
        self.links.changed.connect(self.tile.show)
        self.links._receive(self.js('JSON.stringify(rows)'))
        self.links._follow()
        self.script.assert_called_once()
        self.move()
        self.assertEqual(self.js('rect(a)'), [103, 226, 594, 320])

    def test_display_preference(self):
        self.host.api['Browser']['videoFullscreen'] = 'Fill display'
        self.js('change(a,true); flush()')
        self.assertTrue(self.links.fit(self.body))
        self.move()
        self.assertEqual(self.js('[rect(a),a.fullScreen]'), [[], True])
        self.js('a.frameGeometry={x:0,y:0,width:800,height:600}')
        self.tile.move(76, 95)
        self.links._follow()
        self.move()
        self.assertEqual(self.js('rect(a)'), [0, 0, 800, 600])
        self.js('change(a,false); flush()')
        self.assertEqual(self.js('rect(a)'), [79, 171, 594, 320])

    def test_exit_while_minimized_refits_body_only_on_restore(self):
        self.js('change(a,true); flush(); a.minimized=true; a.minimizedChanged.fire()')
        self.tile.move(76, 95)
        self.js('change(a,false); flush()')
        self.assertEqual(self.js('rect(a)'), TILE)
        self.js('a.minimized=false; a.minimizedChanged.fire(); flush()')
        self.assertEqual(self.js('rect(a)'), [79, 171, 594, 320])
        self.js('a.minimized=true; a.minimizedChanged.fire(); a.minimized=false; a.minimizedChanged.fire()')
        self.assertEqual(self.js('pending.length'), 0)
        self.js('change(a,true); flush(); change(a,false); a.minimized=true; a.minimizedChanged.fire(); flush()')
        self.tile.move(120, 60)
        self.js('a.minimized=false; a.minimizedChanged.fire(); flush()')
        self.assertEqual(self.js('rect(a)'), [123, 136, 594, 320])

    def test_minimizing_again_during_fullscreen_exit_retries_on_next_restore(self):
        self.links._watching = True
        self.js('a.moveable=a.resizeable=true')
        self.assertTrue(self.links.fit(self.body))
        self.move()
        self.js('var original=a.frameGeometry; workspace.activeWindow=b; change(a,true); flush()')
        self.tile.move(100, 150)
        self.links._follow()
        self.move()
        self.assertEqual(self.js('rect(a)'), [100, 150, 600, 400])
        self.script.reset_mock()

        def minimize(hidden):
            self.js(f'a.minimized={json.dumps(hidden)}; a.minimizedChanged.fire()')
            self.links._receive(self.js('JSON.stringify(rows)'))
            self.links.flush_status()
            self.links._follow()

        # KWin can restore the normal frame from before the tile moved.
        # The layout cache already has the new bounds from the fullscreen fit.
        minimize(True)
        self.js('change(a,false); a.frameGeometry=original')
        minimize(False)
        self.assertEqual(self.js('pending.length'), 1)
        minimize(True)
        self.js('flush()')
        self.assertEqual(self.js('rect(a)'), BODY)
        minimize(False)
        self.js('flush()')
        self.assertEqual(self.js('[rect(a),workspace.activeWindow===b]'),
                         [self.links._box(self.body), True])
        minimize(True)
        minimize(False)
        self.assertEqual(self.js('pending.length'), 0)
        self.script.assert_not_called()

    def test_old_exit_reply_cannot_move_a_newly_restored_window(self):
        self.js("""
            function minimize(v) { a.minimized=v; a.minimizedChanged.fire(); }
            change(a,true); flush(); minimize(true); change(a,false);
            minimize(false); minimize(true); minimize(false);
            pending.shift()();
        """)
        self.assertEqual(self.js('rect(a)'), TILE)
        self.js('flush()')
        self.assertEqual(self.js('rect(a)'), BODY)

    def test_minimum_size_on_target_output_only_in_normal_mode(self):
        self.host.resize(1920, 1080)
        self.tile.setGeometry(1710, 896, 200, 176)
        self.body.setGeometry(3, 76, 194, 96)
        # Brave opened on the right display. The narrow tile is on the left,
        # even though its expanded rectangle would straddle both displays.
        self.js("""
            a.moveable=a.resizeable=true;
            a.minSize={width:536,height:120};
            a.output={geometry:{x:1920,y:0,width:1920,height:1080}};
            workspace.screenAt=p=>p.x<1920 ? {geometry:{x:0,y:0,width:1920,height:1080}} : a.output;
        """)
        self.assertTrue(self.links.fit(self.body))
        self.move()
        self.assertEqual(self.js('rect(a)'), [1384, 960, 536, 120])
        self.js('change(a,true); flush()')
        self.assertEqual(self.js('rect(a)'), [1710, 896, 200, 176])
        self.js('change(a,false); flush()')
        self.assertEqual(self.js('rect(a)'), [1384, 960, 536, 120])
        self.tile.setGeometry(*TILE)
        self.body.setGeometry(3, 76, 594, 320)
        self.links._follow()
        self.move()
        self.assertEqual(self.js('rect(a)'), BODY)

    def test_negative_origin_and_decorations_without_shadow_padding(self):
        self.tile.setGeometry(-210, -180, 200, 176)
        self.body.setGeometry(3, 76, 194, 96)
        self.js("""
            a.moveable=a.resizeable=true;
            a.minSize={width:520,height:80};
            a.frameGeometry={x:0,y:0,width:700,height:300};
            a.clientGeometry={x:0,y:36,width:700,height:264};
            a.bufferGeometry={x:-16,y:26,width:732,height:306};
            a.output={geometry:{x:-1280,y:-720,width:1280,height:720}};
        """)
        self.host.api['Browser']['videoFullscreen'] = 'Fill display'
        self.assertTrue(self.links.fit(self.body))
        self.move()
        self.assertEqual(self.js('rect(a)'), [-520, -116, 520, 116])

    def test_detach_rebind_hidden_and_stale_ids(self):
        self.js('change(a,true)')
        self.assertTrue(self.links.bind(self.body, TWO))
        self.js('flush()')
        self.assertEqual(self.js('rect(a)'), [])
        self.assertEqual(self.links.bound_id(self.body), TWO)
        self.tile.hide()
        self.assertFalse(self.receiver.FullscreenArea(TWO, True))
        self.tile.show()
        self.links._set([])
        self.assertIsNone(self.links.bound_id(self.body))
        for wid in (TWO, 'invalid'):
            self.assertFalse(self.receiver.FullscreenArea(wid, True))

    def test_obsolete_replies_and_unrelated_apps(self):
        self.js('change(a,true); change(a,false); pending.shift()()')
        self.assertEqual(self.js('rect(a)'), [])
        self.js("a.desktopFileName='firefox'; a.caption='Brave'; flush(); change(a,true); a.minimizedChanged.fire()")
        self.assertEqual(self.js('[rect(a),pending.length]'), [[], 0])
        self.assertFalse(wl.is_brave({'app': 'Brave', 'title': 'Brave'}))
        for key in ('brave-browser-stable', 'com.brave.Browser.desktop', 'Brave-browser'):
            self.assertTrue(wl.is_brave({'wmclass': key}))

    def test_dialog_and_transient_clients(self):
        self.js('a.transientFor=b; b.dialog=true; a.transientChanged.fire(); change(a,true); change(b,true)')
        self.assertEqual(self.js('pending.length'), 0)
        self.links._latest = self.js('JSON.stringify(rows)')
        self.links._update()
        self.assertEqual([w['normal'] for w in self.links.windows], [False, False])
        self.assertFalse(self.receiver.FullscreenArea(ONE, True))
        self.assertTrue(wl._record(json.loads(self.links._latest)[0][:6])['normal'])

    def test_home_transfers_parked_window_and_leaves_user_minimization_alone(self):
        self.js("""
            var home=client('0_home'), peer=client('0_peer'), child=client('0_child');
            Object.assign(home,{pid:ION_PID, layer:1, skipTaskbar:true, wantsInput:true,
                                active:true, objectNameChanged:signal(), desktopFileNameChanged:signal(),
                                captionChanged:signal()});
            Object.defineProperty(home,'objectName',{
                get(){return this.name},
                set(value){if(value!==this.name){this.name=value; this.objectNameChanged.fire()}}
            });
            child.transientFor=a;
            b.minimized=true;
            for (const w of [a,b,peer,child]) Object.assign(w,{minimizable:true,onAllDesktops:true,activities:[]});
            workspace.stackingOrder=[home,a,b,peer,child];
            workspace.windowList=()=>workspace.stackingOrder;
            workspace.activeWindow=home;
            workspace.windowAdded.fire(home);
            home.objectName='yrn-signature-home-reveal';
        """)
        self.links._watching = True
        self.links._receive(self.js('JSON.stringify(rows)'))
        self.links.park(TWO)
        self.script.assert_not_called()
        self.links.park(ONE)
        self.assertEqual(self.links._parked, {ONE})
        self.move()
        self.assertEqual(self.js('home.objectName'), 'yrn-signature-home')
        self.js('workspace.activeWindow=peer; peer.active=true; workspace.windowActivated.fire(peer)')
        self.assertEqual(self.js('[a.minimized,b.minimized,peer.minimized,child.minimized]'),
                         [True, True, False, True])
        self.links.release_parked([ONE, TWO])
        self.move()
        self.assertEqual(self.js('[a.minimized,b.minimized]'), [False, True])

    def test_launch_baseline_includes_pending_observer_events(self):
        self.assertIsNone(self.links.snapshot_ids())
        self.links._watching = True
        self.assertEqual(self.links.snapshot_ids(), {ONE, TWO})
        self.links._receive(self.js('JSON.stringify(rows.slice(0,1))'))
        self.assertTrue(self.links._events.isActive())
        self.assertEqual(self.links.snapshot_ids(), {ONE})
        self.assertFalse(self.links._events.isActive())
        self.links._receive(json.dumps([[ONE, '', '', '', False, False, True],
                                        ['bad id', '', '', '', False, False, True]]))
        self.assertEqual(self.links.snapshot_ids(), {ONE})
        self.assertEqual(self.links.windows, [])
        self.assertFalse(self.links._known(ONE))
        self.links._owner(wl._SERVICE, 'old', '')
        self.assertIsNone(self.links.snapshot_ids())
        self.links._watching = True
        self.assertIsNone(self.links.snapshot_ids())
        self.links._receive('not json')
        self.assertIsNone(self.links.snapshot_ids())
        self.links._receive('[]')
        self.assertEqual(self.links.snapshot_ids(), set())


if __name__ == '__main__':
    main()
