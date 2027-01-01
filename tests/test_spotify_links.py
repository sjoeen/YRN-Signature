"""Offline Spotify navigation checks. No session, player, network or child processes."""
from email.message import Message
from http.client import HTTPException
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest import TestCase, main
from unittest.mock import Mock, call, patch

with patch.object(sys, 'path', [str(Path(__file__).resolve().parents[1] / 'desktop'), *sys.path]):
    import backend
    import spotify_links as links


TRACK = 'Ab9' + 'T' * 19
ALBUM, FIRST, GUEST = (c * 22 for c in 'LAG')
TRACK_URL = 'https://open.spotify.com/track/' + TRACK
HIGHLIGHT = 'spotify:album:' + ALBUM + '?highlight=spotify%3Atrack%3A' + TRACK
MPRIS = 'org.mpris.MediaPlayer2'
SPOTIFY = MPRIS + '.spotify'
COMMAND = ('/fake/flatpak', 'run', 'com.spotify.Client')


def song(**changes):
    return dict(spotify=True, title='Snow', album='Winter', artist='A&B, Singer, Jr.',
                artist_names=['A&B', 'Singer, Jr.'], track_id='/com/spotify/track/' + TRACK) | changes


def page(url=TRACK_URL, album='spotify:album:' + ALBUM,
         musicians=(GUEST, FIRST), names=('Singer, Jr.', ' a&amp;b ')):
    # The order on the page differs from the order of the displayed credits.
    tags = [f'<meta property="og:url" content="{url}">',
            f'<meta content="{album}" name="music:album">']
    tags += [f'<meta property="music:musician" content="https://open.spotify.com/artist/{a}">'
             for a in musicians]
    tags += [f'<meta property="music:musician_description" content="{n}">' for n in names]
    return '<head>' + ''.join(tags) + '</head>'


def reply(html, status=200, content_type='text/html; charset=utf-8'):
    headers = Message()
    headers['Content-Type'] = content_type
    return SimpleNamespace(status=status, headers=headers, read=Mock(return_value=html.encode()))


class BusError(Exception):
    pass


class SpotifyLinks(TestCase):
    def setUp(self):
        links.credits.cache_clear()
        self.addCleanup(links.credits.cache_clear)
        self.enterContext(patch.object(backend, 'DEV', False))
        self.enterContext(patch('subprocess.Popen', side_effect=AssertionError('Real process')))
        self.enterContext(patch('socket.create_connection', side_effect=AssertionError('Network')))
        self.binary = self.enterContext(patch.object(backend, 'binary', return_value=None))
        self.run_command = self.enterContext(patch.object(backend, 'run', side_effect=AssertionError('Command')))
        self.command = self.enterContext(patch.object(backend, 'app_command', return_value=COMMAND))
        self.launch = self.enterContext(patch.object(backend, 'launch'))
        self.https = self.enterContext(patch.object(links, 'HTTPSConnection'))
        self.connection = self.https.return_value
        self.connection.getresponse.return_value = reply(page())

        self.bus = Mock(spec=['list_names', 'name_has_owner', 'get_name_owner', 'get_object', 'close'])
        self.bus.list_names.return_value = []
        self.bus.name_has_owner.return_value = False
        self.bus.get_name_owner.return_value = ':1.37'
        self.session = Mock(return_value=self.bus)
        self.player = Mock(spec=['OpenUri'])
        self.window = Mock(spec=['Raise'])
        self.props = Mock(spec=['GetAll'])
        interfaces = {MPRIS + '.Player': self.player, MPRIS: self.window,
                      'org.freedesktop.DBus.Properties': self.props}

        def interface(target, name):
            self.assertIs(target, self.bus.get_object.return_value)
            return interfaces[name]

        dbus = SimpleNamespace(SessionBus=self.session, Interface=interface, DBusException=BusError)
        self.enterContext(patch.dict(sys.modules, dbus=dbus))

    def test_only_exact_spotify_resource_ids(self):
        for kind in ('album', 'artist', 'track'):
            for value in (f'spotify:{kind}:{TRACK}', f'/com/spotify/{kind}/{TRACK}',
                          f'https://open.spotify.com/{kind}/{TRACK}?si=discard#extra',
                          f'https://open.spotify.com/{kind}/{TRACK}/',
                          f'https://open.spotify.com/intl-de/{kind}/{TRACK}/?si=discard'):
                self.assertEqual(links.identifier(value, kind), TRACK)
        for bad in (None, 42, TRACK, TRACK_URL[:-1], TRACK_URL + '0', TRACK_URL + '/extra',
                    TRACK_URL + '//', TRACK_URL.replace('/track', '/intl-../track'),
                    TRACK_URL.replace('/track', '/intl-de/extra/track'),
                    TRACK_URL.replace('/track', '/intl-de%2Ftrack'),
                    TRACK_URL[:-1] + 'å', TRACK_URL + '\n', TRACK_URL + '?' + 's' * 1024,
                    'spotify:track:' + TRACK + '?si=extra', 'spotify:album:' + TRACK,
                    '/com/spotify/episode/' + TRACK, 'https://open.spotify.com.evil.invalid/track/' + TRACK,
                    'https://open.spotify.com@evil.invalid/track/' + TRACK, TRACK_URL.replace('https:', 'http:')):
            with self.subTest(value=bad):
                self.assertEqual(links.identifier(bad, 'track'), '')
        with self.assertRaises(ValueError):
            links.credits('../' + TRACK)
        self.https.assert_not_called()

    def test_explicit_ids_skip_lookup_and_preserve_sparse_artist_slots(self):
        item = song(album_uri='https://open.spotify.com/album/' + ALBUM + '#extra',
                    artist_uris=['', 'spotify:artist:' + GUEST])
        self.assertEqual(links.destination('track', item), (HIGHLIGHT, False))
        self.assertEqual(links.destination('album', item), ('spotify:album:' + ALBUM, False))
        self.assertEqual(links.destination('artist', item, 1), ('spotify:artist:' + GUEST, False))
        self.https.assert_not_called()

    def test_matched_credits_cached_across_song_album_and_named_artists(self):
        item = song(track_id='/local/opaque', url=TRACK_URL + '?si=private')
        self.assertEqual(links.destination('track', item), (HIGHLIGHT, False))
        self.assertEqual(links.destination('album', item), ('spotify:album:' + ALBUM, False))
        self.assertEqual(links.destination('artist', item, 0), ('spotify:artist:' + FIRST, False))
        self.assertEqual(links.destination('artist', item, 1), ('spotify:artist:' + GUEST, False))
        self.https.assert_called_once_with('open.spotify.com', timeout=2)
        self.connection.request.assert_called_once_with('GET', '/track/' + TRACK, headers={'Accept': 'text/html'})
        self.connection.getresponse.return_value.read.assert_called_once_with(128 * 1024)
        self.connection.close.assert_called_once()

    def test_stale_or_invalid_page_never_reuses_other_track_or_caches_failure(self):
        self.assertEqual(links.destination('track', song()), (HIGHLIGHT, False))
        other = song(track_id='spotify:track:' + 'Z' * 22)
        other_url = TRACK_URL.replace(TRACK, 'Z' * 22)
        for html in (page(), page(url=''), page(url='https://evil.invalid/track/' + 'Z' * 22),
                     '<head></head>' + page(url=other_url),
                     page(url=other_url, album='file:///tmp/x', musicians=('bad',))):
            with self.subTest(html=html):
                self.connection.getresponse.return_value = reply(html)
                self.assertEqual(links.destination('album', other), ('spotify:search:Winter%20A%26B', True))
        self.connection.getresponse.return_value = reply(page(url=other_url, album='spotify:album:' + FIRST))
        self.assertEqual(links.destination('album', other), ('spotify:album:' + FIRST, False))
        self.assertEqual(self.connection.close.call_count, self.https.call_count)

    def test_only_head_metadata_and_consistent_resource_ids_are_trusted(self):
        tags = page().removeprefix('<head>').removesuffix('</head>')
        other_url = TRACK_URL.replace(TRACK, 'Z' * 22)
        conflict = f'<meta property="og:url" content="{other_url}">'
        other_album = f'<meta property="music:album" content="spotify:album:{FIRST}">'
        duplicate_attr = tags.replace('name="music:album"', f'name="music:album" content="spotify:album:{FIRST}"')
        for html in ('<head></HEAD>' + tags, '<html><BODY>' + tags,
                     '<head><body class="track">' + tags, '<div>' + tags,
                     '<html>Body text' + tags, '<template>' + tags + '</template>', duplicate_attr,
                     conflict + tags, tags + conflict, tags + other_album, other_album + tags):
            with self.subTest(html=html):
                self.connection.getresponse.return_value = reply(html)
                self.assertEqual(links.destination('album', song()), ('spotify:search:Winter%20A%26B', True))
        self.assertEqual(links.credits.cache_info().currsize, 0)
        localized = TRACK_URL.replace('/track/', '/intl-fr/track/')
        same_url = f'<meta property="og:url" content="{localized}/">'
        prefix = '\ufeff<title>Snow</title><script>const tag = "</head>"</script>'
        self.connection.getresponse.return_value = reply(prefix + tags + same_url + '</HEAD>' + other_album)
        self.assertEqual(links.destination('track', song(track_id='', url=localized)), (HIGHLIGHT, False))

    def test_conflicting_track_ids_search_the_visible_name_without_a_lookup(self):
        item = song(url=TRACK_URL.replace(TRACK, 'Z' * 22))
        self.assertEqual(links.destination('track', item), ('spotify:search:Snow%20A%26B', True))
        self.assert_no_navigation()

    def test_unavailable_public_page_uses_track_id_and_retries(self):
        redirects = reply(page(), status=302)
        wrong_type = reply(page(), content_type='application/json')
        self.connection.getresponse.side_effect = [redirects, wrong_type, TimeoutError(), HTTPException(), reply(page())]
        for _ in range(4):
            self.assertEqual(links.destination('track', song()), ('spotify:track:' + TRACK, False))
        self.assertEqual(links.destination('track', song()), (HIGHLIGHT, False))
        redirects.read.assert_not_called()
        wrong_type.read.assert_not_called()
        self.assertEqual(self.connection.request.call_count, 5)
        self.assertEqual(self.connection.close.call_count, 5)

    def test_ambiguous_or_unmatched_artist_searches_the_selected_name(self):
        for names in ((), ('A&amp;B',), ('A&amp;B', 'a&amp;b'), ('Guest', 'Different')):
            with self.subTest(names=names):
                links.credits.cache_clear()
                self.connection.getresponse.return_value = reply(page(names=names))
                self.assertEqual(links.destination('artist', song(), 0), ('spotify:search:A%26B', True))
        links.credits.cache_clear()
        self.connection.getresponse.return_value = reply(page(musicians=(FIRST, 'bad'), names=('A&amp;B', 'A&amp;B')))
        self.assertEqual(links.destination('artist', song(), 0), ('spotify:search:A%26B', True))
        links.credits.cache_clear()
        self.connection.getresponse.return_value = reply(page(musicians=(FIRST,), names=()))
        self.assertEqual(links.destination('artist', song(), 1), ('spotify:search:Singer%2C%20Jr.', True))
        solo = song(artist='A&B', artist_names=['A&B'])
        self.assertEqual(links.destination('artist', solo), ('spotify:artist:' + FIRST, False))

    def test_unknown_destinations_and_invalid_artist_indices_have_no_side_effects(self):
        cases = [('playlist', song(), None), ([], song(), None), ('track', None, None),
                 ('album', song(album='  '), None), ('artist', song(artist_names=['']), 0),
                 ('track', song(), 0), ('track', song(title=None), None)]
        cases += [('artist', song(), i) for i in (-1, 2, True, 1.0, '0')]
        for kind, item, index in cases:
            with self.subTest(kind=kind, index=index), self.assertRaises(ValueError):
                backend.rpc('openSpotify', dict(kind=kind, item=item, artist_index=index))
        self.assert_no_navigation()

    def assert_no_navigation(self):
        self.https.assert_not_called()
        self.bus.name_has_owner.assert_not_called()
        self.player.OpenUri.assert_not_called()
        self.window.Raise.assert_not_called()
        self.command.assert_not_called()
        self.launch.assert_not_called()

    def test_dev_mode_blocks_rpc_and_direct_open_before_lookup(self):
        with patch.object(backend, 'DEV', True):
            with patch.object(links, 'open_link') as handler, self.assertRaises(ValueError):
                backend.rpc('openSpotify', dict(kind='track', item=song()))
            handler.assert_not_called()
            with self.assertRaises(ValueError):
                links.open_link('artist', song(), 1)
        self.session.assert_not_called()
        self.assert_no_navigation()

    def test_spotify_status_preserves_artist_list_and_click_uses_that_snapshot(self):
        self.binary.return_value = '/fake/playerctl'
        self.bus.list_names.return_value = [MPRIS + '.firefox', SPOTIFY]
        meta = {'xesam:artist': ['A&B', 'Singer, Jr.'], 'xesam:title': 'Snow', 'xesam:album': 'Winter',
                'mpris:trackid': '/com/spotify/track/' + TRACK, 'xesam:url': TRACK_URL,
                'mpris:length': 150000000, 'xesam:audioBPM': 96}
        self.props.GetAll.return_value = dict(Metadata=meta, PlaybackStatus='Paused', Position=3000000)
        item = backend.rpc('music', dict(action='status'))
        self.assertEqual(item, song(available=True, playing=False, position=3, length=150, bpm=96,
                                   art='', url=TRACK_URL))
        self.bus.get_name_owner.assert_called_once_with(SPOTIFY)
        self.run_command.assert_not_called()
        self.assert_no_navigation()
        meta['xesam:artist'].clear()
        meta['mpris:trackid'] = '/com/spotify/track/' + 'Z' * 22
        self.bus.name_has_owner.return_value = True
        self.bus.reset_mock()
        result = backend.rpc('openSpotify', dict(kind='artist', item=item, artist_index=1))
        self.assertEqual(result, {'search': False})
        self.props.GetAll.assert_called_once()
        self.bus.name_has_owner.assert_called_once_with(SPOTIFY)
        self.bus.get_name_owner.assert_called_once_with(SPOTIFY)
        self.bus.get_object.assert_called_once_with(':1.37', '/org/mpris/MediaPlayer2', introspect=False)
        self.player.OpenUri.assert_called_once_with('spotify:artist:' + GUEST, timeout=2)
        self.window.Raise.assert_called_once_with(timeout=1)
        self.bus.close.assert_called_once()
        self.assertEqual(self.session.call_args_list, [call(private=True), call(private=True)])
        self.command.assert_not_called()
        self.launch.assert_not_called()

    def test_playerctl_controls_keep_individual_spotify_artists_before_next_poll(self):
        self.binary.return_value = '/fake/playerctl'
        self.bus.list_names.return_value = [SPOTIFY]
        self.props.GetAll.return_value = {'Metadata': {
            'xesam:artist': ['A&B', 'Singer, Jr.'], 'xesam:url': TRACK_URL}}
        self.run_command.side_effect = None
        self.run_command.return_value = ''
        for action in ('play', 'pause', 'play-pause', 'next', 'previous', 'seek'):
            with self.subTest(action=action):
                self.run_command.reset_mock()
                item = backend.rpc('music', dict(action=action, seconds=3))
                self.run_command.assert_called_once()
                self.assertEqual(self.run_command.call_args.args[2], 'position' if action == 'seek' else action)
                self.assertEqual(item['artist_names'], ['A&B', 'Singer, Jr.'])
                self.assertEqual(links.destination('artist', item, 1), ('spotify:artist:' + GUEST, False))

    def test_other_players_cannot_supply_spotify_ids_or_urls(self):
        for source in ('firefox', 'spotifyd', 'spotify.fake'):
            with self.subTest(source=source):
                self.bus.list_names.return_value = [MPRIS + '.' + source]
                self.props.GetAll.return_value = {'Metadata': {
                    'xesam:artist': 'Singer, Jr.', 'xesam:title': 'Snow',
                    'xesam:url': TRACK_URL, 'mpris:trackid': 'spotify:track:' + TRACK}}
                item = backend.rpc('music', {})
                self.assertFalse(item['spotify'])
                self.assertEqual(item['url'], '')
                self.assertEqual(item['artist_names'], ['Singer, Jr.'])
                self.assertEqual(links.destination('track', item), ('spotify:search:Snow%20Singer%2C%20Jr.', True))
        self.assert_no_navigation()

    def test_playerctl_fallback_preserves_opaque_artist_and_legacy_format(self):
        self.binary.return_value = '/fake/playerctl'

        def playerctl(exe, selector, *args):
            self.assertEqual(exe, 'playerctl')
            if args[:2] == ('metadata', '--format'):
                self.assertIn('{{xesam:url}}', args[2])
                return '|||'.join(fields)
            return {('status',): 'Playing', ('metadata', 'xesam:audioBPM'): '96', ('position',): '3'}[args]

        self.run_command.side_effect = playerctl
        for source, url in [('spotify', TRACK_URL), ('spotify', None), ('firefox', TRACK_URL)]:
            with self.subTest(source=source, url=url):
                fields = ['Snow', 'Singer, Jr.', 'Winter', '150000000', '', source, '/opaque']
                if url is not None:
                    fields.append(url)
                item = backend.rpc('music', {})
                self.assertEqual(item['artist_names'], ['Singer, Jr.'])
                self.assertEqual(item['url'], (url or '') if source == 'spotify' else '')
                self.assertEqual(item['spotify'], source == 'spotify')
                self.assertTrue(item['playing'])
                self.assertEqual((item['bpm'], item['position'], item['length']), (96, 3, 150))
        self.assert_no_navigation()

    def test_empty_or_disappearing_player_never_starts_an_app(self):
        self.bus.list_names.return_value = ['org.freedesktop.DBus']
        self.assertEqual(backend.rpc('music', {}), {'available': False})
        self.bus.get_object.assert_not_called()
        self.bus.list_names.return_value = [SPOTIFY]
        self.bus.get_name_owner.side_effect = BusError('Gone')
        self.assertEqual(backend.rpc('music', {}), {'available': False})
        self.assertEqual(self.bus.close.call_count, 2)
        self.assert_no_navigation()

    def test_untrusted_metadata_can_only_supply_bounded_search_text(self):
        for flag in (False, None, 1, 'true'):
            with self.subTest(spotify=flag):
                item = song(spotify=flag, title='x' * 2048, artist_names=['y' * 2048],
                            album_uri='spotify:album:' + ALBUM, artist_uris=['spotify:artist:' + FIRST])
                self.assertEqual(links.destination('track', item),
                                 ('spotify:search:' + 'x' * 160 + '%20' + 'y' * 96, True))
                self.assertEqual(links.destination('artist', item), ('spotify:search:' + 'y' * 160, True))
        self.assert_no_navigation()

    def test_search_launch_encodes_labels_and_never_forwards_arbitrary_urls(self):
        item = song(title='  Snø\n/ ?#% ', track_id='file:///tmp/a', url='https://example.invalid',
                    album_uri='spotify:playlist:' + ALBUM, artist_uris=['--option', 'file:///tmp/a'])
        self.assertEqual(backend.rpc('openSpotify', dict(kind='track', item=item)), {'search': True})
        self.bus.name_has_owner.assert_called_once_with(SPOTIFY)
        self.bus.get_object.assert_not_called()
        self.bus.close.assert_called_once()
        self.command.assert_called_once_with('Spotify')
        self.launch.assert_called_once_with(*COMMAND, 'spotify:search:Sn%C3%B8%20%2F%20%3F%23%25%20A%26B')
        self.assertEqual(links.destination('album', item), ('spotify:search:Winter%20A%26B', True))
        self.assertEqual(links.destination('artist', item, 1), ('spotify:search:Singer%2C%20Jr.', True))
        self.https.assert_not_called()

    def test_absent_dbus_uses_desktop_command_and_reports_launcher_failures(self):
        args = dict(kind='track', item=song(album_uri='spotify:album:' + ALBUM))
        with patch.dict(sys.modules, dbus=None):
            self.command.return_value = None
            with self.assertRaises(ValueError):
                backend.rpc('openSpotify', args)
            self.launch.assert_not_called()
            self.command.return_value = COMMAND
            self.launch.side_effect = FileNotFoundError()
            with self.assertRaises((OSError, ValueError)):
                backend.rpc('openSpotify', args)
        self.launch.assert_called_once_with(*COMMAND, HIGHLIGHT)
        self.https.assert_not_called()

    def test_running_app_rejection_does_not_launch_twice_and_raise_is_optional(self):
        self.bus.name_has_owner.return_value = True
        args = dict(kind='album', item=song(album_uri='spotify:album:' + ALBUM))
        self.player.OpenUri.side_effect = BusError('Rejected')
        with self.assertRaises(ValueError):
            backend.rpc('openSpotify', args)
        self.window.Raise.assert_not_called()
        self.player.OpenUri.side_effect = None
        self.window.Raise.side_effect = BusError('Unsupported')
        self.assertEqual(backend.rpc('openSpotify', args), {'search': False})
        self.assertEqual(self.player.OpenUri.call_args_list, [call('spotify:album:' + ALBUM, timeout=2)] * 2)
        self.assertEqual(self.bus.close.call_count, 2)
        self.command.assert_not_called()
        self.launch.assert_not_called()

    def test_disappearing_owner_does_not_activate_a_replacement_process(self):
        self.bus.name_has_owner.return_value = True
        self.bus.get_name_owner.side_effect = BusError('Gone after owner check')
        with self.assertRaises(ValueError):
            backend.rpc('openSpotify', dict(kind='album', item=song(album_uri='spotify:album:' + ALBUM)))
        self.bus.get_object.assert_not_called()
        self.bus.close.assert_called_once()
        self.command.assert_not_called()
        self.launch.assert_not_called()


if __name__ == '__main__':
    main(verbosity=2)
