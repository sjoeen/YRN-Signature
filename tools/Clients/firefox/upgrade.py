"""Upgrade only the previously managed profile when the user leaves Firefox."""
from pathlib import Path
import json,sys,time,os
from hashlib import sha256
import firefox_theme as ff

PRIOR={
    'chrome/userChrome.css':'da978f0218715a2f1ad7b910b83ba348fb1927c447cfbf010ff6bfe6f0bdcdda',
    'chrome/userContent.css':'89c8de4b20fa8689cb0351f85bf030f27cbb5499d06511b6058d8bfeb7302a9e',
    'user.js':'89dce739ef234712a31bcd76cc912f5cf39d83d6bea450066adf9391cb69bd59',
}
NEW='layout.css.prefers-color-scheme.content-override'

def status(path):
    ff.tree(ff.STATE)
    ff.check(ff.BACKUP)
    r=json.loads(ff.BACKUP.read_bytes())
    if r.get('created')==ff.FILES:
        ff.verify()
        return 'installed'
    ff.require(r.get('created')==PRIOR and ff.identity(path)==dict(r_identity(r),created=ff.FILES),'Unrecognized setup.')
    ff.require(set(r['original'])==set(ff.WANT)-{NEW} and type(r['made_chrome'])==bool,'Invalid prior preferences.')
    ff.require(all(x is None or x in ff.VALID[k] for k,x in r['original'].items()),'Invalid previous value.')
    for name,digest in PRIOR.items():
        ff.check(path/name)
        ff.require(sha256((path/name).read_bytes()).hexdigest()==digest,'Preserving subsequent changes.')
        ff.require(sha256((ff.PACKAGE/name).read_bytes()).hexdigest()==ff.FILES[name],'Changed source.')
    return 'pending'

def r_identity(r):
    return {k:r[k] for k in ('version','profile','inode')}

def upgrade(path):
    with ff.exclusive(path):
        if status(path)=='installed':return
        old=ff.BACKUP.read_bytes()
        r=json.loads(old)
        now,_=ff.prefs((path/'prefs.js').read_bytes())
        r['original'][NEW]=now[NEW]
        ff.inspect_prefs(path,r)
        r.update(ff.identity(path))
        changes=[]
        try:
            for name in ff.FILES:
                p=path/name
                prior=p.read_bytes()
                ff.require(sha256(prior).hexdigest()==PRIOR[name],'Customization changed before update.')
                content=(ff.PACKAGE/name).read_bytes()
                ff.save(p,content,prior)
                changes.append((p,prior,content))
            revised=json.dumps(r,indent=2).encode()
            ff.save(ff.BACKUP,revised,old)
            changes.append((ff.BACKUP,old,revised))
            ff.verify()
        except BaseException:
            for p,prior,current in reversed(changes):ff.save(p,prior,current)
            raise

if __name__=='__main__':
    os.umask(0o077)
    if sys.argv[1:] not in (['apply'],['status'],['wait']):raise SystemExit('Expected apply, status or wait.')
    path=ff.profile()
    state=status(path)
    if sys.argv[1]=='status' or state=='installed':print(state);sys.exit(0)
    while True:
        try:upgrade(path);break
        except RuntimeError as e:
            if str(e)!='Exit Firefox completely before changing its profile.' or sys.argv[1]!='wait':raise
            time.sleep(5)
    print('Firefox theme updated. Prior preferences retained.')
