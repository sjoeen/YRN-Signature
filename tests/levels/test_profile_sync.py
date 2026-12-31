"""Simulate two- and three-profile systems and measure process enumeration."""
import os
import sys
import subprocess
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch, Mock

sys.path[:0]=[str(Path(arg).resolve()) for arg in sys.argv[1:]]
sys.argv[:]=['Power settings','--test']
with ExitStack() as stack:
    home=Path(stack.enter_context(TemporaryDirectory(dir=Path(__file__).resolve().parent)))
    os.environ.clear()
    os.environ.update(HOME=str(home), XDG_RUNTIME_DIR=str(home), QT_QPA_PLATFORM='offscreen',
                      PATH='/usr/bin:/bin', LANG='C.UTF-8',
                      DBUS_SESSION_BUS_ADDRESS='unix:path=/nonexistent',
                      DBUS_SYSTEM_BUS_ADDRESS='unix:path=/nonexistent')
    import dbus
    import backend
    import system_native as systems
    import tools_native as tools
    from common import Api, QApplication, QWidget, QEvent, QMenu, sip, power_choices
    from controls import ControlCenter
    assert backend.DEV
    for obj,func in [(subprocess,'Popen'),(dbus,'SessionBus'),(dbus,'SystemBus'),(backend,'rpc')]:
        stack.enter_context(patch.object(obj,func,side_effect=AssertionError('Unexpected external operation')))
    def exe(pid,name,uid=None):
        file=SimpleNamespace(parent=SimpleNamespace(name=str(pid)),stat=Mock(),resolve=Mock())
        file.stat.return_value=SimpleNamespace(st_uid=os.getuid() if uid is None else uid)
        file.resolve.return_value=SimpleNamespace(name=name)
        return file
    files=[exe(1,'code'),exe(2,'konsole'),exe(3,'codium'),exe(4,'spotify'),
           exe(5,'discord',os.getuid()+1),exe(6,'spotify'),exe(7,'steam')]
    files[-1].resolve.side_effect=FileNotFoundError()
    with patch.object(backend.Path,'glob',return_value=files) as scan, \
         patch.object(backend,'app_command',return_value=None),patch.object(backend,'flatpaks',return_value={}), \
         patch.object(backend,'startup_state',return_value=False):
        states=backend.app_status()
        scan.assert_called_once_with('[0-9]*/exe')
        assert set(states)==set(backend.TOOLS)
        assert {k for k,v in states.items() if v['running']}=={'Spotify','VS Code','Terminal'}
        assert not any(v['canStop'] for v in states.values())
        assert all(f.stat.call_count==1 for f in files)
        assert not files[4].resolve.called
        assert backend.processes('VS Code')==[1,3]
        assert backend.processes('Spotify')==[4,6]
        assert backend.processes('Discord')==[]
    print('PASS one process enumeration, matching aliases, ownership and vanished processes')

    app=QApplication([])
    assert app.platformName()=='offscreen'
    api=Api(home)
    api.data['motion']=False
    host=QWidget()
    host.resize(1280,800)
    host.show()
    host.api=api
    host.motion=False
    host.indicator=SimpleNamespace(data={},refresh=Mock(),display=Mock())
    host.toast=Mock()
    api.host=host
    two='* balanced:\n  Driver: test\n  power-saver:\n'
    three='  performance:\n'+two
    with patch.object(systems,'charge',return_value=None),patch.object(systems,'command',side_effect=[two,'balanced',three,'balanced']):
        normal=systems.snapshot('settings/Power & battery')
        fast=systems.snapshot('settings/Power & battery')
    assert normal['modes']==['power-saver','balanced']
    assert fast['modes']==['power-saver','balanced','performance']
    assert not power_choices({'profile':'balanced','modes':[]})
    assert not power_choices(None)
    assert not power_choices({'profile':'balanced','modes':['unsupported']})
    pending=[]
    def rpc(method,payload,callback):
        if method=='systemStatus' and payload['page']=='main':callback(dict(profile='balanced'),'')
        elif method=='metrics':callback(dict(platform='Linux',profile='balanced'),'')
        else:
            assert (method,payload)==('systemStatus',dict(page='settings/Power & battery'))
            pending.append(callback)
    api.rpc=rpc
    center=ControlCenter(host)
    center.open_page()
    perf=tools.Performance('Performance',api)
    perf.show()
    menus=[]
    def menu(win,*_):
        menus.append([(a.text(),a.isChecked()) for a in win.actions()])
    with patch.object(QMenu,'exec',menu),patch.object(tools,'menu_at') as widget_menu:
        for status,names in [(normal,['Power saver','Balanced']),(fast,['Power saver','Balanced','Performance'])]:
            center.profile_menu()
            assert len(pending)==1
            pending.pop()(status,'')
            assert menus.pop()==[(name,name=='Balanced') for name in names]
            assert center.profiles.isEnabled()
            perf.profile()
            pending.pop()(status,'')
            assert [t for t,fn in widget_menu.call_args.args[1]]==names
            assert all(callable(fn) for t,fn in widget_menu.call_args.args[1])
        widget_menu.reset_mock()
        center.profile_menu()
        pending.pop()(None,'Power daemon stopped')
        assert not menus and center.error.text()=='Power daemon stopped'
        center.profile_menu()
        center.dismiss()
        pending.pop()(normal,'')
        assert not menus
        perf.profile()
        perf.hide()
        pending.pop()(normal,'')
        widget_menu.assert_not_called()
        perf.show()
        host.toast.reset_mock()
        for action in ['hide','switch']:
            for data,error in [(normal,''),(None,'stale error')]:
                perf.profile()
                if action=='hide':
                    perf.hide()
                    perf.show()
                else:
                    perf.page.setCurrentIndex(2)
                    perf.page.setCurrentIndex(0)
                pending.pop()(data,error)
                widget_menu.assert_not_called()
                host.toast.assert_not_called()
        perf.profile()
        pending.pop()(normal,'')
        widget_menu.assert_called_once()
        assert not pending
    for w in [perf,host]:
        w.deleteLater()
        app.sendPostedEvents(None,QEvent.Type.DeferredDelete)
        assert sip.isdeleted(w)
    print('PASS power menu parity, supported modes only, failure handling and stale responses')
