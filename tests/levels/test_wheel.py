"""Use real wheel events with isolated Qt widgets, including high-resolution deltas."""
import os,sys
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock,patch
sys.path.insert(0,str(Path(sys.argv[1]).resolve()))
sys.argv[:]=['Wheel event checks','--test']
with TemporaryDirectory(dir=Path(__file__).resolve().parent) as home:
    os.environ.clear()
    os.environ.update(HOME=home,XDG_RUNTIME_DIR=home,PATH='/usr/bin:/bin',LANG='C.UTF-8',
                      QT_QPA_PLATFORM='offscreen',DBUS_SESSION_BUS_ADDRESS='unix:path=/nonexistent',
                      DBUS_SYSTEM_BUS_ADDRESS='unix:path=/nonexistent')
    from common import QApplication,Qt,QWheelEvent,QPoint,QPointF
    from browser_tabs import TabStrip
    from joined import WindowBar
    app=QApplication([])
    phase=Qt.ScrollPhase
    def send(bar,n=1,y=0,x=0,a=0,mod=False,stage=phase.ScrollUpdate):
        point=QPointF(bar.tabRect(1).center())
        for _ in range(n):
            e=QWheelEvent(point,point,QPoint(x,y),QPoint(0,a),Qt.MouseButton.NoButton,
                Qt.KeyboardModifier.ControlModifier if mod else Qt.KeyboardModifier.NoModifier,stage,False)
            e.ignore()
            bar.wheelEvent(e)
            assert e.isAccepted()
    host=Mock()
    with patch('common.time.monotonic') as clock:
        clock.return_value=1.0
        for bar in [TabStrip(),WindowBar(host)]:
            bar.resize(650,38)
            for i,title in enumerate(['One','Two','Three']):
                bar.addTab(title)
                bar.setTabData(i,i)
            bar.show();app.processEvents()
            changes=[]
            bar.currentChanged.connect(changes.append)
            send(bar,stage=phase.ScrollBegin)
            send(bar,23,y=-2,a=-3)
            assert not changes
            send(bar,y=-2,a=-3)
            assert changes==[1]
            send(bar,10,y=-50,stage=phase.ScrollMomentum)
            send(bar,stage=phase.ScrollEnd)
            assert changes==[1]
            send(bar,11,x=4,y=-1)
            send(bar,2,x=-4)
            assert changes==[1]
            send(bar,10,x=-4)
            assert changes==[1,2]
            send(bar,5,a=20)
            send(bar,a=20,stage=phase.ScrollBegin)
            assert changes==[1,2]
            send(bar,4,a=20)
            clock.return_value+=0.5
            send(bar,a=20)
            assert changes==[1,2]
            send(bar,5,a=20)
            assert changes==[1,2,1]
            send(bar,2,a=120,stage=phase.NoScrollPhase)
            assert changes==[1,2,1,0,2]
            if isinstance(bar,WindowBar):
                send(bar,a=100)
                send(bar,a=20,mod=True)
                host.host.external_tab.assert_not_called()
                send(bar,a=100,mod=True)
                host.host.external_tab.assert_called_once_with(1,-1)
            bar.close()
    print('PASS pixel and angle steps, momentum, axis, reversal, timeout, Ctrl, tab targets and mouse notches')
