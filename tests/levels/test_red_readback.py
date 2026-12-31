"""Guard adjacent Night Light steps against a stale KWin reply, without a live bus."""
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch
import subprocess
import sys
sys.path[:0]=[str(Path(arg).resolve()) for arg in sys.argv[1:]]
import system_native as native

with ExitStack() as stack:
    for obj,name in [(native.dbus,'SessionBus'),(native.dbus,'SystemBus'),(subprocess,'Popen')]:
        stack.enter_context(patch.object(obj,name,side_effect=AssertionError('Unexpected external operation')))
    values=[native.night_kelvin(step) for step in range(1,101)]
    assert all(a>b for a,b in zip(values,values[1:]))
    assert (values[0],values[59],values[-1])==(6425,2000,1000)
    assert all(native.night_strength(k)==i for i,k in enumerate(values,1))
    stack.enter_context(patch.object(native.time,'sleep'))
    for before,after in [(60,61),(61,60),(80,81),(99,100),(100,99)]:
        old=native.night_kelvin(before)
        target=native.night_kelvin(after)
        keys=dict(NightTemperature=str(old),Active='true',Mode='Constant')
        previous=dict(available=True,enabled=True,running=True,manual=True,inhibited=False,target=old)
        desired=dict(previous,target=target)
        with patch.object(native,'night_status',side_effect=[previous,previous,desired]) as read, \
             patch.object(native,'_night_key',side_effect=keys.__getitem__), \
             patch.object(native,'_night_write',side_effect=keys.__setitem__):
            status=native.set_night(None,dict(enabled=True,strength=after))
            assert status['target']==target,(before,after,status['target'],target)
            assert keys['NightTemperature']==str(target)
            assert read.call_count==3
    print('PASS all 100 Red light steps and adjacent delayed KWin readback')
