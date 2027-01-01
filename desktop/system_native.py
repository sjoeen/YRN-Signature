"""Kubuntu services for Ion. Blocking operations run on Api worker threads."""
import os
import re
import subprocess
import threading
import time
from pathlib import Path

import dbus

PROPS = 'org.freedesktop.DBus.Properties'
LIGHT = 'org.kde.ScreenBrightness'
KWIN = 'org.kde.KWin'
BLUE = 'org.bluez'
NM = 'org.freedesktop.NetworkManager'
RUNNER = 'org.kde.krunner1'
TRAY = 'org.kde.StatusNotifierWatcher'
ITEM = 'org.kde.StatusNotifierItem'
DBMENU = 'com.canonical.dbusmenu'
PROFILE = ('power-saver','balanced','performance')


def command(*args, timeout=3):
    proc = subprocess.run(args, env={**os.environ,'LC_ALL':'C'}, timeout=timeout,
                          text=True, capture_output=True, stdin=subprocess.DEVNULL)
    if proc.returncode:
        raise ValueError(proc.stderr.strip()[:135] or 'Device unavailable')
    return proc.stdout.strip()


def method(bus, service, path, interface, name, *args, timeout=1.6):
    obj = bus.get_object(service, path, introspect=False)
    return obj.get_dbus_method(name, interface)(*args, timeout=timeout, byte_arrays=True)


def props(bus, service, path, interface):
    return method(bus,service,path,PROPS,'GetAll',interface)


def soft(fn, *args, default=None):
    try:
        return fn(*args)
    except (OSError, ValueError, IndexError, KeyError, dbus.DBusException, subprocess.TimeoutExpired):
        return default


def charge():
    for battery in sorted(Path('/sys/class/power_supply').glob('BAT*')):
        if (battery/'capacity').is_file():
            return int((battery/'capacity').read_text()), (battery/'status').read_text().strip()


def audio(device):
    raw = command('wpctl','get-volume','@DEFAULT_AUDIO_'+device+'@')
    return round(float(raw.split()[1])*100), '[MUTED]' in raw


def outputs():
    import json
    current = command('pactl','get-default-sink')
    items = json.loads(command('pactl','--format=json','list','sinks'))
    return [(s['name'],s['description'],s['name']==current) for s in items]


def display(bus):
    root='/org/kde/ScreenBrightness'
    names=method(bus,LIGHT,root,PROPS,'Get',LIGHT,'DisplaysDBusNames')
    for name in names:
        path=root+'/'+name
        # A docked display can vanish between enumeration and GetAll.
        d=soft(props,bus,LIGHT,path,LIGHT+'.Display')
        if d and d.get('IsInternal') and d.get('MaxBrightness',0)>0 and 'Brightness' in d:
            return path,int(d['MaxBrightness']),round(100*d['Brightness']/d['MaxBrightness'])
    raise ValueError('Built-in screen unavailable')


# Night Light belongs to KWin. Updating the ordinary compositor settings alone
# does not trigger its KConfig watcher on Plasma 6.7.
_NIGHT = KWIN + '.NightLight'
_NIGHT_PATH = '/org/kde/KWin/NightLight'
_NIGHT_CONFIG = ('--file','kwinrc','--group','NightColor')
_NIGHT_LOCK = threading.Lock()
_LIGHT_LOCK = threading.Lock()
_SUPPRESS_INDICATOR = 1


def night_status(bus):
    state=props(bus,KWIN,_NIGHT_PATH,_NIGHT)
    return {'available':bool(state['available']), 'enabled':bool(state['enabled']),
            'running':bool(state['running']), 'inhibited':bool(state['inhibited']),
            'manual':int(state['mode'])==0, 'current':int(state['currentTemperature']),
            'target':int(state['targetTemperature'])}


def _night_key(key):
    return command('kreadconfig6',*_NIGHT_CONFIG,'--key',key)


def _night_write(key,value):
    args=('kwriteconfig6','--notify',*_NIGHT_CONFIG,'--key',key)
    if value:command(*args,value)
    else:command(*args,'--delete')


def night_kelvin(strength):
    """Keep every original slider position and extend the warm end to 1000 K."""
    if type(strength) is not int or not 1 <= strength <= 100:
        raise ValueError('Choose a red light strength from 1 to 100.')
    return 6500 - 75 * strength if strength <= 60 else 2000 - 25 * (strength - 60)


def night_strength(kelvin):
    value = (6500 - kelvin) / 75 if kelvin >= 2000 else 60 + (2000 - kelvin) / 25
    return max(1, min(100, round(value)))


def set_night(bus,value):
    """Commit only the requested Night Light keys, then verify the compositor."""
    if not isinstance(value,dict) or type(value.get('enabled')) is not bool:
        raise ValueError('Choose a red light setting.')
    enabled=value['enabled']
    kelvin=night_kelvin(value.get('strength'))
    with _NIGHT_LOCK:
        state=night_status(bus)
        if not state['available']:raise ValueError('Night Light is unavailable on this screen.')
        wanted={'NightTemperature':str(kelvin),'Mode':'Constant','Active':'true'} if enabled else {'Active':'false'}
        old={key:_night_key(key) for key in wanted}
        changed=[]
        try:
            for key,target in wanted.items():
                if old[key]!=target:
                    changed.append(key)
                    _night_write(key,target)
            # KDE transitions over several seconds. Check the actual target,
            # not an intermediate temperature being applied to the screen.
            for _ in range(30):
                state=night_status(bus)
                if state['enabled']==enabled and (not enabled or
                        (state['manual'] and (state['inhibited'] or
                         (state['running'] and state['target']==kelvin)))):
                    return state
                time.sleep(.05)
            raise ValueError('KDE did not confirm the new Night Light setting.')
        except Exception as exc:
            # Never overwrite edits made by a concurrent system settings window.
            failed=False
            for key in reversed(changed):
                try:
                    if _night_key(key)==wanted[key]:_night_write(key,old[key])
                except (OSError,ValueError,subprocess.TimeoutExpired):
                    failed=True
            if failed:
                raise ValueError('Check Night Light in KDE. Could not restore all settings.') from exc
            raise


def set_brightness(bus,value):
    # Serialize hardware updates and tell PowerDevil not to draw a second OSD.
    with _LIGHT_LOCK:
        path,maximum,_=display(bus)
        level=max(1,round(maximum*max(2,min(100,int(value)))/100))
        return method(bus,LIGHT,path,LIGHT+'.Display','SetBrightness',
                      dbus.Int32(level),dbus.UInt32(_SUPPRESS_INDICATOR))


def network(bus, details):
    d=props(bus,NM,'/org/freedesktop/NetworkManager',NM)
    active=NM+'.Connection.Active'
    ids=[]
    for path in d['ActiveConnections']:
        info=soft(props,bus,NM,path,active)
        if not info:continue
        if info['Type']=='802-11-wireless':
            ids.append((str(info['Uuid']),str(info['Id'])))
    saved=[]
    if details:
        # Only read names and IDs. NetworkManager manages all credentials.
        for line in command('nmcli','-t','--escape','no','-f','uuid,type,name','connection','show').splitlines():
            if line.count(':')<2:continue
            uid,kind,name=line.split(':',2)
            if kind=='802-11-wireless':
                saved.append((uid,name,any(uid==u for u,n in ids)))
    return (bool(d['WirelessEnabled']),ids[0][1] if ids else '',saved,bool(d['WirelessHardwareEnabled']))


def nearby(bus,saved):
    """List cached access points. Never request or handle network credentials."""
    root='/org/freedesktop/NetworkManager'
    current={name for _,name,_ in saved}
    devices=method(bus,NM,root,NM,'GetDevices')
    names={}
    for device in devices:
        kind=method(bus,NM,device,PROPS,'Get',NM+'.Device','DeviceType')
        if kind!=2:continue
        for ap in method(bus,NM,device,NM+'.Device.Wireless','GetAllAccessPoints'):
            d=soft(props,bus,NM,ap,NM+'.AccessPoint')
            if not d:continue
            name=bytes(d['Ssid']).decode('utf8','replace').strip()
            if not name or name in current:continue
            strength=int(d['Strength'])
            protected=bool(d['Flags'] & 1 or d['RsnFlags'] or d['WpaFlags'])
            if name not in names or names[name][0]<strength:
                names[name]=(strength,protected,(str(device),str(ap)))
    return sorted([(uid,name,pct,protected) for name,(pct,protected,uid) in names.items()],key=lambda t:-t[2])


def bluetooth(bus):
    data=method(bus,BLUE,'/','org.freedesktop.DBus.ObjectManager','GetManagedObjects')
    path,adapter=next(((p,i[BLUE+'.Adapter1']) for p,i in data.items() if BLUE+'.Adapter1' in i),(None,None))
    if not adapter:
        raise ValueError('Bluetooth adapter unavailable')
    devices=[]
    for p,fields in data.items():
        d=fields.get(BLUE+'.Device1')
        if d and d.get('Adapter')==path and d.get('Paired'):
            devices.append((str(p),str(d.get('Alias','Device')),bool(d.get('Connected'))))
    return str(path),bool(adapter['Powered']),devices


def tray_items(bus):
    entries=method(bus,TRAY,'/StatusNotifierWatcher',PROPS,'Get',TRAY,'RegisteredStatusNotifierItems')
    items=[]
    for entry in entries[:32]:
        service,_,path=entry.partition('/')
        path='/'+path if path else '/StatusNotifierItem'
        d=soft(props,bus,service,path,ITEM)
        if not d:
            continue
        title=d.get('Title') or d.get('Id') or service
        menu=str(d.get('Menu',''))
        if menu in ('/','/NO_DBUSMENU'): menu=''
        items.append(((str(service),path,menu),str(title),str(d.get('IconName','')),
                      bool(d.get('ItemIsMenu',False)), d.get('IconPixmap',[])))
    return items


def tray_menu(bus,target):
    service,path,menu=target
    soft(method,bus,service,menu,DBMENU,'AboutToShow',dbus.Int32(0))
    fields=dbus.Array(['label','enabled','visible','type','toggle-state'],signature='s')
    _,tree=method(bus,service,menu,DBMENU,'GetLayout',dbus.Int32(0),dbus.Int32(4),fields)
    return tree[2]


def windows(bus):
    matches=method(bus,KWIN,'/WindowsRunner',RUNNER,'Match','')
    items=[];seen=set()
    for key,title,icon,kind,score,extra in matches:
        if not key.startswith('0_') or key in seen or not title or title in ('Desktop controls','Ion controls'):
            continue
        seen.add(key)
        items.append((str(key),str(title),str(extra.get('subtext','')),str(icon)))
    pages=props(bus,KWIN,'/VirtualDesktopManager',KWIN+'.VirtualDesktopManager')
    return items,[(str(uid),str(name),uid==pages['current']) for idx,uid,name in pages['desktops']]


def applications():
    from gi.repository import Gio
    return sorted([(app.get_id(),app.get_display_name(),app.get_icon().to_string() if app.get_icon() else '')
                   for app in Gio.AppInfo.get_all() if app.should_show() and app.get_id()
                   and app.get_id()!='ion-workspace.desktop'],key=lambda a:(a[1].casefold(),a[0]))


def settings_status(page):
    """Read only the services shown on this settings page."""
    from device_settings import EXTRA,read
    if page in EXTRA:return read(page)
    if page=='Storage':
        import shutil
        return dict(space=shutil.disk_usage(Path.home()))
    if page=='Sound':
        return dict(volume=soft(audio,'SINK'),mic=soft(audio,'SOURCE'),outputs=soft(outputs,default=[]))
    if page=='Microphone':return dict(mic=soft(audio,'SOURCE'))
    if page=='Power & battery':
        listing=soft(command,'powerprofilesctl','list',default='')
        modes=re.findall(r'^\s*\*?\s*([a-z-]+):\s*$',listing,re.M)
        return dict(battery=soft(charge),profile=soft(command,'powerprofilesctl','get'),
                    modes=[name for name in PROFILE if name in modes])
    if page not in ('Display','Wi-Fi','Bluetooth'):
        raise ValueError('Unknown device page.')
    bus=(dbus.SessionBus if page=='Display' else dbus.SystemBus)(private=True)
    try:
        if page=='Display':return dict(light=soft(display,bus))
        if page=='Wi-Fi':return dict(wifi=soft(network,bus,True))
        return dict(bt=soft(bluetooth,bus))
    finally:
        bus.close()


def snapshot(page):
    if page.startswith('settings/'):return settings_status(page.partition('/')[2])
    session=dbus.SessionBus(private=True)
    system=None
    try:
        if page=='night':return night_status(session)
        if page=='windows':
            return windows(session)
        result={'battery':soft(charge)}
        system=soft(lambda:dbus.SystemBus(private=True))
        result['wifi']=soft(network,system,page=='devices') if system else None
        if page=='rail':
            return result
        result['bt']=soft(bluetooth,system) if system else None
        if page=='devices':
            result['outputs']=soft(outputs,default=[])
            if system and result['wifi'] and result['wifi'][0]:
                result['nearby']=soft(nearby,system,result['wifi'][2],default=[])
            return result
        result.update(volume=soft(audio,'SINK'), mic=soft(audio,'SOURCE'), light=soft(display,session),
                      profile=soft(command,'powerprofilesctl','get'), tray=soft(tray_items,session,default=[]))
        from backend import desktop_music
        result['music']=soft(desktop_music,default={})
        return result
    finally:
        if system is not None:system.close()
        session.close()


def act(action,value=None):
    if action.startswith('pointer/'):
        from device_settings import update
        return update(action[8:],value)
    if action=='volume':
        return command('wpctl','set-volume','@DEFAULT_AUDIO_SINK@',str(max(0,min(100,int(value))))+'%')
    if action in ('mute','mic'):
        mode=('1' if value else '0') if type(value) is bool else 'toggle'
        return command('wpctl','set-mute','@DEFAULT_AUDIO_'+('SINK' if action=='mute' else 'SOURCE')+'@',mode)
    if action=='output' and any(value==s[0] for s in outputs()):
        return command('pactl','set-default-sink',value)
    if action=='wifi':
        return command('nmcli','radio','wifi','on' if value else 'off')
    if action=='connect' and re.fullmatch('[a-fA-F0-9-]{36}',value):
        return command('nmcli','--wait','15','connection','up','uuid',value,timeout=18)
    if action=='profile' and value in PROFILE:
        return command('powerprofilesctl','set',value)
    if action=='browser':
        from gi.repository import Gio
        app=Gio.AppInfo.get_default_for_uri_scheme('https')
        if not app:raise ValueError('Choose a default browser first')
        return app.launch([],None)
    if action=='launch':
        from gi.repository import Gio
        try:
            entry=Gio.DesktopAppInfo.new(value)
        except TypeError:
            # PyGObject raises on a NULL result if the launcher was removed.
            entry=None
        if not entry or not entry.should_show():
            raise ValueError('App is no longer available')
        return entry.launch([],None)
    bus=(dbus.SystemBus if action in ('bt','pair','suspend','join') else dbus.SessionBus)(private=True)
    try:
        if action=='light':return set_brightness(bus,value)
        if action=='night':return set_night(bus,value)
        if action=='join':
            (device,ap),name=value
            if not any(uid==(device,ap) and ssid==name for uid,ssid,_,_ in nearby(bus,[])):
                raise ValueError('Network out of range. Refresh the list and try again.')
            # Let NetworkManager and its existing KDE secrets agent handle authentication.
            return method(bus,NM,'/org/freedesktop/NetworkManager',NM,'AddAndActivateConnection',
                          dbus.Dictionary({},signature='sa{sv}'),dbus.ObjectPath(device),dbus.ObjectPath(ap),timeout=25)
        if action=='bt':
            path,_,_=bluetooth(bus)
            return method(bus,BLUE,path,PROPS,'Set',BLUE+'.Adapter1','Powered',dbus.Boolean(value,variant_level=1))
        if action=='pair':
            for path,_,connected in bluetooth(bus)[2]:
                if path==value:
                    return method(bus,BLUE,path,BLUE+'.Device1','Disconnect' if connected else 'Connect',timeout=20)
        if action=='activate':
            return method(bus,KWIN,'/WindowsRunner',RUNNER,'Run',value,'')
        if action=='desktop':
            return method(bus,KWIN,'/VirtualDesktopManager',PROPS,'Set',KWIN+'.VirtualDesktopManager','current',dbus.String(value,variant_level=1))
        if action in ('overview','peek','dnd'):
            group,key={'overview':('kwin','Overview'),'peek':('kwin','Show Desktop'),
                       'dnd':('plasmashell','toggle do not disturb')}[action]
            return method(bus,'org.kde.kglobalaccel','/component/'+group,'org.kde.kglobalaccel.Component','invokeShortcut',key)
        if action=='clipboard':
            return method(bus,'org.kde.klipper','/klipper','org.kde.klipper.klipper','showKlipperPopupMenu')
        if action=='lock':
            return method(bus,'org.freedesktop.ScreenSaver','/ScreenSaver','org.freedesktop.ScreenSaver','Lock')
        if action=='suspend':
            return method(bus,'org.freedesktop.login1','/org/freedesktop/login1','org.freedesktop.login1.Manager','Suspend',dbus.Boolean(True))
        if action in ('restart','shutdown','logout') and value=='confirmed':
            command_name={'restart':'logoutAndReboot','shutdown':'logoutAndShutdown','logout':'logout'}[action]
            return method(bus,'org.kde.Shutdown','/Shutdown','org.kde.Shutdown',command_name)
        if action=='power':
            return method(bus,'org.kde.LogoutPrompt','/LogoutPrompt','org.kde.LogoutPrompt','promptAll')
        if action=='menu':
            return tray_menu(bus,value)
        if action=='menuClick':
            (service,path,menu),idx=value
            return method(bus,service,menu,DBMENU,'Event',dbus.Int32(idx),'clicked',
                          dbus.Int32(0,variant_level=1),dbus.UInt32(0))
        if action=='tray':
            (service,path,menu),x,y=value
            return method(bus,service,path,ITEM,'Activate',dbus.Int32(x),dbus.Int32(y))
        raise ValueError('This device or action is no longer available.')
    finally:
        bus.close()
