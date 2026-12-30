import os,sys,json,tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'desktop'))
from common import Api,QApplication,QWidget,STYLE,QEvent
from PyQt6.QtTest import QTest
from panels import Panels
from controls import ControlCenter
class Status:
    data={'battery':(82,'Charging')}
    def refresh(self):pass
class Host(QWidget,Panels):
    def __init__(self,base):
        super().__init__()
        self.api=Api(base)
        self.notes=[]
        self.api.set('alerts',self.notes)
        self.indicator=Status()
        self._session_alerts=[]
        self.motion=False
    def place_rail(self):pass
    def toast(self,*args):raise AssertionError("duplicate banner")
app=QApplication([]);app.setStyle('Fusion');app.setStyleSheet(STYLE)
with tempfile.TemporaryDirectory() as tmp:
    h=Host(Path(tmp));c=ControlCenter(h);h.show()
    for i in range(4):
        h._receive_live(dict(id=i,title='A new update is available for your laptop.',app='Updater'))
    for width,height in ((1280,800),(960,540),(380,540)):
        h.resize(width,height)
        c.open_page("Alerts")
        QTest.qWait(100)
        c.card.grab().save(f"work/embed-alerts-{width}.png")
        c.dismiss()
        app.sendPostedEvents(None,QEvent.Type.DeferredDelete)
        h.refresh_alerts()
    print("embed OK")
