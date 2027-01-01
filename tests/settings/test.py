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
    elif method=='systemStatus' and args=={'page':'settings/Storage'}:
        callback({'space':(100*2**30,60*2**30,40*2**30)},'')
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
        assert not slider.isEnabled() and (slider.minimum(),slider.maximum())==(1,100)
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
pages=pf.CATEGORIES+pf.WIDGETS+list(pf.INBOX)+sorted(pf.LOCAL_PAGES)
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
        if title=="App switches and startup":perf.page.setCurrentIndex(0)
        jump(title)
        if system:
            topic=name if name in pf.LOCAL_PAGES else title
            linked.add(topic)
            assert api.rpc.call_args.args[:2]==('systemSettings',{'topic':topic})
            if title in ('Camera','Location','Online accounts','Storage'):host.toast.assert_called_once()
        elif title in pf.LOCAL_PAGES:
            linked.add(title)
            assert prefs.current==title and all(c.args[0]!='systemSettings' for c in api.rpc.call_args_list)
        elif title in ('Search and launch apps','Nearby networks'):
            host.center.open_page.assert_called_once_with('Apps' if title.startswith('Search') else 'Devices')
        elif title=='App switches and startup':
            host.open.assert_called_once_with('Performance')
            assert perf.page.currentText()=='Applications' and perf.pages.currentIndex()==1
            assert api.rpc.call_args.args[:2]==('appStatus',{})
        elif title.startswith('Open '):host.open.assert_called_once_with(title[5:] if name=='Storage' else name)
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
    button=next(b for b in prefs.resultButtons if b.accessibleName()==topic)
    api.rpc.reset_mock()
    button.click()
    if topic in pf.LOCAL_PAGES:
        assert not button.system and prefs.current==topic
        assert all(c.args[0]!='systemSettings' for c in api.rpc.call_args_list)
    else:assert api.rpc.call_args.args[:2]==('systemSettings',{'topic':topic})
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
assert prefs.current=='Browser' and not prefs.query and prefs.smallSearch.hasFocus()
prefs.back();pump();assert prefs.current==pf.CATEGORIES[-1]
# When navigation deletes a focused result, Tab should enter the new
# settings page. Its shortcuts must still work after leaving an editor.
for width,search in [(900,prefs.search),(395,prefs.smallSearch)]:
    prefs.resize(width,525);pump()
    assert search.hasFocus()
    QTest.keyClicks(search,'browser');pump()
    result=prefs.resultButtons[0]
    if width==900:
        QTest.keyClick(prefs.windowHandle(),Key.Key_Down);assert result.hasFocus()
        QTest.keyClick(prefs.windowHandle(),Key.Key_Return)
    else:
        host.center.return_focus=result
        QTest.mouseClick(result,Qt.MouseButton.LeftButton)
        assert host.center.return_focus is prefs.area
        host.center.return_focus=None
    pump()
    assert sip.isdeleted(result) and prefs.current=='Browser' and prefs.area.hasFocus()
    QTest.keyClick(prefs.windowHandle(),Key.Key_Tab)
    assert prefs.area.widget().isAncestorOf(app.focusWidget())
    field=prefs.siteRows[0][0];field.setFocus();pump();assert field.hasFocus()
    QTest.keySequence(prefs.windowHandle(),QKeySequence('Alt+Left'));pump()
    assert prefs.current==pf.CATEGORIES[-1] and prefs.area.hasFocus()
    QTest.keySequence(prefs.windowHandle(),QKeySequence('Ctrl+F'));pump()
    assert search.hasFocus()
# A resize behind Controls must only retarget its pending return.
host.center.return_focus=prefs.smallSearch
prefs.area.setFocus()
prefs.resize(900,650);pump()
assert prefs.area.hasFocus() and host.center.return_focus is prefs.search
host.center.return_focus=None
# An error delivered after leaving its page should not interrupt another page.
page('Accounts');jump('Users');assert prefs.current=='Users';jump('Manage local users')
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
# Qt's length limit counts UTF-16 units. A cut emoji must not poison
# autosave, and an emoji that fits should survive saving and reopening.
for count,expected in [(39,'Example'),(38,'x'*38+'🚤')]:
    title.selectAll()
    QApplication.clipboard().setText('x'*count+'🚤')
    title.paste()
    assert api.get('Browser')['sites'][0][0]==expected
    api.save()
    assert Api(home).get('Browser')['sites'][0][0]==expected
title.setText('Example');title.textEdited.emit(title.text())
for value in ('','file:///etc/passwd','javascript:alert(1)','https://foo bar','ftp://example.com','https://name:pass@example.org','https://localhost:xyz',
              'https://[broken','https://payroll..example.org','payroll..example.org',
              'tel:123','[::1]:99999/secret','https;//localhost:8443/secret','intranet:invalid/private'):
    link.setText(value);link.textEdited.emit(value)
    assert api.get('Browser')['sites'][0][1]=='example.org',value
for value in ('example.org./docs','example\u3002org/docs','example%2Eorg/docs',
              'https://[::1]:8080/docs','[2001:db8::1]/docs','https://intranet','intranet:8443/private',
              'intranet/path?key=demo','example.org/redirect?next=https://example.com'):
    link.setText(value);link.textEdited.emit(value)
    assert api.get('Browser')['sites'][0][1]==value,value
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
assert title.hasFocus()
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
        cb(dict(available=True,enabled=v['enabled'],manual=True,running=True,target=__import__('system_native').night_kelvin(v['strength'])),'')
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
# Exercise actual device widgets with simulated live responses and no bus.
def test_devices():
    import system_native as sn
    from controls import ControlCenter
    status={
        'Sound':dict(volume=(55,False),mic=(75,False),outputs=[('id1','Laptop',True),('id2','Speakers',False)]),
        'Microphone':dict(mic=(75,False)),
        'Display':dict(light=('/display',1000,60)),
        'Wi-Fi':dict(wifi=(True,'Home',[('uuid1','Home',True),('uuid2','A&B <Wi-Fi>',False)],True)),
        'Bluetooth':dict(bt=('/adapter',True,[('/key1','Keyboard',True),('/key2','Headset',False)])),
        'Power & battery':dict(battery=(66,'Discharging'),profile='balanced',modes=['power-saver','balanced']),
        'Storage':dict(space=(100*2**30,60*2**30,40*2**30)),
    }
    assert set(status)==pf.DEVICE_PAGES
    sent=[];deferred=[]
    def service(method,args,callback):
        if method=='systemStatus':
            target=args['page']
            if target=='night':callback(dict(available=False),'')
            else:callback(status[target.removeprefix('settings/')],'')
        elif method=='systemAction':
            sent.append((args['action'],args['value']))
            deferred.append(callback)
        else:raise AssertionError(method)
    def check(action,value,error=''):
        assert sent.pop(0)==(action,value)
        deferred.pop(0)(None,error);pump()
        if error and prefs.current in pf.DEVICE_PAGES:assert controls(pf.DevicePage)[0].note.text()==error
    def click(cls,name,action,value,error=''):
        b=by_name(controls(cls),name)
        assert b.isEnabled()
        b.click()
        check(action,value,error)
    def select_page(topic):
        page(topic);pump()
        assert not sent
    with patch.object(backend,'DEV',False),patch.dict(os.environ,{'ION_LIVE':'1'}),patch.object(api,'rpc',side_effect=service):
        select_page('Display')
        slider=by_name(controls(QSlider),'Brightness')
        slider.setValue(44);slider.setValue(11);slider.setValue(20)
        check('light',44);check('light',20)
        assert by_name(controls(QSlider),'Brightness').value()==60
        select_page('Sound')
        slider=by_name(controls(QSlider),'Volume')
        QTest.keyClick(slider,Qt.Key.Key_Left)
        check('volume',54)
        click(pf.Switch,'Mute output','mute',True,'Unable to mute output')
        assert not by_name(controls(pf.Switch),'Mute output').isChecked()
        click(QPushButton,'Select Speakers','output','id2')
        select_page('Microphone')
        click(pf.Switch,'Mute microphone','mic',True)
        select_page('Power & battery')
        chooser=by_name(controls(QComboBox),'Power mode')
        assert chooser.count()==2 and chooser.currentData()=='balanced'
        chooser.activated.emit(0)
        check('profile','power-saver')
        select_page('Wi-Fi')
        click(pf.Switch,'Wi-Fi','wifi',False)
        click(QPushButton,'Connect A&B <Wi-Fi>','connect','uuid2')
        select_page('Bluetooth')
        click(pf.Switch,'Bluetooth','bt',False)
        click(QPushButton,'Disconnect Keyboard','pair','/key1')
        click(QPushButton,'Connect Headset','pair','/key2')
        select_page('Storage')
        assert controls(QProgressBar)[0].value()==60
        # Slider release after the page closes must not mutate the replacement view.
        select_page('Sound')
        by_name(controls(QSlider),'Volume').setValue(18)
        page('Widgets')
        check('volume',18,'late error')
        assert prefs.current=='Widgets' and not controls(pf.DevicePage)
        status['Wi-Fi']=dict(wifi=(False,'',[],False))
        select_page('Wi-Fi')
        assert not by_name(controls(pf.Switch),'Wi-Fi').isEnabled()
        status['Bluetooth']=dict(bt=None)
        select_page('Bluetooth')
        assert not controls(pf.Switch)
        assert not deferred
        page('Widgets')
    with patch.object(sn,'command',side_effect=['* balanced:\n  Driver: foo\n  power-saver:\n','balanced']),patch.object(sn,'charge',return_value=None):
        assert sn.snapshot('settings/Power & battery')==dict(battery=None,modes=['power-saver','balanced'],profile='balanced')
    with patch.object(sn,'command') as command:
        for operation,device in [('mic','SOURCE'),('mute','SINK')]:
            for value,token in [(False,'0'),(True,'1'),(None,'toggle')]:
                sn.act(operation,value)
                command.assert_called_with('wpctl','set-mute','@DEFAULT_AUDIO_'+device+'@',token)
    center=Mock(host=host,api=api)
    for topic in ('Home','Wi-Fi','Bluetooth','Display','Power & battery','Sound'):
        host.reset_mock();api.rpc.reset_mock()
        ControlCenter.settings(center,topic)
        host.settings.assert_called_once_with(topic)
        api.rpc.assert_not_called()
    print('Settings device controls, readback, failure recovery and local routes passed.')
test_devices()
report=['# Settings checks','','Offscreen Qt in a temporary home. Native command launches and service responses were mocked. No changes were applied to the user session.','','| Page | Switches | Selectors | Links |','|---|---:|---:|---:|']
for name,s,c,l in records:report.append(f'| {name} | {s} | {c} | {l} |')
report.extend(['','The button counts reflect the preview. Device controls were tested separately with simulated live services.',
               'The last column tests the external handler independently. Some in-app pages never use that handler.',
               'A module lookup cannot confirm that a live session will show the window.','','| Destination | Opens in | External handler |','|---|---|---|'])
for topic,detail in routes.items():
    target='Workspace' if topic in pf.LOCAL_PAGES else 'System'
    report.append(f'| {topic} | {target} | {detail} |')
report.extend(['','| Dependency | Visible on isolated PATH |','|---|---|'])
for tool,present in tools.items():report.append(f'| {tool} | {"Yes" if present else "No"} |')
(base/'coverage.md').write_text('\n'.join(report)+'\n')
api.saver.stop()
prefs.close();perf.close()
print('PASS')
