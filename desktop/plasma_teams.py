#!/usr/bin/env python3
"""Opt-in Plasma alerts. The UI receives events over a private process pipe."""
import argparse
import hashlib
import html
import json
import os
from pathlib import Path
import re
import socket
import stat
import sys


SERVICE = 'org.freedesktop.Notifications'
OBJECT = '/org/freedesktop/Notifications'
MANAGER = 'org.kde.NotificationManager'
WATCHER = 'org.kde.NotificationWatcher'
CLIENT = 'org.ionworkspace.TeamsWatcher'
ENTRIES = {
    'teams', 'microsoft-teams', 'teams-for-linux', 'teams-for-linux_teams-for-linux',
    'com.github.ismaelmartinez.teams_for_linux',
}
NAMES = {'teams', 'microsoft teams', 'teams for linux', 'teams-for-linux'}


def matches(app, hints):
    # A conflicting explicit desktop entry wins over the display name.
    app = str(app).strip().casefold()
    entry = str(hints.get('desktop-entry', '')).strip().casefold().removesuffix('.desktop')
    return entry in ENTRIES if entry else app in NAMES


def clean(text, length):
    plain = html.unescape(re.sub(r'<[^<>]*>', ' ', str(text)[:2048]))
    return ' '.join(plain.split())[:length]


def payload(title, body, previews):
    message = dict(app='Teams', title='Microsoft Teams', text='New notification')
    if previews:
        message['title'] = clean(title, 110) or message['title']
        message['text'] = clean(body, 380) or message['text']
    return json.dumps(message).encode()


def private_socket(path):
    try:
        details = path.lstat()
        return (stat.S_ISSOCK(details.st_mode) and details.st_uid == os.getuid()
                and stat.S_IMODE(details.st_mode) == 0o600)
    except OSError:
        return False


class Relay:
    def __init__(self, owner, previews, send, desktop=False, stream=False):
        self.owner, self.previews, self.send = owner, previews, send
        self.desktop, self.stream = desktop, stream
        self.recent = {}

    def notify(self, sender, key, app, title, body, hints):
        if sender != self.owner or (not self.desktop and not matches(app, hints)):
            return
        if self.stream:
            # Skip transient alerts and do not relay message bodies to the desktop.
            if hints.get('transient'):
                return
            source = 'Teams' if matches(app, hints) else clean(app, 55) or 'Desktop'
            summary = 'New notification'
            if self.desktop and self.previews and not hints.get('x-kde-private'):
                summary = clean(title, 140) or summary
            data = json.dumps(dict(app=source, title=summary, id=int(key))).encode()
        else:
            data = payload(title, body, self.previews and not hints.get('x-kde-private'))
        # Suppress identical replacement events without keeping plaintext.
        fingerprint = hashlib.blake2s(data + (title[:2048] + '\0' + body[:2048]).encode()).digest()
        if self.recent.get(key) == fingerprint:
            return
        self.send(data)
        self.recent[key] = fingerprint
        if len(self.recent) > 80:
            self.recent.pop(next(iter(self.recent)))


def watch(path, previews, desktop=False, stream=False):
    import dbus
    import dbus.service
    from dbus.mainloop.glib import DBusGMainLoop
    from gi.repository import GLib

    DBusGMainLoop(set_as_default=True)
    loop = GLib.MainLoop()
    bus = dbus.SessionBus(private=True)
    owner = bus.get_name_owner(SERVICE)
    if bus.request_name(CLIENT, dbus.bus.NAME_FLAG_DO_NOT_QUEUE) != dbus.bus.REQUEST_NAME_REPLY_PRIMARY_OWNER:
        raise SystemExit('An alert relay is already running.')
    manager = dbus.Interface(bus.get_object(owner, OBJECT, introspect=False), MANAGER)
    endpoint = path.lstat().st_ino
    parent = os.getppid()
    if not stream:
        client = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
        client.settimeout(0.1)
        client.connect(str(path))
    failed = False

    def check_ion():
        try:
            # The native desktop starts this child directly and owns its private socket.
            if os.getppid() == parent and parent != 1 and path.lstat().st_ino == endpoint:
                return True
        except OSError:
            pass
        loop.quit()
        return False

    def send(data):
        nonlocal failed
        try:
            if stream:
                sys.stdout.buffer.write(data + b'\n')
                sys.stdout.buffer.flush()
            else:
                client.send(data)
        except OSError:
            failed = True
            loop.quit()

    relay = Relay(owner, previews, send, desktop, stream)

    if desktop and stream:
        # Only the parent Ion session writes this private pipe. No title is
        # mirrored when the user has switched off previews.
        def preference(fd, condition):
            try:
                data=os.read(fd,128)
            except OSError:
                data=b''
            if not data:
                loop.quit()
                return False
            relay.previews=data[-1:]==b'1'
            return True
        GLib.io_add_watch(sys.stdin.fileno(),GLib.PRIORITY_HIGH,GLib.IO_IN|GLib.IO_HUP,preference)

    class Watcher(dbus.service.Object):
        @dbus.service.method(WATCHER, in_signature='ususssasa{sv}i', out_signature='',
                             sender_keyword='sender', byte_arrays=True)
        def Notify(self, key, app, replaces, icon, title, body, actions, hints, timeout, sender=None):
            relay.notify(sender, key, app, title, body, hints)

        @dbus.service.method(WATCHER, in_signature='u', out_signature='', sender_keyword='sender')
        def CloseNotification(self, key, sender=None):
            if sender == owner:
                relay.recent.pop(key, None)

    watcher = Watcher(bus, '/NotificationWatcher')
    observer = bus.watch_name_owner(SERVICE, lambda name: loop.quit() if name != owner else None)
    try:
        manager.RegisterWatcher(timeout=3)
        GLib.timeout_add_seconds(3, check_ion)
        if stream:
            send(b'{"ready":true}')
        else:
            print('Relaying Teams notifications to the desktop. Press Ctrl+C to stop.', flush=True)
        loop.run()
    except KeyboardInterrupt:
        pass
    finally:
        try:
            manager.UnRegisterWatcher(timeout=2)
        except dbus.DBusException:
            pass
        observer.cancel()
        watcher.remove_from_connection()
        if not stream:
            client.close()
        bus.close()
    if failed:
        raise SystemExit('The workspace stopped receiving alerts. Reopen it and restart this helper.')


def main():
    parser = argparse.ArgumentParser(description=(
        'Plasma sends this filter all desktop notifications. The filter writes no history.'))
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--teams', action='store_true',
                        help='Opt in to the Plasma watcher and relay Teams alerts until stopped.')
    mode.add_argument('--desktop', action='store_true', help='Mirror application names over the workspace process pipe.')
    parser.add_argument('--stream', action='store_true', help=argparse.SUPPRESS)
    parser.add_argument('--previews', action='store_true', help='Include titles (and bodies for standalone Teams mode).')
    args = parser.parse_args()
    if args.desktop and not args.stream:
        parser.error('Connect desktop alerts from the workspace.')
    if sys.platform != 'linux' or os.getuid() == 0:
        parser.error('Run from a regular Linux desktop account.')
    folder = 'ion' if os.getenv('ION_LIVE') == '1' else 'ion-dev'
    path = Path.home() / '.local/state' / folder / 'alerts.sock'
    if not private_socket(path):
        parser.error('Open the workspace first. Its private notification socket is unavailable.')
    try:
        import dbus
        try:
            watch(path, args.previews, args.desktop, args.stream)
        except dbus.DBusException:
            parser.error('Plasma’s notification watcher is unavailable. Check the current desktop session.')
    except ImportError:
        parser.error('Use the system Python with python3-dbus and python3-gi.')
    except OSError:
        parser.error('Cannot connect to the workspace. Restart the service, then try again.')


if __name__ == '__main__':
    main()
