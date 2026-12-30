"""Small, read-through Plasma settings pages for the desktop."""
import os
import re
import shutil
from pathlib import Path
import dbus
from system_native import command,method,props,soft,PROPS,KWIN

POINTER=KWIN+'.InputDevice'
LABELS={'naturalScroll':'Natural scrolling','leftHanded':'Left-handed buttons','tapToClick':'Tap to click'}
EXTRA={'Mouse':'Button assignments','Touchpad':'More gestures and touchpad options',
       'Keyboard':'Keyboard layouts','Typing':'Repeat delay and layouts','Printers':'Manage printers',
       'Ethernet':'Edit wired connections','VPN':'Manage VPN connections','Proxy':'Edit proxy settings',
       'Default apps':'More default applications','Users':'Manage local users',
       'Language & region':'Change language and region','Accessibility settings':'System accessibility',
       'Sign-in options':'Configure the login screen','Screen lock':'Lock screen options',
       'Software updates':'Review available updates','Online accounts':None}

def input_device(bus,page):
    for event in sorted(Path('/dev/input').glob('event*')):
        path='/org/kde/KWin/InputDevice/'+event.name
        d=soft(props,bus,KWIN,path,POINTER)
        if not d or (d.get('vendor'),d.get('product'))!=(1739,52992):continue
        if not d.get('pointer') or bool(d.get('touchpad'))!=(page=='Touchpad'):continue
        fields={k for k,cap in [('naturalScroll','supportsNaturalScroll'),('leftHanded','supportsLeftHanded'),('tapToClick','tapFingerCount')] if d.get(cap)}
        return path,d,fields
    raise ValueError('The built-in pointing device is unavailable.')

def update(key,value):
    page,field=key.split('/',1)
    if page not in ('Touchpad','Mouse') or field not in LABELS or type(value)!=bool:
        raise ValueError('Unsupported pointer change.')
    bus=dbus.SessionBus(private=True)
    try:
        path,_,fields=input_device(bus,page)
        if field not in fields:raise ValueError('Unsupported pointer feature.')
        method(bus,KWIN,path,PROPS,'Set',POINTER,field,dbus.Boolean(value))
        if bool(method(bus,KWIN,path,PROPS,'Get',POINTER,field))!=value:
            raise ValueError('The device did not apply the change.')
        return True
    finally:bus.close()

def lookup(file,group,key,default):
    return command('kreadconfig6','--file',file,'--group',group,'--key',key,'--default',default) or default

def read(page):
    rows=[];switches=[]
    def info(k,v):rows.append((k,str(v)))
    if page in ('Mouse','Touchpad'):
        bus=dbus.SessionBus(private=True)
        try:
            _,data,fields=input_device(bus,page)
            info('Built-in device',data.get('name',page))
            switches=[(v,'pointer/'+page+'/'+k,bool(data[k])) for k,v in LABELS.items() if k in fields and k in data]
        finally:bus.close()
    elif page=='Printers':
        devices=soft(command,'lpstat','-p',default='')
        rows.extend(('Printer',s[8:].strip()) for s in devices.splitlines() if s.startswith('printer '))
        if not rows:info('Printers','No configured printers available.')
    elif page in ('Keyboard','Typing'):
        info('Input layout',lookup('kxkbrc','Layout','LayoutList','System default'))
        info('Window switching','Alt + Tab   ·   Alt + Shift + Tab')
        info('Switch tabs','Ctrl + Tab   ·   Ctrl + Shift + Tab')
    elif page=='Ethernet':
        data=command('nmcli','-t','-f','TYPE,STATE','device','status')
        states=[line.split(':',1)[1] for line in data.splitlines() if line.startswith('ethernet:')]
        info('Wired network',', '.join(states) or 'No wired adapter detected')
    elif page=='VPN':
        for active in (False,True):
            data=command('nmcli','-t','-f','TYPE','connection','show',*(['--active'] if active else []))
            count=sum(v in ('wireguard','vpn') for v in data.splitlines())
            info('Active tunnels' if active else 'Saved connections',count)
    elif page=='Proxy':
        value=lookup('kioslaverc','Proxy Settings','ProxyType','0')
        info('KDE proxy',{'0':'Direct connection','1':'Manual','2':'Configuration URL','3':'Auto-detect','4':'System settings'}.get(value,'Custom'))
    elif page=='Default apps':
        for title,mime in [('Web browser','x-scheme-handler/https'),('File manager','inode/directory'),('Email','x-scheme-handler/mailto'),('Documents','application/pdf')]:
            current=soft(command,'xdg-mime','query','default',mime,default='')
            info(title,current.removesuffix('.desktop') or 'No default selected')
    elif page=='Users':
        import pwd
        info('Local account',pwd.getpwuid(os.getuid()).pw_name)
        info('Home folder',Path.home())
    elif page=='Online accounts':
        if any(Path(base,'kcm_kaccounts.desktop').exists() for base in ('/usr/share/applications','/usr/local/share/applications')):
            info('Online accounts','Use the sign-in options in the app you want to connect.')
        else:info('App sign-in','The desktop account provider is unavailable. Use each app’s own sign-in screen.')
    elif page=='Sign-in options':
        info('Current session',os.environ.get('XDG_SESSION_TYPE','Desktop').title())
        info('Display manager',Path('/etc/systemd/system/display-manager.service').resolve().stem)
    elif page=='Language & region':
        info('Language',os.environ.get('LANG','System default').split('.')[0])
        info('Time format',os.environ.get('LC_TIME',os.environ.get('LANG','System default')).split('.')[0])
    elif page=='Screen lock':
        info('Lock now','Meta + L')
        auto=lookup('kscreenlockerrc','Daemon','Autolock','default')
        info('Automatic locking',{'false':'Off','true':'On'}.get(auto,'System default'))
        minutes=lookup('kscreenlockerrc','Daemon','Timeout','')
        if minutes and auto!='false':info('Inactivity timeout',minutes+' min')
    elif page=='Software updates':
        if Path('/usr/bin/apt').exists():
            listing=command('apt','list','--upgradable',timeout=8)
            info('System packages',str(sum('/' in x and ' ' in x for x in listing.splitlines()))+' updates in the local package index')
        info('Restart required','Yes' if Path('/run/reboot-required').exists() else 'No')
    elif page!='Accessibility settings':raise ValueError('Unknown settings topic.')
    return dict(facts=rows,switches=switches)
