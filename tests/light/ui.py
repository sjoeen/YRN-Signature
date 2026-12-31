from pathlib import Path
import os,sys,time
from unittest.mock import patch
sys.path.insert(0,'desktop')
from common import *
import preferences,system_native as s
from PyQt6.QtTest import QTest
from types import SimpleNamespace
root=Path(__file__).resolve().parent
virtual=os.getenv('WAYLAND_DISPLAY')=='wt-snip'
if virtual:
 assert Path.home().parent.name.startswith('wt-') and (Path.home().parent/'run').samefile(os.environ['XDG_RUNTIME_DIR'])
else:
 assert Path.home().parent==root and os.environ['QT_QPA_PLATFORM']=='offscreen' and os.environ['DBUS_SESSION_BUS_ADDRESS']=='unix:path=/nonexistent'
app=QApplication(['Night test'])
app.setStyle('Fusion');app.setStyleSheet(STYLE)
api=Api(Path.home())
api.data={'strength':41,'motion':False}
events=[];messages=[]
api.host=SimpleNamespace(show_alerts=lambda:None,toast=messages.append,close_panel=lambda:None,layouts=lambda:None,shortcut_panel=lambda:None,edit_pins=lambda:None)
def wait(n=40):
 QTest.qWait(n);app.sendPostedEvents(None,QEvent.Type.DeferredDelete);app.processEvents()
def until(check,label):
 for i in range(150):
    if check():return
    wait(40)
 raise AssertionError((label,messages,events))
def create(n):
 p=preferences.Preferences(n,api);p.resize(735,620);p.show();p.activateWindow();wait(75)
 return p
def controls():
 return (next(x for x in win.findChildren(preferences.Switch) if x.accessibleName()=='Red light' and x.isVisible()),
         next(x for x in win.findChildren(QSlider) if x.accessibleName()=='Red light strength' and x.isVisible()))
def click(w):
 assert w.isEnabled()
 QTest.mouseClick(w,Qt.MouseButton.LeftButton);wait()
def finish():
 c=api.night_control
 until(lambda:not (c.writing or c.reading or c.next_value),'queue')
 wait(25)
if virtual:
 os.environ['ION_LIVE']='1'
 assert not backend.DEV
 win=create('System')
 btn,slider=controls()
 until(btn.isEnabled,'switch availability')
 assert slider.isEnabled() and not btn.isChecked() and slider.value()==41
 click(btn);finish()
 assert btn.isChecked() and s.snapshot('night')['target']==3425 and api.get('tint')
 for n in range(12,50):slider.setValue(n)
 win.navigate('Home');wait(20);btn,slider=controls();finish()
 print('Slider after page change',slider.value(),s.snapshot('night'))
 assert btn.isChecked() and slider.value()==49 and s.snapshot('night')['target']==2825
 win.navigate('Accessibility');wait(35)
 btn,slider=controls()
 click(btn);finish()
 assert not btn.isChecked() and not s.snapshot('night')['enabled'] and not api.get('tint')
 slider.setValue(12);finish()
 assert not s.snapshot('night')['enabled']
 click(btn);click(btn);click(btn);finish()
 assert btn.isChecked() and s.snapshot('night')['target']==5600
 click(btn);finish()
 assert not s.snapshot('night')['enabled'] and not messages,messages
 print('PASS real KWin GUI switch and slider in 3 settings pages, rapid edits, disabled changes')
 win.close()
 sys.exit(0)
assert backend.DEV
with patch.object(s,'act',side_effect=AssertionError):
 for action,value in [('night',dict(enabled=True,strength=41)),('light',70)]:
    try:backend.rpc('systemAction',dict(action=action,value=value))
    except ValueError:pass
    else:raise AssertionError()
win=create('Home')
btn,slider=controls();assert not btn.isEnabled() and not slider.isEnabled()
win.close();win.deleteLater();wait()
print('PASS isolated preview cannot change brightness or Night Light')
assert [s.night_kelvin(i) for i in range(1,61)]==[6500-i*75 for i in range(1,61)]
assert [s.night_kelvin(i) for i in range(60,101)]==list(range(2000,999,-25))
for v in range(1,101):assert s.night_strength(s.night_kelvin(v))==v
print('PASS old 1 to 60 scale and all 100 Red Light values')
mock={'enabled':False,'inhibited':False,'running':False,'target':6500,'current':6500,'manual':True,'available':True}
def fake(method,payload,cb):
 events.append((method,payload,cb))
def respond(error=''):
 method,payload,cb=events.pop(0)
 if not error and method=='systemAction':
    assert payload['action']=='night'
    req=payload['value']
    mock.update(enabled=req['enabled'],running=req['enabled'],target=s.night_kelvin(req['strength']))
 cb(dict(mock) if not error else None,error);wait(35)
api.rpc=fake
os.environ['ION_LIVE']='1'
with patch.object(backend,'DEV',False):
 win=create('System')
 btn,slider=controls()
 assert not btn.isEnabled() and not slider.isEnabled() and len(events)==1
 respond()
 assert not btn.isChecked() and btn.isEnabled() and slider.value()==41
 slider.setValue(4);wait(190);assert not events and api.get('strength')==4
 api.night_control.refresh()
 click(btn)
 assert len(events)==2
 respond()
 assert btn.isChecked(),'Stale read unexpectedly overwrote newer request'
 respond()
 assert api.get('tint') and btn.isChecked()
 for pos in range(4,101):slider.setValue(pos)
 assert not events
 wait(250);assert len(events)==1 and events[0][1]['value']==dict(enabled=True,strength=100)
 click(btn);click(btn);click(btn)
 assert len(events)==1
 respond()
 assert len(events)==1 and events[0][1]['value']==dict(enabled=False,strength=100)
 respond()
 assert not api.get('tint') and not btn.isChecked()
 click(btn);respond('Write denied')
 assert not btn.isChecked() and messages==['Write denied']
 respond()
 mock.update(available=False)
 api.night_control.refresh();respond()
 assert not btn.isEnabled()
 mock.update(available=True,enabled=True,running=True,target=3500)
 api.night_control.refresh();respond()
 assert btn.isEnabled() and btn.isChecked() and slider.value()==40
 for w in (1100,640,520,335,297):
    win.resize(w,450);wait()
    assert slider.visibleRegion().boundingRect().height()>0
    assert btn.visibleRegion().boundingRect().height()>0
 slider.setValue(22)
 win.navigate('Search');wait(240)
 assert events and events[0][1]['value']==dict(enabled=True,strength=22)
 respond()
 assert not events
 win.close();win.deleteLater();wait()
 print('PASS stale reads, single debounced writes, rapid toggles, rollback, KDE state changes, resizing and page teardown')
for invalid in (None,{'enabled':1,'strength':20},{'enabled':True,'strength':0},{'enabled':True,'strength':101},{'enabled':True,'strength':True}):
 try:s.set_night(None,invalid)
 except ValueError:pass
 else:raise AssertionError('invalid command accepted')
saved={'Active':'false','NightTemperature':'3300','Mode':'DarkLight'}
for failure in ('Mode','Active','Timeout'):
 keys=saved.copy()
 def write(key,value):
    if key==failure:raise OSError('Simulated KConfig failure')
    keys[key]=value
 with patch.object(s,'_night_key',side_effect=keys.__getitem__),patch.object(s,'_night_write',side_effect=write),patch.object(s,'night_status',return_value=dict(mock,enabled=False)),patch.object(s.time,'sleep'):
    try:s.set_night(None,dict(enabled=True,strength=41))
    except (ValueError,OSError):pass
    else:raise AssertionError('Failure undetected')
    assert keys==saved,keys
print('PASS invalid commands and restoration on failed writes or compositor timeout')
with patch.object(s,'method') as call,patch.object(s,'display',return_value=('/display',10000,92)):
 for val,expected in ((-50,200),(0,200),(49,4900),(101,10000)):
    s.set_brightness(None,val)
    args=call.call_args.args
    assert args[4:] == ('SetBrightness',expected,1)
    assert s.dbus.lowlevel.Message.guess_signature(*args[5:])=='iu'
print('PASS display method, range and silent flag')
stale=['gone','incomplete','screen']
with patch.object(s,'method',side_effect=[stale,s.dbus.DBusException('gone'),{},dict(IsInternal=True,Brightness=410,MaxBrightness=1000)]):
 assert s.display(None)==('/org/kde/ScreenBrightness/screen',1000,41)
print('PASS built-in brightness survives hot-unplug during enumeration')
keys=saved.copy()
def broken(key,value):
    if key=='Mode' and value==saved['Mode']:raise OSError('Injected restore failure')
    keys[key]=value
with patch.object(s,'_night_key',side_effect=keys.__getitem__),patch.object(s,'_night_write',side_effect=broken),patch.object(s,'night_status',return_value=dict(mock,enabled=False)),patch.object(s.time,'sleep'):
 try:s.set_night(None,dict(enabled=True,strength=41))
 except ValueError as e:assert 'restore' in str(e)
 else:raise AssertionError('Partial restore failure undetected')
 assert keys['NightTemperature']==saved['NightTemperature'] and keys['Active']==saved['Active']
print('PASS independent keys still restore after one rollback failure')
