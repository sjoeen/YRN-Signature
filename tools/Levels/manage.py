"""Install or remove the two silent Orbit level indicators for this account."""
import argparse,fcntl,os,json,hashlib,subprocess,sys,tempfile,time
from pathlib import Path
HOME=Path.home()
STATE=HOME/'.local/state/yrn-levels'
RECORD=STATE/'before.json'
SOURCE=Path(__file__).with_name('indicator.py')
SCRIPT=HOME/'.local/share/yrn-levels/indicator.py'
NAME='yrn-levels.service'
UNIT=HOME/'.config/systemd/user'/NAME
FILES={SCRIPT:SOURCE.read_bytes(),UNIT:b"""[Unit]
Description=Orbit volume and brightness indicators
After=graphical-session-pre.target
PartOf=graphical-session.target

[Service]
Type=simple
Environment=QT_QPA_PLATFORM=wayland
ExecStart=/usr/bin/python3 -I -B -u "%h/.local/share/yrn-levels/indicator.py"
Restart=on-failure
RestartSec=5
NoNewPrivileges=true
LimitCORE=0
TimeoutStopSec=4

[Install]
WantedBy=graphical-session.target
"""}
KEYS=('AudioFeedback','VolumeOsd','MuteOsd')
K=('--file','plasmaparc','--group','General','--key')
def run(*cmd):
    return subprocess.check_output(cmd,text=True,timeout=12).strip()
def ctl(*args):return run('/usr/bin/systemctl','--user',*args)
def get(key):
    v=run('/usr/bin/kreadconfig6',*K,key,'--default','absent')
    if v not in ('absent','false','true'):raise ValueError('Unexpected setting '+key)
    return v
def setkey(key,v):
    if v==get(key):return
    args=['--delete',''] if v=='absent' else ['--type','bool',v]
    run('/usr/bin/kwriteconfig6',*K,key,'--notify',*args)
    if get(key)!=v:raise RuntimeError('Setting did not take effect '+key)
def create(p,data):
    p.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=p.parent) as f:
        f.write(data);f.flush();os.fsync(f.fileno())
        os.link(f.name,p)
def sha(data):return hashlib.sha256(data).hexdigest()
def record(allow_missing=False):
    r=json.loads(RECORD.read_text())
    if set(r['prior'])!=set(KEYS) or not set(r['prior'].values())<={'absent','true','false'}:raise ValueError('Unexpected backup')
    for p in FILES:
        if allow_missing and not p.exists():continue
        if not p.is_file() or sha(p.read_bytes())!=r['files'][p.name]:raise RuntimeError('Modified '+p.name)
    return r
def verify():
    record()
    if not all(p.read_bytes()==b for p,b in FILES.items()):raise RuntimeError('Version mismatch')
    if ctl('is-enabled',NAME)!='enabled' or ctl('is-active',NAME)!='active':raise RuntimeError('Indicator not active')
    if any(get(k)!='false' for k in KEYS):raise RuntimeError('Native feedback setting changed')
    print('Orbit indicators active. KDE feedback sound, volume and mute overlays disabled.')
def restore():
    if not RECORD.exists():return
    r=record(True)
    if UNIT.exists():ctl('disable','--now',NAME)
    for k,v in r['prior'].items():
        if get(k)=='false':setkey(k,v)
    for p in FILES:
        if p.is_file() and sha(p.read_bytes())==r['files'][p.name]:p.unlink()
    ctl('daemon-reload')
    RECORD.unlink()
def apply():
    if RECORD.exists():return verify()
    if any(p.exists() for p in FILES) or ctl('show',NAME,'-p','FragmentPath','--value'):
        raise RuntimeError('Existing indicator. No files changed.')
    prior={k:get(k) for k in KEYS}
    create(RECORD,json.dumps({'prior':prior,'files':{p.name:sha(v) for p,v in FILES.items()}}).encode())
    try:
        for p,data in FILES.items():create(p,data)
        ctl('daemon-reload')
        ctl('enable','--now',NAME)
        time.sleep(1.2)
        if ctl('is-active',NAME)!='active':raise RuntimeError('Startup failed')
        for k in KEYS:setkey(k,'false')
        verify()
    except BaseException:
        restore()
        raise
def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode',choices=['apply','restore','verify'])
    mode=parser.parse_args().mode
    if os.getuid()==0:raise SystemExit('Use an ordinary Plasma user account.')
    for path in (STATE,RECORD,UNIT,SCRIPT,HOME/'.config/plasmaparc'):
        for p in (path,*path.parents):
            if p==HOME:break
            if p.is_symlink() or (p.exists() and p.stat().st_uid!=os.getuid()):raise RuntimeError('Unexpected target '+p.name)
    os.umask(0o077)
    STATE.mkdir(mode=0o700,parents=True,exist_ok=True)
    fd=os.open(STATE,os.O_DIRECTORY|os.O_RDONLY|os.O_NOFOLLOW)
    try:
        fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        {'apply':apply,'restore':restore,'verify':verify}[mode]()
    finally:os.close(fd)
if __name__=='__main__':main()
