"""Exercise both Qt controls without connecting to any user or system service."""
import os
import sys
import subprocess
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch, Mock

sys.path[:0]=[str(Path(arg).resolve()) for arg in sys.argv[1:]]
sys.argv[:]=['Qt level synchronization','--test']
with ExitStack() as stack:
    home=Path(stack.enter_context(TemporaryDirectory(dir=Path(__file__).resolve().parent)))
    os.environ.clear()
    os.environ.update(HOME=str(home), XDG_RUNTIME_DIR=str(home), QT_QPA_PLATFORM='offscreen',
                      PATH='/usr/bin:/bin', LANG='C.UTF-8',
                      DBUS_SESSION_BUS_ADDRESS='unix:path=/nonexistent',
                      DBUS_SYSTEM_BUS_ADDRESS='unix:path=/nonexistent')
    import dbus
    import backend
    from common import Api, QApplication, QWidget, QEvent, sip
    from controls import ControlCenter
    from preferences import DevicePage
    assert backend.DEV
    for obj,func in [(subprocess,'Popen'),(dbus,'SessionBus'),(dbus,'SystemBus'),(backend,'rpc')]:
        stack.enter_context(patch.object(obj,func,side_effect=AssertionError('Unexpected external operation')))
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
    pending=[]
    writes=[]
    status=dict(light=('/screen',1000,65),volume=(35,False),mic=(45,False),outputs=[('a','Laptop',True)])
    def rpc(method,payload,callback):
        if method=='systemAction':
            writes.append((payload['action'],payload['value']))
        else:
            assert method=='systemStatus'
        pending.append((payload,callback))
    api.rpc=rpc
    def finish(target,error=''):
        payload,callback=pending.pop(0)
        assert payload.get('action')==target or payload.get('page')==target,(payload,target)
        if 'action' in payload:
            if not error and target in ('volume','light'):
                status[target]=(payload['value'],status[target][1]) if target=='volume' else ('/screen',1000,payload['value'])
            callback(None,error)
        else:
            callback(dict(status) if not error else None,error)
    def remove(widget):
        widget.hide()
        widget.deleteLater()
        app.sendPostedEvents(None,QEvent.Type.DeferredDelete)
        assert sip.isdeleted(widget)
    def device(topic):
        page=DevicePage(api,topic)
        page.show()
        return page

    # The desktop controls, Settings and queued writes share a single owner.
    preview=device('Display')
    assert not pending and not preview.findChildren(type(preview.retry))[0].isVisible()
    remove(preview)
    center=ControlCenter(host)
    center.open_page()
    finish('main')
    stack.enter_context(patch.object(backend,'DEV',False))
    os.environ['ION_LIVE']='1'
    page=device('Display')
    finish('settings/Display')
    slider,pct=page.level_field
    assert slider.value()==65 and not writes
    status['light']=('/screen',1000,54)
    page.poll_levels()
    page.poll_levels()
    assert len(pending)==1
    finish('settings/Display')
    assert slider is page.level_field[0] and slider.value()==54 and pct.text()=='54%' and not writes
    # Replies racing a drag cannot replace or move its handle.
    page.poll_levels()
    slider.setSliderDown(True)
    status['light']=('/screen',1000,30)
    finish('settings/Display')
    assert slider.value()==54 and not writes
    slider.setSliderDown(False)
    page.poll_levels()
    slider.setValue(40)
    slider.setValue(39)
    center.run('light',38)
    slider.setValue(31)
    assert writes==[('light',40)]
    finish('settings/Display')
    assert slider.value()==31
    remove(page)
    finish('light')
    assert writes==[('light',40),('light',31)]
    replacement=device('Display')
    assert len(pending)==1
    finish('light')
    finish('settings/Display')
    assert replacement.level_field[0].value()==31
    remove(replacement)
    print('PASS external brightness, drag and stale reads, queued changes survive page disposal')

    page=device('Sound')
    finish('settings/Sound')
    slider,pct=page.level_field
    status.update(volume=(49,True),mic=(30,True))
    page.poll_levels()
    finish('settings/Sound')
    assert slider.value()==49 and pct.text()=='49%'
    assert all(w.isChecked() for w in page.mutes.values()) and len(writes)==2
    center.run('volume',43)
    center.run('volume',45)
    center.run('volume',43)
    center.run('light',55)
    assert writes[2:]==[('volume',43),('light',55)]
    center.update_controls(dict(status,volume=(3,False)))
    assert center.sliders['volume'][0].value()==35
    finish('volume')
    finish('light')
    finish('settings/Sound')
    assert slider.value()==43 and not pending and len(writes)==4
    slider.setValue(0)
    finish('volume','Denied')
    finish('settings/Sound')
    assert page.note.text()=='Denied' and slider.value()==43 and page.retry.isEnabled()
    page.apply('mute',False)
    finish('mute','Cannot change mute')
    finish('settings/Sound')
    assert page.mutes['mute'].isChecked() and page.pane.isEnabled()
    assert page.note.text()=='Cannot change mute'
    status['volume']=None
    page.poll_levels()
    finish('settings/Sound')
    assert page.level_field is None
    status['volume']=(37,False)
    page.poll_levels()
    finish('settings/Sound')
    assert page.level_field[0].value()==37
    page.hide()
    page.poll_levels()
    assert not pending and writes[4:]==[('volume',0),('mute',False)]
    remove(page)
    center.dismiss()
    remove(host)
    print('PASS live volume and mute readback, no feedback writes, independent queues, denial and unplug recovery')
