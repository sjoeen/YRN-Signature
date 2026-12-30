"""Local OS measurements for Pulse. Missing sensors return no reading."""
import ctypes
import os
import platform
import subprocess
import threading
import time
from pathlib import Path

_lock = threading.Lock()
_previous = None
_cache = {}
_last = 0
_last_power = 0
_profile = {}
_aliases = {
    'Spotify': ['spotify'],
    'Discord': ['discord', 'discordcanary', 'discordptb'],
    'Steam': ['steam', 'steamwebhelper'],
    'Teams': ['teams', 'ms-teams', 'teams-for-linux'],
    'Browser': ['brave','chrome','chromium','chromium-browser','msedge','firefox','vivaldi','opera','zen','librewolf'],
    'VS Code': ['code','code-insiders','codium','code-oss'],
}
_programs = {x: name for name, aliases in _aliases.items() for x in aliases}


def _run(args):
    try:
        return subprocess.run(args, capture_output=True, text=True, timeout=1.5,
                              creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0)).stdout
    except (OSError, subprocess.SubprocessError, UnicodeError):
        return ''


def _read(path):
    try:
        return Path(path).read_text(errors='replace').strip()
    except OSError:
        return ''


def _num(path):
    raw = _read(path)
    return int(raw) if raw.isdigit() else None


def _linux(out):
    total = idle = None
    cpu = _read('/proc/stat').split('\n')[0].split()[1:9]
    if len(cpu) >= 5:
        ticks = list(map(int, cpu))
        total, idle = sum(ticks), ticks[3]+ticks[4]
    cores = os.cpu_count()
    if cores:
        out['cores'] = cores
    mem = {}
    for l in _read('/proc/meminfo').splitlines():
        field, _, val = l.partition(':')
        if field in ('MemAvailable','MemTotal'):
            mem[field] = int(val.strip().split()[0])*1024
    if mem.get('MemTotal') and mem.get('MemAvailable') is not None:
        out.update(total=mem['MemTotal'], used=mem['MemTotal']-mem['MemAvailable'])
    for path in Path('/sys/class/thermal').glob('thermal_zone*'):
        if _read(path/'type') in ('x86_pkg_temp','cpu-thermal','cpu_thermal','cpu-thermal-zone'):
            temp = _num(path/'temp')
            if temp is not None:
                out['temp']=temp/1000
                break
    if 'temp' not in out:
        for hw in Path('/sys/class/hwmon').glob('hwmon*'):
            if _read(hw/'name') in ('coretemp','k10temp','zenpower'):
                t = _num(hw/'temp1_input')
                if t is not None:
                    out['temp'] = t / 1000
                    break
    for card in Path('/sys/class/drm').glob('card[0-9]*'):
        v = _num(card/'device'/'gpu_busy_percent')
        if v is not None and v <= 100:
            out['gpu'] = v
            out['gpuName'] = card.name
            break
    for bat in Path('/sys/class/power_supply').glob('*'):
        if _read(bat/'type') != 'Battery' or _read(bat/'scope')=='Device' or _num(bat/'present')==0:
            continue
        out['battery'] = _num(bat/'capacity')
        out['status'] = _read(bat/'status')
        if out['status']=='Discharging':
            secs = _num(bat/'time_to_empty_now')
            watts = _num(bat/'power_now')
            current = _num(bat/'current_now')
            voltage = _num(bat/'voltage_now')
            energy = _num(bat/'energy_now')
            charge = _num(bat/'charge_now')
            if not watts and current and voltage:
                watts = current*voltage/1e6
            if watts:
                out['watts'] = watts / 1e6
            if not secs and energy and watts:
                secs = energy*3600/watts
            if not secs and charge and current:
                secs = charge*3600/current
            if secs and secs < 2**31:
                out['seconds'] = round(secs)
        break
    processes = {}
    pages = os.sysconf('SC_PAGE_SIZE')
    for p in Path('/proc').glob('[0-9]*'):
        stat = _read(p/'stat')
        name = _programs.get(stat[stat.find('(')+1:stat.rfind(')')].lower())
        if not name:
            continue
        row = stat.rsplit(')',1)[-1].split()
        if len(row)>=22:
            processes[(p.name,row[19])] = name, int(row[11])+int(row[12]), int(row[21])*pages
    return total,idle,processes


def _win(out):
    from ctypes import wintypes as w
    k = ctypes.WinDLL('kernel32', use_last_error=True)
    d = w.DWORD
    u = ctypes.c_ulonglong
    sz = ctypes.c_size_t
    class Mem(ctypes.Structure):
        _fields_=[('length',d),('load',d),('total',u),('avail',u),('rest',u*5)]
    class Bat(ctypes.Structure):
        _fields_=[('ac',ctypes.c_ubyte),('flags',ctypes.c_ubyte),('level',ctypes.c_ubyte),
                  ('save',ctypes.c_ubyte),('seconds',d),('full',d)]
    class Entry(ctypes.Structure):
        _fields_=[('size',d),('usage',d),('pid',d),('heap',sz),('module',d),('threads',d),
                  ('parent',d),('priority',w.LONG),('flags',d),('exe',w.WCHAR*260)]
    class Counters(ctypes.Structure):
        _fields_=[('size',d),('faults',d),('peak',sz),('rss',sz),('other',sz*6)]
    b=Bat()
    if k.GetSystemPowerStatus(ctypes.byref(b)) and b.flags!=255 and not (b.flags & 128):
        if b.level <= 100:
            out['battery']=b.level
        out['status']='Charging' if b.flags & 8 else 'Plugged in' if b.ac==1 else 'Discharging' if b.ac==0 else ''
        if b.ac==0 and b.seconds!=0xffffffff:
            out['seconds']=b.seconds
    m=Mem()
    m.length=ctypes.sizeof(m)
    if k.GlobalMemoryStatusEx(ctypes.byref(m)):
        out['total']=m.total
        out['used']=m.total-m.avail
    out['cores']=os.cpu_count()
    idle,kernel,user=u(),u(),u()
    total=idlet=None
    if k.GetSystemTimes(ctypes.byref(idle),ctypes.byref(kernel),ctypes.byref(user)):
        total=kernel.value+user.value
        idlet=idle.value
    k.CreateToolhelp32Snapshot.restype = w.HANDLE
    k.OpenProcess.restype = w.HANDLE
    k.CloseHandle.argtypes=[w.HANDLE]
    k.GetProcessTimes.argtypes=[w.HANDLE]+[ctypes.POINTER(u)]*4
    getmem=ctypes.WinDLL('psapi').GetProcessMemoryInfo
    getmem.argtypes=[w.HANDLE,ctypes.POINTER(Counters),d]
    k.Process32FirstW.argtypes=k.Process32NextW.argtypes=[w.HANDLE,ctypes.POINTER(Entry)]
    proc={}
    snap=k.CreateToolhelp32Snapshot(2,0)
    if snap and snap!=w.HANDLE(-1).value:
        try:
            row=Entry()
            row.size=ctypes.sizeof(row)
            ok=k.Process32FirstW(snap,ctypes.byref(row))
            while ok:
                name=_programs.get(os.path.splitext(row.exe)[0].lower())
                if name:
                    handle=k.OpenProcess(0x0410,False,row.pid)
                    if handle:
                        try:
                            st,end,kt,ut=u(),u(),u(),u()
                            pm=Counters()
                            pm.size=ctypes.sizeof(pm)
                            if k.GetProcessTimes(handle,ctypes.byref(st),ctypes.byref(end),ctypes.byref(kt),ctypes.byref(ut)):
                                mem=pm.rss if getmem(handle,ctypes.byref(pm),pm.size) else None
                                proc[(row.pid,st.value)]=name,kt.value+ut.value,mem
                        finally:
                            k.CloseHandle(handle)
                ok=k.Process32NextW(snap,ctypes.byref(row))
        finally:
            k.CloseHandle(snap)
    return total,idlet,proc


def _get_profile():
    if os.name=='nt':
        text=_run(['powercfg','/getactivescheme']).lower()
        key=next((name for guid,name in [('a1841308-3541-4fab-bc81-f71556f20b4a','power-saver'),
                                          ('381b4222-f694-41f0-9685-ff5bb260df2e','balanced'),
                                          ('8c5e7fda-e8bf-4a96-9a85-a6e23a8c635c','performance')] if guid in text),None)
        return {'profile':key}
    if platform.system()=='Linux':
        current=_run(['powerprofilesctl','get']).strip()
        return {'profile':current if current in ('power-saver','balanced','performance') else None}
    return {}


def metrics():
    global _previous,_last,_cache,_last_power,_profile
    with _lock:
        now=time.monotonic()
        if _cache and now-_last<.78:
            return dict(_cache)
        out={"platform":platform.system()}
        if os.name=='nt':
            total,idle,procs=_win(out)
        elif platform.system()=='Linux':
            total,idle,procs=_linux(out)
        else:
            return {}
        if not _profile or now-_last_power>5:
            _profile=_get_profile()
            _last_power=now
        out.update(_profile)
        delta=0
        prev={}
        if _previous and total is not None and _previous[0] is not None:
            prevtotal,previdle,prev=_previous
            delta=total-prevtotal
            if delta>0:
                out['cpu']=round(max(0,min(100,100*(1-(idle-previdle)/delta))),1)
        if out.get('total'):
            out['ram']=round(100*out['used']/out['total'],1)
        apps={}
        for pid,(name,cpu,mem) in procs.items():
            a=apps.setdefault(name,{})
            if mem is not None:
                a['ram']=a.get('ram',0)+mem
            if delta>0 and pid in prev:
                a['cpu']=a.get('cpu',0)+max(0,cpu-prev[pid][1])*100/delta
        out['apps']=apps
        _previous=(total,idle,procs)
        _cache=out
        _last=now
        return dict(out)

