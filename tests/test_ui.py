from pathlib import Path
import sys,os,tempfile
sys.path.insert(0,str(Path('desktop').resolve()))
from common import *
from desktop import Desktop
from PyQt6.QtTest import QTest
app=QApplication([]);app.setStyle('Fusion');app.setStyleSheet(STYLE)
base=tempfile.TemporaryDirectory();a=Api(Path(base.name))
a.data={'board':[],'free':True,'motion':True}
data=dict(wifi=(True,'Home network',[('a','Home network',True)],True),bt=('p',True,[('b','Headphones',True)]),battery=(83,'Discharging'),outputs=[('a','Built-in audio (speakers)',True),('b','Bluetooth headphones',False)],mic=(100,False),volume=(40,False),light=('p',100,68),profile='balanced',music=dict(available=True,title='Night swimming',artist='Songs for evening',playing=True),tray=[(('service','/item','/menu'),'Example app','',False,[])])
calls=[]
def fake(method,args,cb=None):
 calls.append([method,args])
 answer={'systemStatus':([('win','Test window','Title','')],[('desktop','Desktop 1',True)]) if args.get('page')=='windows' else data,'installedApps':[('1','Konsole',''),('2','Dolphin','')]}.get(method)
 if cb:QTimer.singleShot(10,lambda:cb(answer,''))
a.rpc=fake
h=Desktop(a);h.resize(1280,800);h.show();QTest.qWait(200)
c=h.center
for size in [(1280,800),(960,540),(1829,1143)]:
 h.resize(*size)
 QTest.mouseClick(h.indicator,Qt.MouseButton.LeftButton)
 QTest.qWait(230)
 assert c.isVisible()
 for page in c.pages:
  c.tabs[page].click();QTest.qWait(80)
  assert c.card.geometry().right()<h.width()
  if size[0]==1280:
   h.grab(QRect(0,h.height()-710,540,710)).save('work/'+page+'.png')
  if page=='Controls':
   c.sliders['volume'][0].setValue(52);QTest.qWait(200)
   assert ['systemAction',{'action':'volume','value':52}] in calls
  if page=='Apps':
   c.query.setText('Kon');assert c.results.currentItem().text()=='Konsole'
 QTest.keyClick(c,Qt.Key.Key_Escape);assert not c.isVisible()
 assert h.indicator.y()>h.buttons[-1].geometry().bottom()
h.apps();QTest.qWait(240);h.close_panel()
h.settings();QTest.qWait(290);h.close_panel()
h.close()
print('Offscreen controls passed')
