import sys,tempfile,os,json
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'desktop'))
from common import Api,QApplication,QWidget,STYLE,QEvent,QFrame,QVBoxLayout
from PyQt6.QtTest import QTest
from PyQt6 import sip
import focus
app=QApplication([]);app.setStyle('Fusion');app.setStyleSheet(STYLE)
with tempfile.TemporaryDirectory() as tmp:
    api=Api(Path(tmp))
    messages=[]
    api.toast=messages.append
    parent=QFrame();parent.setObjectName('tile')
    f=focus.create('Focus',api)
    box=QVBoxLayout(parent)
    box.setContentsMargins(3,1,3,4);box.addWidget(f)
    parent.show()
    def snap(w,h,prefix='ready'):
        parent.resize(w+6,h+5)
        QTest.qWait(10)
        parent.grab().save(f'work/focus-{prefix}-{w}-{h}.png')
        for btn in [*f.presets.values(),f.action,f.reset_button]:
            assert f.rect().contains(btn.geometry()),(w,h,btn.geometry())
            assert btn.width()>=btn.fontMetrics().horizontalAdvance(btn.text())+4,(w,h,btn.text(),btn.width())
    with patch('focus.QProcess.startDetached') as notify,patch('focus.now',return_value=1000) as clock:
        assert focus.backend.DEV
        assert f.readout=='25:00' and f.state=='Ready' and f.presets[25].isChecked()
        for w,h in [(259,124),(270,210),(300,245),(360,380),(542,485),(690,180),(645,380),(820,660),(1200,650)]:
            snap(w,h)
        f.presets[15].click()
        assert f.minutes==15 and f.presets[15].isChecked()
        assert api.get('Focus')=={'minutes':15}
        f.action.click()
        assert f.timer.isActive()
        clock.return_value=1417.4
        f.tick()
        assert f.readout=='08:03'
        for w,h in [(360,380),(259,124),(690,180),(820,660),(1200,650)]:
            snap(w,h,'running')
        f.action.click()
        assert f.state=='Paused' and not f.timer.isActive()
        f.presets[5].click()
        assert f.minutes==15
        api.set('Focus',dict(minutes=5))
        clock.return_value=2000
        assert f.minutes==15
        f.tick()
        assert f.readout=='08:03'
        f.action.click()
        assert 2482.5 < f.deadline < 2482.7
        parent.hide()
        clock.return_value=2484
        f.tick()
        assert f.readout=='00:00' and f.state=='Complete'
        assert len(messages)==1 and notify.call_count==0
        f.tick()
        f.finish()
        assert len(messages)==1
        parent.show();snap(340,390,'complete')
        f.action.click()
        assert f.readout=='05:00'
        f.reset_button.click()
        assert not f.timer.isActive() and f.state=='Ready'
        with patch('focus.backend.DEV',False):
            f.toggle()
            clock.return_value+=301
            f.toggle()
            f.finish();f.tick()
            assert len(messages)==2 and notify.call_count==1
        f.toggle()
        f.close()
        assert not f.timer.isActive()
        f.show()
        f.toggle()
        parent.deleteLater()
        app.sendPostedEvents(None,QEvent.Type.DeferredDelete)
        assert sip.isdeleted(f)
        assert len(messages)==2
        api.save()
        assert json.loads(api.path.read_text())=={'Focus':{'minutes':5}}
        print("Focus tests passed")
with tempfile.TemporaryDirectory() as tmp, patch('focus.QProcess.startDetached') as notify:
    api=Api(Path(tmp));results=[];api.toast=results.append
    f=focus.create('Focus',api)
    f.show(); f.remaining=.12; f.toggle(); f.hide()
    QTest.qWait(250)
    assert f.state=='Complete' and len(results)==1 and notify.call_count==0
    f.reset(); f.remaining=.12; f.toggle(); f.close()
    QTest.qWait(250)
    assert f.state=='Ready' and len(results)==1
    print('Real-time hidden completion and cancellation OK')
