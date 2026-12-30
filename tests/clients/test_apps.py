"""Isolated profile tests. No real desktop or browser connections."""
import os,sys,tempfile,json,shutil
from pathlib import Path
from unittest.mock import patch
ROOT=Path(sys.argv[1] if len(sys.argv)>1 else 'outputs/Clients').resolve()
sys.path[:0]=[str(ROOT),str(ROOT.parent/'ion-dev' if (ROOT.parent/'ion-dev').is_dir() else ROOT.parents[1]/'desktop')]
import clients as a,backend
from chat import chat_palette
from subprocess import check_call
original=b"""# unrelated\r\n[desktop]\r\nappearanceTheme = "dark"\r\naccessibilityHighContrast = true\r\n[desktop.appearanceDarkChromeTheme]\r\naccent = "#a67df2"\r\naccentSource = "chatgpt"\r\ncontrast = 60\r\nink = "#d4bfff"\r\nopaqueWindows = false\r\nsurface = "#181818" # Test\r\n[desktop.appearanceDarkChromeTheme.fonts]\r\n"""
flat={'Spotify':('/usr/bin/flatpak','run','com.spotify.Client')}
with tempfile.TemporaryDirectory() as base:
    h=Path(base);state=h/'.local/state/yrn-clients'
    state.mkdir(parents=True)
    (h/'.codex').mkdir()
    cfg=h/'.codex/config.toml'
    cfg.write_bytes(original);cfg.chmod(0o600)
    scripts=h/'.local/share/yrn-clients'
    with patch.multiple(a,HOME=h,INSTALL=scripts,TOML=cfg,UNIT=h/'.config/systemd/user'/a.SERVICE,
      ENTRY=h/'.local/share/applications/com.spotify.Client.desktop',STATE=state,RECORD=state/'before.json',
      COMMAND=scripts/'spotify/spotify_launch.py'),patch.object(backend,'HOME',h),patch.object(backend,'tool',return_value=None):
        def fake(*v):
            if v[0]=='desktop-file-validate':check_call(v)
            if v[0]=='/usr/bin/systemctl':return {'is-active':'active','is-enabled':'enabled'}.get(v[2],'')
            return ''
        def expect_failure(fn):
            try:fn()
            except (RuntimeError,ValueError):return
            raise AssertionError('Should have refused')
        with patch.object(a,'run',side_effect=fake):
            assert backend.app_command('Spotify',flat)==flat['Spotify']
            a.apply();a.status();a.apply()
            assert cfg.stat().st_mode&0o777==0o600
            assert chat_palette.transform(cfg.read_bytes())[1]==chat_palette.TARGET
            assert set(json.loads(a.RECORD.read_bytes())['previous'])==set(chat_palette.TARGET)
            assert backend.app_command('Spotify',flat)==('/usr/bin/python3','-B',str(a.COMMAND))
            assert backend.app_command('Spotify',{}) is None
            with patch.object(backend,'flatpaks',return_value=flat):
                assert backend.startup_state('Spotify') is False
                with patch.object(backend.os,'access',return_value=False):
                    assert backend.app('Spotify','startupOn')
                launch=backend.startup('Spotify')
                assert '"/usr/bin/flatpak" "run" "com.spotify.Client"' in launch.read_text()
                assert backend.startup_state('Spotify') and backend.app('Spotify','startupOff')
                with patch.object(backend.os,'access',return_value=True):
                    assert backend.app('Spotify','startupOn')
                assert '"/usr/bin/gtk-launch" "com.spotify.Client"' in launch.read_text()
                assert backend.startup_state('Spotify') and backend.app('Spotify','startupOn')
            text=a.ENTRY.read_bytes()
            a.ENTRY.write_text('hand edited');expect_failure(a.restore);a.ENTRY.write_bytes(text)
            changed=cfg.read_bytes()
            cfg.write_bytes(changed.replace(b'#171521',b'#171520'));expect_failure(a.restore)
            cfg.write_bytes(changed.replace(b'contrast = 60',b'contrast = 70'))
            a.restore();a.restore()
            assert backend.startup_state('Spotify')
            startup=launch.read_text()
            assert backend.app('Spotify','startupOff') and not launch.exists()
            early=startup.replace('"/usr/bin/gtk-launch" "com.spotify.Client"',f'"/usr/bin/python3" "-B" "{a.COMMAND}"')
            launch.write_text(early.replace('spotify_launch.py','other.py'))
            assert backend.startup_state('Spotify') is None
            expect_failure(lambda:backend.app('Spotify','startupOff'))
            launch.write_text(early)
            assert backend.startup_state('Spotify') and backend.app('Spotify','startupOff')
            assert not launch.exists()
            print('PASS Spotify sign-in enable, refresh, fallback, theme removal, foreign commands and disable')
            assert cfg.read_bytes()==original.replace(b'contrast = 60',b'contrast = 70')
            assert backend.app_command('Spotify',flat)==flat['Spotify']
            assert not a.UNIT.exists() and not a.ENTRY.exists()
            a.ENTRY.write_text('private');expect_failure(a.apply)
            assert a.ENTRY.read_text()=='private'
            a.ENTRY.unlink()
        def broken(*args):
            if 'enable' in args:raise RuntimeError('simulated failure')
            return fake(*args)
        with patch.object(a,'run',side_effect=broken):expect_failure(a.apply)
        assert not a.RECORD.exists() and not a.UNIT.exists() and not a.ENTRY.exists()
        assert cfg.read_bytes()==original.replace(b'contrast = 60',b'contrast = 70')
print('PASS theme-only four-field change, route, duplicate install, conflict guards, failed installation and restore')
