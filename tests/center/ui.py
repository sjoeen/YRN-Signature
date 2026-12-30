"""Isolated Glass panel and power checks. Routed actions never leave this process."""
import os,sys,traceback,subprocess
from pathlib import Path
from unittest.mock import patch,MagicMock
from contextlib import ExitStack
out=Path.home()
assert out.parent==Path(__file__).resolve().parent and out.name.startswith('case-')
assert os.getenv('QT_QPA_PLATFORM')=='offscreen'
assert all(os.environ['DBUS_'+bus+'_BUS_ADDRESS']=='unix:path=/nonexistent' for bus in ('SYSTEM','SESSION'))
sys.path.insert(0,str(Path('desktop').resolve()))
from common import *
import night_control as nc
import system_native as system
from desktop import Desktop
from PyQt6.QtTest import QTest
assert backend.DEV
app=QApplication(['Glass checks'])
app.setStyle('Fusion');app.setStyleSheet(STYLE)
calls=[];errors=[]
data=dict(wifi=(True,'Home Wi-Fi',[('a','Home Wi-Fi',True)],True),bt=('p',True,[('b','Headphones',True)]),battery=(82,'Charging'),outputs=[('a','Built-in speakers',True),('b','Headphones',False)],mic=(100,False),volume=(58,False),light=('p',100,74),profile='balanced',music={},tray=[])
night=dict(enabled=False,available=True,running=False,manual=True,target=6500)
def mock(method,args,cb=None):
    calls.append((method,args))
    if method=='systemAction' and args.get('action')=='night':
        night.update(enabled=args['value']['enabled'],running=args['value']['enabled'],target=5000)
    answer={'installedApps':[('notes','Notes','')],'systemStatus':([],[]) if args.get('page')=='windows' else
            night.copy() if args.get('page')=='night' else data,'systemAction':night.copy()}.get(method,[])
    if cb:cb(answer,'')
def actions():
    return [args for method,args in calls if method=='systemAction']
def wait(t=5):
    QTest.qWait(t)
    assert not errors,errors
def click(w):
    assert w.isVisible() and w.isEnabled(),(w,w.accessibleName())
    pt=w.mapTo(c,w.rect().center())
    assert c.mask().contains(pt) and c.childAt(pt)==w,(pt,w,c.childAt(pt),w.accessibleName())
    QTest.mouseClick(w,Qt.MouseButton.LeftButton)
    wait()
def key(w,k,mods=MOD.NoModifier):
    QTest.keyClick(w,k,mods)
    wait()
def button(name):
    options=[b for b in c.findChildren(QAbstractButton) if b.isVisible() and (b.text()==name or b.accessibleName()==name)]
    assert len(options)==1,(name,options)
    return options[0]
def alt():
    key(app.focusWidget() or h,Key.Key_F4,MOD.AltModifier)
def check_mask(widget):
    assert c.isVisible() and widget.isVisible()
    assert c.mask().boundingRect()==widget.geometry(),(c.mask().boundingRect(),widget.geometry())
    assert not c.mask().contains(widget.geometry().topLeft())
    assert c.mask().contains(widget.geometry().center())
    assert h.rect().contains(widget.geometry())
    assert not c.mask().contains(QPoint(h.width()-2,h.height()//2))
def screenshot(widget,stem):
    assert h.grab(widget.geometry().adjusted(-12,-12,12,12)).save(str(out/(stem+'.png')))
def panel(size):
    h.resize(*size);wait(15)
    c.open_page();wait(10)
    check_mask(c.card)
    assert not c.energy.isVisible() and not c.night.isEnabled()
    c.dismiss();wait()
    # Exercise live Night Light binding via a strictly in-process RPC mock.
    with patch.object(backend,'DEV',False),patch.dict(os.environ,{'ION_LIVE':'1'}):
        c.open_page()
    wait(12)
    check_mask(c.card)
    assert c.night.isEnabled()
    if size[0] in (1280,352):screenshot(c.card,'Glass-controls-'+str(size[0]))
    scroll=next(area for area in c.findChildren(QScrollArea) if area.isVisible())
    assert scroll.widget().width()<=scroll.viewport().width(),(size,scroll.widget().width(),scroll.viewport().width())
    assert 'QSlider:focus::groove' not in c.styleSheet()
    if size[0]>=960:
        point=edit.mapTo(h,edit.rect().center())
        assert h.childAt(point)==edit
        edit.setFocus()
        QTest.keyClicks(edit,'hello')
        key(edit,Key.Key_Escape)
        assert edit.text()=='hello' and c.isVisible()
        edit.clear()
        p=button('Power')
        p.setFocus()
        key(p,Key.Key_Tab)
        assert c.isAncestorOf(app.focusWidget())
    if size[0]==1280:
        calls.clear()
        for state in (True,False):
            click(c.night)
            assert night['enabled']==state==c.night.isChecked()
        assert actions()==[dict(action='night',value=dict(enabled=val,strength=20)) for val in (True,False)]
        calls.clear()
        for k in ('light','volume'):
            s=c.sliders[k][0];s.setValue(23);s.setValue(69)
        wait(210)
        assert sorted((v['action'],v['value']) for v in actions())==[('light',69),('volume',69)]
        calls.clear()
        click(c.microphone);click(c.sliders['volume'][2])
        assert [v['action'] for v in actions()]==['mic','mute']
        print('PASS nonmodal typing, panel focus, Night Light toggles, debounced sliders, microphone and mute')
    calls.clear()
    for p in ['Devices','Apps','Alerts','Controls']*2:
        click(c.tabs[p])
        assert c.page==p
        check_mask(c.card)
    click(button('Power'))
    check_mask(c.energy)
    assert not c.card.isVisible() and not c.poll.isActive() and not c.tick.isActive()
    assert app.focusWidget() is button('Cancel')
    if size[0] in (1280,352):screenshot(c.energy,'Glass-power-'+str(size[0]))
    key(button('Cancel'),Key.Key_Space)
    assert not c.isVisible() and not actions()
    alt();check_mask(c.energy)
    alt()
    assert not c.isVisible() and not actions()
    for title,action in [('Sleep','suspend'),('Restart','restart'),('Shut down','shutdown'),('Log out','logout')]:
        for mode in ('escape','cancel','accept'):
            alt()
            check_mask(c.energy)
            assert app.focusWidget() is button('Cancel')
            click(button(title))
            check_mask(c.energy)
            assert app.focusWidget() is button('Cancel')
            assert not actions()
            if mode=='escape':key(button('Cancel'),Key.Key_Escape)
            elif mode=='cancel':click(button('Cancel'))
            else:
                click(button(title))
                assert actions()==[dict(action=action,value='confirmed')]
                calls.clear()
            assert not c.isVisible() and not actions()
    print('PASS',size,'panel geometry and pages, repeated Alt+F4, confirmations, Cancel and Escape')
def native():
    with patch.object(system,'method') as call,patch.object(system.dbus,'SessionBus',return_value=MagicMock()) as bus:
        for code,method in [('restart','logoutAndReboot'),('shutdown','logoutAndShutdown'),('logout','logout')]:
            call.reset_mock()
            for value in [None,'Confirm',True]:
                try:system.act(code,value)
                except ValueError:pass
                else:raise AssertionError(code)
            call.assert_not_called()
            system.act(code,'confirmed')
            call.assert_called_once_with(bus.return_value,'org.kde.Shutdown','/Shutdown','org.kde.Shutdown',method)
    print('PASS mocked session routing refuses missing confirmation')
with ExitStack() as block:
    block.enter_context(patch.object(sys,'excepthook',lambda *err:errors.append(traceback.format_exception(*err))))
    for owner,keyname in [(system.dbus,'SystemBus'),(system.dbus,'SessionBus'),(backend,'rpc'),(subprocess,'Popen')]:
        block.enter_context(patch.object(owner,keyname,side_effect=AssertionError('No external actions')))
    native()
    a=Api(out);a.data={'board':[],'motion':False,'free':True,'desktopClock':False}
    a.rpc=mock
    h=Desktop(a);h.resize(1280,800);h.show();wait(40)
    c=h.center
    edit=QLineEdit(h);edit.setGeometry(720,80,200,48);edit.show();edit.setFocus()
    for size in [(1280,800),(960,540),(352,488),(1829,1143)]:panel(size)
    for mode in ('dismiss','select','power','confirm'):
        c.open_page();wait(20);calls.clear()
        expected=[]
        for name in ('light','volume'):
            s=c.sliders[name][0];s.setFocus()
            target=s.value()-1
            QTest.keyClick(s,Key.Key_Left)
            assert s.value()==target
            expected.append((name,target))
        if mode=='dismiss':QTest.keyClick(s,Key.Key_Escape)
        if mode=='select':c.select('Devices')
        if mode=='power':c.show_power()
        if mode=='confirm':c.sleep()
        wait(190)
        assert sorted((v['action'],v['value']) for v in actions())==sorted(expected),(mode,actions())
        c.dismiss();wait(10);calls.clear()
    print('PASS user slider adjustments survive immediate close, navigation, power and confirm exactly once')
    h.motion=True
    for _ in range(10):
        c.open_page();c.show_power();c.open_page('Devices');c.show_power();c.show_power('shutdown');c.dismiss()
    wait(260)
    assert not c.isVisible() and not actions()
    app.removeEventFilter(h);h.close();h.deleteLater();wait(30)
    print('PASS repeated mixed power and controls rebuilds with animations')
