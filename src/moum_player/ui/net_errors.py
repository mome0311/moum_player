"""Short, plain messages for the errors of the online lookups (album details, covers, tags).

The raw text of an exception ("[Errno 11001] getaddrinfo failed", "503 Service Unavailable", "_ssl.c:1006 ...") means
nothing to most people, so it is never shown: `friendly()` maps the common network failures to one short sentence and
writes the raw text to the log instead.
"""
from __future__ import annotations

import logging
import re

from .i18n import tr

logger = logging.getLogger(__name__)

_HTTP = re.compile(r"^\s*(?:http\s*(?:error)?\s*)?([1-5]\d\d)\b", re.IGNORECASE)

# (pattern on the lower-cased raw text, message); the first match wins
_PATTERNS = [
    (re.compile(r"timed out|timeout|time out|10060"), "The service did not answer in time. Try again in a moment."),
    (re.compile(r"getaddrinfo|name or service|nodename|name resolution|11001|11002|no address|network is unreachable|"
                r"no route|10051|10065|network disabled|no network|offline|no internet|not connected|failed to resolve"),
     "No internet connection."),
    (re.compile(r"refused|10061|connection reset|10054|connection aborted|10053|broken pipe|remote end closed"),
     "The service refused the connection. Try again later."),
    (re.compile(r"ssl|certificate|tls|handshake"), "A secure connection could not be made."),
    (re.compile(r"unexpected answer|too large|only https|invalid|malformed|json"),
     "The service sent an answer that could not be used."),
]

_HTTP_TEXT = {
    404: "The service has nothing for this.",
    401: "The service did not allow the request.",
    403: "The service did not allow the request.",
    429: "Too many requests. Wait a moment and try again.",
    503: "The service is busy right now. Try again later.",
    502: "The service is busy right now. Try again later.",
    504: "The service is busy right now. Try again later.",
}


def friendly(raw) -> str:
    """A short user message for a failed online request (an exception or its text). Logs the raw text."""
    text = str(raw or "").strip()
    logger.warning("online request failed: %s", text or "(no details)")
    low = text.lower()
    if low == "stopped":
        return tr("Stopped.")
    m = _HTTP.match(low)
    if m:
        code = int(m.group(1))
        return tr(_HTTP_TEXT.get(code, "The service has a problem right now. Try again later." if code >= 500
                                 else "The service did not answer as expected."))
    for pat, msg in _PATTERNS:
        if pat.search(low):
            return tr(msg)
    return tr("No internet connection.") if not text else tr("The service did not answer as expected.")
