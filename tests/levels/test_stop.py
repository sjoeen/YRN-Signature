"""Exercise real Qt Alt+F4 and graceful Unix signal paths on a throwaway layer."""
import tempfile,sys,os,json,signal
from pathlib import Path
from unittest.mock import Mock
with tempfile.TemporaryDirectory() as root:
 os.environ.update(HOME=root,XDG_RUNTIME_DIR=root,QT_QPA_PLATFORM='offscreen',
                   DBUS_SESSION_BUS_ADDRESS='unix:path=/nonexistent',DBUS_SYSTEM_BUS_ADDRESS='unix:path=/nonexistent')
 sys.path.insert(0,str(Path(sys.argv[1]).resolve()))
 sys.argv[1:]=['--test']
 from common import Api
 from desktop import Desktop
 from ion_native import handle_stop
 from PyQt6 import sip
 from PyQt6.QtCore import QTimer
 from PyQt6.QtWidgets import QApplication
 app=QApplication(['Workspace'])
 app.setQuitOnLastWindowClosed(False)
 api=Api(Path(root));api.rpc=lambda *a:None
 api.data={'board':[],'motion':False,'free':True}
 d=Desktop(api);d.resize(1100,760);d._layer=True;d.show()
 app.processEvents()
 d.center.show_power=Mock()
 assert not d.close()
 d.center.show_power.assert_called_once()
 app.processEvents()
 assert d.isVisible()
 handle_stop(app,d)
 QTimer.singleShot(30,lambda:signal.raise_signal(signal.SIGTERM))
 QTimer.singleShot(2000,lambda:app.exit(3))
 assert app.exec()==0 and not d.isVisible() and d._service_stop
 d.center.show_power.assert_called_once()
 assert json.loads(api.path.read_text())['board']==[]
 app.removeEventFilter(d)
 sip.delete(d)
 print('PASS Alt+F4 opens power once, service stop saves and exits without a power prompt')
