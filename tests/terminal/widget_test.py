"""Offscreen real Terminal tile + Glass profile. No current user, app or bus access."""
import os, sys, shutil
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace
here = Path(__file__).resolve().parent
home = Path.home()
assert os.environ['QT_QPA_PLATFORM'] == 'offscreen'
assert home.parent == here and home.name.startswith('home-')
assert os.environ['DBUS_SESSION_BUS_ADDRESS'].endswith('/nobus')
root = Path('desktop').resolve()
sys.path.insert(0, str(root))
from common import Api, STYLE
from desktop import Tile
from terminal_native import backend
from PyQt6.QtWidgets import QApplication, QWidget, QDialog, QPushButton, QLineEdit, QPlainTextEdit
from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest
assert not backend.DEV
os.chdir(home)
os.environ['SHELL'] = '/bin/bash'
(home/'.config').mkdir()
shutil.copyfile(here/'Workspacerc', home/'.config/Workspacerc')
shutil.copytree(root/'konsole', home/'.local/share/konsole')
app = QApplication(['Workspace'])
app.setApplicationName('Workspace')
app.setStyle('Fusion')
app.setStyleSheet(STYLE)
api = Api(home)
api.rpc = lambda *args: (_ for _ in ()).throw(AssertionError(args))
host = SimpleNamespace(api=api, area=QWidget(), linked={}, free=False, full='')
host.area.resize(900, 650)
host.area.show()
host.area.activateWindow()
wait = QTest.qWait
def tile(w=445, h=216):
    t = Tile(host,'Terminal')
    t.resize(w,h)
    t.show()
    wait(120)
    return t
def children():
    return {int(p) for p in Path('/proc/self/task/'+str(os.getpid())+'/children').read_text().split()}
def until(condition):
    for i in range(90):
        if condition():return
        wait(30)
    raise AssertionError(condition)
def type_in(term, text):
    d = term.session.active_display()
    term.setFocus()
    assert d.hasFocus()
    QTest.keyClicks(d, text)
    QTest.keyClick(d, Qt.Key.Key_Return)
def snap(w,name):
    if '--pictures' in sys.argv:w.grab().save(str(here/(name+'.png')))
with patch('terminal_native._bridge') as bridge:
    for dev,live in [(False, '0'),(True,'1')]:
        os.environ['ION_LIVE'] = live
        with patch.object(backend,'DEV',dev):
            t=tile()
            assert not t.body.back.isVisible()
            assert t.body.library.isVisible()
            assert t.body.rows.count()==8
            t.body.external()
            t.deleteLater()
            wait(70)
    assert not bridge.called and not children()
print('PASS preview and --test preserve all saved command tools and never open a shell')
with patch('terminal_native._bridge', side_effect=OSError('Unavailable')):
    t=tile()
    assert t.body.library.isVisible() and t.body.back.isVisible() and not children()
print('PASS missing plugin offers safe library fallback, retry and external terminal')
x=t.body
x.back.click();wait(150)
assert len(children())==1
assert x.session.running and x.session.active_display().isVisible()
assert x.actions.parentWidget() == t.head and x.actions.isVisible()
assert x.session.active_display().width()>375
assert x.session.active_display().height()>123
snap(t,'widget')
view=x.session.active_display().grab().toImage()
assert view.pixelColor(view.width()//2, view.height()-10).name()=='#302643'
type_in(x,'echo glass > test')
until(lambda:Path('test').exists())
assert Path('test').read_text()=='glass\n'
print('PASS embedded Konsole starts, uses Glass colors and responds to input')
t.resize(264,163);wait(135)
assert x.session.active_display().width()>200 and x.session.active_display().height()>65
snap(t,'small')
t.resize(445,216);wait(100)
x.actions.click()
wait(80)
menu=app.activePopupWidget()
assert menu
a=next(a for a in menu.actions() if a.text()=='Saved commands')
menu.close();a.trigger();wait(80)
assert x.search.hasFocus() and x.library.isVisible() and x.session.running
snap(t,'library')
x.edit(True);wait(75)
dialog=next(w for w in x.findChildren(QDialog) if w.isVisible())
dialog.findChild(QLineEdit).setText('Example')
command='echo example > sample'
dialog.findChild(QPlainTextEdit).setPlainText(command)
next(b for b in dialog.findChildren(QPushButton) if b.text()=='Save').click()
wait(85)
assert x.rows.count()==9
host.area.activateWindow();wait(50)
x.action.click()
assert app.clipboard().text()==command
assert not Path('sample').exists()
x.back.click();wait(80)
assert not Path('sample').exists() and x.session.active_display().hasFocus()
d=x.session.active_display()
QTest.keyClick(d,Qt.Key.Key_V,Qt.KeyboardModifier.ControlModifier|Qt.KeyboardModifier.ShiftModifier)
wait(100)
assert not Path('sample').exists()
QTest.keyClick(d,Qt.Key.Key_Return)
until(lambda:Path('sample').exists())
assert Path('sample').read_text()=='example\n'
print('PASS shell survives compact resize and library view, saving or copying never executed a command, Ctrl+Shift+V waited for Enter')
t2=tile(320,200); t2.move(495,0)
y=t2.body
assert len(children())==2 and y.rows.count()==9
type_in(y,'echo second > other')
until(lambda:Path('other').exists())
t.hide();wait(50);t.show();wait(70)
assert len(children())==2
type_in(x,'exit')
until(lambda:len(children())==1 and x.library.isVisible())
assert not x.session.running and y.session.running
x.back.click();wait(130)
assert len(children())==2
type_in(x,'echo fresh > restarted')
until(lambda:Path('restarted').exists())
assert Path('restarted').read_text()=='fresh\n'
print('PASS independent duplicate tiles, hide and restore, shell exit and restart')
host.area.deleteLater()
until(lambda:not children())
print('PASS tile teardown left no shell processes')
from desktop import Desktop
api = Api(home)
api.data.update(board=['Terminal','Terminal#2'],motion=False)
with patch.object(backend,'DEV',True), patch.dict(os.environ,{'ION_LIVE':'0'}):
    desktop=Desktop(api)
    desktop.resize(1080,650)
    desktop.show()
    desktop.activateWindow()
    wait(70)
    assert not children()
    x=desktop.tiles['Terminal'].body
    y=desktop.tiles['Terminal#2'].body
    with patch.object(backend,'DEV',False), patch.dict(os.environ,{'ION_LIVE':'1'}):
        x.open_shell()
        y.open_shell()
    wait(130)
    assert len(children())==2
    desktop.switch_to('Terminal')
    wait(50)
    d=x.session.active_display()
    assert d.hasFocus() and desktop.current=='Terminal'
    ctrl=Qt.KeyboardModifier.ControlModifier
    from PyQt6.QtGui import QKeyEvent
    from PyQt6.QtCore import QEvent
    app.sendEvent(d,QKeyEvent(QEvent.Type.KeyPress,Qt.Key.Key_K,ctrl,chr(11)));wait(60)
    assert d.hasFocus() and not desktop.panel and not desktop.center.isVisible()
    desktop.full='Terminal';desktop.arrange()
    QTest.keyClick(d,Qt.Key.Key_Escape)
    assert desktop.full=='Terminal'
    QTest.keyClick(d,Qt.Key.Key_Tab,ctrl);wait(65)
    assert desktop.current==desktop.full=='Terminal#2' and y.session.active_display().hasFocus()
    QTest.keyClick(y.session.active_display(),Qt.Key.Key_Backtab,ctrl|Qt.KeyboardModifier.ShiftModifier)
    wait(60)
    assert desktop.current==desktop.full=='Terminal' and d.hasFocus()
    app.sendEvent(d,QKeyEvent(QEvent.Type.KeyPress,Qt.Key.Key_C,ctrl,chr(3)));wait(65)
    type_in(x,'echo switched > switch')
    until(lambda:Path('switch').exists())
    assert Path('switch').read_text()=='switched\n'
    print('PASS desktop shortcuts. Ctrl+K and Escape reach the shell. Ctrl+Tab and Ctrl+Shift+Tab change tiles and transfer typing focus')
    desktop.deleteLater()
    until(lambda:not children())
