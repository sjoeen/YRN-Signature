import sys,tempfile,os
from pathlib import Path
sys.path.insert(0,str(Path('desktop').resolve()))
from common import *
from desktop import Desktop
from PyQt6.QtTest import QTest
app=QApplication(['Ion']);app.setStyle('Fusion');app.setStyleSheet(STYLE)
tmp=tempfile.TemporaryDirectory();a=Api(Path(tmp.name));a.rpc=lambda *args:None
a.data={'board':[],'motion':False,'free':True}
h=Desktop(a);h.resize(1280,800);h.show()
def key(k):
 QTest.keySequence(app.focusWidget() or h,QKeySequence(k));QTest.qWait(25)
QTest.qWait(50)
h.open('Today');key('Ctrl+Alt+D');assert h.board==['Today','Today#2'],h.board
key('Ctrl+Alt+S');assert not h.rail.isVisible()
key('Ctrl+Alt+S');assert h.rail.isVisible()
h.shortcut_panel();QTest.qWait(50)
fields=h.panel.findChildren(QKeySequenceEdit); assert len(fields)==8
fields[0].setKeySequence(QKeySequence('Ctrl+Shift+Q'))
next(w for w in h.panel.findChildren(QPushButton) if w.text()=='Save').click()
assert h.shortcuts['Apps']=='Ctrl+Shift+Q'
# The sidebar and its shortcut share a launcher. Results may arrive after reopening.
calls=[];previous_rpc=a.rpc
a.rpc=lambda *args:calls.append(args)
key('Ctrl+Shift+Q');assert h.modal
late=next(cb for method,data,cb in calls if method=='installedApps')
h.close_panel();QTest.qWait(25);calls.clear()
QTest.mouseClick(next(b for b in h.buttons if b.name=='Apps'),Qt.MouseButton.LeftButton)
QTest.qWait(25)
loaded=next(cb for method,data,cb in calls if method=='installedApps')
query=h.panel.findChild(QLineEdit)
results=next(view for view in h.panel.findChildren(QListWidget) if view.accessibleName()=="Installed apps")
query.setText('kAtE')
loaded([('other.desktop','Other',''),('org.kde.kate.desktop','Kate','')],'')
late([('stale.desktop','Kate (old)','')],'')
visible=[results.item(i).text() for i in range(results.count()) if not results.item(i).isHidden()]
assert 'Kate' in visible and 'Other' not in visible and 'Kate (old)' not in visible,visible
QTest.keyClick(query,Qt.Key.Key_Return)
assert not h.modal
assert [c[1] for c in calls if c[0]=='systemAction']==[dict(action='launch',value='org.kde.kate.desktop')],calls
a.rpc=previous_rpc
h.close_panel();h.remove('Today');key('Ctrl+Alt+D');print(h.board)
row1={'title':'A','id':'0_{00000000-1111-2222-3333-444444444441}','desktop':'firefox.desktop','wmclass':'firefox','active':True,'minimized':False,'app':'Firefox','icon':'firefox'}
row2={**row1,'id':'0_{00000000-1111-2222-3333-444444444442}','desktop':'org.kde.kate','app':'Kate','wmclass':'kate','icon':'kate'}
h.links._set([row1,row2]);QTest.qWait(120)
assert len(h.groups)==2
assert 'Browser' in h.groups
assert any(w.name.startswith('@') for w in h.buttons)
h.links.bind=lambda *args:True
h.join_window(row1);assert 'Window' in h.tiles
h.join_window(row2,separate=True);assert 'Window#2' in h.tiles
a.save();assert 'Window' not in a.get('board')
h.links._set([]);QTest.qWait(20);assert not h.tiles['Window'].body.fit.isEnabled()
h.remove('Window');h.remove('Window#2');h.close()
print('Shortcuts and window integration passed')
