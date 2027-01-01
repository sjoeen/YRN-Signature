"""Bounded in-memory BPM checks of the Spotify Flatpak output alone."""
from collections import OrderedDict
import json
import os
import select
import subprocess
import sys
import threading
import time

from tempo_math import estimate

RATE=8000
SECONDS=12
LIMIT=2*RATE*SECONDS
FLAGS='{ node.dont-fallback = true node.dont-reconnect = true }'


def output_serial(graph):
    """Select exactly one live Spotify playback node owned by the Spotify Flatpak."""
    clients=set()
    matches=[]
    for row in graph:
        if row.get('type')!='PipeWire:Interface:Client':continue
        p=row['info']['props']
        if (type(row.get('id')) is int and row['id']>0 and
                p.get('pipewire.sec.flatpak') is True and
                p.get('pipewire.access.portal.app_id')=='com.spotify.Client' and
                p.get('application.process.binary')=='spotify'):
            clients.add(row['id'])
    for row in graph:
        if row.get('type')!='PipeWire:Interface:Node':continue
        info=row['info']
        p=info['props']
        serial=p.get('object.serial')
        if (type(p.get('client.id')) is int and p['client.id'] in clients
                and info.get('state')=='running'
                and p.get('media.class')=='Stream/Output/Audio'
                and p.get('application.name')=='Spotify' and p.get('node.name')=='spotify'
                and type(serial) is int and serial>0):
            matches.append(serial)
    return matches[0] if len(matches)==1 else None


def current_serial():
    raw=subprocess.check_output(['/usr/bin/pw-dump'],stdin=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL,timeout=2)
    return output_serial(json.loads(raw))


def measure(cancel):
    """Target a PipeWire serial. Never reconnect to a default input or a mixed sink."""
    if '--test' in sys.argv or not sys.platform.startswith('linux') or cancel.is_set():return
    serial=current_serial()
    if not serial or cancel.is_set():return
    cmd=['/usr/bin/pw-cat','--record','--target='+str(serial),'--format=s16','--rate=8000',
         '--channels=1','--raw','--properties='+FLAGS,'-']
    pcm=bytearray()
    try:
        with subprocess.Popen(cmd,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL,bufsize=0) as stream:
            try:
                deadline=time.monotonic()+SECONDS+3
                while len(pcm)<LIMIT:
                    if cancel.is_set() or time.monotonic()>deadline:return
                    if not select.select([stream.stdout],[],[],.12)[0]:continue
                    chunk=os.read(stream.stdout.fileno(),min(8192,LIMIT-len(pcm)))
                    if not chunk:return
                    pcm.extend(chunk)
            finally:
                if stream.poll() is None:
                    stream.terminate()
                    try:stream.wait(timeout=.5)
                    except subprocess.TimeoutExpired:stream.kill();stream.wait()
        if not cancel.is_set():return estimate(bytes(pcm))
    finally:
        pcm.clear()


# Only the UI thread touches these. Duplicate tiles share a job and a small
# session cache. Workers never hold widgets or publish results to stale tracks.
_cache=OrderedDict()
_jobs={}


class _Job:
    def __init__(self,key):
        self.key=key
        self.listeners=set()
        self.cancel=threading.Event()
        self.done=threading.Event()
        self.result=None
        threading.Thread(target=self.run,daemon=True,name='Spotify tempo').start()

    def run(self):
        try:
            value=measure(self.cancel)
            if value and not self.cancel.is_set():
                import backend
                # Match the widget's status source, including playerctl-only sessions.
                data=backend.music()
                if (not self.cancel.is_set() and data.get('spotify') and data.get('playing') and
                        data.get('track_id')==self.key[0] and
                        tuple(data.get(k) for k in ('artist','title','album'))==self.key[1:]):
                    self.result=value
        except (OSError,ValueError,RuntimeError,KeyError,TypeError,subprocess.SubprocessError):
            pass
        finally:self.done.set()


class Probe:
    def __init__(self):
        self.job=None

    def release(self,*_):
        job=self.job
        if job is None:return
        self.job=None
        job.listeners.discard(self)
        if not job.listeners:
            job.cancel.set()
            if _jobs.get(job.key) is job:_jobs.pop(job.key)

    def read(self,key,active,*,retry=False):
        if self.job and self.job.key!=key:self.release()
        if not key:self.release();return None,False
        if retry:_cache.pop(key,None)
        now=time.monotonic()
        job=_jobs.get(key)
        result,attempts,after=_cache.get(key,(None,0,0))
        if job and job.done.is_set():
            _jobs.pop(key)
            result=job.result
            attempts+=1
            after=now+(9 if attempts==1 else 30)
            _cache[key]=(result,attempts,after)
            if len(_cache)>48:_cache.popitem(last=False)
            job=None
        if self.job and (not active or self.job is not job):self.release()
        if not active or result or attempts>=3 or now<after:return result,False
        if not job:
            job=_jobs[key]=_Job(key)
        job.listeners.add(self)
        self.job=job
        return None,True
