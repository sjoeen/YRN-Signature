import sys,os
from pathlib import Path
sys.path.insert(0,str(Path('desktop').resolve()))
from common import *
import desktop,window_links,saved_groups
from saved_groups import *
from workspace import DEFAULTS,workspace_shortcuts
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
 api.data=dict(board=[],pins=['Browser','Notes','Files','Terminal','Teams','Gmail'],motion=False,free=False)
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
def check_shortcuts():
 controls,hide,old='Ctrl+Alt+C','Ctrl+Shift+Space','Ctrl+Alt+Space'
 assert DEFAULTS['Controls']==controls and DEFAULTS['Hide widgets']==hide
 previous=dict(DEFAULTS,Controls=old,Apps='Ctrl+Shift+Q')
 assert workspace_shortcuts({'ionKeys':previous})==dict(DEFAULTS,Apps='Ctrl+Shift+Q')
 assert previous['Controls']==old
 for saved in (None,[],{'Controls':None},{'Controls':hide},{'Controls':old},{'Hide widgets':hide}):
  assert workspace_shortcuts({'ionKeys':saved})==DEFAULTS
 # Broken or partial maps must not let Apps take over Hide widgets. Falling
 # back to Ctrl+K can itself conflict with another saved shortcut.
 for saved in ({'Apps':hide},{'Apps':hide.lower(),'Sidebar':'Ctrl+K'},
               {'Hide widgets':DEFAULTS['Sidebar']}):
  assert workspace_shortcuts({'ionKeys':saved})==DEFAULTS
 repeated={'Apps':'Ctrl+U','Sidebar':'Ctrl+U','Layouts':'Ctrl+Y'}
 assert workspace_shortcuts({'ionKeys':repeated})==dict(DEFAULTS,Apps='Ctrl+U',Layouts='Ctrl+Y')
 # A complete rotation of keys is a valid customization, including an
 # explicitly chosen legacy Controls key in the current settings format.
 rotated=dict(DEFAULTS,Apps=hide,Sidebar='Ctrl+K',Controls=old)
 rotated['Hide widgets']=DEFAULTS['Sidebar']
 assert workspace_shortcuts({'ionKeys':rotated,'ionKeysVersion':2})==rotated
 assert workspace_shortcuts({'ionKeys':rotated})==dict(rotated,Controls=controls)
 for saved,expected in [
    ({'Controls':'Ctrl+Shift+U'},'Ctrl+Shift+U'),
    ({'Controls':'Ctrl+U','Hide widgets':'Ctrl+U'},controls),
    ({'Apps':controls},old),
    ({'Apps':controls,'Controls':old},old),
    ({'Hide widgets':controls,'Controls':controls},old),
    ({'Apps':controls,'Sidebar':old},None)]:
  keys=workspace_shortcuts({'ionKeys':saved})
  assert len(set(keys.values()))==len(DEFAULTS),keys
  if expected:assert keys['Controls']==expected,keys
  for action,value in saved.items():
   if action!='Controls':assert keys[action]==value
 def press(sequence,target=h):
  target.setFocus();QTest.keySequence(target,QKeySequence(sequence));wait()
 press(controls);assert c.isVisible() and c.page=='Controls' and not h.clean
 press(old,c.tabs['Apps']);assert c.page=='Controls'
 press(hide,c.tabs['Controls']);assert c.isVisible() and not h.clean
 repeat=QKeyEvent(QEvent.Type.KeyPress,Key.Key_C,MOD.ControlModifier|MOD.AltModifier,'',True)
 QApplication.sendEvent(c.tabs['Controls'],repeat);assert c.isVisible()
 QTest.keySequence(h.windowHandle(),QKeySequence(controls));wait()
 assert not c.isVisible() and not h.clean
 press(controls);assert c.isVisible()
 press('Meta+Space',c.tabs['Apps']);assert not c.isVisible()
 desk=next(b for b in h.buttons if b.name=='desk')
 for target in (h,desk,h.indicator):
  press(old,target);assert not c.isVisible() and not h.clean
 press(hide,h.indicator);assert h.clean and not c.isVisible()
 press(old,h.restore);assert h.clean and not c.isVisible()
 press('Space',h.restore);assert not h.clean
 press('Space',desk);assert h.clean
 press(hide,desk);assert not h.clean and not c.isVisible()
 # Banners can already be visible when the Restore widgets button appears.
 h.toast('Today  2 opened')
 press(hide,desk)
 assert h.status.isVisible() and not h.status.geometry().intersects(h.restore.geometry())
 h.resize(870,620);wait()
 h.toast('Another notification')
 point=h.restore.mapTo(h,h.restore.rect().center())
 assert h.childAt(point) is h.restore and not h.status.geometry().intersects(h.restore.geometry())
 QTest.mouseClick(h.windowHandle(),Qt.MouseButton.LeftButton,pos=point);wait()
 assert not h.clean
 h.resize(1300,820);wait()
 press('Meta+Space',desk);assert c.isVisible() and c.page=='Controls'
 press('Esc',c.tabs['Controls']);assert not c.isVisible()
 def button(text):
  return next(b for b in h.panel.findChildren(QPushButton) if b.text()==text)
 h.shortcut_panel();wait()
 fields={f.accessibleName():f for f in h.panel.findChildren(QKeySequenceEdit)}
 assert fields['Controls'].keySequence()==QKeySequence(controls)
 assert fields['Hide widgets'].keySequence()==QKeySequence(hide)
 press(old,button('Save'));assert h.panel and not c.isVisible()
 press(hide,fields['Controls']);assert not h.clean and h.panel
 click(button('Save'));assert h.panel and h.shortcuts['Controls']==controls
 press(old,fields['Controls']);assert fields['Controls'].keySequence()==QKeySequence(old)
 press('Ctrl+Alt+H',fields['Hide widgets'])
 click(button('Save'));api.save()
 assert workspace_shortcuts(Api(Path.home()))['Controls']==old
 press(old,h.indicator);assert c.isVisible() and c.page=='Controls'
 press(controls,c.tabs['Controls']);assert c.isVisible()
 press(old,c.tabs['Controls']);assert not c.isVisible() and not h.clean
 for page in ('Personalization','Startup apps'):
  h.settings(page);wait()
  assert any(w.text()=='Restore your saved board with Ctrl+Alt+H.' for w in h.panel.findChildren(QLabel))
  h.close_panel();wait()
 h.shortcut_panel();wait()
 click(button('Defaults'));click(button('Save'))
 assert h.shortcuts==DEFAULTS
 print('PASS separate Controls and Hide widgets keys, saved overrides and legacy defaults')
def check_panel_arrows():
 # Use the window handle so every key reaches the actual new focus target.
 win=h.windowHandle()
 def send(seq):
  QTest.keySequence(win,QKeySequence(seq));wait(2)
  return app.focusWidget()
 draft=h.tiles['Today'].body.input
 draft.setFocus();QTest.keyClicks(draft,'Keep this draft')
 query=send('Ctrl+K')
 assert isinstance(query,QLineEdit) and h.panel.isAncestorOf(query)
 send('Shift+Tab')
 zoom=send('Shift+Tab')
 more=send('Shift+Tab')
 assert more.accessibleName()=='More options' and zoom.accessibleName()=='Maximize or restore'
 # Right from More used to enter the rail, then the tile's Close button.
 for seq,target in [('Right',zoom),('Left',more),('Right',zoom),('Up',more)]:
  assert send(seq) is target
 for _ in range(24):
  assert h.panel.isAncestorOf(send('Right'))
 assert query.hasFocus()
 QTest.keyClicks(query,'Toda')
 assert send('Left') is query and query.cursorPosition()==3
 # Controls may cover an open panel. Dismissal must return to that panel.
 more.setFocus()
 assert c.isAncestorOf(send('Ctrl+Alt+C'))
 assert send('Ctrl+Alt+C') is more
 send('Esc')
 assert not h.panel and draft.text()=='Keep this draft'
 h.shortcut_panel();wait()
 save=next(b for b in h.panel.findChildren(QPushButton) if b.text()=='Save')
 save.setFocus()
 assert h.panel.isAncestorOf(send('Right')) and send('Left') is save
 send('Esc')
 # Choosing an action replaces all the buttons. Keep focus on Cancel
 # throughout that transition, including over another panel.
 draft.setFocus()
 query=send('Ctrl+K')
 send('Alt+F4');send('Left')
 assert send('Left').accessibleName()=='Shut down'
 send('Space');wait()
 cancel=one('Cancel');submit=one('Shut down')
 assert cancel.hasFocus()
 for seq,target in [('Left',submit),('Right',cancel),('Up',submit),('Down',cancel)]:
  assert send(seq) is target
 assert send('Esc') is query
 send('Esc')
 assert not h.panel and draft.text()=='Keep this draft'
 print('PASS button arrows stay in Apps, shortcuts and power controls and preserve typing focus')
def check_restore_focus():
 win=h.windowHandle()
 def send(seq):
  QTest.keySequence(win,QKeySequence(seq));wait(2)
 draft=h.tiles['Today'].body.input
 draft.setFocus()
 for sidebar in (False,True):
  if h.railHidden==sidebar:send('Ctrl+Alt+S')
  assert h.rail.isVisible()==sidebar
  for restore in ('Ctrl+Shift+Space','Esc','Space'):
   send('Ctrl+Shift+Space')
   assert h.clean and h.restore.isVisible() and h.restore.hasFocus()
   send(restore)
   assert not h.clean and not h.restore.isVisible() and draft.hasFocus()
   before=draft.text()
   send('Space')
   assert draft.text()==before+' ' and not h.clean and not c.isVisible()
 print('PASS Hide widgets returns typing to the previous field with and without the sidebar')
def check_missing_origin():
 # Controls is nonmodal. The original field can end up behind a panel
 # or disappear completely before the user dismisses Controls.
 draft=h.tiles['Today'].body.input
 draft.setFocus();c.open_page();wait()
 h.apps();wait()
 c.tabs['Controls'].setFocus()
 QTest.keySequence(h.windowHandle(),QKeySequence('Esc'));wait()
 assert not c.isVisible() and h.panel and h.panel.isAncestorOf(app.focusWidget())
 h.close_panel()
 draft.setFocus();c.open_page();wait()
 h.remove('Today');wait()
 assert sip.isdeleted(draft)
 QTest.keySequence(h.windowHandle(),QKeySequence('Esc'));wait()
 assert not c.isVisible() and h.area.hasFocus()
 QTest.keySequence(h.windowHandle(),QKeySequence('Space'));wait()
 assert not h.panel and not h.board and not c.isVisible()
 print('PASS Controls skips missing or covered fields without arming an unrelated button')
def check_modal_controls():
 # On Wayland the global shortcut opens a separate layer, still interactive
 # when a window-modal Notes editor blocks the desktop underneath.
 h.dismiss_all();h.resize(1300,820);wait()
 c.make_layer(lambda *args,**kwargs:None)
 h.open('Notes');wait()
 notes=h.tiles['Notes'].body
 click(notes.add)
 assert app.activeModalWidget() is notes.editor
 c.toggle();c.activateWindow();wait()
 click(one('Power'))
 click(next(b for b in c.findChildren(QToolButton) if b.isVisible() and b.accessibleName()=='Shut down'))
 assert one('Cancel').hasFocus()
 QTest.keyClick(app.focusWindow(),Qt.Key.Key_Tab)
 submit=one('Shut down')
 assert submit.hasFocus() and app.activeModalWidget() is notes.editor
 def requests():
  return [args[1] for args in calls if args[0]=='systemAction' and args[1].get('action')=='shutdown']
 win=app.focusWindow()
 for chord in ('Ctrl+Shift+Space','Ctrl+Alt+Space','Meta+Space'):
  QTest.keySequence(win,QKeySequence(chord));wait()
  assert not requests() and submit.hasFocus() and not h.clean
 # Releasing a blocked Space must not finish an in-progress mouse click,
 # even if the modifier is released first. Dragging off still cancels.
 left=Qt.MouseButton.LeftButton
 QTest.mousePress(win,left,MOD.NoModifier,submit.mapTo(c,submit.rect().center()))
 QTest.keySequence(win,QKeySequence('Ctrl+Shift+Space'))
 assert not requests() and submit.isDown()
 QTest.keyPress(win,Key.Key_Space,MOD.ControlModifier)
 QTest.keyRelease(win,Key.Key_Control)
 QTest.keyRelease(win,Key.Key_Space)
 assert not requests() and submit.isDown()
 QTest.mouseRelease(win,left,MOD.NoModifier,QPoint(5,5))
 assert not requests() and not submit.isDown()
 # A deliberate plain Space press still completes if Ctrl is pressed later.
 QTest.keyPress(win,Key.Key_Space)
 assert submit.isDown()
 QTest.keyPress(win,Key.Key_Control)
 QTest.keyRelease(win,Key.Key_Space,MOD.ControlModifier);wait()
 assert requests()==[dict(action='shutdown',value='confirmed')] and not c.isVisible()
 assert app.activeModalWidget() is notes.editor
 notes.editor.reject();wait()
 print('PASS separate Controls layer ignores modified Space during a modal edit and accepts plain Space')
def check_layer_close():
 # Simulate KWin closing the Home surface while Apps is still open.
 h._layer=object()
 h.apps();wait()
 # Delay Home's Expose. Calling show() does not guarantee that the
 # compositor has mapped Home before it handles a separate Power layer.
 win=h.windowHandle()
 class HoldFrame(QObject):
  def eventFilter(self,obj,event):
   return obj is win and event.type()==QEvent.Type.Expose
 hold=HoldFrame()
 def pause_remap():
  app.installEventFilter(hold)
  try:
   assert not h.close() and not h.close() and not c.isVisible()
   wait()
   assert h.isVisible() and not c.isVisible()
  finally:app.removeEventFilter(hold)
 def frame():app.sendEvent(win,QExposeEvent(QRegion(h.rect())))
 pause_remap()
 frame();frame()
 wait()
 assert h.isVisible() and h.panel and c.energy.isVisible()
 assert not h.close() and not c.isVisible()
 wait()
 assert h.isVisible() and not c.isVisible()
 # A queued callback from a now hidden surface must not open Power
 # over a later appearance of Home.
 pause_remap()
 frame()
 h.hide();h.show();wait()
 assert not c.isVisible()
 # Cancel before remap, before Expose and before the deferred show.
 def esc():app.sendEvent(win,QKeyEvent(QEvent.Type.KeyPress,Key.Key_Escape,MOD.NoModifier))
 assert not h.close()
 esc();wait()
 assert h.panel and not c.isVisible()
 pause_remap()
 esc();frame();wait()
 assert h.panel and not c.isVisible()
 pause_remap()
 frame();esc();wait()
 assert h.panel and not c.isVisible()
 assert not h.close()
 h.hide();h.show();wait()
 assert h.panel and not c.isVisible()
 # Home can receive Escape while the separate layer is gaining focus.
 c.show_power();esc();wait()
 assert h.panel and not c.isVisible()
 c.show_power()
 app.sendEvent(c.windowHandle(),QKeyEvent(QEvent.Type.KeyPress,Key.Key_Escape,MOD.NoModifier))
 wait()
 assert h.panel and not c.isVisible()
 pause_remap()
 c.open_page();wait()
 frame();wait()
 QTest.keyClick(c.windowHandle(),Key.Key_Escape);wait()
 assert h.panel and not c.isVisible()
 for keys in ('Ctrl+Alt+C','Meta+Space'):
  comb=QKeySequence(keys)[0]
  for action in ('open','cancel','reopen'):
   if action=='reopen':
    c.open_page();wait()
    h.activateWindow();wait()
   assert not h.close()
   if action=='cancel':
    previous=h.focusWidget()
    app.sendEvent(win,QKeyEvent(QEvent.Type.KeyPress,Key.Key_Tab,MOD.NoModifier))
    assert h.focusWidget() is previous
    esc()
   app.sendEvent(win,QKeyEvent(QEvent.Type.KeyPress,comb.key(),comb.keyboardModifiers()))
   wait()
   assert c.isVisible() and c.page=='Controls' and c.isActiveWindow(),(keys,action,c.page,app.activeWindow())
   QTest.keyClick(c.windowHandle(),Key.Key_Escape);wait()
   assert h.panel and not c.isVisible()
 # A new Controls request or a service stop supersedes pending Power.
 assert not h.close()
 c.open_page();c.dismiss();wait()
 assert not c.isVisible()
 h.close_panel()
 assert not h.close()
 h._service_stop=True
 assert h.close()
 wait()
 assert not h.isVisible() and not c.isVisible()
 print('PASS Power follows Home remapping and respects cancellation and shutdown')
start()
def rail_button(name):
 return next(b for b in h.buttons if b.name==name)
def check_hints():
 for name in ('Notes','Gmail'):
  assert 'another widget' in rail_button(name).toolTip()
 assert rail_button('Teams').toolTip()=='Teams'
 assert '‹Draft>' in rail_button('Browser').toolTip()
l._set([dict(rec(30,title='<Draft>'),active=True)])
check_hints()
QTest.mouseClick(rail_button('Teams'),Qt.MouseButton.MiddleButton)
assert ('app',dict(name='Teams',action='start')) in calls and not h.board
check_shortcuts()
check_hints()  # Saving shortcuts rebuilds the rail even without new window data.
QTest.keyClick(rail_button('Notes'),Qt.Key.Key_Up,MOD.ControlModifier);wait()
assert h.pins[0]=='Notes'
check_hints()
h.open('Today')
l._set([rec(30,title='Renamed'),rec(29,'teams','In a call'),rec(28,'today','Schedule')])
assert 'Renamed' in rail_button('Browser').toolTip() and 'In a call' in rail_button('Teams').toolTip()
assert 'Schedule' in rail_button('Today').toolTip()
l._set([])
assert 'another widget' in rail_button('Browser').toolTip() and rail_button('Teams').toolTip()=='Teams'
assert 'another widget' in rail_button('Today').toolTip()
check_panel_arrows()
check_restore_focus()
check_missing_origin()
print('PASS pin hints and running titles survive shortcut saves and keyboard reordering')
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
check_modal_controls()
check_layer_close()
stop()
c.deleteLater();wait()
