#!/usr/bin/python3
"""Manage the Orbit client palette, launcher and local Glass button artwork."""
import argparse,fcntl,hashlib,json,os,shutil,subprocess,tempfile
from contextlib import contextmanager
from pathlib import Path
from chat import chat_palette

SOURCE=Path(__file__).resolve().parent
HOME=Path.home()
CONFIG=HOME/'.config'
DATA=HOME/'.local/share'
STATE=HOME/'.local/state/yrn-clients'
INSTALL=DATA/'yrn-clients'
TOML=HOME/'.codex/config.toml'
SERVICE='yrn-chat-glass.service'
UNIT=CONFIG/'systemd/user'/SERVICE
ENTRY=DATA/'applications/com.spotify.Client.desktop'
RECORD=STATE/'before.json'
APP='/usr/bin/python3'
SCRIPTS=('chat/glass.py','spotify/spotify_launch.py','spotify/spotify_theme.py','spotify/orbit-spotify.css')
COMMAND=INSTALL/'spotify/spotify_launch.py'

def require(ok,message):
    if not ok:raise RuntimeError(message)

def run(*argv):
    return subprocess.check_output(argv,text=True,timeout=55).strip()

def check(path):
    require(path.is_relative_to(HOME) and '..' not in path.parts,'Expected a local path.')
    for item in (path,*path.parents):
        if item==HOME:break
        require(not item.is_symlink(),'Linked target '+item.name)
        if item.exists():require(item.stat().st_uid==os.getuid(),'Unexpected owner for '+item.name)

def assets():
    require(not any(ch in str(HOME) for ch in '%"\n\\$`'),'Unsupported application path.')
    rows={INSTALL/k:(SOURCE/k).read_bytes() for k in SCRIPTS}
    rows[ENTRY]=f'''[Desktop Entry]
Type=Application
Name=Spotify
GenericName=Music Player
Icon=com.spotify.Client
Exec={APP} -B "{COMMAND}" %U
Terminal=false
MimeType=x-scheme-handler/spotify;
Categories=Audio;Music;Player;AudioVideo;
StartupWMClass=spotify
X-GNOME-UsesNotifications=true
X-Flatpak=com.spotify.Client
X-YRN-Orbit=true
'''.encode()
    rows[UNIT]=f'''[Unit]
Description=Glass artwork for the ChatGPT window controls
PartOf=graphical-session.target
After=graphical-session-pre.target
ConditionPathExists=/usr/lib/chatgpt/ChatGPT

[Service]
Type=simple
ExecStart={APP} -B -u "%h/.local/share/yrn-clients/chat/glass.py"
NoNewPrivileges=yes
Restart=on-failure
RestartSec=10
TimeoutStopSec=4

[Install]
WantedBy=graphical-session.target
'''.encode()
    return rows

def put(path,data,prior=None):
    check(path)
    path.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as temp:
        temp.write(data)
        temp.flush()
        os.fsync(temp.fileno())
    try:
        if prior is None:os.link(temp.name,path)
        else:
            require(path.is_file() and path.read_bytes()==prior,'Settings changed while preparing '+path.name)
            os.chmod(temp.name,path.stat().st_mode&0o777)
            os.replace(temp.name,path)
    finally:Path(temp.name).unlink(missing_ok=True)

def fingerprint(path):return hashlib.sha256(path.read_bytes()).hexdigest()
def ctl(*args):return run('/usr/bin/systemctl','--user',*args)

def owned(record,missing=False):
    rows=assets()
    require(set(record['files'])=={str(p.relative_to(HOME)) for p in rows},'Managed paths changed.')
    for path,data in rows.items():
        check(path)
        if missing and not path.exists():continue
        require(path.is_file() and fingerprint(path)==record['files'][str(path.relative_to(HOME))],
                'Missing or modified app asset '+path.name)
    return rows

def status():
    check(RECORD)
    require(RECORD.is_file(),'The client theme is not installed.')
    record=json.loads(RECORD.read_text())
    rows=owned(record)
    require(all(p.read_bytes()==v for p,v in rows.items()),'Installed components differ from this version.')
    check(TOML)
    require(chat_palette.transform(TOML.read_bytes())[1]==chat_palette.TARGET,'ChatGPT colors changed.')
    require(ctl('is-enabled',SERVICE)=='enabled' and ctl('is-active',SERVICE)=='active','Glass is not active.')
    run(APP,'-B',str(COMMAND),'--verify')
    print('Verified ChatGPT appearance and Glass service, Spotify launcher and full cache inventory.')

def restore():
    check(RECORD)
    if not RECORD.exists():return
    record=json.loads(RECORD.read_bytes())
    rows=owned(record,missing=True)
    check(TOML)
    old=TOML.read_bytes()
    fields=chat_palette.transform(old)[1]
    updated=old if fields==record['previous'] else chat_palette.transform(old,record['previous'])[0]
    if UNIT.exists():ctl('disable','--now',SERVICE)
    if old!=updated:put(TOML,updated,old)
    for p,v in rows.items():
        if p.exists():
            require(fingerprint(p)==record['files'][str(p.relative_to(HOME))],'Asset changed during restoration.')
            p.unlink()
    ctl('daemon-reload')
    run('kbuildsycoca6','--noincremental')
    RECORD.unlink()
    print('Original launcher and ChatGPT settings restored. Private Spotify cache retained for running clients.')

def apply():
    if RECORD.exists():return status()
    rows=assets()
    check(TOML)
    before=TOML.read_bytes()
    updated,prior=chat_palette.transform(before)
    for p in rows:
        check(p)
        require(not p.exists(),'Existing user file '+p.name+' would be overwritten.')
    require(not ctl('show',SERVICE,'-p','FragmentPath','--value'),'Existing systemd unit.')
    record={'previous':prior,'files':{str(p.relative_to(HOME)):hashlib.sha256(v).hexdigest() for p,v in rows.items()}}
    # Build first so a missing or incompatible Flatpak has no effect on either app.
    run(APP,'-B',str(SOURCE/'spotify/spotify_launch.py'),'--prepare')
    put(RECORD,json.dumps(record,indent=2).encode())
    try:
        for path,data in rows.items():put(path,data)
        run('desktop-file-validate',str(ENTRY))
        if updated!=before:put(TOML,updated,before)
        ctl('daemon-reload')
        ctl('enable','--now',SERVICE)
        run('kbuildsycoca6','--noincremental')
        status()
    except BaseException:
        restore()
        raise

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode',choices=['apply','restore','verify'])
    args=parser.parse_args()
    if os.geteuid()==0:raise SystemExit('Run in your ordinary KDE user session.')
    os.umask(0o077)
    check(STATE);STATE.mkdir(mode=0o700,parents=True,exist_ok=True)
    check(RECORD)
    fd=os.open(STATE,os.O_DIRECTORY|os.O_RDONLY|os.O_NOFOLLOW)
    try:
        fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        {'apply':apply,'verify':status,'restore':restore}[args.mode]()
    finally:os.close(fd)
if __name__=='__main__':main()
