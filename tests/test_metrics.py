from pathlib import Path
import sys,os
from unittest.mock import patch
from threading import Thread
sys.path.insert(0,str(Path('desktop').resolve()))
import metrics as m
import tools_native as t
from common import Api,STYLE
from PyQt6.QtWidgets import QApplication
from PyQt6.QtTest import QTest
assert Path.home().parent==Path('work').resolve()
assert os.environ['QT_QPA_PLATFORM']=='offscreen'
assert os.environ['DBUS_SESSION_BUS_ADDRESS'].endswith('/nonexistent')
home=Path.home()
def fake(p):
    return home/Path(p).relative_to('/')
def set_file(p,value):
    dest=fake(p)
    dest.parent.mkdir(parents=True,exist_ok=True)
    dest.write_text(str(value))
def reset():
    m._previous=None
    m._last=0
    m._cache={}
    m._profile={}
    m._last_power=0
with patch.object(m,'Path',fake):
    # In these fixtures Path('/foo') is redirected once. _read accepts an already
    # redirected Path too, so its wrapper needs to leave the fake root in place.
    def sandbox(p):
        return Path(p) if Path(p).is_relative_to(home) else fake(p)
    m.Path=sandbox
    assert m._linux({})==(None,None,{})
    c='/sys/class/drm/card1/'
    set_file(c+'device/vendor','0x8086')
    set_file(c+'gt/gt0/rps_act_freq_mhz','951')
    set_file(c+'gt/gt0/rps_max_freq_mhz','1521')
    set_file('/sys/class/drm/card1-DP-1/device/gpu_busy_percent','10')
    out={};m._graphics(out)
    assert out==dict(gpuName='Intel graphics',gpuMHz=951,gpuMaxMHz=1521),out
    set_file(c+'gt/gt0/rps_act_freq_mhz','0')
    out={};m._graphics(out)
    assert out['gpuMHz']==0 and 'gpu' not in out
    set_file('/sys/class/drm/card2/device/vendor','0x1002')
    set_file('/sys/class/drm/card2/device/gpu_busy_percent','33')
    out={};m._graphics(out)
    assert out==dict(gpuName='AMD graphics',gpu=33),out
    set_file('/sys/class/drm/card2/device/gpu_busy_percent','101')
    out={};m._graphics(out)
    assert out['gpuMHz']==0 and 'gpu' not in out
    print('PASS missing sensors, Intel MHz, connector filtering, real utilization priority and limits')
    set_file('/sys/class/power_supply/ADP1/type','Mains')
    set_file('/sys/class/power_supply/ADP1/online','1')
    b='/sys/class/power_supply/BAT0/'
    for key,value in dict(type='Battery',capacity=100,status='Full',energy_full=53000000,energy_full_design=73000000,cycle_count=159,power_now=0).items():
        set_file(b+key,value)
    out={};m._battery(out)
    assert out==dict(battery=100,status='Full',plugged=True,health=72.6,cycles=159),out
    set_file(b+'status','Charging');set_file(b+'power_now',23000000)
    out={};m._battery(out)
    assert out['watts']==23 and 'seconds' not in out
    set_file('/sys/class/power_supply/ADP1/online','0')
    for key,value in dict(status='Discharging',capacity=55,energy_now=10500000,power_now=7000000).items():
        set_file(b+key,value)
    out={};m._battery(out)
    assert not out['plugged'] and out['watts']==7 and out['seconds']==5400
    for key,value in dict(power_now=0,current_now=1000000,voltage_now=10500000).items():
        set_file(b+key,value)
    out={};m._battery(out)
    assert out['watts']==10.5 and out['seconds']==3600
    set_file(b+'capacity','102')
    out={};m._battery(out)
    assert 'battery' not in out
    set_file(b+'scope','Device');out={};m._battery(out)
    assert 'status' not in out and 'battery' not in out
    print('PASS plugged, unplugged, charging, discharging, units, health, missing and invalid battery data')
    set_file('/proc/meminfo','MemTotal:  4000 kB\nMemAvailable:  1000 kB\nSwapFree:    750 kB\nSwapTotal:    2000 kB\n')
    set_file('/proc/uptime','127.75 89.4')
    set_file('/proc/stat','cpu  0 0 0 1000 0 0 0 0')
    set_file('/proc/cpuinfo','model name : Intel(R) Fake(TM) CPU')
    def proc(num,comm,ticks,start=55):
        set_file(f'/proc/{num}/stat',f"{num} ({comm}) S 0 0 0 0 0 0 0 0 0 0 {ticks} 0 0 0 0 0 0 0 {start} 0 200")
    for i,app in enumerate(('code','firefox','konsole','obsidian','code'),1):proc(i,app,10)
    proc(6,'unrelated',0)
    set_file('/proc/7/stat','7 (code) S '+'x '*20+'3 7')
    reset()
    with patch.object(m,'_get_profile',return_value={'profile':'balanced'}),patch.object(m.time,'monotonic',return_value=100) as clock:
        first=m.metrics()
        assert first['used']==3000*1024 and first['ram']==75
        assert first['swap']==1250*1024 and first['uptime']==127 and first['cpuName']=='Intel Fake CPU'
        assert 'cpu' not in first
        assert set(first['apps'])=={'VS Code','Browser','Terminal','Obsidian'}
        assert first['apps']['VS Code']['ram']==400*os.sysconf('SC_PAGE_SIZE')
        set_file('/proc/stat','cpu  20 0 0 1080 0 0 0 0')
        proc(1,'code',15)
        proc(2,'firefox',18)
        proc(3,'konsole',2222,start=123456)
        proc(4,'obsidian',11)
        proc(5,'code',11)
        clock.return_value=100.5
        assert m.metrics()==first
        clock.return_value=101.5
        current=m.metrics()
        assert current['cpu']==20 and current['apps']['Browser']['cpu']==8
        assert current['apps']['VS Code']['cpu']==6
        assert current['apps']['Obsidian']['cpu']==1
        assert 'cpu' not in current['apps']['Terminal']
        set_file('/proc/meminfo','MemTotal: 1024 kB\nMemAvailable: 4000 kB')
        set_file('/proc/stat','cpu NaN * x % 0')
        clock.return_value=103
        current=m.metrics()
        assert not {'ram','used','cpu'} & current.keys()
    print('PASS RAM, swap, uptime, process aggregation, PID reuse, malformed data, caching and CPU deltas')
app=QApplication(['Test']);app.setStyle('Fusion');app.setStyleSheet(STYLE)
api=Api(home)
events=[]
def rpc(name,args,cb):
    events.append(name)
    if name=='metrics':cb(dict(battery=65,status='Charging',cpu=20,ram=15,gpu=55,apps=first['apps']),None)
    elif name=='appStatus':cb({x:dict(running=True) for x in first['apps']},None)
    else:raise AssertionError(name)
api.rpc=rpc
w=t.create('Performance',api)
w.resize(860,510);w.show();QTest.qWait(100)
w.page.setCurrentIndex(1);QTest.qWait(120)
assert w.rows.count()==4
for i in range(4):
    tooltip=w.rows.item(i).toolTip()
    assert any(unit in tooltip for unit in ('KB','MB','MiB','KiB')),tooltip
w.metrics['apps']={'code.exe':{'cpu':32,'ram':2000000},'Browser':{'cpu':10},'firefox':{'cpu':25}}
w.draw_apps()
tips=[w.rows.item(i).toolTip() for i in range(4)]
assert any('VS Code' in t and '32' in t for t in tips),tips
assert any('Browser' in t and '10' in t for t in tips),tips
w.hide();QTest.qWait(90);assert not w.timer.isActive()
w.close()
print('PASS canonical app keys, process fallback, no double counting and clean widget shutdown')
reset()
with patch.object(m,'Path',sandbox), patch.object(m,'_get_profile',return_value={}), \
        patch.object(m.time,'monotonic',return_value=200) as clock:
    # Concurrent readers must share one complete, fresh sample even on a
    # machine without sensors or access to the host's /proc and /sys.
    set_file('/proc/meminfo','MemTotal:  4000 kB\nMemAvailable:  1000 kB\n')
    set_file('/proc/stat','cpu  0 0 0 1000 0 0 0 0')
    set_file('/sys/class/drm/card2/device/gpu_busy_percent','33')
    m.metrics()
    set_file('/proc/stat','cpu  20 0 0 1080 0 0 0 0')
    clock.return_value=201
    result=[]
    jobs=[Thread(target=lambda:result.append(m.metrics())) for i in range(4)]
    for j in jobs:j.start()
    for j in jobs:j.join()
    assert len(result)==4
    assert all(v==result[0] for v in result)
    assert [result[0][key] for key in ('cpu','ram','gpu')]==[20,75,33]
    print('PASS four simultaneous readers share the expected CPU, memory and GPU readings')
