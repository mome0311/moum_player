"""Small HTTP client for the online lookups (covers, tag suggestions): public APIs only.

* MusicBrainz (musicbrainz.org/ws/2, JSON) - at most one request per second, as its rules ask;
* Cover Art Archive (coverartarchive.org) - the MusicBrainz releases' cover images;
* iTunes Search API (itunes.apple.com/search).

The User-Agent names the program only (no user, no machine, no library details). Every call has a
timeout; a network problem raises OfflineError (the UI says "could not reach ..."), never anything
else. Nothing runs by itself: the UI calls in only when the user presses a button. Tests replace
the Fetcher with a fake one (no network in the test suite).
"""
from __future__ import annotations

import functools
import http.client
import json
import logging
import re
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from .. import __version__

USER_AGENT = f"moum-player/{__version__} (+https://github.com/)"
TIMEOUT_SEC = 12.0
MB_INTERVAL_SEC = 1.05                     # MusicBrainz: one request per second
MAX_IMAGE_BYTES = 12 * 1024 * 1024
RETRY_WAITS = (2.0, 5.0, 10.0)             # seconds before the 2nd, 3rd and 4th try of a request answered 429 / 503
MAX_RETRY_AFTER = 15.0


log = logging.getLogger(__name__)


@functools.lru_cache(maxsize=1)
def ssl_context() -> ssl.SSLContext:
    """The TLS context for every online request: the OS certificate store (truststore), so chains that Windows
    trusts but Python's bundled CA list does not still work. Without truststore: the default context."""
    try:
        import truststore

        return truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    except Exception:                                    # not installed / not usable: never a crash
        log.warning("truststore is not available; using the default TLS context")
        return ssl.create_default_context()


class OfflineError(Exception):
    """The service could not be reached (no network, timeout, server error)."""


def _retry_wait(exc: urllib.error.HTTPError, default: float) -> float:
    """How long to wait before asking again: the server's Retry-After (seconds, capped) when it sends one."""
    try:
        got = float(exc.headers.get("Retry-After", "")) if exc.headers is not None else 0.0
    except (TypeError, ValueError):
        got = 0.0
    return min(MAX_RETRY_AFTER, max(default, got)) if got > 0 else default


def _sleep(seconds: float, cancel=None) -> None:
    """Sleep in short slices so that `cancel()` ends the wait within a fraction of a second."""
    end = time.monotonic() + seconds
    while True:
        left = end - time.monotonic()
        if left <= 0:
            return
        if cancel is not None and cancel():
            raise OfflineError("stopped")
        time.sleep(min(0.2, left))


def get_json(fetcher, url: str, params: dict | None = None, cancel=None) -> dict:
    """fetcher.get_json with the cancel callable handed on (only the real Fetcher takes it; test fakes do not)."""
    if cancel is not None and isinstance(fetcher, Fetcher):
        return fetcher.get_json(url, params, cancel=cancel)
    return fetcher.get_json(url, params)


# Covers come only from the services moum player asks (iTunes, Deezer, Cover Art Archive): an address in an
# answer that points anywhere else (another host, the local network) is not fetched.
IMAGE_HOSTS = ("mzstatic.com", "dzcdn.net", "deezer.com", "coverartarchive.org", "archive.org")


def image_host_ok(url: str) -> bool:
    """True for an https address on one of IMAGE_HOSTS (or a subdomain of one)."""
    try:
        parts = urllib.parse.urlsplit(str(url))
        host = (parts.hostname or "").lower().rstrip(".")
    except ValueError:
        return False
    if parts.scheme != "https" or not host:
        return False
    return any(host == h or host.endswith("." + h) for h in IMAGE_HOSTS)


_DIGITS = re.compile(r"[0-9]{1,20}")
_MBID = re.compile(r"[0-9A-Za-z-]{1,64}")         # a UUID in practice; nothing that changes the address's path


def numeric_id(v) -> str | None:
    """An id from an answer that goes into an address (Deezer): digits only, else None."""
    if isinstance(v, bool):
        return None
    s = str(v) if isinstance(v, (int, str)) else ""
    return s if _DIGITS.fullmatch(s) else None


def mbid(v) -> str | None:
    """A MusicBrainz id from an answer that goes into an address: letters, digits and hyphens only, else None."""
    s = v if isinstance(v, str) else ""
    return s if _MBID.fullmatch(s) else None


class _HttpsOnlyRedirect(urllib.request.HTTPRedirectHandler):
    """urllib follows a redirect to http:// (or ftp://) too: refuse any that leaves https, before it is opened."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if urllib.parse.urlsplit(newurl).scheme != "https":
            raise OfflineError("only https addresses are used")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _urlopen(req, timeout: float, context):
    """urlopen with the https-only redirects (replaced in tests)."""
    opener = urllib.request.build_opener(urllib.request.HTTPSHandler(context=context), _HttpsOnlyRedirect())
    return opener.open(req, timeout=timeout)


class Fetcher:
    """get_json / get_bytes over urllib. Thread-safe; MusicBrainz calls are spaced out."""

    def __init__(self, timeout: float = TIMEOUT_SEC):
        self.timeout = timeout
        self._lock = threading.Lock()
        self._last_mb = 0.0

    def _wait_turn(self, url: str) -> None:
        if "musicbrainz.org" not in url:
            return
        with self._lock:
            wait = self._last_mb + MB_INTERVAL_SEC - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            self._last_mb = time.monotonic()

    def _open(self, url: str, params: dict | None, accept: str, head: int = 0, cancel=None) -> bytes:
        if params:
            url = url + ("&" if "?" in url else "?") + urllib.parse.urlencode(params)
        if urllib.parse.urlsplit(url).scheme != "https":     # an answer must not send us to file:// or ftp://
            raise OfflineError("only https addresses are used")
        headers = {"User-Agent": USER_AGENT, "Accept": accept}
        if head:
            headers["Range"] = f"bytes=0-{head - 1}"        # a server that ignores it sends everything: we stop reading
        req = urllib.request.Request(url, headers=headers)
        for attempt in range(len(RETRY_WAITS) + 1):
            if cancel is not None and cancel():
                raise OfflineError("stopped")
            self._wait_turn(url)
            if cancel is not None and cancel():
                raise OfflineError("stopped")
            try:
                with _urlopen(req, timeout=self.timeout, context=ssl_context()) as r:
                    if urllib.parse.urlsplit(r.geturl() or url).scheme != "https":
                        raise OfflineError("only https addresses are used")
                    return r.read(head if head else MAX_IMAGE_BYTES + 1)
            except urllib.error.HTTPError as exc:
                if exc.code == 404:
                    raise LookupError(url) from exc          # nothing there (e.g. a release without a cover)
                if exc.code in (429, 503) and attempt < len(RETRY_WAITS):   # busy / rate limited: wait and ask again
                    _sleep(_retry_wait(exc, RETRY_WAITS[attempt]), cancel)
                    continue
                raise OfflineError(f"{exc.code} {exc.reason}") from exc
            except (urllib.error.URLError, TimeoutError, OSError, http.client.HTTPException) as exc:
                raise OfflineError(str(getattr(exc, "reason", exc))) from exc
        raise OfflineError("no answer")

    def get_json(self, url: str, params: dict | None = None, cancel=None) -> dict:
        """`cancel()` -> True stops a wait between retries at once (OfflineError("stopped"))."""
        data = self._open(url, params, "application/json", cancel=cancel)
        try:
            return json.loads(data.decode("utf-8"))
        except (UnicodeDecodeError, ValueError) as exc:
            raise OfflineError("unexpected answer") from exc

    def get_bytes(self, url: str) -> bytes:
        if not image_host_ok(url):
            raise OfflineError("not a cover address moum player uses")
        data = self._open(url, None, "image/*")
        if len(data) > MAX_IMAGE_BYTES:
            raise OfflineError("image too large")
        return data

    def get_head(self, url: str, n: int = 65536) -> bytes:
        """The first `n` bytes of an image (enough to read its size); the rest is not downloaded."""
        if not image_host_ok(url):
            raise OfflineError("not a cover address moum player uses")
        return self._open(url, None, "image/*", head=n)

    def get_data(self, url: str) -> bytes:
        """A small non-image file (the AccurateRip database files): any content type."""
        data = self._open(url, None, "*/*")
        if len(data) > MAX_IMAGE_BYTES:
            raise OfflineError("answer too large")
        return data


def mb_quote(text: str) -> str:
    """A value for a MusicBrainz (Lucene) query: quoted, with the special characters escaped."""
    out = []
    for ch in str(text):
        if ch in '+-&|!(){}[]^"~*?:\\/':
            out.append("\\" + ch)
        else:
            out.append(ch)
    return '"' + "".join(out).strip() + '"'


_default: Fetcher | None = None


def default_fetcher() -> Fetcher:
    global _default
    if _default is None:
        _default = Fetcher()
    return _default
