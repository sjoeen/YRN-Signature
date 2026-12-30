"""Offline package checks. The native DBus tests run separately inside private KDE."""
import json,os,sys,tempfile,configparser
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path('tools').resolve()))
with tempfile.TemporaryDirectory() as root:
    directory=Path(root)
    for name,folder in zip(('XDG_DATA_HOME','XDG_CONFIG_HOME','XDG_STATE_HOME'),('data','config','state')):
        os.environ[name]=str(directory/folder)
    import appearance as theme
    import quiet_levels,swipe
    assert theme.DATA.parent==directory
    theme.STATE.mkdir(parents=True,exist_ok=True)
    assets=theme.files()
    assert assets['color-schemes/YRNOrbit.colors']==assets['plasma/desktoptheme/yrn-orbit/colors']
    cp=configparser.ConfigParser();cp.read_string(assets['color-schemes/YRNOrbit.colors'].decode())
    assert cp['Colors:View']['BackgroundNormal']=='23,21,33'
    assert cp['Colors:Window']['BackgroundNormal']=='33,28,48'
    for path in ('kwin/decorations/org.yrn.signature.glass','kwin/tabbox/yrn-glass-home','plasma/desktoptheme/yrn-orbit'):
        assert json.loads(assets[path+'/metadata.json'])['KPlugin']['Id']==Path(path).name
    assert assets['konsole/YRNGlass.profile'] and assets['konsole/YRNGlass.colorscheme']
    assert json.loads((swipe.SOURCE/'metadata.json').read_bytes())['KPlugin']['Id']==swipe.ID
    assert len(quiet_levels.STEPS)==4
    assert 'AdjustBrightnessStep' in quiet_levels.BODY
    print('PASS package IDs, palette, startup profiles, four brightness bindings')
    old={k:theme.MISSING for k in theme.TARGET}
    old.update({theme.PALETTE:'BreezeLight',theme.PLASMA:'kubuntu','portal':'prefer-light'})
    values=old.copy()
    def save(k,v):values[k]=v
    def fail(k,v):
        if v=='yrn-glass-home':raise RuntimeError('simulated KWin failure')
        save(k,v)
    def refuse(fn,what):
        try:fn()
        except RuntimeError as exc:assert what in str(exc),(what,exc)
        else:raise AssertionError(what)
    with patch.object(theme,'read',side_effect=values.get),patch.object(theme,'write',side_effect=save),patch.object(theme.time,'sleep'),patch.object(theme,'run',return_value='org.yrn.signature.glass'):
        with patch.object(theme,'write',side_effect=fail):
            refuse(theme.apply,'simulated')
        assert values==old and not theme.BACKUP.exists()
        theme.apply();theme.apply();theme.verify()
        assert values==theme.TARGET
        file=theme.DATA/'konsole/YRNGlass.profile'
        file.write_text('custom');refuse(theme.restore,'edited')
        assert file.read_text()=='custom'
        file.write_bytes(assets['konsole/YRNGlass.profile'])
        values[theme.PLASMA]='custom';refuse(theme.restore,'later preference')
        values[theme.PLASMA]='yrn-orbit'
        theme.restore();theme.restore()
        assert values==old and not theme.BACKUP.exists()
        print('PASS conflict protection, forced rollback, reapply and exact settings restoration')
