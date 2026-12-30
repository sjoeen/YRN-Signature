import sys,json,tempfile,os
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'desktop'))
from common import Api, QWidget,QApplication,STYLE,QPushButton,QLabel,QEvent,QTimer
from PyQt6.QtTest import QTest
from panels import Panels
from plasma_teams import Relay
class Host(QWidget,Panels):
    def __init__(self,base):
        super().__init__()
        self.api=Api(base)
        self.notes=[]
        self.api.set('alerts',self.notes)
        self._session_alerts=[]
    def place_rail(self):pass
    def toast(self,*args):raise AssertionError("duplicate banner")
def click(widget,caption):
    match=[btn for btn in widget.findChildren(QPushButton) if btn.text()==caption and btn.isVisible()]
    assert len(match)==1,(caption,len(match));match[0].click()
app=QApplication([]);app.setStyle('Fusion');app.setStyleSheet(STYLE)
with tempfile.TemporaryDirectory() as t:
    host=Host(Path(t))
    a,b=host.alerts_widget(),host.alerts_widget()
    a.resize(330,440)
    b.resize(470,550)
    for w in a,b:w.show()
    app.processEvents()
    samples=[]
    r=Relay(':1.32',True,lambda event:samples.append(json.loads(event)),True,True)
    args=(1,'Sender','<b>Sensitive title</b>','PRIVATE BODY',{})
    r.notify(':spoof',*args)
    assert samples==[]
    for _ in range(2):r.notify(':1.32',*args)
    assert samples==[dict(id=1,app='Sender',title='Sensitive title')]
    host._receive_live(samples[0])
    host.refresh_alerts()
    app.processEvents()
    for w in a,b:
        assert any('Sensitive title' in txt.text() and txt.isVisible() for txt in w.findChildren(QLabel))
    assert host.unread('alerts')
    host._receive_live(dict(app='Sender',title='New title',id=1))
    assert len(host.all_alerts())==1
    for i in range(2,4):host._receive_live(dict(app='A'*45,title='Verylong'*20,id=i))
    host.refresh_alerts();app.processEvents()
    click(a,'Mark read')
    assert not host.unread('alerts')
    host.api.save()
    assert json.loads(host.api.path.read_text())==dict(alerts=[])
    host.api.set('previews',False);host.update_alerts()
    assert all(i['title']=='New notification' for i in host.all_alerts())
    click(b,'Clear');assert host.all_alerts()==[]
    host.api.set('previews',True)
    host.notes.append(dict(app='Existing',title='Local entry'))
    host.update_alerts()
    r=Relay(':1.32',False,lambda event:host._receive_live(json.loads(event)),False,True)
    r.notify(':1.32',*args)
    assert len(host.all_alerts())==1
    r.notify(':1.32',2,'Microsoft Teams','Title','Secret',{})
    assert len(host.all_alerts())==2 and host.unread('Teams')
    host.refresh_alerts()
    app.processEvents()
    assert a.width()==330
    a.grab().save('work/test-alerts.png')
    # Trigger a failed process startup only in a fake home with no socket or bus.
    assert not (Path.home()/'.local/state/ion-dev/alerts.sock').exists()
    assert os.environ.get('DBUS_SESSION_BUS_ADDRESS')=='unix:path=/nonexistent'
    click(a,'All apps')
    for _ in range(100):
        if not host.relay:break
        QTest.qWait(10)
    assert host.relay is None and host._relay_error
    assert len(host.all_alerts())==1
    for w in a,b:w.close();w.deleteLater()
    app.sendPostedEvents(None,QEvent.Type.DeferredDelete)
    host.refresh_alerts()
    print('Alerts OK')
