"""Local Linux operations called directly by the Qt desktop."""
from urllib.parse import urlsplit
from pathlib import Path
import os,sys,subprocess as sp, json, shutil, time, threading, re, importlib.metadata
from configparser import ConfigParser, Error as ConfigError
ROOT=Path(__file__).resolve().parent
HOME=Path.home().resolve()
WIN=os.name=='nt'
DEV='--test' in sys.argv
def run(*args,timeout=6):
    s=sp.run(args,capture_output=True,text=True,errors='replace',timeout=timeout,stdin=sp.DEVNULL)
    if s.returncode: raise ValueError(s.stderr.strip()[:240] or 'Command unavailable')
    return s.stdout.strip()
def launch(*args):
    return sp.Popen(args,stdin=sp.DEVNULL,stdout=sp.DEVNULL,stderr=sp.DEVNULL,start_new_session=True)
def binary(*candidates):
    return next((shutil.which(n) for n in candidates if shutil.which(n)),None)
BROWSERS={'Firefox':'firefox','Brave':'brave-browser','Chrome':'google-chrome','Chromium':'chromium','Vivaldi':'vivaldi','Zen':'zen','Edge':'microsoft-edge','Opera':'opera','LibreWolf':'librewolf'}
_BRAVE_NAMES=(BROWSERS['Brave'],'brave','brave-browser-stable','com.brave.Browser')
_BROWSER_FALLBACKS=('firefox','google-chrome','chromium')

def _browser_binary(app):
    if app not in BROWSERS:return
    if app!='Brave':return binary(BROWSERS[app],app.lower())
    if WIN:return binary(BROWSERS[app],'brave')
    # Check executable Flatpak exports without running a subprocess in the UI.
    data=Path(os.getenv('XDG_DATA_HOME') or HOME/'.local/share')
    if not data.is_absolute():data=HOME/'.local/share'
    return binary(*_BRAVE_NAMES,str(data/'flatpak/exports/bin/com.brave.Browser'),
                  '/var/lib/flatpak/exports/bin/com.brave.Browser')

def browser_available(app):
    return bool(_browser_binary(app))

def default_browser():
    if DEV:return 'System default'
    return 'Brave' if browser_available('Brave') else 'Built-in tabs'

def _brave_start(url,launch_id):
    # Brave shares a process across windows. The temporary title identifies
    # only this launch to KWin. Keep the handoff local with no listening port
    # or temporary files. The target stays in quoted HTML attributes, never JS.
    import base64,html
    dest=html.escape(url,quote=True)
    page=f"""<!doctype html>
<meta charset="utf-8">
<meta name="referrer" content="no-referrer">
<meta name="color-scheme" content="dark">
<title>YRN-{launch_id}</title>
<noscript><meta http-equiv="refresh" content="1;url={dest}"></noscript>
<a href="{dest}" rel="noreferrer">Open in Brave</a>
<script>document.links[0].hidden = true; setTimeout(() => location.replace(document.links[0].href), 260)</script>
"""
    return 'data:text/html;charset=utf-8;base64,'+base64.b64encode(page.encode()).decode('ascii')

def website(url,app='System default',new_window=False,launch_id=None):
    if launch_id is not None and (app!='Brave' or new_window is not True
            or not isinstance(launch_id,str) or not re.fullmatch('[0-9a-f]{32}',launch_id)):
        raise ValueError('Invalid Brave window request')
    if not isinstance(url,str):raise ValueError('Invalid link')
    parts=urlsplit(url)
    if parts.scheme not in ('http','https'):raise ValueError('Invalid link')
    if app=='Brave':
        if (not parts.hostname or parts.username is not None or not url.isprintable() or
                url!=url.strip() or '\\' in parts.netloc or any(c.isspace() for c in parts.netloc)):
            raise ValueError('Invalid link')
        _=parts.port  # Reject malformed ports before handing the URL to Brave.
    if app in BROWSERS:
        target=_browser_binary(app)
        if not target:
            if app=='Brave':raise ValueError('Brave is not installed or could not be found.')
            raise ValueError(app+' is not on PATH. Choose System default in Settings.')
        flags=[]
        if app=='Brave' and new_window is True:
            flags.append('--new-window')
            if os.getenv('XDG_SESSION_TYPE')=='wayland':flags.append('--ozone-platform=wayland')
        if launch_id is not None:
            # Keep long URLs within Linux's argument limit. Sandboxed browser
            # packages may filter non-HTTP launch arguments. Leave these to
            # manual fitting rather than risk losing or misidentifying a tab.
            separate=WIN or Path(target).name=='com.brave.Browser' or '/snap/' in target
            page=None if separate or len(url)>45000 else _brave_start(url,launch_id)
            if not page or len(page)>120000:
                launch(target,*flags,url)
                return 'separate'
            url=page
        launch(target,*flags,url)
    elif WIN: os.startfile(url)
    else: launch('xdg-open',url)
    return True
def inside(path):
    p=Path(path).expanduser().resolve()
    if not p.is_relative_to(HOME):raise ValueError('Choose a location inside your home directory.')
    return p
def folder(path):
    if path=='home':return HOME
    if path in ('desktop','documents','downloads'):
        p=HOME/path.title()
        if not WIN and binary('xdg-user-dir'):
            key='DOWNLOAD' if path=='downloads' else path.upper()
            try: location=run('xdg-user-dir',key)
            except (ValueError,OSError,sp.TimeoutExpired): location=''
            if location and Path(location).is_absolute():
                target=inside(location)
                if target!=HOME:return target
                # An unconfigured xdg-user-dir returns HOME, just like an
                # explicit mapping to HOME. Honor the latter on its own.
                cfg=Path(os.environ.get('XDG_CONFIG_HOME') or HOME/'.config')/'user-dirs.dirs'
                try: data=cfg.read_text(encoding='utf-8',errors='replace')
                except OSError: data=''
                if re.search(rf'(?m)^\s*XDG_{key}_DIR\s*=',data):return target
        return inside(p)
    return inside(path)
def files(path='home',query=''):
    p=folder(path)
    if not p.is_dir():raise ValueError('Folder unavailable')
    items=[];start=time.monotonic()
    for root,dirs,names in os.walk(p,onerror=lambda e:None):
        dirs[:]=[d for d in dirs if not d.startswith('.') and d not in ('node_modules','AppData','__pycache__')]
        for n in dirs+names:
            if n.startswith('.') or query.casefold() not in n.casefold():continue
            a=Path(root)/n
            try:
                if a.is_symlink():continue
                s=a.stat()
                items.append(dict(name=n,path=str(a),dir=a.is_dir(),size=s.st_size,modified=s.st_mtime))
            except OSError:pass
            if len(items)>=1200:break
        if not query or len(items)>=1200 or time.monotonic()-start>2:break
    return dict(path=str(p),parent=str(p.parent if p!=HOME else p),items=sorted(items,key=lambda i:(not i['dir'],i['name'].casefold())))
def desktop_music(action='status',seconds=0):
    """MPRIS for the live session. Only contact an already running player."""
    try:import dbus
    except ImportError:return {'available':False}
    bus=None
    try:
        bus=dbus.SessionBus(private=True)
        prefix='org.mpris.MediaPlayer2.'
        candidates=[s for s in bus.list_names() if s.startswith(prefix)]
        if not candidates:return {'available':False}
        def priority(name):
            app=name[len(prefix):].split('.')[0].lower()
            return (app not in ('spotify','spotifyd'),name)
        source=min(candidates,key=priority)
        owner=bus.get_name_owner(source)
        target=bus.get_object(owner,'/org/mpris/MediaPlayer2',introspect=False)
        props=dbus.Interface(target,'org.freedesktop.DBus.Properties')
        iface=prefix+'Player'
        player=dbus.Interface(target,iface)
        commands={'play':'Play','pause':'Pause','play-pause':'PlayPause','previous':'Previous','next':'Next'}
        if action in commands:getattr(player,commands[action])(timeout=1.8)
        elif action=='seek':
            current=props.Get(iface,'Metadata',timeout=1.5)
            track=current.get('mpris:trackid')
            if not track:raise ValueError('This player does not support seeking.')
            position=max(0,int(float(seconds)*1000000))
            player.SetPosition(dbus.ObjectPath(track),dbus.Int64(position),timeout=1.8)
        state=props.GetAll(iface,timeout=1.5)
        meta=state.get('Metadata',{})
        artists=meta.get('xesam:artist',[])
        artist=', '.join(map(str,artists)) if isinstance(artists,(list,tuple)) else str(artists)
        try:bpm=float(meta.get('xesam:audioBPM',0))
        except (TypeError,ValueError):bpm=0
        return dict(available=True,spotify=source==prefix+'spotify',track_id=str(meta.get('mpris:trackid','')),
                    title=str(meta.get('xesam:title','')),artist=artist,
                    artist_names=list(map(str,artists)) if isinstance(artists,(list,tuple)) else [artist],
                    url=str(meta.get('xesam:url','')) if source==prefix+'spotify' else '',
                    album=str(meta.get('xesam:album','')),playing=state.get('PlaybackStatus')=='Playing',
                    position=max(0,int(state.get('Position',0)))/1e6,
                    length=max(0,int(meta.get('mpris:length',0)))/1e6,
                    bpm=bpm if 30<=bpm<=300 else None,art='')
    except dbus.DBusException:
        if action!='status':raise ValueError('The player did not accept this control. Try playing a song first.')
        return {'available':False}
    finally:
        if bus is not None:bus.close()

def music(action='status',seconds=0):
    if not binary('playerctl'):return desktop_music(action,seconds)
    def player(*args):return run('playerctl','--player=spotify,spotifyd,chromium,firefox,%any',*args)
    if action in ('play','pause','play-pause','next','previous'):player(action)
    if action=='seek':player('position',str(max(0,float(seconds))))
    if not WIN:
        # MPRIS retains individual artist credits and the canonical Spotify URL.
        # Do not split playerctl's display string on commas inside an artist name.
        native=desktop_music()
        if native.get('spotify'):return native
    try:
        fields=player('metadata','--format','{{title}}|||{{artist}}|||{{album}}|||{{mpris:length}}|||{{mpris:artUrl}}|||{{playerName}}|||{{mpris:trackid}}|||{{xesam:url}}').split('|||')
        if len(fields)==7:fields.append('')
        title,artist,album,length,art,source,track_id,url=fields
        status=player('status')
        try:
            bpm=float(player('metadata','xesam:audioBPM'))
            if not 30<=bpm<=300:bpm=None
        except (ValueError,sp.TimeoutExpired):bpm=None
        try:pos=float(player('position'))
        except ValueError:pos=0
        return dict(available=True,spotify=source=='spotify',track_id=track_id,bpm=bpm,
                    url=url if source=='spotify' else '',title=title,artist=artist,artist_names=[artist] if artist else [],
                    album=album,playing=status=='Playing',position=pos,length=float(length or 0)/1e6,
                    art=art if art.startswith('https://') else '')
    except ValueError:return {'available':False}
TOOLS={'Spotify':['spotify'],'Discord':['discord'],'Steam':['steam'],'Teams':['teams-for-linux','teams'],'Browser':[*_BRAVE_NAMES,*_BROWSER_FALLBACKS],'VS Code':['code','codium'],'Terminal':['konsole','gnome-terminal','x-terminal-emulator','xterm'],'Obsidian':['obsidian']}
def tool(name):
    if name=='Browser':return _browser_binary('Brave') or binary(*_BROWSER_FALLBACKS)
    return binary(*TOOLS[name])
FLATPAKS={'Teams':'com.github.IsmaelMartinez.teams_for_linux','Discord':'com.discordapp.Discord',
          'VS Code':'com.visualstudio.code','Steam':'com.valvesoftware.Steam',
          'Obsidian':'md.obsidian.Obsidian','Spotify':'com.spotify.Client'}
TEAMS_LAUNCHERS=('teams-for-linux','teams-for-linux_teams-for-linux',FLATPAKS['Teams'],'teams','microsoft-teams')

def flatpaks():
    """Query once per status refresh, even when several apps are installed."""
    exe=None if WIN else binary('flatpak')
    if not exe:return {}
    try:installed=set(run(exe,'list','--app','--columns=application',timeout=2).splitlines())
    except (ValueError,OSError,sp.TimeoutExpired):return {}
    return {name:(exe,'run',pkg) for name,pkg in FLATPAKS.items() if pkg in installed}

def teams_desktop():
    # Ask the desktop to handle registered launchers. Never parse or run Exec as a shell command.
    gio=binary('gio')
    if not gio:return
    folders=[os.getenv('XDG_DATA_HOME') or HOME/'.local/share']
    folders.extend((os.getenv('XDG_DATA_DIRS') or '/usr/local/share:/usr/share').split(os.pathsep))
    seen=set()
    for folder in folders:
        if not Path(folder).is_absolute():continue
        for ident in TEAMS_LAUNCHERS:
            path=Path(folder)/'applications'/(ident+'.desktop')
            if ident in seen or not path.is_file():continue
            seen.add(ident)
            try:
                entry=ConfigParser(interpolation=None,strict=False,delimiters=('=',))
                entry.read(path,encoding='utf-8')
                group=entry['Desktop Entry']
                if group.get('Type')!='Application' or group.getboolean('Hidden',False):continue
                if group.get('TryExec') and not binary(group['TryExec']):continue
                if group.get('Exec') or group.getboolean('DBusActivatable',False):
                    return (gio,'launch',str(path))
            except (ConfigError,KeyError,ValueError,OSError):continue

def app_command(name,installed=None):
    if WIN and name=='Teams':
        # Launch the installed MSIX alias directly, never a command or URL from a search path.
        base=Path(os.getenv('LOCALAPPDATA',''))
        if base.is_absolute() and '..' not in base.parts:
            alias=base/'Microsoft/WindowsApps/ms-teams.exe'
            if alias.is_file() and not alias.is_symlink():return (str(alias),)
        return
    exe=tool(name)
    if exe:return (exe,)
    if WIN or name not in FLATPAKS:return
    command=(flatpaks() if installed is None else installed).get(name)
    if name=='Spotify' and command:
        # Match the user's managed launcher. Keep the normal Flatpak fallback.
        script=HOME/'.local/share/yrn-clients/spotify/spotify_launch.py'
        entry=HOME/'.local/share/applications/com.spotify.Client.desktop'
        if script.is_file() and not script.is_symlink() and entry.is_file() and not entry.is_symlink():
            try:
                if 'X-YRN-Orbit=true' in entry.read_text().splitlines():
                    return ('/usr/bin/python3','-B',str(script))
            except (OSError,UnicodeError):pass
    if command:return command
    if name=='Teams':return teams_desktop()

def startup(name):return HOME/'.config/autostart'/('ion-'+name.replace(' ','-')+'.desktop')

def startup_state(name):
    """True for Ion entries, False for an empty slot, None for an unmanaged slot."""
    if WIN:return None
    p=startup(name)
    try:
        if p.is_symlink():return None
        if not p.exists():return False
        if not p.is_file() or p.stat().st_size>8192:return None
        lines=p.read_text(encoding='utf-8').splitlines()
    except (OSError,UnicodeError):return None
    # Recognize the exact layout written by earlier versions, including the expected launcher.
    if len(lines)<4 or lines[:2]!=['[Desktop Entry]','Type=Application']:return None
    managed=len(lines)==5 and lines[4]=='X-Ion-Managed=true'
    if lines[2]!='Name=Ion '+name and not (managed and lines[2]=='Name='+name):return None
    if managed:lines.pop()
    if len(lines)!=4 or not re.fullmatch(r'Exec="[^"]+"(?: "[^"]+")*',lines[3]):return None
    exe,*args=lines[3][6:-1].split('" "')
    base=Path(exe).name
    if base in TOOLS[name] and not args:return True
    if base=='flatpak' and args==['run',FLATPAKS.get(name)]:return True
    if name=='Spotify' and managed:
        if exe=='/usr/bin/gtk-launch' and args==[FLATPAKS[name]]:return True
        # Recognize the exact early launcher even after its theme was removed.
        script=str(HOME/'.local/share/yrn-clients/spotify/spotify_launch.py').replace('%','%%')
        if exe=='/usr/bin/python3' and args==['-B',script]:return True
    if name=='Teams' and base=='gio' and len(args)==2 and args[0]=='launch':
        if Path(args[1]).stem in TEAMS_LAUNCHERS and args[1].endswith('.desktop'):return True
    return None

PROTECTED_APPS=('Browser','VS Code','Terminal')
def window_tool():
    if WIN or DEV or not os.getenv('DISPLAY') or os.getenv('WAYLAND_DISPLAY'):return
    if os.getenv('XDG_SESSION_TYPE','x11').lower()=='x11':return binary('wmctrl')

def window_list(wm):
    if not wm:return []
    try:rows=run(wm,'-lp',timeout=2).splitlines()
    except (ValueError,OSError,sp.TimeoutExpired):return []
    return [(fields[0],int(fields[2])) for fields in map(str.split,rows)
            if len(fields)>=3 and re.fullmatch('0x[0-9a-fA-F]+',fields[0]) and fields[2].isdecimal()]

def app_status():
    installed=flatpaks()
    pids=process_groups()
    running=any(ids for name,ids in pids.items() if name not in PROTECTED_APPS)
    window_pids={pid for _,pid in window_list(window_tool())} if running else set()
    result={}
    for name,ids in pids.items():
        available=bool(app_command(name,installed))
        enabled=startup_state(name)
        result[name]=dict(running=bool(ids),available=available,startup=enabled is True,
                          canStartup=enabled is not None and not DEV,
                          canStop=available and name not in PROTECTED_APPS and not window_pids.isdisjoint(ids))
    return result

def process_groups():
    """Read each executable once, even with every application visible."""
    groups={name:[] for name in TOOLS}
    if WIN or not Path('/proc').exists():return groups
    paths={exe:name for name,executables in TOOLS.items() for exe in executables}
    uid=os.getuid()
    for f in Path('/proc').glob('[0-9]*/exe'):
        try:
            if f.stat(follow_symlinks=False).st_uid!=uid:continue
            name=paths.get(f.resolve().name.lower())
            if name:groups[name].append(int(f.parent.name))
        except (OSError,RuntimeError):pass
    return groups

def processes(name):
    return process_groups()[name]

def app(name,action):
    if name not in TOOLS:raise ValueError('Unknown application.')
    if action in ('startupOn','startupOff'):
        enabled=startup_state(name)
        if enabled is None:raise ValueError('Use your desktop settings to manage this sign-in entry.')
        if action=='startupOff':
            # Disabling an Ion entry must also work after the app has been uninstalled.
            if enabled:startup(name).unlink()
            return True
        if enabled:return True
    command=app_command(name)
    if not command:
        if name=='Teams' and not WIN:raise ValueError('Teams unavailable. Install Teams for Linux or add its desktop launcher.')
        if name=='Teams':raise ValueError('Teams unavailable. Install Microsoft Teams or enable its app execution alias in Windows Settings.')
        raise ValueError(name+' is not installed or not available on PATH')
    if action=='start':launch(*command)
    elif action=='stop':
        wm=window_tool()
        if name in PROTECTED_APPS or not wm:raise ValueError('Close this app normally to protect unsaved work.')
        pids=processes(name)
        windows=[wid for wid,pid in window_list(wm) if pid in pids]
        if not windows:raise ValueError('No window found. Use the app’s Quit menu.')
        for wid in windows:run(wm,'-ic',wid)
    elif action=='startupOn':
        p=startup(name)
        if name=='Spotify' and command[:2]==('/usr/bin/python3','-B'):
            # Resolve the desktop ID again at login so removing the theme restores Flatpak.
            if os.access('/usr/bin/gtk-launch',os.X_OK):
                command=('/usr/bin/gtk-launch',FLATPAKS[name])
            else:
                command=flatpaks().get(name)
                if not command:raise ValueError('Spotify is not installed.')
        if any(set(arg)&set('\n\r"\\$`') for arg in command):
            raise ValueError('Use your desktop settings to add this launcher at sign-in.')
        line=' '.join('"'+arg.replace('%','%%')+'"' for arg in command)
        p.parent.mkdir(parents=True,exist_ok=True)
        with p.open('x',encoding='utf-8') as f:
            f.write('[Desktop Entry]\nType=Application\nName='+name+'\nExec='+line+'\nX-Ion-Managed=true\n')
    else:raise ValueError('Unknown application action.')
    return True
def repos(base='~/Projects',github=False):
    result={}
    if github:
        result={r['name']:dict(name=r['name'],repo=r['nameWithOwner'],lang=r.get('primaryLanguage',{}).get('name','') if r.get('primaryLanguage') else '',desc=r.get('description') or '',private=r['isPrivate'],local=False,updated=r['updatedAt']) for r in json.loads(run('gh','repo','list','--limit','200','--json','name,nameWithOwner,description,isPrivate,updatedAt,primaryLanguage',timeout=20))}
    root=inside(base)
    if root.is_dir():
        for p in list(root.iterdir())[:500]:
            if p.is_symlink() or not (p/'.git').exists():continue
            r=result.setdefault(p.name,dict(name=p.name,repo='',lang='',desc='',private=True,updated=''))
            r.update(local=True,path=str(p),size=0,dirty=None,ahead=0)
            try:
                git=lambda *a:run('git','--no-optional-locks','-c','core.fsmonitor=false','-C',str(p),*a,timeout=3)
                state=git('status','--porcelain','--branch','--untracked-files=normal','--ignore-submodules=none').splitlines()
                if not state or not state[0].startswith('## '):raise ValueError('Status unavailable')
                r['dirty']=len(state)>1
                m=re.search(r'ahead (\d+)',state[0]);r['ahead']=int(m[1]) if m else 0
                r['branch']=state[0][3:].split('...')[0]
                r['updated']=git('log','-1','--format=%cI')
                r['desc']=git('log','-1','--format=%s')
                url=git('remote','get-url','origin')
                m=re.fullmatch(r'(?:https://github.com/|git@github.com:)([\w.-]+/[\w.-]+)',url)
                r['repo']=m[1].removesuffix('.git') if m else ''
            except (ValueError,OSError,sp.TimeoutExpired):pass
            start=time.monotonic()
            for d,dirs,names in os.walk(p):
                try:r['size']+=sum((Path(d)/n).lstat().st_size for n in names)
                except OSError:pass
                if time.monotonic()-start>.1:r['approx']=True;break
    return list(result.values())

def assistant_exe(provider):
    if provider not in ('codex','claude'):raise ValueError('Choose Codex or Claude Code.')
    exe=binary(provider)
    if not exe and not WIN:
        exe=next((str(p) for p in [HOME/'.local/bin'/provider,HOME/'.npm-global/bin'/provider] if p.is_file() and os.access(p,os.X_OK)),None)
    if not exe or (WIN and Path(exe).suffix.lower()!='.exe'):raise ValueError('Install the native '+provider+' CLI and sign in first.')
    return exe

def assistant_action(provider):
    if WIN and provider=='codex':
        try:
            os.startfile('codex://threads/new')
            return 'Opened Codex'
        except OSError:pass
    exe=assistant_exe(provider)
    if WIN:sp.Popen([exe],cwd=HOME,creationflags=sp.CREATE_NEW_CONSOLE)
    else:
        term=binary('konsole','gnome-terminal','x-terminal-emulator','xterm')
        if not term:raise ValueError('Install a supported terminal such as Konsole.')
        sp.Popen([term,'--' if term.endswith('gnome-terminal') else '-e',exe],cwd=HOME,start_new_session=True)
    return 'Opened '+('Codex' if provider=='codex' else 'Claude Code')

def chat(provider,messages):
    import tempfile
    exe=assistant_exe(provider)
    if not isinstance(messages,list) or not 1<=len(messages)<=13:raise ValueError('Start a new chat.')
    for i,m in enumerate(messages):
        if m.get('role')!=('user','assistant')[i%2] or not isinstance(m.get('text'),str) or len(m['text'])>5000:raise ValueError('Invalid message.')
    if messages[-1]['role']!='user':raise ValueError('Message required.')
    prompt='You are J.A.R.V.I.S, a conversational desktop assistant. Reply directly to the final user message in this conversation. Text response only. Never use tools or access files. Conversation in JSON:\n'+json.dumps(messages,ensure_ascii=False)
    with tempfile.TemporaryDirectory(prefix='ion-chat-') as tmp:
        if provider=='codex':
            args=[exe,'exec','--ignore-user-config','--ephemeral','--skip-git-repo-check','--sandbox','read-only','-c','features.shell_tool=false','-']
        else:
            args=[exe,'--print','--no-session-persistence','--tools','','--strict-mcp-config','--output-format','text']
        try:result=sp.run(args,creationflags=getattr(sp,"CREATE_NO_WINDOW",0),input=prompt,capture_output=True,cwd=tmp,timeout=150,text=True,encoding='utf-8',errors='replace')
        except sp.TimeoutExpired:raise ValueError('The assistant timed out. Try again.')
    if result.returncode or not result.stdout.strip():
        raise ValueError('No reply from '+provider+'. Check CLI version, sign-in and connection.')
    return result.stdout.strip()

KDE_MODULES={
    'Display':('kcm_kscreen',),'Sound':('kcm_pulseaudio',),'Notifications':('kcm_notifications',),
    'Power & battery':('kcm_powerdevilprofilesconfig','kcm_powerdevilglobalconfig'),
    'Multitasking':('kcm_kwintabbox',),'About':('kcm_about-distro','kcm_about_distro'),
    'Bluetooth':('kcm_bluetooth',),'Mouse':('kcm_mouse',),'Touchpad':('kcm_touchpad',),
    'Printers':('kcm_printer_manager','kcm_print_manager'),'Keyboard':('kcm_keyboard',),
    'Wi-Fi':('kcm_networkmanagement',),'Ethernet':('kcm_networkmanagement',),
    'VPN':('kcm_networkmanagement',),'Proxy':('kcm_proxy',),
    'Background':('kcm_wallpaper',),'Colors':('kcm_colors',),
    'Default apps':('kcm_componentchooser',),'Startup apps':('kcm_autostart',),
    'Users':('kcm_users',),'Online accounts':('kcm_kaccounts',),
    'Date & time':('kcm_clock',),'Language & region':('kcm_regionandlang',),
    'Typing':('kcm_keyboard',),'Accessibility settings':('kcm_access',),
    'Screen lock':('kcm_screenlocker',),'Sign-in options':('kcm_sddm','kcm_users'),
    'Microphone':('kcm_pulseaudio',),'Privacy':('kcm_recentFiles',),
    'Software updates':('kcm_updates',),
}

def kde_settings(exe,topic):
    # Never send an unavailable shortcut to the unrelated System Settings home.
    if topic=='Storage':
        viewer=binary('kdf','filelight')
        if viewer:launch(viewer)
        else:
            space=shutil.disk_usage(HOME)
            return f'Home storage · {space.free/2**30:.1f} GiB free of {space.total/2**30:.1f} GiB'
        return 'Opening storage'
    if topic in ('Camera','Location'):
        raise ValueError(topic+' access is managed in each app or browser’s site permissions.')
    candidates=KDE_MODULES.get(topic,())
    if candidates:
        try:
            rows=run(exe,'--list',timeout=3).splitlines()
            available={row.split()[0] for row in rows if row.strip()}
        except (OSError,ValueError,sp.TimeoutExpired):available=set()
        # KWin can omit its plug-ins from --list outside an active compositor.
        if topic=='Multitasking' and Path('/usr/share/applications/kcm_kwintabbox.desktop').is_file():
            available.add('kcm_kwintabbox')
        for module in candidates:
            if module in available:
                launch(exe,module)
                return 'Opening system settings · '+topic
    if topic=='Online accounts':
        raise ValueError('KDE Online Accounts is unavailable. Sign in through the app or install kaccounts-integration.')
    raise ValueError(topic+' has no available settings page in this Plasma session.')

def system_settings(topic):
    entries={
      'Display':('display','display'),'Sound':('sound','sound'),'Notifications':('notifications','notifications'),
      'Power & battery':('powersleep','power'),'Storage':('storagesense','system'),'Multitasking':('multitasking','multitasking'),'About':('about','system'),
      'Bluetooth':('bluetooth','bluetooth'),'Mouse':('mousetouchpad','mouse'),'Touchpad':('devices-touchpad','mouse'),'Printers':('printers','printers'),'Keyboard':('typing','keyboard'),
      'Wi-Fi':('network-wifi','wifi'),'Ethernet':('network-ethernet','network'),'VPN':('network-vpn','network'),'Proxy':('network-proxy','network'),
      'Background':('personalization-background','appearance'),'Colors':('colors','appearance'),
      'Installed apps':('appsfeatures','applications'),'Default apps':('defaultapps','default-apps'),'Startup apps':('startupapps','applications'),
      'Users':('otherusers','system'),'Online accounts':('emailandaccounts','online-accounts'),'Sign-in options':('signinoptions','system'),
      'Date & time':('dateandtime','system'),'Language & region':('regionlanguage','system'),'Typing':('typing','keyboard'),
      'Accessibility settings':('easeofaccess','universal-access'),'Privacy':('privacy','privacy'),'Camera':('privacy-webcam','privacy'),
      'Microphone':('privacy-microphone','privacy'),'Location':('privacy-location','privacy'),'Screen lock':('lockscreen','privacy'),'Software updates':('windowsupdate','system')}
    if topic not in entries:raise ValueError('Unknown settings page')
    win,gnome=entries[topic]
    if DEV:return 'Preview · '+topic
    if WIN:os.startfile('ms-settings:'+win)
    elif topic=='Software updates' and binary('plasma-discover','gnome-software'):
        app=binary('plasma-discover','gnome-software')
        if app.endswith('plasma-discover'):launch(app,'--mode','update')
        else:launch(app,'--mode=updates')
    else:
        desktop=os.environ.get('XDG_CURRENT_DESKTOP','').lower()
        kde=binary('systemsettings','systemsettings6','systemsettings5')
        control=binary('gnome-control-center')
        if kde and ('kde' in desktop or not control):
            discover=binary('plasma-discover') if topic=='Installed apps' else None
            if discover:launch(discover,'--mode','installed')
            else:return kde_settings(kde,topic)
        elif control:
            try:panels=run(control,'--list').split()
            except Exception:panels=[]
            launch(control,*([gnome] if gnome in panels else []))
        elif binary('xfce4-settings-manager','cinnamon-settings','mate-control-center'):
            launch(binary('xfce4-settings-manager','cinnamon-settings','mate-control-center'))
        else:raise ValueError('No supported system settings app was found.')
    return 'Opening system settings · '+topic



# Optional local Dunst relay. No access to mail accounts or the session bus.
import socket,collections
alerts=collections.deque(maxlen=80)
def notify_socket():
    return str(HOME/'.local/state'/('ion' if os.getenv('ION_LIVE')=='1' else 'ion-dev')/'alerts.sock')

def forward_alert():
    app=os.environ.get('DUNST_APP_NAME','').lower()
    text=os.environ.get('DUNST_BODY','')[:380]
    title=os.environ.get('DUNST_SUMMARY','')[:110]
    # Match the sender, never a URL or an app name mentioned in the body.
    sender=(os.environ.get('DUNST_DESKTOP_ENTRY') or app).strip().casefold().removesuffix('.desktop')
    sources={'Teams':('teams','microsoft teams','teams for linux','teams-for-linux',
                      'teams-for-linux_teams-for-linux','com.github.ismaelmartinez.teams_for_linux',
                      'microsoft-teams','teams.microsoft.com'),
             'Discord':('discord','com.discordapp.discord','discord.com'),
             'Gmail':('gmail','mail.google.com'),
             'Outlook':('outlook','microsoft outlook','outlook.office.com','outlook.live.com')}
    name=next((n for n,ids in sources.items() if sender in ids),None)
    if name:
        with socket.socket(socket.AF_UNIX,socket.SOCK_DGRAM) as client:
            client.settimeout(0.3)
            try:client.sendto(json.dumps(dict(app=name,title=title,text=text)).encode(),notify_socket())
            except OSError:pass

def listen_alerts():
    address=notify_socket()
    try:
        Path(address).unlink(missing_ok=True)
        inbox=socket.socket(socket.AF_UNIX,socket.SOCK_DGRAM)
        inbox.bind(address)
        os.chmod(address,0o600)
    except OSError:return
    def listen():
        while True:
            try:
                item=json.loads(inbox.recv(8192))
                if isinstance(item,dict) and item.get('app') in ('Gmail','Outlook','Discord','Teams'):
                    alerts.append(dict(app=item['app'],title=str(item.get('title',''))[:110],text=str(item.get('text',''))[:380]))
            except (ValueError,TypeError):continue
            except OSError:break
    threading.Thread(target=listen,daemon=True).start()


def rpc(method,data):
    if method=='externalTab':
        if DEV or os.getenv('ION_LIVE')!='1':raise ValueError('Open the live desktop to switch app tabs.')
        from external_tabs import cycle
        return cycle(**data)
    if method in ('systemStatus','systemAction','installedApps'):
        import system_native
        if method=='installedApps':return system_native.applications()
        if method=='systemStatus':return system_native.snapshot(**data)
        if DEV:raise ValueError('System changes are disabled in test mode.')
        return system_native.act(**data)
    if DEV and method in ('app','web','openFile','showFolder','assistant','chat','power','openSpotify'):
        raise ValueError('External actions are disabled in test mode.')
    if DEV and method=='music' and data.get('action','status')!='status':
        raise ValueError('Player controls are disabled in test mode.')
    if method=='notifications':return [alerts.popleft() for _ in range(len(alerts)) if alerts]
    if method=='systemSettings':return system_settings(**data)
    if method=='chat':return chat(**data)
    if method=='assistant':return assistant_action(**data)
    if method=='preview':
        p=inside(data['path'])
        if not p.is_file() or p.suffix.lower() not in '.txt .md .csv .json .log .py .js .css .html .toml .ini .yaml .yml'.split():return ''
        with p.open('rb') as f:return f.read(3200).decode('utf8',errors='replace')
    if method=='files':return files(**data)
    if method=='openFile':
        p=inside(data['path'])
        if not p.is_file() or p.suffix.lower() not in '.txt .csv .md .pdf .png .jpg .jpeg .gif .webp .mp3 .mp4 .mkv .wav .odt .docx .pptx .xlsx .json .log .webm .ogg .flac'.split():raise ValueError('Open this file from the system file manager.')
        if WIN:os.startfile(p)
        else:launch('xdg-open',str(p))
        return True
    if method=='showFolder':
        p=folder(data['path'])
        if not p.is_dir():raise ValueError('Directory not found')
        if WIN:os.startfile(p)
        else:launch('xdg-open',str(p))
        return True
    if method=='web':return website(**data)
    if method=='openSpotify':
        from spotify_links import open_link
        return open_link(**data)
    if method=='music':return music(**data)
    if method=='appStatus':return app_status()
    if method=='app':return app(**data)
    if method=='metrics':
        from metrics import metrics
        return metrics()
    if method=='power':
        if data['profile'] not in ('power-saver','balanced','performance'):raise ValueError('Unknown profile')
        return run('powerprofilesctl','set',data['profile'])
    if method=='repos':return repos(**data)
    if method=='packages':
        def stamp(d):
            try:return Path(d._path).stat().st_mtime
            except (AttributeError,OSError):return 0
        mapping={}
        for mod,dist in importlib.metadata.packages_distributions().items():
            for name in dist:mapping.setdefault(name,[]).append(mod)
        return dict(executable=sys.executable,items=sorted([dict(name=d.name,version=d.version,modules=mapping.get(d.name,[]),date=stamp(d)) for d in importlib.metadata.distributions() if d.name],key=lambda d:d['name'].lower()))
    if method=='exit':return True
    if method=='env':return dict(home=str(HOME),windows=WIN)
    raise ValueError('Unknown action')

