"""Exercise Horizon's live-search boundary with fixtures and no GUI or sockets."""
import json
import os
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'desktop'))
import search_suggest as suggest
from PyQt6.QtCore import QCoreApplication, QObject, pyqtSignal

assert suggest.backend.DEV, 'Run with --test'
app = QCoreApplication([])
query = 'oslo weather'
for text in ('os', query, 'Chicago 2027', 'blå øy', '東京', ' rock-n-roll ', "what’s new"):
    assert suggest.eligible(text), text
for text in (
    None, '', '   ', 'a ', '12345', 'x' * 101, 'oslo\nweather', 'test\t', 'foo\u200bcom',
    'https', 'www', 'localhost', 'localhost:3000', 'https://user:password@example.org',
    'example.org', 'site:example.org', 'find example.com', 'www．example．com', '127.0.0.1',
    '[::1]', 'file:///tmp/a', 'javascript:alert(1)', '/home/me', '../src', '~/docs', r'C:\docs',
    'name@example.org', 'user:pass', 'sk-test-abcdef', 'ghp_abc', 'Authorization Basic xyz',
    'bearer abc', 'api key abc', 'my password is abc', 'otp 1234', 'pin 5791', 'abc123456',
    'myPassword', 'passord qwerty', 'access key example', 'api  key x', 'abc123', 'A1b2c3',
    '4111 1111 1111 1111', 'phone 123 45 678', 'aBcDeFgHiJkLm', 'a'*30,
):
    assert not suggest.eligible(text), text


def fixture(*items):
    return json.dumps([query, items, [], {'meta': 'ignored'}]).encode()


results = suggest._suggestions
for body in (b'', b'\xff', b'{}', b'["wrong",["bad"]]', b'["oslo weather",{}]',
             b'["oslo weather",["bad"],NaN]',
             b'callback(["oslo weather", ["bad"]])', b'[' * 3000,
             fixture('forecast', 'x' * suggest._MAX_BODY)):
    assert results(body, query) == []
body = fixture(query, 'OSLO   Weather', '  oslo forecast ', 'OSLO FORECAST', 'vær i oslo',
               None, 3, [], {}, 'x'*121, '<b>markup</b>', 'a\nb', 'test\u202ereversed',
               'https://example.com', 'example.com', 'javascript:foo', 'user@example.com')
assert results(body, query) == ['oslo forecast', 'vær i oslo']
assert results(fixture(*map(str, range(50))), query) == list('012345')


class Field(QObject):
    value = query
    visible = focused = active = True
    minimized = False

    def text(self):return self.value
    def isVisible(self):return self.visible
    def hasFocus(self):return self.focused
    def isActiveWindow(self):return self.active
    def window(self):return self
    def isMinimized(self):return self.minimized


field = Field()
prefs = {'onlineSuggestions': True, 'engine': 'Brave'}
provider = suggest.SearchSuggest({'Browser': prefs}, field)
received = []
provider.ready.connect(lambda text, items: received.append((text, items)))
with patch.dict(os.environ, ION_LIVE='1'):
    provider.request(query)
    assert not provider.debounce.isActive() and provider.manager is None
    assert 'PyQt6.QtNetwork' not in sys.modules

from PyQt6 import QtNetwork
from PyQt6.QtNetwork import QNetworkReply, QNetworkRequest


class Reply(QObject):
    readyRead = pyqtSignal()
    finished = pyqtSignal()
    body = fixture('oslo forecast')
    status = 200
    failure = QNetworkReply.NetworkError.NoError
    running = True
    aborted = False

    def setReadBufferSize(self, n):self.limit = n
    def bytesAvailable(self):return len(self.body)
    def read(self, n):return self.body[:n]
    def error(self):return self.failure
    def isRunning(self):return self.running
    def attribute(self, key):
        assert key == QNetworkRequest.Attribute.HttpStatusCodeAttribute
        return self.status

    def finish(self):
        self.running = False
        self.finished.emit()

    def abort(self):
        self.aborted = True
        self.finish()  # A real abort may emit finished synchronously.


def send():
    assert provider.debounce.isActive()
    provider.debounce.stop()
    provider.debounce.timeout.emit()
    return provider.reply


# The only manager available to the simulated live field is a fixture.
with patch.object(QtNetwork, 'QNetworkAccessManager') as manager, \
        patch.object(suggest, 'backend', SimpleNamespace(DEV=False)), \
        patch.dict(os.environ, ION_LIVE='0'):
    manager.return_value.get.side_effect = lambda request: Reply()
    provider.request(query)
    assert not provider.debounce.isActive()
    os.environ['ION_LIVE'] = '1'
    for enabled in (None, False, 1, 'true'):
        prefs['onlineSuggestions'] = enabled
        provider.request(query)
        assert not provider.debounce.isActive()
    prefs.pop('onlineSuggestions')
    provider.request(query)
    assert not provider.debounce.isActive()
    prefs['onlineSuggestions'] = True
    for engine in ('Other', None, []):
        prefs['engine'] = engine
        provider.request(query)
        assert not provider.debounce.isActive()
    prefs.pop('engine')
    for name, value in (('visible', False), ('focused', False), ('active', False),
                        ('minimized', True), ('value', 'other')):
        provider.request(query)
        with patch.object(field, name, value):
            assert send() is None
    provider.request(query)
    prefs['engine'] = 'Google'
    assert send() is None
    provider.request(query)
    prefs['onlineSuggestions'] = False
    assert send() is None
    prefs['onlineSuggestions'] = True
    with patch.dict(sys.modules, {'PyQt6.QtNetwork': None}):
        provider.request(query)
        assert send() is None and received.pop() == (query, [])
    manager.assert_not_called()

    for engine, host in (('Google', 'suggestqueries.google.com'), ('Brave', 'search.brave.com'),
                         ('DuckDuckGo', 'duckduckgo.com')):
        prefs['engine'] = engine
        field.value = 'blå øy'
        provider.request(field.value)
        reply = send()
        request = manager.return_value.get.call_args.args[0]
        url = urlsplit(bytes(request.url().toEncoded()).decode('ascii'))
        assert url.scheme == 'https' and url.netloc == host and parse_qs(url.query)['q'] == [field.value]
        attr = QNetworkRequest.Attribute
        for key in (attr.CookieLoadControlAttribute, attr.CookieSaveControlAttribute, attr.AuthenticationReuseAttribute):
            assert request.attribute(key) == QNetworkRequest.LoadControl.Manual.value
        assert request.attribute(attr.CacheLoadControlAttribute) == QNetworkRequest.CacheLoadControl.AlwaysNetwork.value
        assert request.attribute(attr.CacheSaveControlAttribute) is False
        assert request.maximumRedirectsAllowed() == 0
        assert request.attribute(attr.RedirectPolicyAttribute) == QNetworkRequest.RedirectPolicy.ManualRedirectPolicy.value
        assert not request.hasRawHeader(b'Cookie') and not request.hasRawHeader(b'Referer')
        assert 0 < request.transferTimeout() <= 2000 and reply.limit == suggest._MAX_BODY+1
        provider.cancel()
        assert reply.aborted and not received
    manager.assert_called_once()

    field.value = query
    provider.request(query)
    provider.request(query)
    assert provider.debounce.isSingleShot() and 150 <= provider.debounce.interval() <= 500
    assert manager.return_value.get.call_count == 3
    old = send()
    provider.request(query)
    new = send()
    old.finish()
    assert not received and old.aborted and provider.reply is new
    new.finish()
    assert received.pop() == (query, ['oslo forecast'])
    assert not provider.deadline.isActive() and provider.pending is None and provider.reply is None

    for name, value in (('status', 302), ('status', 429), ('body', b'bad'),
                        ('failure', QNetworkReply.NetworkError.TimeoutError)):
        provider.request(query)
        reply = send()
        setattr(reply, name, value)
        reply.finish()
        assert received.pop() == (query, [])
    provider.request(query)
    reply = send()
    reply.body = b'x' * reply.limit
    reply.readyRead.emit()
    assert reply.aborted and received.pop() == (query, [])
    provider.request(query)
    reply = send()
    provider.deadline.timeout.emit()
    assert reply.aborted and received.pop() == (query, [])
    for change in ({'engine': 'Google'}, {'onlineSuggestions': False}):
        provider.request(query)
        reply = send()
        with patch.dict(prefs, change):
            reply.finish()
    provider.request(query)
    reply = send()
    with patch.object(field, 'focused', False):
        reply.finish()
    provider.request(query)
    reply = send()
    field.value = 'example.com'
    provider.request(field.value)
    assert reply.aborted and not provider.debounce.isActive() and not received

print('Search eligibility, opt-in, request privacy, engine selection and cancellation passed offline.')
