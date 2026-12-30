"""Isolated Settings integration tests. Run via bash tests/settings/run.sh."""
from pathlib import Path
import os,sys
from types import SimpleNamespace as Obj
from unittest.mock import Mock,patch
home=Path.home();base=Path(__file__).parent.resolve()
assert home.parent==base
assert os.getenv('QT_QPA_PLATFORM')=='offscreen' and os.getenv('DBUS_SESSION_BUS_ADDRESS')=='unix:path=/nonexistent'
sys.path.insert(0,str(Path('desktop').resolve()))
from common import *
import preferences as pf
from tools_native import Performance
from PyQt6.QtTest import QTest
assert backend.DEV
raw=(home/'list').read_text()
available={row.split()[0] for row in raw.splitlines() if row.startswith('kcm')}
assert available and {'kcm_kscreen','kcm_pulseaudio','kcm_networkmanagement','kcm_sddm','kcm_powerdevilprofilesconfig'} <= available
topics=sum(REG['settings'].values(),[])
assert len(set(topics))==len(topics)
known={'systemsettings','plasma-discover','kdf','filelight','kwriteconfig6','qdbus6','wpctl','pactl','nmcli','bluetoothctl','powerprofilesctl','brightnessctl'}
tools={tool: bool(backend.binary(tool)) for tool in sorted(known)}
print(len(available),'KDE modules in isolated environment.',len(topics),'native destinations.')
routes={}
with patch.object(backend,'DEV',False),patch.object(backend,'run',return_value=raw) as run,patch.object(backend,'launch') as launch:
 for topic in topics:
    run.reset_mock(); launch.reset_mock()
    try: result=backend.system_settings(topic)
    except ValueError as e:
        assert topic in {'Camera','Location','Online accounts'},(topic,str(e))
        assert 'permissions' in str(e) or 'kaccounts' in str(e)
        assert not launch.called
        routes[topic]='Explains unavailable permission or component'
        continue
    if topic=='Storage' and not launch.called:
        assert result.startswith('Home storage') and 'GiB free' in result
        routes[topic]='Home filesystem usage'
        continue
    assert launch.call_count==1
    exe,*args=launch.call_args.args
    exe=Path(exe)
    assert exe.is_file() and os.access(exe,os.X_OK)
    if exe.name=='plasma-discover':
        assert args==['--mode',{'Installed apps':'installed','Software updates':'update'}[topic]]
    elif topic=='Storage':assert exe.name in ('kdf','filelight')
    else:
        assert exe.name.startswith('systemsettings') and len(args)==1
        module=args[0]
        assert module in available or ('Exec=systemsettings '+module) in Path('/usr/share/applications/'+module+'.desktop').read_text()
        assert run.call_args.args==(str(exe),'--list')
        assert module in backend.KDE_MODULES[topic]
    routes[topic]=' '.join([exe.name,*args])
 launch.reset_mock()
 for bad in ['Bogus','', 'Sound --help','Display\n']:
    try:backend.system_settings(bad)
    except ValueError:pass
    else:raise AssertionError(bad)
 assert not launch.called
 run.return_value='kcm_mouse - ✓\nkcm_pulseaudio - Eksempel\n'
 backend.system_settings('Microphone')
 assert launch.call_args.args[1:] == ('kcm_pulseaudio',)
 launch.reset_mock()
 for error in (ValueError(),OSError(),backend.sp.TimeoutExpired('x',1)):
    run.side_effect=error
    try:backend.system_settings('Bluetooth')
    except ValueError:pass
    else:raise AssertionError('silent generic fallback')
    assert not launch.called
 run.side_effect=None;run.return_value='kcm_print_manager - legacy\nkcm_kaccounts - Accounts'
 for topic,target in [('Printers','kcm_print_manager'),('Online accounts','kcm_kaccounts')]:
    backend.system_settings(topic)
    assert launch.call_args.args[1:]==(target,)
print('Native dispatch and failure paths checked with all launches mocked.')
app=QApplication([])
api=Api(home);api.data={'motion':False,'board':[]}
host=Mock(railHidden=False,free=False,settings_key='',tiles={},current='')
api.host=host
perf=Performance('Performance',api)
host.tiles['Performance#2']=Obj(body=perf)
def opened(name):
    host.current='Performance#2' if name=='Performance' else name
host.open.side_effect=opened
def fake_rpc(method,args,callback=None):
    if method=='appStatus':callback({},'')
    elif method=='systemSettings':
        t=args['topic']; assert t in topics
        callback('Home storage · Preview' if t=='Storage' else 'Opening','Unavailable here' if t in ('Camera','Location','Online accounts') else '')
    else:raise AssertionError(method)
api.rpc=Mock(side_effect=fake_rpc)
def pump():
    app.processEvents();app.sendPostedEvents(None,QEvent.Type.DeferredDelete)
def by_name(controls,name):
    return next(b for b in controls if b.accessibleName()==name)
def controls(cls):
    return prefs.area.widget().findChildren(cls)
prefs=pf.Preferences('Home',api);prefs.resize(900,660);prefs.show();pump()
def page(name):
    prefs.navigate(name);pump()
    assert prefs.current==name and prefs.heading.text()==name
def jump(name):
    by_name(prefs.resultButtons,name).click();pump()
def test_switch(c):
    key=c.accessibleName()
    before=c.isChecked()
    if key=='Red light':
        assert not c.isEnabled()
        slider=by_name(controls(QSlider),'Red light strength')
        assert not slider.isEnabled() and (slider.minimum(),slider.maximum())==(1,60)
        return
    changes=[]
    api.changed.connect(changes.append)
    c.click()
    assert c.isChecked()!=before and (changes or key=='Free layout'),key
    if key=='Free layout':host.set_free.assert_called_with(not before)
    if key=='Do not disturb':assert api.get('dnd')==c.isChecked()
    if key=='Show previews':host.update_alerts.assert_called()
    c.click()
    assert c.isChecked()==before
    api.changed.disconnect(changes.append)
def test_combo(c):
    assert c.count()>1
    i=c.currentIndex()
    changes=[]
    api.changed.connect(changes.append)
    for new in range(c.count()):
        if new==c.currentIndex():continue
        changes.clear();c.setCurrentIndex(new)
        assert changes,(c.accessibleName(),c.currentText(),new)
    c.setCurrentIndex(i)
    api.changed.disconnect(changes.append)
pages=pf.CATEGORIES+pf.WIDGETS+list(pf.INBOX)
records=[];linked=set()
for name in pages:
    page(name)
    toggles=controls(pf.Switch);choices=controls(QComboBox)
    for c in toggles:test_switch(c)
    for c in choices:test_combo(c)
    links=[(b.accessibleName(),b.system) for b in prefs.resultButtons]
    records.append((name,len(toggles),len(choices),len(links)))
    for title,system in links:
        page(name);host.reset_mock();api.rpc.reset_mock()
        jump(title)
        if system:
            linked.add(title)
            assert api.rpc.call_args.args[:2]==('systemSettings',{'topic':title})
            if title in ('Camera','Location','Online accounts','Storage'):host.toast.assert_called_once()
        elif title=='App switches and startup':
            host.open.assert_called_once_with('Performance')
            assert perf.page.currentText()=='Applications' and perf.pages.currentIndex()==1
            assert api.rpc.call_args.args[:2]==('appStatus',{})
        elif title.startswith('Open '):host.open.assert_called_once_with(name)
        elif title in ('Desktop layouts','Keyboard shortcuts','Edit sidebar pins','Notification center','Balance tiles','Hide sidebar'):
            getattr(host,{'Desktop layouts':'layouts','Keyboard shortcuts':'shortcut_panel','Edit sidebar pins':'edit_pins','Notification center':'show_alerts','Balance tiles':'balance','Hide sidebar':'toggle_rail'}[title]).assert_called_once()
        elif title.startswith(('Desktop controls','Sound, brightness')):
            host.center.open_page.assert_called_once()
        elif title=='Replay animation':assert prefs.current=='Accessibility'
        elif title=='Restore list order':assert api.get('native.tools.Terminal.order')==[]
        else:
            target={'Background and layout':'Personalization','Customize widgets':'Widgets','All widgets':'Widgets','Recent sites and shortcuts':'Browser','Start of the week':'Calendar'}.get(title,title.split('    ·')[0])
            assert prefs.current==target,(name,title,prefs.current,target)
assert linked==set(topics),set(topics)-linked
print('Pages',len(records),'switches',sum(r[1] for r in records),'selectors',sum(r[2] for r in records),'links',sum(r[3] for r in records))
# Real category buttons, compact dropdown, search results and keyboard navigation.
prefs.resize(910,620);pump()
for idx,category in enumerate(pf.CATEGORIES):
    prefs.buttons[category].click();pump()
    assert prefs.current==category and prefs.small.currentIndex()==idx
for topic in topics:
    prefs.searchChanged(topic);pump()
    button=next(b for b in prefs.resultButtons if b.system and b.accessibleName()==topic)
    button.click()
    assert api.rpc.call_args.args[:2]==('systemSettings',{'topic':topic})
for query,target in [('night','System'),('shortcuts','Browser'),('repo','GitHub'),('animation','Accessibility'),('Battery','Performance')]:
    prefs.searchChanged(query);pump()
    assert any(b.accessibleName()==target for b in prefs.resultButtons),(query,target)
prefs.resize(395,525);pump()
assert prefs.small.isVisible() and not prefs.rail.isVisible()
for idx,name in enumerate(pf.CATEGORIES):
    prefs.small.activated.emit(idx);pump()
    assert prefs.current==name
prefs.smallSearch.setFocus()
prefs.searchChanged('xxxyyy-nothing');pump()
assert not prefs.resultButtons
QTest.keyClick(prefs.smallSearch, Qt.Key.Key_Escape);pump()
assert not prefs.query
prefs.searchChanged('Browser');pump()
QTest.keyClick(prefs.smallSearch, Qt.Key.Key_Return);pump()
assert prefs.current=='Browser' and not prefs.query
prefs.back();pump();assert prefs.current==pf.CATEGORIES[-1]
prefs.resize(900,650);pump()
# An error delivered after leaving its page should not interrupt another page.
page('Privacy & security');jump('Camera')
cb=api.rpc.call_args.args[2]
host.toast.reset_mock()
page('Widgets');cb(None,'late');host.toast.assert_not_called()
# Check per-instance actions in duplicated widgets target their origin only.
for name in ('Terminal','Packages','Downloads','Files'):
    body=Mock(changed=False,order_key='order.example')
    other=Mock(changed=False,order_key='order.other')
    host.settings_key=name+'#3';host.tiles[host.settings_key]=Obj(body=body);host.tiles[name]=Obj(body=other)
    page(name)
    if name=='Terminal':jump('New command');body.edit.assert_called_once_with(True)
    if name=='Packages':by_name(controls(pf.Switch),'Changes only').click();body.toggle.assert_called_once()
    if name in ('Terminal','Packages'):
        jump('Restore list order')
        body.draw.assert_called_once()
        assert api.get('native.tools.'+name+'.order.example')==[]
    else:
        by_name(controls(QComboBox),'Sort by').setCurrentText('Size');body.sort_by.assert_called_once_with('Size')
    assert not other.method_calls
    del host.tiles[name];del host.tiles[host.settings_key]
# GitHub path restrictions include symlinks to locations outside the test home.
page('GitHub')
folder,editor=controls(QLineEdit)
(home/'external').symlink_to(base,target_is_directory=True)
(home/'example.txt').touch()
for value in ['../bad','/etc','~/../bad','~/external','~/example.txt','relative','']:
    folder.setText(value);folder.editingFinished.emit()
    assert folder.text()=='~/Projects' and api.get('native.tools.GitHub.base') is None,value
folder.setText('~/Projects/work');folder.editingFinished.emit()
assert api.get('native.tools.GitHub.base')=='~/Projects/work'
for value in ['bad; rm','x y','/bad','../../bad','-x']:
    editor.setText(value);editor.editingFinished.emit()
    assert editor.text()=='code'
editor.setText('editor-1');editor.editingFinished.emit()
assert api.get('native.tools.GitHub.editor')=='editor-1'
# Browser URL validation, shortcut editing, deletion, undo and reorder.
api.set('Browser',{'browser':'Built-in tabs','sites':[['Example','example.org'],['Second','example.com']]})
page('Browser')
title,link=prefs.siteRows[0]
for value in ('','file:///etc/passwd','javascript:alert(1)','https://foo bar','ftp://example.com','https://name:pass@example.org','https://localhost:xyz','https://[broken'):
    link.setText(value);link.textEdited.emit(value)
    assert api.get('Browser')['sites'][0][1]=='example.org',value
link.setText('https://example.net');link.textEdited.emit(link.text())
assert api.get('Browser')['sites'][0][1]=='https://example.net'
by_name(controls(QPushButton),'Move up Second').click();pump()
assert api.get('Browser')['sites'][0][0]=='Second'
by_name(controls(QPushButton),'Remove shortcut Second').click();pump()
assert len(api.get('Browser')['sites'])==1
def simple_button(label):return next(b for b in controls(QPushButton) if b.text()==label)
simple_button('Undo removal').click();pump()
assert len(api.get('Browser')['sites'])==2
simple_button('+ Add site').click();pump()
title,link=prefs.siteRows[-1]
for field,text in [(title,'Docs'),(link,'docs.example.org')]:
    field.setText(text);field.textEdited.emit(text)
assert api.get('Browser')['sites'][-1]==['Docs','docs.example.org']
with patch.object(backend,'DEV',False),patch.object(backend,'binary',side_effect=lambda *cmd:'firefox' if 'firefox' in cmd else None):
    page('Browser');chooser=by_name(controls(QComboBox),'Browser')
    for n in ['Built-in tabs','System default','Firefox','Chrome','Brave']:
        assert chooser.model().item(chooser.findText(n)).isEnabled()==(n in ['Built-in tabs','System default','Firefox'])
# Bind real switch signals to a stub RPC. All reads and writes stay in memory.
def night_rpc(method,args,cb):
    if method=='systemStatus':
        assert args['page']=='night'
        cb(dict(available=True,enabled=False,manual=True,running=False,target=5000),'')
    else:
        assert method=='systemAction' and args['action']=='night'
        v=args['value']
        cb(dict(available=True,enabled=v['enabled'],manual=True,running=True,target=6500-v['strength']*75),'')
with patch.object(backend,'DEV',False),patch.dict(os.environ,{'ION_LIVE':'1'}),patch.object(api,'rpc',side_effect=night_rpc) as fake:
    page('System')
    red=by_name(controls(pf.Switch),'Red light')
    slider=by_name(controls(QSlider),'Red light strength')
    assert red.isEnabled() and slider.isEnabled() and not red.isChecked()
    red.click();assert api.get('tint') is True
    slider.setValue(40);slider.sliderReleased.emit()
    assert api.get('strength')==40 and fake.call_args.args[1]['value']=={'enabled':True,'strength':40}
    red.click();assert api.get('tint') is False
    page('Home');assert not by_name(controls(pf.Switch),'Red light').isChecked()
    page('Widgets')
print('Search, navigation, duplicate targeting, field validation, browser shortcuts, Night Light and callback lifetime passed.')
report=['# Settings checks','','Offscreen Qt in a temporary home. Native command launches and service responses were mocked. No changes were applied to the user session.','','| Page | Switches | Selectors | Links |','|---|---:|---:|---:|']
for name,s,c,l in records:report.append(f'| {name} | {s} | {c} | {l} |')
report.extend(['','Native routing was checked against the installed module list. A module lookup cannot confirm that a live session will show the window.','','| Destination | Route |','|---|---|'])
for topic,detail in routes.items():report.append(f'| {topic} | {detail} |')
report.extend(['','| Dependency | Visible on isolated PATH |','|---|---|'])
for tool,present in tools.items():report.append(f'| {tool} | {"Yes" if present else "No"} |')
(base/'coverage.md').write_text('\n'.join(report)+'\n')
api.saver.stop()
prefs.close();perf.close()
print('PASS')
