"""Exercise the tab canvas mapping without WebEngine or a graphical session."""
import sys
from pathlib import Path
from unittest.mock import Mock, patch
from types import SimpleNamespace as NS
sys.path.insert(0,str(Path('desktop').resolve()))
if 'patched' in sys.argv:sys.path.insert(0,str(Path(__file__).resolve().parent))
from browser_tabs import Tabs,Qt,QPalette,QColor
for mode in ['Dark','System']:
 for scheme in Qt.ColorScheme:
  for light in [False,True]:
   palette=QPalette()
   palette.setColor(QPalette.ColorRole.Window,QColor('#eeeeee' if light else '#211c30'))
   v=Mock()
   owner=NS(api=Mock(),web=Mock());owner.api.get.return_value={'scheme':mode}
   with patch('browser_tabs.QApplication') as app:
    app.styleHints.return_value.colorScheme.return_value=scheme
    app.palette.return_value=palette
    Tabs.colors(owner,v)
   dark=mode=='Dark' or scheme==Qt.ColorScheme.Dark or (scheme==Qt.ColorScheme.Unknown and not light)
   v.page.return_value.setBackgroundColor.assert_called_once_with(QColor('#171521' if dark else '#ffffff'))
   v.settings.return_value.setAttribute.assert_called_once_with(owner.web.QWebEngineSettings.WebAttribute.ForceDarkMode,mode=='Dark')
print('PASS 12 browser canvas and dark-mode combinations')
