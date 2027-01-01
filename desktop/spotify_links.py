"""Resolve a clicked player credit into one Spotify desktop link."""
from functools import lru_cache
from html.parser import HTMLParser
from http.client import HTTPSConnection, HTTPException
import re
from urllib.parse import quote

_ID = r'([A-Za-z0-9]{22})'
_KINDS = {'track': 'title', 'artist': 'artist', 'album': 'album'}


def identifier(value, kind):
    """Accept resource IDs only from known Spotify URL, URI and MPRIS forms."""
    if not isinstance(value, str) or len(value) > 1024 or kind not in _KINDS:
        return ''
    for prefix in ('spotify:' + kind + ':', '/com/spotify/' + kind + '/',
                   'https://open.spotify.com/' + kind + '/'):
        if value.startswith(prefix):
            token = value[len(prefix):]
            if prefix.startswith('https:'):
                token = token.partition('?')[0].partition('#')[0]
            return token if re.fullmatch(_ID, token) else ''
    return ''


class _Credits(HTMLParser):
    def __init__(self):
        super().__init__()
        self.track = self.album = ''
        self.artists = []
        self.names = []

    def handle_starttag(self, tag, attrs):
        if tag != 'meta':
            return
        attrs = dict(attrs)
        key = attrs.get('property') or attrs.get('name')
        value = attrs.get('content') or ''
        if key == 'og:url':
            self.track = identifier(value, 'track')
        elif key == 'music:album':
            self.album = identifier(value, 'album')
        elif key == 'music:musician':
            self.artists.append(identifier(value, 'artist'))
        elif key == 'music:musician_description':
            self.names.append(value.strip().casefold())


@lru_cache(maxsize=32)
def credits(track):
    """Read public sharing tags only on a click. No credentials or redirects."""
    if not re.fullmatch(_ID, track):
        raise ValueError('Invalid track')
    connection = HTTPSConnection('open.spotify.com', timeout=2)
    try:
        connection.request('GET', '/track/' + track, headers={'Accept': 'text/html'})
        response = connection.getresponse()
        if response.status != 200 or response.headers.get_content_type() != 'text/html':
            raise ValueError('No public credits')
        page = response.read(128 * 1024).decode('utf-8', 'replace').partition('</head>')[0]
    finally:
        connection.close()
    meta = _Credits()
    meta.feed(page)
    if meta.track != track or not (meta.album or any(meta.artists)):
        raise ValueError('Missing or mismatched Spotify credits')
    return meta


def _label(value):
    return ' '.join(value[:1024].split()) if isinstance(value, str) else ''


def destination(kind, item, artist_index=None):
    """Return a generated URI and whether it falls back to a Spotify search."""
    if not isinstance(item, dict) or not isinstance(kind, str) or kind not in _KINDS:
        raise ValueError('Unknown Spotify destination')
    artists = item.get('artist_names')
    names = [_label(v) for v in artists[:32]] if isinstance(artists, (list, tuple)) else []
    name = _label(item.get(_KINDS[kind]))
    index = 0
    if artist_index is not None:
        if kind != 'artist' or type(artist_index) is not int or not 0 <= artist_index < len(names):
            raise ValueError('Unknown artist')
        index = artist_index
        name = names[index]
    elif kind == 'artist' and len(names) == 1 and names[0]:
        name = names[0]
    if not name:
        raise ValueError('Missing Spotify credit')

    if item.get('spotify') is True:
        track = identifier(item.get('track_id'), 'track') or identifier(item.get('url'), 'track')
        album = identifier(item.get('album_uri'), 'album')
        uris = item.get('artist_uris')
        if kind == 'artist' and isinstance(uris, (list, tuple)) and index < len(uris):
            artist = identifier(uris[index], 'artist')
            if artist:
                return 'spotify:artist:' + artist, False
        if track and (kind == 'artist' or not album):
            try:
                meta = credits(track)
            except (OSError, HTTPException, ValueError):
                pass
            else:
                album = album or meta.album
                if kind == 'artist':
                    # Match the name, not the order of collaborators on the page.
                    matches = [a for a, n in zip(meta.artists, meta.names)
                               if n == name.casefold() and a]
                    if len(matches) == 1 and len(meta.artists) == len(meta.names):
                        return 'spotify:artist:' + matches[0], False
                    if (not meta.names and len(meta.artists) == 1 and meta.artists[0]
                            and len(names) <= 1):
                        return 'spotify:artist:' + meta.artists[0], False
        if kind == 'album' and album:
            return 'spotify:album:' + album, False
        if kind == 'track' and track and album:
            # Show the song in its album instead of asking the player to play it.
            return 'spotify:album:' + album + '?highlight=' + quote('spotify:track:' + track, safe=''), False
        if kind == 'track' and track:
            return 'spotify:track:' + track, False

    # Never pass an arbitrary metadata URL or unescaped text to the launcher.
    extra = '' if kind == 'artist' else (next((v for v in names if v), '') or _label(item.get('artist')))
    query = (name[:160] + ' ' + extra[:96]).strip()
    return 'spotify:search:' + quote(query, safe=''), True


def open_link(kind, item, artist_index=None):
    import backend
    if backend.DEV:
        raise ValueError('Spotify navigation is disabled in test mode.')
    uri, search = destination(kind, item, artist_index)
    # The Flatpak launcher also uses MPRIS for an existing instance. Address
    # the specific desktop app, even if another media player supplied the text.
    if _open_running(uri):
        return {'search': search}
    command = backend.app_command('Spotify')
    if not command:
        raise ValueError('Spotify is not installed.')
    backend.launch(*command, uri)
    return {'search': search}


def _open_running(uri):
    try:
        import dbus
    except ImportError:
        return False
    bus = None
    try:
        bus = dbus.SessionBus(private=True)
        service = 'org.mpris.MediaPlayer2.spotify'
        if not bus.name_has_owner(service):
            return False
        target = bus.get_object(bus.get_name_owner(service), '/org/mpris/MediaPlayer2', introspect=False)
        dbus.Interface(target, 'org.mpris.MediaPlayer2.Player').OpenUri(uri, timeout=2)
        try:
            dbus.Interface(target, 'org.mpris.MediaPlayer2').Raise(timeout=1)
        except dbus.DBusException:
            pass
        return True
    except dbus.DBusException as exc:
        raise ValueError('The Spotify app did not accept this link.') from exc
    finally:
        if bus is not None:
            bus.close()
