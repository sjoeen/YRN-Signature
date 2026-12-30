#!/usr/bin/python3
"""Set or restore scrolling for the built-in Synaptics pointer pair only."""
import argparse
import dbus
from pathlib import Path

args = argparse.ArgumentParser()
args.add_argument("mode",choices=("natural","restore","status"))
mode = args.parse_args().mode
bus = dbus.SessionBus()
name = 'org.kde.KWin.InputDevice'
found = 0
for ev in Path('/dev/input').glob('event*'):
    try:
        proxy = bus.get_object('org.kde.KWin','/org/kde/KWin/InputDevice/'+ev.name,introspect=False)
        props = dbus.Interface(proxy,'org.freedesktop.DBus.Properties')
        d = props.GetAll(name)
    except dbus.DBusException:
        continue
    if (d.get('vendor'),d.get('product'))!=(1739,52992) or not d.get('supportsNaturalScroll'):
        continue
    if mode!='status':
        props.Set(name,'naturalScroll',dbus.Boolean(mode=='natural'))
    state = bool(props.Get(name,'naturalScroll'))
    print(d['name'],'natural scrolling', state)
    if mode!='status' and state!=(mode=='natural'):
        raise SystemExit('KWin could not apply scroll setting')
    found+=1
if not found:
    raise SystemExit('Built-in pointing devices not found')
