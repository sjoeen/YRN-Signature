"""Isolated interactive shell test. No display access or live user settings."""
import sys,os,pathlib,time,signal
from pathlib import Path
from unittest.mock import patch
assert os.environ.get('QT_QPA_PLATFORM')=='offscreen'
here=Path(__file__).resolve().parent
assert Path.home().parent==here and Path.home().name.startswith('home-')
assert os.environ['DBUS_SESSION_BUS_ADDRESS'].endswith('/nobus')
sys.path.insert(0,str(Path('desktop').resolve()))
import terminal_native as n
from PyQt6.QtWidgets import QApplication,QWidget,QVBoxLayout
from PyQt6.QtCore import QEvent,Qt
from PyQt6.QtTest import QTest
from PyQt6 import sip
os.chdir(Path.home())
os.environ['SHELL']='/bin/bash'
app=QApplication(['Terminal test'])
h=QWidget();h.resize(700,380);h.show();h.activateWindow()
lay=QVBoxLayout(h)
a=n.TerminalSession(h);b=n.TerminalSession(h)
wait=QTest.qWait
def until(condition):
 for i in range(120):
    if condition():return
    wait(24)
 raise AssertionError(condition)
def children():
 return set(int(p) for p in Path('/proc/self/task/'+str(os.getpid())+'/children').read_text().split())
def run(term,text,enter=True):
 term.focus()
 d=term.active_display()
 assert d and d.hasFocus() and d.property('nativeTerminal')
 QTest.keyClicks(d,text)
 if enter:QTest.keyClick(d,Qt.Key.Key_Return)
def denied():
 try:a.open()
 except RuntimeError:return
 raise AssertionError('should refuse')
denied()
os.environ['ION_LIVE']='1'
with patch.object(n.backend,'DEV',True),patch.object(n,'_bridge') as loader:
 denied();assert not loader.called
with patch.object(n,'_bridge',side_effect=OSError('missing')):denied()
with patch.object(os,'geteuid',return_value=0):denied()
assert not children()
print('PASS preview, test, root and dependency guards')
closed=[]
a.closed.connect(lambda:closed.append(1))
def launch(t):
 before=children()
 view=t.open();assert t.open() is view
 lay.addWidget(view);view.show();wait(80)
 assert t.running and len(t.displays())==1
 until(lambda:len(children()-before)==1)
 pid,=children()-before
 assert Path(f'/proc/{pid}/exe').readlink().name=='bash'
 return pid
p=launch(a)
run(a,'echo ok > one')
until(lambda:Path('one').exists())
assert Path('one').read_text()=='ok\n'
run(a,'stty size > sizes')
until(lambda:Path('sizes').exists())
h.resize(970,690);wait(130)
run(a,'stty size >> sizes')
until(lambda:len(Path('sizes').read_text().splitlines())==2)
sizes=[[int(v) for v in l.split()] for l in Path('sizes').read_text().splitlines()]
assert all(y>x for x,y in zip(*sizes)),sizes
print('PASS typed commands, resize and PTY dimensions',sizes)
q=launch(b)
run(b,'pwd > two')
until(lambda:Path('two').exists())
assert Path('two').read_text().strip()==str(Path.home())
run(a,'read -r line')
wait(65)
from PyQt6.QtGui import QKeyEvent
app.sendEvent(a.active_display(),QKeyEvent(QEvent.Type.KeyPress,Qt.Key.Key_C,Qt.KeyboardModifier.ControlModifier,chr(3)))
wait(130)
run(a,'echo resumed > resumed')
until(lambda:Path('resumed').exists())
print('PASS Ctrl+C reached shell and two sessions ran independently')
a.focus();app.clipboard().setText('echo explicit > paste')
a.paste();wait(100)
assert not Path('paste').exists()
QTest.keyClick(a.active_display(),Qt.Key.Key_Return)
until(lambda:Path('paste').exists())
assert Path('paste').read_text().strip()=='explicit'
print('PASS paste required Enter')
run(a,'exit')
until(lambda:closed==[1] and children()=={q})
assert not a.running and a.view is None and b.running
p=launch(a);assert len(children())==2
a.close();a.close()
until(lambda:not a.closing and children()=={q})
assert closed==[1,1]
print('PASS exit, reopen and repeated close')
p=launch(a)
a.view.hide();wait(120);a.view.show();wait(120)
assert children()=={p,q}
h.deleteLater();wait(180)
until(lambda:not children())
print('PASS hiding and destroying host cleanly releases both shells')
# Running programs should not survive removal of the terminal that owns them.
h=QWidget();h.resize(620,340);h.show();h.activateWindow()
lay=QVBoxLayout(h)
a=n.TerminalSession(h)
p=launch(a)
run(a,'sleep 20')
def processes(pid):
 try:return {int(k) for k in Path(f'/proc/{pid}/task/{pid}/children').read_text().split()}
 except FileNotFoundError:return set()
until(lambda:processes(p))
worker,=processes(p)
assert Path(f'/proc/{worker}/exe').readlink().name=='sleep'
h.deleteLater();wait(155)
def ended(pid):
 try:return Path(f'/proc/{pid}/stat').read_text().split()[2]=='Z'
 except FileNotFoundError:return True
until(lambda:not children() and ended(worker))
print('PASS destroying terminal releases running foreground program')
