from pathlib import Path
import os,sys,math
sys.path.insert(0,str(Path('desktop').resolve()))
from common import *
from desktop import Desktop
from PyQt6.QtTest import QTest
from tools_native import Performance
assert Path.home().parent==Path('tests/performance').resolve()
assert os.environ['QT_QPA_PLATFORM']=='offscreen' and os.environ['DBUS_SESSION_BUS_ADDRESS'].endswith('/nonexistent')
app=QApplication(['Bloom test']);app.setStyle('Fusion');app.setStyleSheet(STYLE)
api=Api(Path.home())
api.data={'board':['Performance'],'motion':False}
sample=dict(sampleTime=100,cpu=24,ram=42,used=6700000000,total=15900000000,temp=48,gpuMHz=650,gpuMaxMHz=1200,battery=83,watts=1.2,cycles=72,health=98.6,profile='balanced')
def rpc(name,args,cb=None):
    if name=='metrics':cb(sample,'')
    if name=='appStatus':cb({'Browser':{'running':True,'available':True}},'')
api.rpc=rpc
h=Desktop(api)
h.resize(1280,720);h.show()
QTest.qWait(90)
tile=h.tiles['Performance'];w=tile.body
assert w.timer.isActive() and w.timer.interval()==1000
w.timer.stop()
def snap(width,height):
    tile.resize(width,height)
    QTest.qWait(20)
    assert w.rect().contains(w.page.geometry())
    assert w.rect().contains(w.cards.mapTo(w,w.cards.rect().bottomRight()))
    assert all(w.cards.rect().contains(b.geometry()) for b in w.graphs.values())
    if width>=240 and height>=180:assert w.history.height()>12
    assert tile.grab().save(str(Path.home()/f'Performance-{width}.png'))
for t in range(40,100):w.readings(dict(sample,sampleTime=t,cpu=31+17*math.sin(t/4)+8*math.sin(t*3)))
w.readings(sample)
assert w.headline.value=='24%' and w.headline.title=='CPU'
assert w.graphs['CPU'].number=='48°C' and w.graphs['GPU'].number=='650 MHz' and w.graphs['RAM'].number=='6.7 GB'
for width,height in ((445,352),(320,265),(240,183),(186,147),(802,450)):
    snap(width,height)
print('PASS Bloom tile layout and sensor labels at five sizes')
w.readings(dict(sample,sampleTime=102,cpu=16))
assert w.graphs['CPU'].samples[-3:]==[24,None,16]
w.readings(dict(sample,sampleTime=102.5,cpu=17))
assert w.graphs['CPU'].samples[-3:]==[24,None,17]
w.readings(dict(sample,sampleTime=172))
assert w.graphs['CPU'].samples==[None]*59+[24]
w.readings(dict(sample,sampleTime=173,gpu=67))
assert w.graphs['GPU'].samples==[None]*59+[67] and w.graphs['GPU'].number=='67%'
g=w.graphs
QTest.mouseClick(g['GPU'],Qt.MouseButton.LeftButton)
assert w.headline.title=='GPU' and w.headline.value=='67%'
QTest.keyClick(g['RAM'],Qt.Key.Key_Space)
assert w.headline.title=='Memory' and w.headline.value=='42%'
QTest.keyClick(g['CPU'],Qt.Key.Key_Return)
assert w.headline.title=='CPU'
g['RAM'].setFocus()
QTest.keyClick(g['RAM'],Qt.Key.Key_Right,Qt.KeyboardModifier.ControlModifier)
assert w.charts.indexOf(g['RAM'])==1
w.rotate()
assert w.selection=='GPU'
w.readings(dict(sample,sampleTime=174))
assert w.headline.title=='GPU clock' and w.headline.value=='650 MHz'
w.page.setCurrentText('Applications');assert w.rows.count()==1 and w.action.text()=='App controls'
w.page.setCurrentText('Power');assert '98.6%' in w.power.toPlainText() and w.action.text()=='Power profile'
w.readings({},'Test sensor error')
assert w.headline.value=='—' and w.power.toPlainText()=='Test sensor error'
assert all(v.number=='—' for v in w.graphs.values())
w.page.setCurrentIndex(0)
w.put('charts',['GPU','GPU',None,'bad',[]])
w.arrange()
assert w.charts.count()==3 and w.selection=='GPU'
w.put('charts',None)
w.arrange()
assert w.charts.count()==3 and w.selection=='CPU'
w.readings(dict(sample,sampleTime=175,cpu=0,used=0,temp=0,gpuMHz=0))
assert w.headline.value=='0%' and w.graphs['GPU'].number=='0 MHz' and w.graphs['CPU'].number=='0°C'
assert '0%' in w.history.accessibleDescription()
w.hide();assert not w.timer.isActive()
h.close()
app.removeEventFilter(h)
h.deleteLater()
QTest.qWait(65)
assert sip.isdeleted(w) and sip.isdeleted(h)
print('PASS history timing, gaps, no duplicate samples, sensor units, input, power, missing data and persisted order')
