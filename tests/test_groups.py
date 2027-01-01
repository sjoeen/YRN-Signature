import json,sys,os
from pathlib import Path
sys.path.insert(0,str(Path('desktop').resolve()))
from common import *
import desktop,window_links,saved_groups
from saved_groups import *
from PyQt6.QtQml import QJSEngine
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
def apps_focus():
 # A button shown before the layout parents it briefly opens its own window.
 windows=[]
 class Watch(QObject):
  def eventFilter(self,obj,event):
   if event.type()==QEvent.Type.Show and isinstance(obj,QPushButton) and obj.isWindow():
    windows.append(obj.text())
   return False
 watch=Watch()
 app.installEventFilter(watch)
 for live in (False,True):
  l.live=live
  c.open_page();wait()
  assert c.tabs['Controls'].hasFocus()
  for page in ('Devices','Apps'):
   QTest.keyClick(h.windowHandle(),Key.Key_Tab,MOD.ControlModifier);wait()
   assert c.page==page
  assert not windows,windows
  assert c.fit_mode.isVisible()==live and c.query.hasFocus()
  QTest.keyClick(h.windowHandle(),Key.Key_X)
  assert c.query.text()=='x'
  QTest.keyClick(h.windowHandle(),Key.Key_Tab)
  assert (c.fit_mode if live else c.results).hasFocus()
  c.dismiss();wait()
 app.removeEventFilter(watch)
 print('PASS Controls keeps keyboard focus in Apps search with and without window linking')
def apps_resize_focus():
 def pages(count,active=0):
  c.show_windows(([(str(i),f'Window {i}','','') for i in range(25)],
                  [(str(i),f'Desktop {i}',i==active) for i in range(count)]))
 def visible(w):
  assert w.hasFocus() and w.visibleRegion().contains(w.rect().center()),(w,w.geometry(),w.visibleRegion().boundingRect())
 def key(k):
  QTest.keyClick(h.windowHandle(),k);wait()
 c.open_page('Apps');wait()
 pages(1);wait()
 key(Key.Key_Tab);visible(c.fit_mode)
 for width,height,count in [(320,488,1),(320,488,11),(1300,820,11),(320,488,11),(320,780,11),(320,420,11)]:
  h.resize(width,height);pages(count);wait()
  visible(c.fit_mode)
 key(Key.Key_Space);assert c.fit_mode.isChecked()
 key(Key.Key_Tab);visible(c.groups_button)
 key(Key.Key_Space);assert c.group_panel.isVisible()
 key(Key.Key_Space);visible(c.query)
 h.resize(1300,820);wait()
 for _ in range(3):key(Key.Key_Tab)
 assert c.results.hasFocus()
 for k in (Key.Key_Home,Key.Key_End,Key.Key_Up,Key.Key_PageUp,Key.Key_Home):key(k)
 selected=c.results.currentItem()
 h.resize(320,488);wait()
 assert c.results.hasFocus() and c.results.currentItem() is selected
 def visible_result():
  viewport=c.results.viewport()
  point=c.results.visualItemRect(c.results.currentItem()).center()
  assert viewport.visibleRegion().contains(point) and c.childAt(viewport.mapTo(c,point)) is viewport
 visible_result()
 for height in (488,420,350):
  h.resize(320,height);wait()
  for k in (Key.Key_Home,Key.Key_End,Key.Key_Up,Key.Key_PageUp):
   key(k);visible_result()
   if k==Key.Key_End:assert c.results.currentRow()==25
 # Programmatic reselection on refresh must respect manual scrolling.
 bar=c.findChild(QScrollArea).verticalScrollBar()
 key(Key.Key_End)
 bar.setValue(0);wait()
 pages(11,1);wait()
 assert c.results.hasFocus() and c.results.currentRow()==25 and bar.value()==0
 key(Key.Key_Up);visible_result()
 c.query.setFocus()
 bar.setValue(bar.maximum());wait()
 bottom=bar.value()
 pages(11,2);wait()
 assert bottom>0 and bar.value()==bottom
 # Rebuild before a pending layout settles. Only the new search field owns focus.
 pages(1);c.select('Apps');wait()
 visible(c.query)
 c.dismiss();h.resize(1300,820);wait()
 print('PASS focused Apps controls stay visible as desktops wrap and on viewport resize')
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
def stale_tab_clicks():
 windows=[rec(i) for i in (41,42,43)]
 a,b,c=[w['id'] for w in windows]
 l._watching=True
 def open_tabs():
  l._set(windows)
  for w in windows:h.join_window(w)
  body=h.tiles['Window'].body
  body.select(b);wait(110);moves.clear()
  return body,body.tabs
 def closing(wid):
  l._receive(json.dumps([[w['id'],w['title'],w['desktop'],w['wmclass'],False,w['id']!=b]
                         for w in windows if w['id']!=wid]))
  assert l._events.isActive()
 body,bar=open_tabs()
 closing(b)
 QTest.mouseClick(bar,Qt.MouseButton.MiddleButton,pos=bar.tabRect(1).center())
 assert body.members==[a,c] and l.bound_id(body)==a
 assert not any(c in move for move in moves)
 h.dismiss_all();wait()
 body,bar=open_tabs()
 closing(a)
 QTest.mouseClick(bar,Qt.MouseButton.LeftButton,pos=bar.tabRect(1).center())
 assert body.members==[b,c] and body.wid==l.bound_id(body)==b
 assert not any(move.get(b)=='minimize' for move in moves)
 h.dismiss_all();wait()
 body,bar=open_tabs()
 point=bar.tabRect(0).center()
 QTest.mousePress(bar,Qt.MouseButton.MiddleButton,pos=point)
 closing(a);l.flush_status()
 QTest.mouseRelease(bar,Qt.MouseButton.MiddleButton,pos=point)
 assert body.members==[b,c] and body.wid==b
 QTest.mouseClick(bar,Qt.MouseButton.LeftButton,pos=bar.tabRect(1).center())
 assert body.wid==c
 QTest.mouseClick(bar,Qt.MouseButton.MiddleButton,pos=bar.tabRect(0).center())
 assert body.members==[c] and body.wid==c
 h.dismiss_all();wait();l._watching=False;l._set([])
 print('PASS tab clicks stay with the original window through queued closes and mid-click updates')
def home_group(active_first):
 # Exercise the actual observer and placement commands together. KWin can
 # enumerate the selected app before or after an inactive, Home-tucked one.
 engine=QJSEngine()
 def js(code):
  result=engine.evaluate(code)
  assert not result.isError(),(result.toString(),result.property('stack').toString())
  return result.toVariant()
 ids=[rec(i)['id'] for i in range(51,57)]
 js('var ION_PID=%d, ids=%s, activeFirst=%s;'%(os.getpid(),json.dumps(ids),json.dumps(active_first))+"""
 var ION_BUS='test', ION_PATH='/test', pending=[], clients=[], active;
 function signal() {
     const slots=[];
     return {connect:f=>slots.push(f), fire:arg=>slots.forEach(f=>f(arg))};
 }
 function callDBus(bus,path,iface,method,value) {
     if (method==='Status') pending.push(value);
 }
 var workspace={windowList:()=>clients.slice(), get stackingOrder(){return clients.slice()},
     windowAdded:signal(),windowRemoved:signal(),windowActivated:signal(),
     get activeWindow(){return active},
     set activeWindow(w){if (w!==active) {active=w; this.windowActivated.fire(w)}}
 };
 function client(index,name,minimized=false,parent=null) {
     let marker='';
     const w={internalId:ids[index].slice(2),pid:99,caption:name,desktopFileName:name,
         normalWindow:true,wantsInput:true,minimizable:true,onAllDesktops:true,activities:[],
         minimizedChanged:signal(),objectNameChanged:signal(),captionChanged:signal(),
         desktopFileNameChanged:signal(),transientFor:parent,setMaximize(){},
         get active(){return this===active},
         get objectName(){return marker},set objectName(v){marker=v; this.objectNameChanged.fire()},
         get minimized(){return minimized},set minimized(v){
             if (v===minimized) return;
             minimized=v;
             // Wayland KWin changes attached dialogs before notifying the parent.
             for (const c of clients) if (c.transientFor===this) c.minimized=v;
             this.minimizedChanged.fire();
         }};
     return w;
 }
 var editor=client(0,'kate'), brave=client(1,'brave-browser'), terminal=client(2,'konsole',true);
 var dialog=client(3,'dialog',false,brave), hidden=client(4,'hidden',true,brave);
 var home=client(5,'ion-workspace');
 Object.assign(home,{pid:ION_PID,caption:'Workspace'});
 Object.assign(brave,{fullScreen:true,keepAbove:true});
 active=brave;
 clients=[home,...(activeFirst ? [editor,brave] : [brave,editor]),terminal,dialog,hidden];
 """+window_links._OBSERVE)
 def move(commands):
  js('(function(){'+window_links._move_code(commands)+'})()')
  return True
 def receive():
  for message in js('pending.splice(0)'):l._receive(message)
 before=l._move
 l._move=move;l._watching=True
 preset=dict(apps=['kate.desktop','brave-browser.desktop','konsole.desktop'],active=0)
 api.data['windowGroupsV1']=[preset]
 js("workspace.activeWindow=home; home.objectName='yrn-signature-home-reveal'")
 receive()  # Final Home status is still in the 50 ms batch on Restore.
 assert restore_group(h,preset,ids[:3])==''
 assert js('editor.active && !editor.minimized && brave.minimized && terminal.minimized')
 assert js('dialog.minimized && hidden.minimized && brave.fullScreen && brave.keepAbove')
 # A launch in another tile can force an early status flush. Check each
 # intermediate snapshot in one order and the usual coalesced batch in the other.
 for message in js('pending.splice(0)'):
  l._receive(message)
  if active_first:l.flush_status()
  assert l._parked=={ids[1]}
 l.flush_status();wait(110)
 body=h.tiles['Window'].body
 assert_group(body,ids[:3],ids[0])
 assert l._parked=={ids[1]}
 if not active_first:
  # Revisiting the tab parks it again, this time without Home.
  assert body.select(ids[1])
  wait(110);receive();l.flush_status()
  assert js('brave.active && !brave.minimized && !dialog.minimized && hidden.minimized')
  assert body.select(ids[0])
  wait(110);receive();l.flush_status()
  assert js('editor.active && brave.minimized && dialog.minimized && hidden.minimized')
  assert l._parked=={ids[1]}
 body.detach(ids[1])
 receive();l.flush_status()
 assert js('editor.active && !brave.minimized && !dialog.minimized && hidden.minimized && terminal.minimized')
 assert not l._parked
 h.dismiss_all();wait();l._move=before;l._watching=False;l._set([])
 api.data.pop('windowGroupsV1',None)
 print('PASS saved group keeps tucked tabs and prior dialog states:', 'active first' if active_first else 'inactive first')
start()
apps_focus()
apps_resize_focus()
validate()
stale_tab_clicks()
home_group(True)
home_group(False)
groups()
assert any('first window group' in w.text() for w in c.group_panel.findChildren(QLabel))
click(c.groups_button);assert c.query.isVisible()
c.dismiss()
w=[rec(1),rec(2,'org.kde.dolphin'),rec(3,'org.kde.konsole')]
ids=[r['id'] for r in w]
l._set(w)
for r in w:h.join_window(r);wait(130)
b=h.tiles['Window'].body
assert not saved_groups(api)
api.save()
assert 'firefox' not in api.path.read_text()
assert b.pin.isEnabled() and not b.pin.isChecked()
click(b.pin)
assert b.pin.isChecked()
assert saved_groups(api)==[{'apps':['firefox.desktop','org.kde.dolphin.desktop','org.kde.konsole.desktop'],'active':2}]
b.select(ids[1]);wait(130);assert not b.pin.isChecked()
click(b.pin)
assert len(saved_groups(api))==1 and saved_groups(api)[0]['active']==1
raw=api.path.read_text();assert not any(t in raw for t in ids+['Private document','0_{'])
click(b.pin)
assert c.isVisible() and c.group_panel.isVisible()
fields=review()
assert len(fields)==3 and all(not f.isEnabled() for f in fields)
c.dismiss()
print('PASS save/update from pin, privacy, already-joined windows excluded')
for width in [1340,600,476,352,340,324,300,275]:
 h.resize(width,650);wait(120)
 print('strip',width,b.strip.width(),[(x.geometry().x(),x.width()) for x in (b.tabs,b.pin,b.add,b.detach_button)])
 assert b.pin.isVisible() and b.pin.width()>14
 assert all(b.strip.rect().contains(x.geometry()) for x in (b.tabs,b.pin,b.add,b.detach_button)), width
h.resize(1030,651);wait(150)
assert h.grab(QRect(0,0,1030,104)).save(str(out/'strip.png'))
stop()
moves.clear();start()
assert h.board==[] and len(saved_groups(api))==1 and not moves
w=[rec(11),rec(12,'org.kde.dolphin'),rec(13,'org.kde.konsole')]
ids=[r['id'] for r in w]
l._set(w[:2]);wait(200)
assert not h.linked and not moves
groups()
assert c.grab(c.card.geometry()).save(str(out/'list.png'))
fields=review();assert [f.currentData() for f in fields]==[ids[0],ids[1],None]
click(one('Restore group'));assert c.isVisible() and not h.linked and not moves
l._set(list(reversed(w)))
click(one('Refresh'));assert [f.currentData() for f in choices()]==ids
l._set(w[1:]);wait();click(one('Restore group'))
assert not h.linked and not moves and 'changed' in c.error.text()
l._set(w+[rec(14)]);click(one('Refresh'))
f=choices()[0]
assert f.currentData() is None and f.count()==3
f.setCurrentIndex(1)
assert c.grab(c.card.geometry()).save(str(out/'review.png'))
click(one('Restore group'));wait(230)
assert not c.isVisible()
b=h.tiles['Window'].body
assert_group(b,ids,ids[1])
assert set(l._parked)=={ids[0],ids[2]}
assert not any(rec(14)['id'] in move for move in moves)
print('PASS cold restart, no automatic moving, missing/changed/ambiguous clients, refresh, active tab and correct identities restored')
h.dismiss_all();wait(200)
assert set(l._parked)==set() and set(l._bound)==set()
l._set([rec(21),rec(22)])
h.join_window(rec(21));wait(155)
h.join_window(rec(22));wait(155)
b=h.tiles['Window'].body
click(b.pin)
assert len(saved_groups(api))==2
h.dismiss_all();wait(200)
moves.clear();l._set([rec(31),rec(32)])
groups();click(one('Review group 2'))
a,d=choices()
assert a.currentData() is d.currentData() is None
a.setCurrentIndex(1);d.setCurrentIndex(1)
click(one('Restore group'));assert not h.linked and not moves
assert 'different window' in c.error.text()
d.setCurrentIndex(2)
click(one('Restore group'));wait(170)
b=h.tiles['Window'].body
assert_group(b,[rec(31)['id'],rec(32)['id']],rec(32)['id'])
print('PASS repeated apps require distinct choices and exact order')
click(b.pin);click(one('Review group 2'));click(one('Forget saved group'));click(one('Keep'))
assert len(saved_groups(api))==2
click(one('Review group 2'));click(one('Forget saved group'));click(one('Forget group'))
assert len(saved_groups(api))==1 and not b.pin.isChecked() and len(b.members)==2
c.dismiss()
print('PASS forget/cancel and active groups unchanged')
h.dismiss_all();wait()
l._set(w)
for width in [1300,650,465,390,352,320]:
 h.resize(width,600);wait(60)
 groups();wait(230)
 print('panel',width,c.card.width(),c.groups_button.geometry(),c.group_panel.geometry())
 fields=review();wait(80)
 print('review',width,[f.geometry().width() for f in fields],one('Restore group').geometry())
 assert c.grab(c.card.geometry()).save(str(out/f'review{width}.png'))
 c.dismiss();wait()
h.resize(1200,780);wait()
c.open_page('Apps');wait(120)
c.show_windows(([],[(str(i),'Desktop '+str(i),i==0) for i in range(11)]))
for w in (1280,350,490,820,320,364):
 h.resize(w,710);wait(90)
 assert len(c.page_buttons)==13
 assert all(c.pagesHolder.rect().contains(bt.geometry()) and bt.width()>=bt.minimumSizeHint().width() for bt in c.page_buttons)
 assert all(bt.width()>=bt.minimumSizeHint().width() for bt in (c.fit_mode,c.groups_button))
 assert c.group_panel.isHidden() and not c.pagesHolder.isHidden()
 click(c.groups_button);assert not c.pagesHolder.isVisible()
 click(c.groups_button);assert c.pagesHolder.isVisible()
c.dismiss()
print('PASS 11 desktops across live resizes and group toggles')
h.resize(1200,780);wait()
group=saved_groups(api)[0]
moves.clear()
h.board=['Notes']*6
assert restore_group(h,group,ids) and not moves
h.board=[]
l.live=False
assert restore_group(h,group,ids) and not moves
l.live=True
assert restore_group(h,group,ids[::-1]) and not moves
original=l._move
l._move=lambda commands:False
assert restore_group(h,group,ids)
assert not h.linked and not h.board and not l._parked and not l._bound
l._move=original
print('PASS no capacity, unavailable backend, wrong app, placement error rollback')
groups()
for i in range(15):
 c.select('Apps');wait(7);click(c.groups_button)
 c.select('Devices');wait(12)
 c.select('Controls');wait(14)
c.dismiss();wait(300)
print('PASS rapid controls rebuild')
stop()
start();assert len(saved_groups(api))==1;stop()
print('PASS saved preset survives shutdown and delete persists')
