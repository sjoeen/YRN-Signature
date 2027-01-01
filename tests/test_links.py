"""Offline tests with all KWin calls replaced."""
import os,sys,json
from pathlib import Path
from unittest import TestCase,main
from unittest.mock import Mock,patch
os.environ['QT_QPA_PLATFORM']='offscreen'
os.environ.pop('ION_LIVE',None)
sys.path.insert(0,str(Path('desktop').resolve()))
from PyQt6.QtCore import QPoint
from PyQt6.QtGui import QIcon
from PyQt6.QtQml import QJSEngine
from PyQt6.QtWidgets import QWidget,QApplication,QMenu
from PyQt6.QtTest import QTest
import window_links as wl
from workspace import Workspace
app=QApplication([])
ONE='0_{00000000-1111-2222-3333-444444444444}'
TWO='0_{00000000-1111-2222-3333-444444444445}'

class Links(TestCase):
    def setUp(self):
        self.host=QWidget()
        self.host.api=Mock()
        self.host.toast=Mock()
        self.host.resize(800,600)
        self.parent=QWidget(self.host)
        self.parent.setGeometry(20,50,600,400)
        self.body=QWidget(self.parent)
        self.body.setGeometry(2,34,450,300)
        self.host.show()
        self.links=wl.WindowLinks(self.host)
        self.script=self.enterContext(patch.object(wl,'_script'))
        self.changed=Mock()
        self.links.changed.connect(self.changed)
        self.apps=[wl._record([ONE,'Work','brave-browser','Brave-browser',True,False]),
                   wl._record([TWO,'Notes','org.kde.konsole','konsole',False,True])]
        self.links._set(self.apps)

    def tearDown(self):
        self.links.live=False
        self.host.close()
        self.host.deleteLater()
        QTest.qWait(10)

    def test_dev_guard(self):
        self.assertFalse(self.links.live)
        self.assertFalse(self.links.activate(ONE))
        self.assertFalse(self.links.bind(self.body,ONE))
        self.assertFalse(self.links.toggle(ONE))
        self.assertFalse(self.links.request_close(ONE))
        self.links.refresh()
        self.script.assert_not_called()
        self.host.api.rpc.assert_not_called()

    def observer(self):
        links=self.links
        links.live=links._registered=True
        links._bus=Mock()
        links._bus.baseService.return_value=':1.12'
        links._bus.call.return_value.arguments.return_value=[False]
        links.refresh()
        self.assertTrue(links._watching)
        return links

    def test_replacement_listener_gets_a_fresh_deadline(self):
        # KWin changes owner 640 ms after startup. Its 750 ms reconnect then
        # precedes the original 1500 ms check, but the new status arrives later.
        with patch.object(wl.QTimer,'singleShot') as posted:
            links=self.observer()
            links._receive('[]')
            links.flush_status()
            links._owner(wl._SERVICE,':1.1',':1.2')
            links._home_available(True)  # Late reply before the replacement starts.
            self.assertTrue(links.reveal_home())
            for event in sorted(posted.call_args_list,key=lambda call:call.args[0]):
                event.args[1]()
        self.assertTrue(links._registered and links._watching)
        self.assertTrue(links._listener_wait.isActive())
        self.assertTrue(links._launch_wait.isActive())
        self.assertEqual(self.script.call_count,2)
        links._receive('[]')
        links._home_available(True)
        self.assertEqual(links.snapshot_ids(),set())
        self.assertEqual(self.script.call_count,3)
        self.assertTrue(self.script.call_args.args[1].startswith('ion-home-'))
        links._bus.unregisterObject.assert_not_called()
        self.host.api.rpc.assert_not_called()

    def test_listener_timeout_polls_until_owner_replacement(self):
        links=self.observer()
        links._listener_wait.start(1)
        QTest.qWait(60)
        self.assertFalse(links._watching)
        self.assertTrue(links._registered and links._health.isActive())
        self.script.assert_called_with(None,wl._PLUGIN)
        self.host.api.rpc.assert_called_once()
        old_poll=self.host.api.rpc.call_args.args[2]
        links._receive('[]')  # A late reply from the unloaded script.
        self.assertFalse(links._events.isActive())
        with patch.object(wl.QTimer,'singleShot') as posted:
            links._owner(wl._SERVICE,':1.1',':1.2')
            old_poll(([],[]),'')  # The replacement has not installed its observer yet.
            self.assertEqual(links.windows,self.apps)
            posted.call_args.args[1]()
        self.assertTrue(links._watching and links._listener_wait.isActive())
        self.assertFalse(links._health.isActive())
        links._receive('[]')
        self.assertEqual(links.snapshot_ids(),set())
        links._bus.unregisterObject.assert_not_called()

    def test_old_poll_cannot_replace_or_clear_new_owners_poll(self):
        links=self.links
        links.live=True  # Registration failed, so both owners use polling.
        links.refresh()
        rpc=self.host.api.rpc
        old_poll=rpc.call_args.args[2]
        with patch.object(wl.QTimer,'singleShot') as posted:
            links._owner(wl._SERVICE,':1.1',':1.2')
            posted.call_args.args[1]()
        self.assertEqual(rpc.call_count,2)
        new_poll=rpc.call_args.args[2]
        old_poll(([],[]),'')
        self.assertEqual(links.windows,self.apps)
        links.refresh()
        self.assertEqual(rpc.call_count,2)
        new_poll(([(ONE,'New window','','demo')],[]),'')
        self.assertEqual([w['title'] for w in links.windows],['New window'])

    def test_listener_deadline_validates_pending_status(self):
        links=self.observer()
        links._receive('invalid')
        links._listener_wait.start(1)
        QTest.qWait(60)
        self.assertFalse(links._watching)
        self.script.assert_called_with(None,wl._PLUGIN)
        self.host.api.rpc.assert_called_once()
        links._health.timeout.emit()
        self.assertTrue(links._watching and links._listener_wait.isActive())
        links._receive('[]')
        links._listener_wait.start(1)
        QTest.qWait(60)
        self.assertTrue(links._watching)
        self.assertEqual(links.snapshot_ids(),set())
        self.host.api.rpc.assert_called_once()

    def test_registration_failure_stays_in_fallback(self):
        links=self.links
        links.live=True
        links._bus=Mock()
        with patch.object(wl.QTimer,'singleShot') as posted:
            links._owner(wl._SERVICE,':1.1',':1.2')
            posted.call_args.args[1]()
        self.host.api.rpc.assert_called_once()
        self.assertTrue(links._health.isActive())
        links.shutdown()
        links._bus.registerObject.assert_not_called()
        links._bus.unregisterObject.assert_not_called()
        self.script.assert_not_called()

    def test_listener_wait_ends_on_status_owner_change_or_shutdown(self):
        links=self.observer()
        self.assertTrue(links._listener_wait.isActive())
        links._receive('[]')
        links.flush_status()
        self.assertFalse(links._listener_wait.isActive())
        links._owner(wl._SERVICE,':1.1','')
        links.refresh()
        links._receive('invalid')
        links._owner(wl._SERVICE,':1.2','')
        self.assertFalse(links._listener_wait.isActive() or links._events.isActive())
        links.refresh()
        self.assertTrue(links._listener_wait.isActive())
        links.shutdown()
        self.assertFalse(links._listener_wait.isActive())
        links._bus.unregisterObject.assert_called_once_with(links._path)
        self.host.api.rpc.assert_not_called()

    def test_records(self):
        self.assertEqual(self.links.for_app('Browser'),self.apps[:1])
        self.assertEqual(self.links.for_app('Terminal'),self.apps[1:])
        self.assertFalse(self.links.for_app('Notes'))
        self.assertIsNone(wl._record(['x', 'Example','app','app',True,False]))
        self.assertIsNone(wl._record([ONE,'Ion','ion-workspace','Ion',True,False]))
        self.assertEqual(self.changed.call_count,1)
        self.links._set(self.apps)
        self.assertEqual(self.changed.call_count,1)

    def test_follow(self):
        self.links.live=True
        self.assertTrue(self.links.bind(self.body,ONE))
        QTest.qWait(120)
        self.assertEqual(self.script.call_count,1)
        self.assertIn(json.dumps({ONE:[22,84,450,300,True]}),self.script.call_args.args[0])
        self.parent.move(47,66)
        self.body.resize(560,210)
        QTest.qWait(240)
        self.assertEqual(self.script.call_count,2)
        self.assertIn(json.dumps({ONE:[49,100,560,210,False]}),self.script.call_args.args[0])
        self.links.unbind(self.body)
        self.parent.move(4,30)
        QTest.qWait(240)
        self.assertEqual(self.script.call_count,2)
        self.assertFalse(self.links.fit(self.body))

    def test_stale(self):
        self.links.live=True
        self.assertTrue(self.links.bind(self.body,ONE))
        self.links._set(self.apps[1:])
        QTest.qWait(260)
        self.assertFalse(self.links.fit(self.body))
        self.assertFalse(self.links.activate(ONE))
        self.assertFalse(self.links.bind(self.body,ONE))
        self.assertFalse(self.links.bind(self.body,"')"))
        self.assertFalse(self.links.request_close(ONE))
        self.assertFalse(self.links.request_close("')"))
        self.script.assert_not_called()
        self.host.api.rpc.assert_not_called()

    def test_actions(self):
        self.links.live=True
        self.assertTrue(self.links.toggle(ONE))
        self.assertIn(json.dumps({ONE:'minimize'}),self.script.call_args.args[0])
        self.assertTrue(self.links.toggle(TWO))
        self.host.api.rpc.assert_called_once_with('systemAction',dict(action='activate',value=TWO))

    def test_close_menu(self):
        host=self.host
        host.links=self.links
        host.all_widgets=[]
        host.groups={'@demo':self.apps}
        host.linked={}
        host.api.icon.return_value=QIcon()
        def actions():
            menus=[]
            with patch.object(QMenu,'exec',lambda menu,pos:menus.append(menu)):
                Workspace.rail_menu(host,'@demo',QPoint())
            return [a for a in menus[0].actions() if a.text()=='Close window']
        self.assertFalse(actions())
        self.links.live=True
        first,second=actions()
        first.trigger()
        self.assertIn(json.dumps({ONE:'close'}),self.script.call_args.args[0])
        second.trigger()
        self.assertIn(json.dumps({TWO:'close'}),self.script.call_args.args[0])
        self.assertEqual(self.links.windows,self.apps)
        self.assertEqual(self.changed.call_count,1)
        self.links._set(self.apps[1:])
        first.trigger()
        self.assertEqual(self.script.call_count,2)
        self.host.api.rpc.assert_not_called()

    def test_close_eligibility(self):
        # Run the actual generated KWin code against a target and its sibling.
        for flags,expected in [({},1),({'closeable':False},0),({'lockScreen':True},0),
                               ({'pid':os.getpid()},0),({'normalWindow':False},0),
                               ({'normalWindow':False,'dialog':True},1),
                               ({'deleted':True},0),({'specialWindow':True},0),
                               ({'skipTaskbar':True},0),({'popupWindow':True},0)]:
            with self.subTest(flags=flags):
                engine=QJSEngine()
                result=engine.evaluate("""
                    function client(id) {
                        return {internalId:id,normalWindow:true,closeable:true,
                                calls:0,closeWindow(){this.calls++}};
                    }
                    const a=client('%s'), b=client('%s');
                    Object.assign(a,%s);
                    const workspace={windowList:()=>[a,b]};
                    %s
                    [a.calls,b.calls]
                """%(ONE[2:],TWO[2:],json.dumps(flags),wl._move_code({ONE:'close'})))
                self.assertFalse(result.isError(),result.toString())
                self.assertEqual(result.toVariant(),[expected,0])

    def test_close_failure(self):
        self.links.live=True
        self.script.side_effect=RuntimeError()
        self.assertFalse(self.links.request_close(ONE))
        self.host.toast.assert_called_once()
        self.assertEqual(self.links.windows,self.apps)

    def test_dialog(self):
        self.links.live=True
        self.links._receive(json.dumps([[ONE,'Title','demo','Demo',False,True]]))
        self.links._receive(json.dumps([[ONE,'Changed','demo','Demo',True,False]]))
        QTest.qWait(120)
        self.assertTrue(self.links.windows[0]['active'])
        self.assertEqual(self.links.windows[0]['title'],'Changed')
        self.assertEqual(self.changed.call_count,2)
        self.links._receive('not json')
        QTest.qWait(90)
        self.assertEqual(self.changed.call_count,2)

if __name__=='__main__':main(verbosity=2)
