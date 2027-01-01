"""Opt-in, transient search completions for a focused Horizon field."""
import json
import os
import re
from unicodedata import normalize
from urllib.parse import quote

from PyQt6.QtCore import QObject, QTimer, QUrl, pyqtSignal

import backend


_ENDPOINTS = {
    'Brave': 'https://search.brave.com/api/suggest?q=',
    'Google': 'https://suggestqueries.google.com/complete/search?client=firefox&q=',
    'DuckDuckGo': 'https://duckduckgo.com/ac/?type=list&q=',
}
_MAX_BODY = 32768
_SENSITIVE = re.compile(
    r"\b(?:localhost|https?|www|ftp|mailto|ssh|bearer|auth|authorization|credentials?|pin|otp|2fa)\b|"
    r"pass[ -]?(?:word|wd|phrase|code|ord)|secret|token|(?:api|private|access)[ -]?key|"
    r"seed[ -]?phrase|(?:verification|access|recovery)[ -]?code|\b(?:sk-|xox[baprs]-|akia|gh[pousr]-)", re.I)


def eligible(query):
    """Allow short, word-like searches. Keep ambiguous input local."""
    if not isinstance(query, str) or not 2 <= len(query) <= 100:
        return False
    text = normalize('NFC', query)
    # Exclude domain, scheme, path, email, shell and control characters anywhere.
    if any(not (c.isalpha() or c.isdecimal() or c in " -'’") for c in text):
        return False
    if sum(c.isalpha() for c in text) < 2 or sum(c.isdecimal() for c in text) > 4:
        return False
    if _SENSITIVE.search(' '.join(text.split())):
        return False
    for word in text.split():
        if len(word) > 24 or (len(word) >= 8 and any(c.isdecimal() for c in word)):
            return False
        if re.search(r'[a-zA-Z]\d{3}|\d[a-zA-Z]+\d', word) or len(re.findall('[a-z][A-Z]', word)) >= 2:
            return False
    return True


def _suggestions(body, query):
    """Accept only the engines' JSON [query, [suggestions], ...] format."""
    def reject_constant(_):
        raise ValueError('Non-JSON number')

    if len(body) > _MAX_BODY:
        return []
    try:
        data = json.loads(body.decode('utf-8'), parse_constant=reject_constant)
    except (ValueError, RecursionError):
        return []
    if not (isinstance(data, list) and len(data) >= 2 and isinstance(data[0], str)
            and isinstance(data[1], list)):
        return []
    key = ' '.join(query.split()).casefold()
    if ' '.join(data[0].split()).casefold() != key:
        return []
    seen = {key}
    items = []
    for item in data[1]:
        if not isinstance(item, str) or not item.isprintable() or len(item) > 120:
            continue
        item = ' '.join(item.split())
        if not item or item.casefold() in seen or re.search(r'[<>@/\\:]|^\S+\.\S+$', item):
            continue
        items.append(item)
        seen.add(item.casefold())
        if len(items) == 6:
            break
    return items


def _request(engine, query):
    from PyQt6.QtNetwork import QNetworkRequest

    url = _ENDPOINTS[engine] + quote(query.strip(), safe='')
    request = QNetworkRequest(QUrl(url))
    attr = QNetworkRequest.Attribute
    request.setAttribute(attr.RedirectPolicyAttribute, QNetworkRequest.RedirectPolicy.ManualRedirectPolicy.value)
    request.setMaximumRedirectsAllowed(0)
    for control in (attr.CookieLoadControlAttribute, attr.CookieSaveControlAttribute, attr.AuthenticationReuseAttribute):
        request.setAttribute(control, QNetworkRequest.LoadControl.Manual.value)
    request.setAttribute(attr.CacheLoadControlAttribute, QNetworkRequest.CacheLoadControl.AlwaysNetwork.value)
    request.setAttribute(attr.CacheSaveControlAttribute, False)
    request.setRawHeader(b'Cache-Control', b'no-store')
    request.setRawHeader(b'Accept', b'application/json')
    request.setRawHeader(b'Accept-Encoding', b'identity')
    request.setTransferTimeout(1800)
    return request


class SearchSuggest(QObject):
    """One debounced request per field. The network manager has no shared profile."""
    ready = pyqtSignal(str, list)

    def __init__(self, api, field):
        super().__init__(field)
        self.api = api
        self.manager = self.reply = self.pending = None
        self.debounce = QTimer(self, singleShot=True, interval=250)
        self.debounce.timeout.connect(self._send)
        self.deadline = QTimer(self, singleShot=True, interval=2200)
        self.deadline.timeout.connect(self._timeout)

    def _engine(self, query):
        if backend.DEV or os.getenv('ION_LIVE') != '1' or not eligible(query):
            return None
        prefs = self.api.get('Browser', {})
        if not isinstance(prefs, dict) or prefs.get('onlineSuggestions') is not True:
            return None
        engine = prefs.get('engine', 'Brave')
        field = self.parent()
        if (isinstance(engine, str) and engine in _ENDPOINTS and field.isVisible()
                and field.hasFocus() and field.isActiveWindow() and not field.window().isMinimized()
                and field.text() == query):
            return engine

    def request(self, query):
        self.cancel()
        engine = self._engine(query)
        if engine:
            self.pending = (engine, query)
            self.debounce.start()

    def cancel(self):
        self.debounce.stop()
        self.deadline.stop()
        # abort() can emit finished() synchronously, even for a repeated query.
        reply, self.reply, self.pending = self.reply, None, None
        if reply is not None:
            if reply.isRunning():
                reply.abort()
            reply.deleteLater()

    def _send(self):
        engine, query = self.pending
        if self._engine(query) != engine:
            self.cancel()
            return
        if self.manager is None:
            try:
                from PyQt6.QtNetwork import QNetworkAccessManager
            except ImportError:
                self._deliver([])
                return
            self.manager = QNetworkAccessManager(self)
        self.reply = self.manager.get(_request(engine, query))
        self.reply.setReadBufferSize(_MAX_BODY + 1)
        self.reply.readyRead.connect(self._check_size)
        self.reply.finished.connect(self._finished)
        self.deadline.start()

    def _check_size(self):
        if self.sender() is self.reply and self.reply.bytesAvailable() > _MAX_BODY:
            self._deliver([])

    def _timeout(self):
        self._deliver([])

    def _finished(self):
        from PyQt6.QtNetwork import QNetworkReply, QNetworkRequest

        reply = self.sender()
        if reply is not self.reply:
            return
        items = []
        if (reply.error() == QNetworkReply.NetworkError.NoError
                and reply.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute) == 200):
            items = _suggestions(bytes(reply.read(_MAX_BODY + 1)), self.pending[1])
        self._deliver(items)

    def _deliver(self, items):
        engine, query = self.pending
        self.cancel()
        if self._engine(query) == engine:
            self.ready.emit(query, items)
