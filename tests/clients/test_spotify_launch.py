"""Run against staged helper files. No real client, session bus or network access."""
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import shutil
import stat
import sys
import tempfile
from unittest.mock import patch
from zipfile import ZipFile

here = Path(__file__).resolve().parent
files = Path(sys.argv[1]).resolve() if len(sys.argv)>1 else here
with tempfile.TemporaryDirectory(dir=here) as root:
    scratch = Path(root)
    package = scratch/'package'
    package.mkdir()
    for name in ('spotify_launch.py','spotify_theme.py','orbit-spotify.css'):
        src = files/name
        if not src.exists() and files == here:
            src = here.parent/'spotify'/name
        shutil.copyfile(src,package/name)
    sys.path.insert(0,str(package))
    import spotify_launch as runner
    import spotify_theme as style
    assert runner.HERE == package and style.CSS.parent == package
    os.environ['XDG_CACHE_HOME'] = str(scratch/'cache with spaces')
    os.environ['HOME'] = str(scratch)
    os.umask(0o077)
    def refuse(fn,expected):
        try: fn()
        except expected: return
        raise AssertionError('Expected failure')
    def create_app(name):
        deploy = scratch/'app'/runner.APP/'x86_64/stable'/name
        src = deploy/'files'
        (src/'bin').mkdir(parents=True)
        (src/style.APPS).mkdir(parents=True)
        for exe in ('bin/spotify','extra/share/spotify/spotify'):
            (src/exe).write_bytes(b'dummy fixture')
            (src/exe).chmod(0o700)
        (src/'bin/entry').symlink_to('spotify')
        for archive,names in style.STYLES.items():
            with ZipFile(src/style.APPS/archive,'w') as z:
                z.writestr('index.html','<link href="'+names[0]+'">')
                for name in names:
                    z.writestr(name,':root {--background-base:#000}')
                z.writestr('untouched.js','no changes')
        return deploy

    initial = create_app('A'*64)
    source = initial/'files'
    original = (source/style.APPS/'xpui.spa').read_bytes()
    cache = Path(os.environ['XDG_CACHE_HOME'])/'yrn-spotify'
    proc, launched = [],[]
    live = [initial]
    def info(cmd,**kwargs):
        assert cmd==['/usr/bin/flatpak','info','--user','--show-location','com.spotify.Client']
        proc.append(cmd)
        return str(live[0])+'\n'
    def execv(exe,args):
        assert exe==args[0]=='/usr/bin/flatpak'
        launched.append(args)
    with patch.object(runner.subprocess,'check_output',side_effect=info), \
            patch.object(runner.os,'execv',side_effect=execv), \
            patch.object(style,'build', wraps=style.build) as build:
        refuse(lambda:runner.main(['--verify']),FileNotFoundError)
        assert not cache.exists()
        with ThreadPoolExecutor(max_workers=8) as pool:
            paths = list(pool.map(lambda _:runner.themed(),range(8)))
        assert len(set(paths))==1 and build.call_count==1
        target = paths[0]
        assert stat.S_IMODE(cache.stat().st_mode) == 0o700
        assert stat.S_IMODE(target.stat().st_mode) == 0o700
        assert original == (source/style.APPS/'xpui.spa').read_bytes()
        assert (target/'bin/entry').read_bytes()==b'dummy fixture'
        with ZipFile(target/style.APPS/'xpui.spa') as z:
            assert z.read('xpui-snapshot.css').endswith(style.CSS.read_bytes())
            assert z.read('untouched.js')==b'no changes'
        runner.main(['--prepare'])
        runner.main(['--verify'])
        assert not launched
        print('PASS first build, private cache, eight concurrent launches, preflight, exact resource checks')
        uris = ['spotify:track:AAAA?si=test','spotify:search:example%20query','spotify://album/id']
        runner.main([])
        runner.main(uris)
        assert launched[0]==['/usr/bin/flatpak','run','--user','--branch=stable','--arch=x86_64',
                              '--app-path='+str(target),'--command=spotify','--file-forwarding',
                              'com.spotify.Client','@@u','@@']
        assert launched[1]==launched[0][:-1]+uris+['@@']
        for bad in ('--arg','@@','@@u','spotify:', 'spotify: ', 'file:///tmp/a','https://example.com','spotify:bad\n'):
            refuse(lambda:runner.main([bad]),SystemExit)
        assert len(launched)==2
        print('PASS argument boundaries, empty launch, URI forwarding, invalid scheme and marker rejection')
        style.CSS.write_bytes(style.CSS.read_bytes()+b'\n')
        new=runner.themed()
        assert new!=target and build.call_count==2
        live[0]=create_app('B'*64)
        updated=runner.themed()
        assert updated not in (target,new) and build.call_count==3
        print('PASS automatic refresh for CSS and new Flatpak releases')
        (updated/'bin/spotify').write_bytes(b'bad')
        refuse(lambda:runner.main(['--verify']),ValueError)
        runner.main(uris)
        assert launched[-1]==[arg for arg in launched[1] if not arg.startswith('--app-path=')]
        live[0]=create_app('C'*64)
        with patch.object(style,'build',side_effect=ValueError('Unsupported resources')):
            runner.main([])
            assert launched[-1]==[arg for arg in launched[0] if not arg.startswith('--app-path=')]
            refuse(lambda:runner.main(['--prepare']),ValueError)
        assert not list(cache.glob('.prepare-*'))
        with patch.object(runner,'release',side_effect=(initial/'files',live[0]/'files')):
            style.CSS.write_bytes(style.CSS.read_bytes()+b'\n')
            refuse(lambda:runner.themed(),RuntimeError)
        assert not list(cache.glob('.prepare-*'))
        print('PASS changed cache refusal, untouched fallback, failed-build cleanup, mid-build update guard')
        for letter,missing in zip('DEF', ('xpui-snapshot.css','pip-mini-player-snapshot.css','login.css')):
            live[0]=create_app(letter*64)
            archive,names=next((a,n) for a,n in style.STYLES.items() if missing in n)
            with ZipFile(live[0]/'files'/style.APPS/archive,'w') as z:
                z.writestr('index.html','<link href="'+names[0]+'">')
                for name in names:
                    if name!=missing:z.writestr(name,':root {--background-base:#000}')
            refuse(lambda:runner.main(['--prepare']),ValueError)
            runner.main(uris)
            assert launched[-1]==[arg for arg in launched[1] if not arg.startswith('--app-path=')]
            assert not list(cache.glob('.prepare-*'))
        print('PASS missing main, mini-player or login stylesheet keeps the original launcher and links')
        cache.rename(cache.parent/'renamed')
        cache.symlink_to('renamed',target_is_directory=True)
        refuse(lambda:runner.themed(),ValueError)
        assert cache.is_symlink()
        print('PASS symlink guard')
