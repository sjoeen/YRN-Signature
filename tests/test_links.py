"""Offline tests with all KWin calls replaced."""
import os,sys,json
from pathlib import Path
from unittest import TestCase,main
from unittest.mock import Mock,patch
os.environ['QT_QPA_PLATFORM']='offscreen'
os.environ.pop('ION_LIVE',None)
sys.path.insert(0,str(Path('desktop').resolve()))
from PyQt6.QtWidgets import QWidget,QApplication
from PyQt6.QtTest import QTest
import window_links as wl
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
        self.links.refresh()
        self.script.assert_not_called()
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
        self.script.assert_not_called()
        self.host.api.rpc.assert_not_called()

    def test_actions(self):
        self.links.live=True
        self.assertTrue(self.links.toggle(ONE))
        self.assertIn(json.dumps({ONE:'minimize'}),self.script.call_args.args[0])
        self.assertTrue(self.links.toggle(TWO))
        self.host.api.rpc.assert_called_once_with('systemAction',dict(action='activate',value=TWO))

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
