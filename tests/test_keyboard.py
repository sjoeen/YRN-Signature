import sys,os
from pathlib import Path
sys.path.insert(0,str(Path('desktop').resolve()))
from common import *
import desktop,window_links,saved_groups
from saved_groups import *
from PyQt6.QtTest import QTest
out=Path('work').resolve()
assert Path.home().parent==out
app=QApplication(['Workspace']);app.setStyle('Fusion');app.setStyleSheet(STYLE)
assert backend.DEV and app.platformName()=='offscreen'
window_links._catalog=lambda:{}
window_links._script=lambda *args:(_ for _ in ()).throw(AssertionError('real script forbidden'))
calls=[];moves=[]
def wait(n=35):
 QTest.qWait(n);app.sendPostedEvents(None,QEvent.Type.DeferredDelete);app.processEvents()
def click(widget):
 assert not sip.isdeleted(widget) and widget.isVisible() and widget.isEnabled(),(widget.objectName(),widget.isVisible(),widget.isEnabled())
 QTest.mouseClick(widget,Qt.MouseButton.LeftButton);wait()
def rec(i,app='firefox',title=None):
 return window_links._record([f'0_{{00000000-1111-2222-3333-{i:012d}}}',title or f'Private document {i}',app+'.desktop',app,False,False])
def start():
 global h,api,l,c
 api=Api(Path.home())
 if not api.data:api.data={'board':[], 'pins':['Browser','Notes','Files','Terminal'],'motion':False,'free':False}
 api.rpc=lambda *args:calls.append(args)
 h=desktop.Desktop(api);h.resize(1300,820);h.show();h.activateWindow();h.poll.stop()
 l=h.links;l.live=True;l._move=lambda v:moves.append(v.copy()) or True
 c=h.center;wait()
def stop():
 h.dismiss_all();wait(210);l.live=False;h.close();h.deleteLater();wait()
def one(s):
 return next(b for b in c.findChildren(QPushButton) if b.isVisible() and (b.text()==s or b.accessibleName().startswith(s)))
def review():
 click(one('Review group'))
 return choices()
def choices():return [w for w in c.group_panel.findChildren(QComboBox) if w.isVisible()]
def groups():
 c.open_page('Apps'); wait();assert c.fit_mode.isVisible() and c.query.isVisible() and c.results.isVisible()
 c.show_windows(([],[('1','Desktop 1',True)]));wait(20)
 assert all(c.pagesHolder.rect().contains(w.geometry()) for w in c.page_buttons)
 assert all(w.isVisible() and w.width()>=w.minimumSizeHint().width() for w in (c.groups_button,c.fit_mode))
 assert c.grab(c.card.geometry()).save(str(out/f'apps{h.width()}.png'))
 click(c.groups_button); assert c.group_panel.isVisible() and not c.query.isVisible() and not c.fit_mode.isVisible() and not c.results.isVisible()
def assert_group(body,ids,active):
 assert body.members==ids and body.wid==active and body.tabs.count()==len(ids)
 assert l._bound[body]==active and body.pin.isChecked()
 assert [body.tabs.tabData(i) for i in range(len(ids))]==ids
def validate():
 for value in ['<bad>.desktop','foo','../../home/foo.desktop','\n.desktop','|.desktop','x'*250+'.desktop','🚀.desktop',True,['app.desktop'],None,{'app':'firefox'},b'foo.desktop','a.desktop\n','a.desktop\x00']:
  assert identity({'desktop':value})==''
 for value in ['org.kde.Dolphin.desktop','firefox_firefox.desktop','ga++.desktop','chromium-browser.desktop']:
  assert identity({'desktop':value})==value.lower()
 for bad in [None,{},'hello!',[None,{'apps':[],'active':0},{'apps':['x.desktop'],'active':True},{'apps':['x.desktop'],'active':-1},{'apps':['x.desktop'],'active':1},{'apps':['x.desktop','/y.desktop'],'active':0},{'apps':[{},None],'active':0}]]:
  api.data['windowGroupsV1']=bad
  assert not saved_groups(api)
 api.data.pop('windowGroupsV1',None)
 print('PASS corrupt settings and unsafe IDs rejected')
def key(w,k):
 assert w.isEnabled() and w.isVisible()
 QTest.keyClick(w,k); wait(2)
def tabto(target):
 for i in range(70):
  if target.hasFocus():
   wait(20)
   assert target.visibleRegion().boundingRect().height()>0,(target.accessibleName(),target.mapTo(c,QPoint()),c.geometry())
   return
  key(app.focusWidget() or c,Qt.Key.Key_Tab)
 raise AssertionError(('Failed to tab to',target.accessibleName(),target.focusPolicy()))
start()
h.resize(352,488);wait(250)
w=[rec(31),rec(32),rec(33),rec(34,'dolphin')]
l._set(w)
ids=[x['id'] for x in w]
api.set('windowGroupsV1',[{'apps':['firefox.desktop']*3+['dolphin.desktop'],'active':1}])
c.open_page('Apps');wait(100)
QApplication.setActiveWindow(c.window());c.query.setFocus();wait(45)
tabto(c.groups_button);key(c.groups_button,Qt.Key.Key_Space)
b=one('Review group');tabto(b);key(b,Qt.Key.Key_Space)
f=choices()
assert [x.currentData() for x in f]==[None,None,None,ids[3]]
for i,n in enumerate([3,1,2]):
 tabto(f[i])
 for _ in range(n):key(f[i],Qt.Key.Key_Down)
assert [x.currentData() for x in f]==[ids[2],ids[0],ids[1],ids[3]]
b=one('Restore group');tabto(b); wait(150)
assert b.visibleRegion().boundingRect().height()>0
key(b,Qt.Key.Key_Backtab)
previous=app.focusWidget()
assert previous and previous.visibleRegion().boundingRect().height()>0
tabto(b)
key(b,Qt.Key.Key_Space);wait(210)
assert_group(h.tiles['Window'].body,[ids[2],ids[0],ids[1],ids[3]],ids[0])
print('PASS keyboard-only restore of four tabs with three same-app clients, wrong initial order and unique active ID on small screen')
stop()
