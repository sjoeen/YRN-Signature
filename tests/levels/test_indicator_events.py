"""Check the actual silent service paths with stand-ins for the OS and no input."""
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch, Mock
import os,sys,subprocess
sys.path[:0]=[str(Path(arg).resolve()) for arg in sys.argv[1:]]
os.environ['QT_QPA_PLATFORM']='offscreen'
os.environ['DBUS_SESSION_BUS_ADDRESS']=os.environ['DBUS_SYSTEM_BUS_ADDRESS']='unix:path=/nonexistent'
import dbus
import indicator
import system_native as native

with ExitStack() as stack:
    for obj,name in [(dbus,'SessionBus'),(dbus,'SystemBus'),(subprocess,'Popen'),(indicator.QProcess,'start')]:
        stack.enter_context(patch.object(obj,name,side_effect=AssertionError('Unexpected external operation')))
    with patch.object(native,'command') as cmd:
        native.act('volume',54)
        assert cmd.call_count==1
        cmd.assert_called_with('wpctl','set-volume','@DEFAULT_AUDIO_SINK@','54%')
    with patch.object(native,'display',return_value=('/screen',10000,62)),patch.object(native,'method') as method:
        native.set_brightness(None,53)
        assert method.call_count==1
        assert method.call_args.args[4:]==('SetBrightness',5300,1)
    events=[]
    watcher=SimpleNamespace(current={},dirty=set(),name='internal',maximum=10000,stopping=False,
                            queries={'sink':Mock(),'source':Mock()},query=Mock(),displays=Mock(),
                            view=SimpleNamespace(show_level=lambda *args:events.append(args)))
    def sample(key,data,code=0):
        watcher.queries[key].readAllStandardOutput.return_value=data
        indicator.Sources.read(watcher,key,code)
    sample('sink',b'Volume: 0.62')
    sample('source',b'Volume: 0.45')
    sample('sink',b'Volume: 0.62')
    sample('source',b'Volume: 0.90')
    sample('sink',b'Volume: nan')
    sample('sink',b'Volume: 0.11',1)
    assert not events and not watcher.query.called
    sample('sink',b'Volume: 0.63')
    sample('sink',b'Volume: 0.63 [MUTED]')
    sample('source',b'Volume: 0.92 [MUTED]')
    sample('source',b'Volume: 0.70 [MUTED]')
    sample('source',b'Volume: 0.70')
    assert events==[('Volume',63,False),('Volume',63,True),('Microphone',92,True),('Microphone',70,False)]
    events.clear()
    indicator.Sources.brightness(watcher,'external',10000,'','')
    indicator.Sources.brightness(watcher,'internal',6100,'','')
    assert events==[('Brightness',61)] and not watcher.displays.called
    watcher.dirty.add('sink')
    sample('sink',b'Volume: 0.63 [MUTED]')
    watcher.query.assert_called_once_with('sink')
    assert not watcher.dirty
    print('PASS silent output routes, no initial or duplicate popup, mute handling and internal display events')
