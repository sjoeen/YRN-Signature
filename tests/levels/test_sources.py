from pathlib import Path
import sys,threading
from unittest.mock import patch
sys.path.insert(0,str(Path(sys.argv[1]).resolve()))
import backend
import tempo_source as t
client={'id':1,'type':'PipeWire:Interface:Client','info':{'props':{'pipewire.sec.flatpak':True,'pipewire.access.portal.app_id':'com.spotify.Client','application.process.binary':'spotify'}}}
def node(serial=20,**props):
    return {'id':4,'type':'PipeWire:Interface:Node','info':{'state':'running','props':{'object.serial':serial,'media.class':'Stream/Output/Audio','client.id':1,'application.name':'Spotify','node.name':'spotify',**props}}}
assert t.output_serial([node(),client])==20
for inputs in ([],[node()],[client,node(0)],[client,node('20')],[client,node(),node(21)],[client,node(**{'client.id':9})],[client,node(**{'media.class':'Audio/Source'})],[client,node(**{'media.class':'Audio/Sink'})]):
    assert t.output_serial(inputs) is None
for owner,reference in ((None,None),(True,1),(1,True),(0,0),('1','1')):
    assert t.output_serial([client|{'id':owner},node(**{'client.id':reference})]) is None
assert 'node.dont-fallback = true' in t.FLAGS and 'node.dont-reconnect = true' in t.FLAGS
with patch.object(t,'current_serial',return_value=None),patch.object(t.subprocess,'Popen',side_effect=AssertionError):
    assert t.measure(threading.Event()) is None
    with patch.object(t,'current_serial',return_value=123):
        ev=threading.Event();ev.set()
        assert t.measure(ev) is None
class Job:
    def __init__(self,key):
        self.key=key;self.cancel=threading.Event();self.done=threading.Event()
        self.listeners=set();self.result=None
with patch.object(t,'_Job',Job):
    a,b=t.Probe(),t.Probe()
    k=('id','artist','title','album')
    assert a.read(k,True)==b.read(k,True)==(None,True)
    assert a.job is b.job
    j=a.job
    b.release()
    assert not j.cancel.is_set()
    a.release()
    assert j.cancel.is_set()
    a.read(k,True);a.job.result=94;a.job.done.set()
    assert a.read(k,True)==b.read(k,False)==(94,False)
    assert a.read(k,True,retry=True)==(None,True)
    j=a.job
    assert a.read(k+('new',),True)==(None,True) and j.cancel.is_set()
    a.release()
    assert not t._jobs

# With playerctl but no Python D-Bus bindings, validate the sample with the
# same player snapshot the widget uses. Run the worker synchronously here.
def playerctl(exe,selector,*args):
    assert exe=='playerctl'
    if args[:2]==('metadata','--format'):
        return '|||'.join(['title','artist','album','120000000','',source,track,''])
    return {('status',):status,('metadata','xesam:audioBPM'):'',('position',):'14'}[args]

with (patch.dict(sys.modules,dbus=None),patch.object(backend,'binary',return_value='/fake/playerctl'),
      patch.object(backend,'run',side_effect=playerctl),patch.object(t.threading.Thread,'start'),
      patch.object(t,'measure',return_value=130),patch.object(t.subprocess,'Popen',side_effect=AssertionError)):
    for source,status,track,want in [('spotify','Playing','id',130),('spotify','Paused','id',None),
                                     ('spotify','Playing','other',None),('firefox','Playing','id',None)]:
        job=t._Job(('id','artist','title','album'))
        job.run()
        assert job.done.is_set() and job.result==want,(source,status,track,job.result)
print('PASS Spotify-only source, rejection, shared probe, cleanup, cache and retries')
