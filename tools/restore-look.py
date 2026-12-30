#!/usr/bin/python3 -B
"""Return only Ion and its pointer to the working build before the six design choices."""
from pathlib import Path
import hashlib, os, sys, tarfile, tempfile, subprocess
import deploy

def restore_look():
    if os.geteuid()==0:raise SystemExit('Run this as the signed-in Kubuntu user.')
    os.umask(0o077)
    root=Path(__file__).resolve().parent
    archive=root/'backups'/'before-designs.tar.gz'
    with tempfile.TemporaryDirectory(dir=root/'backups',prefix='restore-') as tmp:
        with archive.open('rb') as raw:
            if hashlib.file_digest(raw,'sha256').hexdigest()!='95b081908053c8291eaf8b1f07a5ad501a690d7197d043249d1adb42cc447e78':
                raise SystemExit('The earlier Ion backup has changed. No changes made.')
            raw.seek(0)
            with tarfile.open(fileobj=raw,mode='r:gz') as source:
                source.extractall(tmp,members=[m for m in source if m.name.startswith('ion-dev/') and m.isfile()],filter='data')
        source=Path(tmp)/'ion-dev'
        if not (source/'ion_native.py').is_file():raise SystemExit('Backup is missing the launcher.')
        import screenshots
        toolbar=screenshots.managed() and screenshots.ENTRY.read_bytes()==screenshots.BODY.encode()
        if toolbar:screenshots.apply(screenshots.accelerator(),region_only=True)
        try:deploy.deploy(False,source)
        except BaseException:
            if toolbar:screenshots.apply(screenshots.accelerator())
            raise
    subprocess.run([str(root/'prism.py'),'restore'],check=True)

if __name__=='__main__':
    if sys.argv[1:]:raise SystemExit('Usage: ./restore-look.py')
    restore_look()
