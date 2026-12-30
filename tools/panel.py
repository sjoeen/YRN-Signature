#!/usr/bin/python3
"""Migrate only the known original Ion panel. Preserve KDE's native service applets."""
import json,os,re,tarfile,subprocess,time,sys
from pathlib import Path
import dbus

config=Path.home()/'.config'
layout='plasma-org.kde.plasma.desktop-appletsrc'
root=Path(__file__).resolve().parent
backup=root/'backups'
shell='org.kde.plasmashell'
unit='plasma-plasmashell.service'
base='[Containments][1]'
panel='[Containments][2]'
tray='[Applets][7]'
launcher='[Applets][3]'
def js(expr):
    return json.loads(subprocess.check_output(['qdbus6',shell,'/PlasmaShell','org.kde.PlasmaShell.evaluateScript',expr],text=True,timeout=8))
def status():
    return js('print(JSON.stringify([panels().map(p=>[p.id,p.location,p.hiding,p.widgetIds]),desktopById(1).widgets().map(w=>[w.id,w.type])]))')
def services():
    bus=dbus.SessionBus(private=True)
    try:
        for name in [shell,'org.freedesktop.Notifications','org.kde.klipper','org.kde.plasmanetworkmanagement']:
            if not bus.name_has_owner(name):return False
        obj=bus.get_object('org.kde.StatusNotifierWatcher','/StatusNotifierWatcher')
        return bool(obj.Get('org.kde.StatusNotifierWatcher','IsStatusNotifierHostRegistered',dbus_interface='org.freedesktop.DBus.Properties'))
    finally:bus.close()
def sections(text):
    result={}
    for part in re.split(r'(?m)(?=^\[)',text):
        if part.strip():
            key,_,body=part.partition('\n')
            result[key]=body.strip()
    return result
def check_disk(prefix):
    cfg=sections((config/layout).read_text())
    sub=prefix+tray
    for group,name in [(prefix+launcher,'kickoff'),(sub,'systemtray'),(sub+'[Applets][13]','notifications'),
                       (sub+'[Applets][16]','networkmanagement'),(sub+'[Applets][18]','volume'),
                       (sub+'[Applets][24]','bluetooth'),(sub+'[Applets][25]','battery')]:
        if 'plugin=org.kde.plasma.'+name not in cfg.get(group,'').splitlines():return False
    return True

def snapshot(label):
    save=backup/(label+'-'+time.strftime('%Y%m%d-%H%M%S')+'.tar.gz')
    with tarfile.open(save,'x:gz') as tf:
        for name in (layout,'plasmashellrc'):
            tf.add(config/name,arcname='.config/'+name)
    print('Saved',save.name,flush=True)

def restore():
    panels,widgets=status()
    if any(p[0]!=2 for p in panels):
        raise RuntimeError('New Plasma panels found. No changes made.')
    if panels and panels[0][1:3]==['bottom','none'] and check_disk(panel):return
    if any(k not in [3,7] for k,_ in widgets):
        raise RuntimeError('New Plasma desktop widgets found. No changes made.')
    snapshot('before-panel-restore')
    subprocess.run(['systemctl','--user','stop',unit],check=True)
    try:
        with tarfile.open(backup/'session-before.tar.gz') as tf:
            for name,groups in [(layout,(base,panel)),('plasmashellrc',('[PlasmaViews][Panel 2]',))]:
                path=config/name
                current=sections(path.read_text())
                original=sections(tf.extractfile('.config/'+name).read().decode())
                # Keep the current wallpaper and all unrelated applet and shell settings.
                def belongs(k):
                    if name==layout:return k==base or k.startswith((base+tray,base+launcher,panel))
                    return k.startswith(groups)
                result={k:v for k,v in current.items() if not belongs(k)}
                result.update({k:v for k,v in original.items() if belongs(k)})
                tmp=path.with_suffix('.ion-restore')
                with tmp.open('x') as f:
                    f.write('\n\n'.join(k+'\n'+v for k,v in result.items())+'\n')
                tmp.replace(path)
    finally:
        subprocess.run(['systemctl','--user','start',unit],check=True)
    time.sleep(4)
    print(status(),services())
    if not check_disk(panel):raise RuntimeError('Verify the restored layout.')

def move():
    before=status()
    if before!=[[[2,'top','autohide',[3,4,5,6,7,22,23]]],[]] or not check_disk(panel) or not services():
        raise RuntimeError('Unexpected Plasma state. No changes made.')
    snapshot('before-panel-move')
    print(js('var d=desktopById(1),p=panelById(2);d.addWidget(p.widgetById(3));d.addWidget(p.widgetById(7));print(JSON.stringify([d.widgetIds,p.widgetIds]))'))
    print(status(),services())

def remove():
    panels,widgets=status()
    if panels!=[[2,'top','autohide',[4,5,6,22,23]]] or sorted(widgets)!=[[3,'org.kde.plasma.kickoff'],[7,'org.kde.plasma.systemtray']]:
        raise RuntimeError('Service applets have not moved safely')
    if not check_disk(base) or not services():raise RuntimeError('Plasma migration still pending')
    snapshot('before-panel-removal')
    print(js('var p=panelById(2); if (p.widgetIds.join(",")==="4,5,6,22,23") p.remove();print(JSON.stringify(panels().length))'))
    time.sleep(2)
    print(status(),services())

if __name__=='__main__':
    os.umask(0o077)
    if sys.argv[1:] == ['move']:move()
    elif sys.argv[1:] == ['remove']:remove()
    elif sys.argv[1:] == ['restore']:restore()
    else:print(status(),'service health',services(),'on desktop',check_disk(base),'on panel',check_disk(panel))
