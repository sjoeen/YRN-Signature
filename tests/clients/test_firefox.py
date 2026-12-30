"""Run against temporary HOME only. No Firefox service or live profile access."""
from pathlib import Path
import os,sys,tempfile,json,subprocess,fcntl,hashlib
from unittest.mock import patch
from contextlib import contextmanager
from types import SimpleNamespace
here=Path(__file__).resolve().parent
sys.path.insert(0,str(Path(sys.argv[1]).resolve()))
import firefox_theme as ff

@contextmanager
def profile():
    with tempfile.TemporaryDirectory(dir=here) as tmp:
        home=Path(tmp);root=home/'snap/firefox/common/.mozilla/firefox';p=root/'fixture.default'
        p.mkdir(parents=True)
        cfg=root/'profiles.ini'
        cfg.write_text('[General]\nStartWithLastProfile=1\nVersion=2\n[Profile0]\nIsRelative=1\nPath=fixture.default\nDefault=1\n')
        prefs=p/'prefs.js'
        prefs.write_bytes(b'// Preferences\r\nuser_pref("independent", "leave me alone");\r\n')
        prefs.chmod(0o600)
        state=home/'.local/state/yrn-firefox'
        with patch.multiple(ff,HOME=home,ROOT=root,STATE=state,BACKUP=state/'before.json'):
            yield SimpleNamespace(home=home,p=p,cfg=cfg,prefs=prefs,state=state)
def refusal(fn,reason=''):
    try:fn()
    except (RuntimeError,OSError,ValueError,ff.ConfigError) as e:
        assert reason in str(e),e
        return
    raise AssertionError(fn)
def invocation(x,name):
    result=subprocess.run([sys.executable,'-B',str(Path(ff.__file__)),name],env={'HOME':str(x.home),'PATH':'/usr/bin:/bin','LANG':'C.UTF-8'},text=True,capture_output=True)
    assert result.returncode==0,result.stderr
    return json.loads(result.stdout)
def launch(x):
    lines=[]
    for key,value in ff.WANT.items():
        lines.append(f'user_pref("{key}", {value});\n'.encode())
    x.prefs.write_bytes(b''.join(lines)+b'user_pref("independent", "unchanged");\r\n')

with profile() as x:
    orig=x.prefs.read_bytes()
    assert invocation(x,'apply')==dict(installed=True,preferences_saved=False)
    assert x.prefs.read_bytes()==orig
    assert not (x.p/'.parentlock').exists()
    assert invocation(x,'verify')==ff.apply()
    assert not ff.BACKUP.stat().st_mode & 0o077
    assert 'independent' not in ff.BACKUP.read_text()
    assert sorted(str(p.relative_to(x.state)) for p in x.state.glob('**/*'))==['before.json']
    assert all((x.p/n).read_bytes()==(ff.PACKAGE/n).read_bytes() for n in ff.FILES)
    assert invocation(x,'restore')=={'installed':False}
    assert sorted(f.name for f in x.p.iterdir())==['prefs.js']
    assert x.prefs.read_bytes()==orig
    assert invocation(x,'restore')=={'installed':False}
    print('PASS isolated CLI install/reapply/verify/restore, no unrelated preferences in backup')

with profile() as x:
    ff.apply();launch(x)
    assert ff.verify()['preferences_saved']
    ff.restore()
    assert x.prefs.read_bytes()==b'user_pref("independent", "unchanged");\r\n'
    assert x.prefs.stat().st_mode & 0o777==0o600
    print('PASS Firefox-created prefs removed, unrelated newer values and CRLF preserved')

with profile() as x:
    x.prefs.write_bytes(b'user_pref("browser.tabs.inTitlebar", 1);\nuser_pref("toolkit.legacyUserProfileCustomizations.stylesheets", false);\n')
    orig=x.prefs.read_bytes()
    d=x.p/'chrome';d.mkdir();(d/'own.css').write_bytes(b'test')
    ff.apply();launch(x);ff.restore()
    assert x.prefs.read_bytes()==orig+b'user_pref("independent", "unchanged");\r\n'
    assert (d/'own.css').read_bytes()==b'test'
    print('PASS restores prior int and boolean while preserving unrelated chrome assets')

for name in ff.FILES:
    with profile() as x:
        (x.p/'chrome').mkdir()
        (x.p/name).write_bytes(b'custom')
        refusal(ff.apply,'existing')
        assert (x.p/name).read_bytes()==b'custom' and not ff.BACKUP.exists()
    with profile() as x:
        ff.apply();(x.p/name).write_bytes(b'custom')
        refusal(ff.restore,'edited');refusal(ff.apply,'edited')
        assert ff.BACKUP.exists() and all((x.p/n).exists() for n in ff.FILES)
print('PASS refuses all preexisting and subsequently edited customization files')

with profile() as x:
    ff.apply();launch(x)
    x.prefs.write_bytes(x.prefs.read_bytes().replace(b', 0);',b', 2);'))
    refusal(ff.restore,'later');assert ff.BACKUP.exists()
    x.cfg.write_text(x.cfg.read_text()+'\n[Profile1]\nIsRelative=1\nPath=other\n')
    refusal(ff.restore,'unambiguous')
with profile() as x:
    ff.apply(); x.p.rename(x.p.with_name('renamed'))
    x.p.mkdir();x.prefs.touch()
    refusal(ff.restore,'different Firefox')
for key in ('../bad','/tmp/foo','bad/name'):
    with profile() as x:
        x.cfg.write_text(x.cfg.read_text().replace('fixture.default',key))
        refusal(ff.apply,'Unsafe')
with profile() as x:
    x.cfg.write_text(x.cfg.read_text()+'\n[Install123]\nDefault=elsewhere\n')
    refusal(ff.apply,'different profile')
with profile() as x:
    x.prefs.write_bytes(b'user_pref("browser.tabs.inTitlebar", 0);\n'*2)
    refusal(ff.apply,'duplicate')
print('PASS mismatched/recreated profiles, later changed preferences, ambiguous registry, escapes and duplicate prefs rejected')

for name in ('chrome','chrome/userChrome.css','user.js','.parentlock','prefs.js','../profiles.ini'):
    with profile() as x:
        target=x.p/name
        target.parent.mkdir(exist_ok=True)
        target.unlink(missing_ok=True)
        target.symlink_to(x.home/'no-such-link')
        refusal(ff.apply,'Unsafe')
with profile() as x:
    os.link(x.prefs,x.home/'copy')
    refusal(ff.apply,'Unsafe')
with profile() as x:
    x.state.parent.mkdir(parents=True);x.state.symlink_to(x.home)
    refusal(ff.apply,'Unsafe')
with profile() as x:
    ff.apply(); ff.BACKUP.rename(x.home/'old'); ff.BACKUP.symlink_to(x.home/'old')
    refusal(ff.restore,'Unsafe')
print('PASS source/target symlink and hardlink safety')

with profile() as x:
    fd=(x.p/'.parentlock').open('w')
    for lock in (fcntl.lockf,fcntl.flock):
        lock(fd,fcntl.LOCK_EX)
        r=subprocess.run([sys.executable,'-B',str(Path(ff.__file__)),'apply'],env={'HOME':str(x.home)},capture_output=True)
        assert r.returncode and b'Exit Firefox' in r.stderr
        lock(fd,fcntl.LOCK_UN)
    fd.close()
    assert not ff.BACKUP.exists() and not (x.p/'chrome').exists()
    print('PASS refuses live POSIX and flock locks')
with profile() as x:
    original=ff.save
    def abort(path,*args,**kw):
        if path.name=='user.js':raise RuntimeError('interrupted')
        original(path,*args,**kw)
    with patch.object(ff,'save',side_effect=abort):refusal(ff.apply,'interrupted')
    assert not ff.BACKUP.exists() and not (x.p/'chrome').exists()
    print('PASS rollback after failure writing final preference file')
