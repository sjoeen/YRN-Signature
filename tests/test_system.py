"""Isolated tests for the Ion native backend. No live D-Bus or hardware calls."""
import os
import json
import tempfile
import traceback
os.environ['QT_QPA_PLATFORM']='offscreen'
import subprocess
import sys
from pathlib import Path
from unittest import TestCase, main
from unittest.mock import patch
from types import SimpleNamespace
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'desktop'))
import backend
import system_native as s
from gi.repository import Gio
from PyQt6.QtWidgets import QApplication,QPushButton
from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest
from common import Api
from desktop import Desktop

class Native(TestCase):
    def setUp(self):
        self.session=self.enterContext(patch.object(s.dbus,'SessionBus')).return_value
        self.system=self.enterContext(patch.object(s.dbus,'SystemBus')).return_value
        self.run=self.enterContext(patch.object(subprocess,'run',return_value=SimpleNamespace(returncode=0,stdout='OK',stderr='')))
        self.method=self.enterContext(patch.object(s,'method'))
        self.enterContext(patch.object(s,'charge',return_value=(86,'Discharging')))
        self.enterContext(patch.object(backend,'desktop_music',return_value={'available':False}))

    def test_command_errors(self):
        self.run.return_value=SimpleNamespace(returncode=1,stderr=' ' + 'abc'*80)
        self.assertEqual(len(self.assert_command_error()),135)
        self.run.return_value.stderr=''
        self.assertIn('unavailable',self.assert_command_error())
        self.run.side_effect=subprocess.TimeoutExpired(['fake'],1)
        self.assertEqual(s.soft(s.command,'fake',default='n/a'),'n/a')

    def assert_command_error(self):
        with self.assertRaises(ValueError) as ex:s.command('fake')
        return str(ex.exception)

    def test_audio(self):
        self.run.return_value.stdout='Volume: 0.74 [MUTED]\n'
        self.assertEqual(s.audio('SOURCE'),(74,True))
        self.run.return_value.stdout='Volume: 0.41\n'
        self.assertEqual(s.audio('SINK'),(41,False))
        self.run.return_value.stdout='unavailable'
        self.assertIsNone(s.soft(s.audio,'SINK'))
        for n,safe in [(-100,'0%'),(101,'100%'),(32,'32%')]:
            s.act('volume',n)
            self.assertEqual(self.run.call_args.args[0],('wpctl','set-volume','@DEFAULT_AUDIO_SINK@',safe))
        for key,target in [('mute','SINK'),('mic','SOURCE')]:
            s.act(key)
            self.assertEqual(self.run.call_args.args[0],('wpctl','set-mute',f'@DEFAULT_AUDIO_{target}@','toggle'))

    def test_outputs(self):
        items=[{'name':'out0','description':'Laptop'},{'name':'out1','description':'Headphones'}]
        with patch.object(s,'command',side_effect=['out1',json.dumps(items)]):
            self.assertEqual(s.outputs(),[('out0','Laptop',False),('out1','Headphones',True)])
        with patch.object(s,'outputs',return_value=[('out1','Headphones',True)]):
            s.act('output','out1')
            self.assertEqual(self.run.call_args.args[0],('pactl','set-default-sink','out1'))
            with self.assertRaises(ValueError):s.act('output','removed')
            self.assertEqual(self.run.call_count,1)

    def test_brightness(self):
        ext={'IsInternal':False,'MaxBrightness':400,'Brightness':100}
        internal={'IsInternal':True,'MaxBrightness':1000,'Brightness':657}
        self.method.side_effect=[['display1','display0'],ext,internal]
        self.assertEqual(s.display(self.session),('/org/kde/ScreenBrightness/display0',1000,66))
        self.method.side_effect=[['display1'],ext]
        self.assertIsNone(s.soft(s.display,self.session))
        self.method.side_effect=None
        with patch.object(s,'display',return_value=('/display',1000,66)):
            for n,expected in [(-1,20),(58,580),(150,1000)]:
                s.act('light',n)
                args=self.method.call_args.args
                self.assertEqual(args[1:5],(s.LIGHT,'/display',s.LIGHT+'.Display','SetBrightness'))
                self.assertEqual(args[5],expected)
                self.assertEqual(s.dbus.lowlevel.Message.guess_signature(*args[5:]),'iu')
        self.assertEqual(self.session.close.call_count,3)

    def test_network(self):
        nm={'ActiveConnections':['/wired','/wifi'],'WirelessEnabled':True,'WirelessHardwareEnabled':True}
        wifi={'Type':'802-11-wireless','Uuid':'1','Id':'example:5GHz'}
        self.method.side_effect=[nm,{'Type':'ethernet'},wifi]
        self.run.return_value.stdout='0:802-3-ethernet:example\n1:802-11-wireless:example:5GHz\n2:802-11-wireless:second\n'
        self.assertEqual(s.network(self.system,True),(True,'example:5GHz',[('1','example:5GHz',True),('2','second',False)],True))
        for v,expected in [(True,'on'),(False,'off')]:
            s.act('wifi',v)
            self.assertEqual(self.run.call_args.args[0],('nmcli','radio','wifi',expected))
        uid='12345678-0123-4567-89ab-123456789abc'
        s.act('connect',uid)
        self.assertEqual(self.run.call_args.args[0][-3:],('up','uuid',uid))
        with self.assertRaises(ValueError):s.act('connect','invalid')
        self.assertEqual(self.run.call_count,4)

    @staticmethod
    def access_point(ssid, strength, flags=0, wpa=0, rsn=0):
        return {'Ssid':s.dbus.ByteArray(ssid), 'Strength':s.dbus.Byte(strength), 'Flags':flags,
                'WpaFlags':wpa, 'RsnFlags':rsn}

    def test_network_manager_stale_connection_and_bad_row(self):
        nm={'ActiveConnections':['/old','/wifi'],'WirelessEnabled':True,'WirelessHardwareEnabled':True}
        wifi={'Type':'802-11-wireless','Uuid':'u','Id':'Household'}
        self.method.side_effect=[nm,s.dbus.DBusException('Vanished'),wifi]
        self.run.return_value.stdout='broken row\nu:802-11-wireless:Household\n'
        self.assertEqual(s.network(self.system,True),(True,'Household',[('u','Household',True)],True))

    def test_wifi_nearby(self):
        ap=self.access_point
        self.method.side_effect=[
            ['/eth0','/wifi0','/wifi1'],1,2,
            ['/weak','/early','/saved','/gone','/hidden','/medium','/legacy'],
            ap(b'Guest',30),ap(b'Office',8,wpa=1),ap(b'Home',88,flags=1),
            s.dbus.DBusException('Access point vanished'),ap(b'',94),ap(b'Cafe',65),ap(b'Old',42,flags=1),
            2,['/strong'],ap(b'Guest',99,rsn=1)]
        self.assertEqual(s.nearby(self.system,[('uid','Home',False)]),[
            (('/wifi1','/strong'),'Guest',99,True),
            (('/wifi0','/medium'),'Cafe',65,False),
            (('/wifi0','/legacy'),'Old',42,True),
            (('/wifi0','/early'),'Office',8,True)])
        self.run.assert_not_called()

    def test_offline_no_scan(self):
        with patch.object(s,'network',return_value=(False,'',[],True)), patch.object(s,'nearby') as nearby, \
             patch.object(s,'outputs',return_value=[]), patch.object(s,'bluetooth',return_value=None):
            d=s.snapshot('devices')
            nearby.assert_not_called()
            self.assertFalse(d.get('nearby'))
            self.assertFalse(d['wifi'][0])

    def test_join(self):
        chosen=(('/wifi0','/AP1'),'Guest')
        self.method.side_effect=[['/wifi0'],2,['/AP1'],self.access_point(b'Guest',50,rsn=1),('/saved','/active')]
        self.assertEqual(s.act('join',chosen),('/saved','/active'))
        args=self.method.call_args.args
        self.assertEqual(args[:5],(self.system,s.NM,'/org/freedesktop/NetworkManager',s.NM,'AddAndActivateConnection'))
        self.assertEqual(s.dbus.lowlevel.Message.guess_signature(*args[5:]),'a{sa{sv}}oo')
        self.assertEqual(args[5:],({},'/wifi0','/AP1'))
        self.run.assert_not_called()
        self.system.close.assert_called_once()

    def test_join_stale_ids(self):
        chosen=(('/wifi0','/AP1'),'Guest')
        for now in [[],[(('/wifi0','/AP1'),'Other',95,True)],
                    [(('/other','/AP1'),'Guest',77,False)],[(('/wifi0','/AP2'),'Guest',77,False)]]:
            with self.subTest(new=now),patch.object(s,'nearby',return_value=now):
                with self.assertRaises(ValueError):s.act('join',chosen)
        self.method.assert_not_called()
        self.run.assert_not_called()
        self.assertEqual(self.system.close.call_count,4)

    def test_denied_join(self):
        chosen=(('/wifi0','/AP1'),'Guest')
        self.method.side_effect=s.dbus.DBusException('Permission denied')
        with patch.object(s,'nearby',return_value=[(*chosen,45,True)]):
            with self.assertRaises(s.dbus.DBusException):s.act('join',chosen)
        self.run.assert_not_called()
        self.system.close.assert_called_once()

    def test_no_system_bus(self):
        s.dbus.SystemBus.side_effect=s.dbus.DBusException('No bus')
        with patch.object(s,'tray_items',return_value=[]),patch.object(s,'display',return_value=('/screen',110,50)):
            self.run.return_value.stdout='Volume: 0.72'
            d=s.snapshot('main')
            self.assertIsNone(d['wifi'])
            self.assertIsNone(d['bt'])
            self.assertEqual(d['volume'],(72,False))
            self.assertEqual(d['light'],('/screen',110,50))
            self.assertEqual(d['battery'],(86,'Discharging'))

    def test_bt(self):
        self.method.return_value={'/hci0':{s.BLUE+'.Adapter1':{'Powered':False}}}
        for i in range(4):
            d=dict(Adapter='/hci0' if i<3 else '/hci1',Paired=i!=2,Connected=bool(i),Alias='Headset')
            self.method.return_value['/dev'+str(i)]={s.BLUE+'.Device1':d}
        self.assertEqual(s.bluetooth(self.system),('/hci0',False,[('/dev0','Headset',False),('/dev1','Headset',True)]))
        s.act('bt',True)
        args=self.method.call_args.args
        self.assertEqual(args[:5],(self.system,s.BLUE,'/hci0',s.PROPS,'Set'))
        self.assertEqual(s.dbus.lowlevel.Message.guess_signature(*args[5:]),'ssv')
        for path,expected in [('/dev0','Connect'),('/dev1','Disconnect')]:
            s.act('pair',path)
            self.assertEqual(self.method.call_args.args[2:5],(path,s.BLUE+'.Device1',expected))
        with self.assertRaises(ValueError):s.act('pair','/dev2')
        self.method.return_value={}
        self.assertIsNone(s.soft(s.bluetooth,self.system))
        self.assertEqual(self.system.close.call_count,4)

    def test_safeguards(self):
        with patch.object(backend,'DEV',True),patch.object(s,'act') as mock:
            for action in ('suspend','power','light','wifi','bt','connect','join','menuClick','activate','desktop','launch','lock','volume'):
                with self.assertRaises(ValueError):backend.rpc('systemAction',{'action':action,'value':'test'})
            mock.assert_not_called()
        with self.assertRaises(ValueError):s.act('profile','fake')
        with self.assertRaises(ValueError):s.act('unsupported')
        self.run.assert_not_called()
        self.method.assert_not_called()
        for mode in ('performance','power-saver','balanced'):
            s.act('profile',mode)
            self.assertEqual(self.run.call_args.args[0],('powerprofilesctl','set',mode))

    def test_window_switcher(self):
        ok=('0_dummy','Test','icon',100,1,{'subtext':'Testing'})
        entries=[ok,ok,('1_fake','Other','icon',0,0,{}),('0_0','Ion controls','',0,0,{}),('0_1','','',0,0,{})]
        pages={'desktops':[(0,'a','First'),(1,'b','Second')],'current':'b'}
        self.method.side_effect=[entries,pages]
        self.assertEqual(s.snapshot('windows'),([('0_dummy','Test','Testing','icon')],[('a','First',False),('b','Second',True)]))
        self.system.close.assert_not_called()
        self.session.close.assert_called_once()
        self.method.side_effect=None
        s.act('desktop','a')
        self.assertEqual(s.dbus.lowlevel.Message.guess_signature(*self.method.call_args.args[5:]),'ssv')
        s.act('activate','0_dummy')
        self.assertEqual(self.method.call_args.args[4:],('Run','0_dummy',''))

    def test_tray(self):
        self.method.side_effect=[[':1.3','org.example/Item',':1.5/Item'],{'Title':'First','Menu':'/NO_DBUSMENU'},
            s.dbus.DBusException('No longer available'),{'Id':'Last','Menu':'/Menu','ItemIsMenu':True}]
        items=s.tray_items(self.session)
        self.assertEqual(items,[((':1.3','/StatusNotifierItem',''),'First','',False,[]),((':1.5','/Item','/Menu'),'Last','',True,[])])
        target=items[-1][0]
        self.method.side_effect=[None,(123,(0,{},[(1,{'label':'Show'},[])]))]
        self.assertEqual(s.act('menu',target),[(1,{'label':'Show'},[])])
        self.assertEqual(s.dbus.lowlevel.Message.guess_signature(*self.method.call_args.args[5:]),'iias')
        self.method.side_effect=None
        s.act('menuClick',(target,1))
        self.assertEqual(s.dbus.lowlevel.Message.guess_signature(*self.method.call_args.args[5:]),'isvu')
        s.act('tray',(target,10,20))
        self.assertEqual(s.dbus.lowlevel.Message.guess_signature(*self.method.call_args.args[5:]),'ii')

    def test_missing_services(self):
        self.method.side_effect=s.dbus.DBusException('Unavailable')
        self.run.side_effect=FileNotFoundError('Missing CLI')
        self.assertEqual(s.snapshot('rail'),{'battery':(86,'Discharging'),'wifi':None})
        self.assertEqual(s.snapshot('devices'),{'battery':(86,'Discharging'),'wifi':None,'bt':None,'outputs':[]})
        r=s.snapshot('main')
        for k in ('wifi','bt','profile','light','volume','mic'):self.assertIsNone(r[k])
        self.assertEqual(r['tray'],[])
        self.assertEqual(self.system.close.call_count,3)
        self.assertEqual(self.session.close.call_count,3)
        with self.assertRaises(s.dbus.DBusException):s.act('overview')
        self.assertEqual(self.session.close.call_count,4)

    def test_prompt_only(self):
        s.act('power')
        self.method.assert_called_once_with(self.session,'org.kde.LogoutPrompt','/LogoutPrompt','org.kde.LogoutPrompt','promptAll')
        self.run.assert_not_called()
        s.act('suspend')
        self.assertEqual(self.method.call_args.args[0],self.system)
        self.assertEqual(self.method.call_args.args[4],'Suspend')
        self.assertEqual(s.dbus.lowlevel.Message.guess_signature(*self.method.call_args.args[5:]),'b')
        for action,shortcut in (('dnd','toggle do not disturb'),('overview','Overview'),('peek','Show Desktop')):
            s.act(action)
            self.assertEqual(self.method.call_args.args[4:],('invokeShortcut',shortcut))

    def test_launcher(self):
        with patch.object(Gio,'DesktopAppInfo') as info:
            entry=info.new.return_value
            entry.should_show.return_value=False
            with self.assertRaises(ValueError):s.act('launch','hidden.desktop')
            entry.launch.assert_not_called()
            entry.should_show.return_value=True
            s.act('launch','visible.desktop')
            entry.launch.assert_called_once_with([],None)
            info.new.assert_called_with('visible.desktop')

    def test_launcher_removed_after_search(self):
        with patch.object(Gio,'DesktopAppInfo') as info:
            info.new.side_effect=TypeError('constructor returned NULL')
            with self.assertRaisesRegex(ValueError,'App is no longer available'):
                s.act('launch','removed.desktop')
            info.new.return_value.launch.assert_not_called()



class Confirmations(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])

    def setUp(self):
        self.errors=[]
        self.enterContext(patch.object(sys,'excepthook',lambda t,e,tb:self.errors.append((str(t),str(e),traceback.format_tb(tb)))))
        tmp=self.enterContext(tempfile.TemporaryDirectory())
        self.api=Api(Path(tmp))
        self.api.data={'board':[],'free':True,'motion':False}
        self.calls=[]
        self.chosen=(('/wifi0','/ap1'),'Coffee & Tea')
        def fake(method,args,cb=None):
            self.calls.append((method,args))
            if method=='systemStatus' and cb:
                cb(dict(wifi=(True,'',[],True),nearby=[(*self.chosen,75,True)],outputs=[],bt=None),'')
        self.api.rpc=fake
        self.h=Desktop(self.api)
        self.h.resize(1280,800)
        self.h.show()
        self.c=self.h.center
        self.c.open_page('Devices')
        QTest.qWait(10)

    def tearDown(self):
        self.c.dismiss()
        self.h.close()
        self.api.saver.stop()
        self.app.removeEventFilter(self.h)
        self.h.deleteLater()
        QTest.qWait(5)
        self.assertFalse(self.errors, f'PyQt exception: {self.errors}')

    def click(self,caption):
        QTest.qWait(6)
        choices=[b for b in self.c.findChildren(QPushButton) if b.isVisible() and b.text()==caption]
        self.assertTrue(choices,caption)
        choices[0].click()

    def test_join_confirmation_and_cancel(self):
        self.c.groups['nearby'].itemAt(0).widget().click()
        self.click('Cancel')
        self.assertEqual(self.c.page,'Devices')
        self.assertFalse(any(method=='systemAction' for method,_ in self.calls))
        self.c.groups['nearby'].itemAt(0).widget().click()
        self.click('Join')
        self.assertEqual([args for method,args in self.calls if method=='systemAction'],[{'action':'join','value':self.chosen}])
        self.assertFalse(self.c.isVisible())

    def test_stale_device_and_app_replies(self):
        pending=[]
        def delayed(method,args,cb=None):
            if cb:pending.append((method,args,cb))
        self.api.rpc=delayed
        self.c.refresh()
        self.c.select('Apps')
        self.c.confirm('Sleep?', 'Accept', lambda:None)
        QTest.qWait(12)
        self.assertGreaterEqual(len(pending),3)
        for method,args,cb in reversed(pending):
            cb(None,'Stale error must be discarded')
        self.assertFalse(self.c.error.isVisible())
        self.assertFalse(self.c.pending)
        self.click('Cancel')
        self.c.dismiss()
        for method,args,cb in pending:cb(None,'Late reply')
        self.assertFalse(self.c.isVisible())

    def test_blank_network_and_disabled_devices(self):
        self.c.update_devices(dict(wifi=(False,'',[('id','Example',False)],True),
                                   bt=('/hci',False,[('device','Keyboard',False)]),outputs=[]))
        for item in ('wifi','bt'):
            self.assertFalse(self.c.groups[item].itemAt(0).widget().isEnabled())
        self.c.update_devices(dict(wifi=None,bt=None,outputs=[]))
        for item in ('wifi','nearby','bt','outputs'):
            self.assertEqual(self.c.groups[item].count(),1)
            self.assertNotIsInstance(self.c.groups[item].itemAt(0).widget(),QPushButton)

    def test_ctrl_tab_confirmation(self):
        self.c.confirm_join(*self.chosen)
        QTest.keyClick(self.app.focusWidget() or self.c,Qt.Key.Key_Tab,Qt.KeyboardModifier.ControlModifier)
        self.assertFalse(any(method=='systemAction' for method,_ in self.calls))

    def test_repeat_sleep_cancel(self):
        footer=[b for b in self.c.findChildren(QPushButton) if b.isVisible() and b.text()=='Sleep'][0]
        footer.click()
        if footer.isVisible() and footer.isEnabled():footer.click()
        self.click('Cancel')
        self.assertFalse(any(method=='systemAction' for method,_ in self.calls))

if __name__=='__main__':main(verbosity=2)
