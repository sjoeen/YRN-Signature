import sys
from pathlib import Path
from unittest.mock import patch,MagicMock
sys.path.insert(0,sys.argv[1])
import device_settings as dev
bus=MagicMock()
d={'naturalScroll': True,'touchpad':True,'pointer':True,'supportsNaturalScroll':True,
   'vendor':1739,'product':52992,'name':'test pointer','tapToClick':False,'tapFingerCount':3}
with patch.object(dev.dbus,'SessionBus',return_value=bus),patch.object(dev.Path,'glob',return_value=[Path('event3')]),patch.object(dev,'props',return_value=d),patch.object(dev,'method',return_value=True) as method:
 assert len(dev.read('Touchpad')['switches'])==2 and not method.called
 for key,val in [('Touchpad/enabled',True),('Touchpad/tapToClick',2),('Mouse/tapToClick',True),('Touchpad/leftHanded',True)]:
    try:dev.update(key,val)
    except ValueError:continue
    raise AssertionError(key)
 assert not method.called
 assert dev.update('Touchpad/tapToClick',True) and method.call_count==2
 assert method.call_args_list[0].args[4]=='Set' and method.call_args_list[1].args[4]=='Get'
 try:dev.update('Touchpad/tapToClick',False)
 except ValueError:pass
 else:raise AssertionError('Readback mismatch ignored')
print('PASS pointer capabilities, isolated reads, action scope and denied write recovery')
