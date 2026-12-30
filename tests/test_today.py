import sys,tempfile
from pathlib import Path
sys.path.insert(0,str(Path('desktop').resolve()))
from common import *
from desktop import Desktop
from PyQt6.QtTest import QTest
from today import CAL,TASKS,records
from datetime import date,timedelta
app=QApplication([]);app.setStyle('Fusion');app.setStyleSheet(STYLE)
tmp=tempfile.TemporaryDirectory();a=Api(Path(tmp.name))
d=date.today()
a.data={'board':[],'free':True,'motion':True,CAL:dict(events=[dict(id=str(i),name=title,time=t,kind='Study',day=(d+timedelta(days=i//2)).isoformat()) for i,(title,t) in enumerate([('Project review','10:00'),('Design studio','14:30'),('Call','16:45')])])}
a.rpc=lambda *args:None
h=Desktop(a)
h.resize(1280,800);h.show()
def shot(name):
 QTest.qWait(275);h.grab().save('work/'+name+'.png')
shot('empty');assert h.deskTime.isVisible()
h.deskTime.click();QTest.qWait(220)
w=h.tiles['Today'].body
assert not h.deskTime.isVisible()
w.input.setText('Send meeting notes');w.add_task();task=a.data[TASKS][0]
assert task['due']==d.isoformat()
w.toggle(task['id']);assert a.data[TASKS][0]['state']==2
w.toggle(task['id']);w.input.setText('Prepare slides');w.add_task()
w.focus.click();QTest.qWait(210)
f=h.tiles['Focus'].body;f.toggle()
shot('agenda')
h.expand('Focus');QTest.qWait(250);h.open('Tasks',True);QTest.qWait(250)
assert 'Today' in h.tiles and h.tiles['Focus'].body.state=='Focus'
assert len(h.tiles['Tasks'].body.items)==2
w.toggle(task['id']);assert h.tiles['Tasks'].body.items[0]['state']==2
w.open_event('0');QTest.qWait(250);assert h.tiles['Calendar'].body.editor.isVisible()
h.tiles['Calendar'].body.editor.reject();QTest.qWait(10)
h.remove('Calendar');h.remove('Tasks');QTest.qWait(250)
h.hide_tiles();assert not f.isVisible() and f.state=='Focus'
h.hide_tiles();QTest.qWait(250);f.toggle();assert f.state=='Paused'
for n in ('Today','Focus'):
 h.settings(n);QTest.qWait(295);h.close_panel()
h.apps();shot('launcher');h.close_panel()
h.set_free(True)
h.bounds['Today']=[0,0,.1,.1];h.arrange();QTest.qWait(80)
h.tiles['Today'].grab().save('work/tiny.png')
h.remove('Today');h.remove('Focus');QTest.qWait(300)
assert h.deskTime.isVisible()
a.set('desktopClock',False);assert not h.deskTime.isVisible()
a.set('motion',False);h.open('Focus');QTest.qWait(100)
assert not hasattr(h.tiles['Focus'],'_fadeAnim')
h.close();print('Today, Tasks, Calendar, Focus, layout and motion tests passed')
