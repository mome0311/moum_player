"""Tag auto-complete: songs whose tags are missing or poor, and suggested values.

Weak tags: no title (or the title is just the file name), no artist, no album, no year, no track
number. Suggestions come from
  (a) the file and folder names: "01 Title", "01 Artist - Title", "1-02 Title", "Artist/Album/01 Title",
      disc folders ("Disc 1", "CD2"), a year in the album folder ("Album (2021)", "[2021] Album");
  (b) MusicBrainz (recording search by artist + title, the length deciding between hits), only when
      the user asks for it.
Only fields that are weak get a suggestion; a value the song already has is never replaced. No Qt,
no file or database writes here (the UI stores the ticked values as player overrides).

Field names are the override's: title, artist, album, year, track_no.
"""
from __future__ import annotations

import os
import re
import unicodedata
from dataclasses import dataclass, field

from .online_lookup import Fetcher, OfflineError, mb_quote

MB_RECORDING_URL = "https://musicbrainz.org/ws/2/recording/"
FIELDS = ("title", "artist", "album", "year", "track_no")
FIELD_NAMES = {"title": "Title", "artist": "Artist", "album": "Album", "year": "Year", "track_no": "Track #"}

# folder names that say nothing about the album / artist
_GENERIC = {"music", "my music", "musik", "itunes", "itunes media", "media", "downloads", "download", "desktop",
            "incoming", "new folder", "新しいフォルダー", "unknown album", "unknown artist", "various", "misc",
            "songs", "audio", "mp3", "flac", "wav", "aiff", "m4a", "library", "import", "imports", "music library",
            "moum player", "untitled", "tracks", "singles"}
_DISC = re.compile(r"^(disc|disk|cd|dvd)\s*[-_ ]?\s*(\d{1,2})$", re.IGNORECASE)
_DISC_TRACK = re.compile(r"^(?P<disc>\d{1,2})[-.](?P<track>\d{1,3})[\s._)\-]+(?P<rest>.+)$")
_TRACK = re.compile(r"^(?P<track>\d{1,3})(?:\s*[._)\-]\s*|\s+)(?P<rest>.+)$")
_YEAR_IN = re.compile(r"^(?:\[(?P<y1>(19|20)\d\d)\]\s*(?P<a1>.+)|(?P<a2>.+?)\s*[\(\[](?P<y2>(19|20)\d\d)[\)\]])$")


@dataclass
class Suggestion:
    """One song: {field: (current value, suggested value, where it came from)}; source: file | musicbrainz."""
    track: object
    changes: dict = field(default_factory=dict)


def _clean(s: str) -> str:
    s = unicodedata.normalize("NFC", s or "").replace("_", " ")
    return re.sub(r"\s+", " ", s).strip(" -.")


def _same(a: str, b: str) -> bool:
    k = lambda s: re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", s or "").casefold())
    return k(a) == k(b)


_PLACEHOLDER_TITLE = re.compile(r"^(?:track|trk|トラック|audio\s*track)\s*[-_ ]?\d{1,3}$", re.IGNORECASE)


def weak_title(title: str, path: str) -> bool:
    """True when a song's title says nothing: empty, just the file name, or a placeholder like "Track 01"."""
    stem = os.path.splitext(os.path.basename(path or ""))[0]
    t = (title or "").strip()
    return not t or _same(t, stem) or bool(_PLACEHOLDER_TITLE.match(t))


def weak_fields(t) -> list[str]:
    """Which of FIELDS this song lacks (a title that is just the file name counts as missing)."""
    out = []
    if weak_title(t.title, t.path):
        out.append("title")
    if not t.artist:
        out.append("artist")
    if not t.album:
        out.append("album")
    if not t.year:
        out.append("year")
    if not t.track_number:
        out.append("track_no")
    return out


def parse_path(path: str) -> dict:
    """What the file / folder names say: title, artist, album, year, track_no, disc (only the ones found)."""
    p = path.replace("\\", "/")
    parts = [x for x in p.split("/") if x]
    stem = os.path.splitext(parts[-1])[0] if parts else ""
    out: dict = {}
    rest = stem
    m = _DISC_TRACK.match(stem)
    if m:
        out["disc"], out["track_no"], rest = int(m["disc"]), int(m["track"]), m["rest"]
    else:
        m = _TRACK.match(stem)
        if m and int(m["track"]) > 0:
            out["track_no"], rest = int(m["track"]), m["rest"]
    rest = _clean(rest)
    if " - " in rest:
        a, b = rest.split(" - ", 1)
        if a.strip() and b.strip():
            out["artist"], out["title"] = _clean(a), _clean(b)
    elif rest and not rest.isdigit():                  # "1.flac": a number says nothing about the title
        out["title"] = rest
    dirs = parts[:-1]
    if dirs:
        d = dirs[-1]
        dm = _DISC.match(d.strip())
        if dm:
            out.setdefault("disc", int(dm[2]))
            dirs = dirs[:-1]
    if dirs and _useful_dir(dirs[-1]):
        album = dirs[-1].strip()
        ym = _YEAR_IN.match(album)
        if ym:
            album = (ym["a1"] or ym["a2"]).strip()
            out["year"] = int(ym["y1"] or ym["y2"])
        if album and not album.endswith(":"):
            out["album"] = _clean(album)
        if len(dirs) >= 2 and _useful_dir(dirs[-2]):
            out.setdefault("artist", _clean(dirs[-2]))
    return out


def _useful_dir(name: str) -> bool:
    """A folder name that can be an album / artist: not a drive, not generic ("Music", "Downloads"),
    not 1-2 letters ("dl"), not a bare number."""
    n = name.strip()
    return (not n.endswith(":") and n.casefold() not in _GENERIC and len(n) >= 3 and not n.isdigit())


def _current(t, f: str):
    return {"title": t.title, "artist": t.artist, "album": t.album, "year": t.year,
            "track_no": t.track_number}[f]


def suggest_from_path(t) -> Suggestion:
    weak = weak_fields(t)
    s = Suggestion(t)
    if not weak:
        return s
    found = parse_path(t.path)
    for f in weak:
        v = found.get(f)
        if v in (None, "") or (f == "title" and _same(str(v), str(t.title or ""))):
            continue
        s.changes[f] = (_current(t, f), v, "file")
    return s


def candidates(tracks) -> list:
    """The songs worth looking at (some field weak)."""
    return [t for t in tracks if weak_fields(t)]


# ---- MusicBrainz ----------------------------------------------------------------------------------------------------
def _pick_release(rec: dict, album_hint: str) -> dict | None:
    rels = rec.get("releases") or []
    if not rels:
        return None

    def rank(r):
        rg = r.get("release-group") or {}
        same = bool(album_hint) and _same(r.get("title", ""), album_hint)
        album = (rg.get("primary-type") or "") == "Album"
        comp = "Compilation" in (rg.get("secondary-types") or [])
        date = r.get("date") or "9999"
        return (not same, comp, not album, date)

    return sorted(rels, key=rank)[0]


def lookup(t, fetcher: Fetcher, known: dict | None = None) -> dict:
    """MusicBrainz's values for song `t` (title, artist, album, year, track_no; only those found).
    `known`: values already suggested from the file names (used to search when the tags are empty).
    {} when there is nothing to search with or no good match. OfflineError when unreachable."""
    known = known or {}
    title = t.title if t.title and "title" not in weak_fields(t) else known.get("title") or t.title
    artist = t.artist or known.get("artist", "")
    if not title:
        return {}
    q = f"recording:{mb_quote(title)}" + (f" AND artistname:{mb_quote(artist)}" if artist else "")
    try:
        data = fetcher.get_json(MB_RECORDING_URL, {"query": q, "fmt": "json", "limit": 10})
    except LookupError:
        return {}
    best, best_key = None, None
    for rec in data.get("recordings") or []:
        score = int(rec.get("score", 0) or 0)
        if score < 80:
            continue
        length = (rec.get("length") or 0) / 1000.0
        diff = abs(length - t.duration) if length and t.duration else 3.0
        if length and t.duration and diff > 8:
            continue
        key = (diff > 3, -score, diff)
        if best is None or key < best_key:
            best, best_key = rec, key
    if best is None:
        return {}
    out: dict = {"title": best.get("title", "")}
    credit = "".join((c.get("name") or "") + (c.get("joinphrase") or "") for c in best.get("artist-credit") or [])
    if credit.strip():
        out["artist"] = credit.strip()
    rel = _pick_release(best, t.album or known.get("album", ""))
    if rel is not None:
        out["album"] = rel.get("title", "")
        y = (rel.get("date") or "")[:4]
        if y.isdigit():
            out["year"] = int(y)
        for m in rel.get("media") or []:
            off = m.get("track-offset")
            if isinstance(off, int):
                out["track_no"] = off + 1
                break
            tr = (m.get("track") or [{}])[0]
            if str(tr.get("number", "")).isdigit():
                out["track_no"] = int(tr["number"])
                break
    return {k: v for k, v in out.items() if v not in ("", None)}


def suggest_online(t, fetcher: Fetcher, base: Suggestion | None = None) -> Suggestion:
    """`base` (from the file names) completed with MusicBrainz's values for the fields still weak.
    MusicBrainz wins over a file-name guess for title / artist / album / year / track #."""
    s = Suggestion(t, dict(base.changes) if base else {})
    known = {f: v[1] for f, v in s.changes.items()}
    vals = lookup(t, fetcher, known)
    for f in weak_fields(t):
        v = vals.get(f)
        if v in (None, ""):
            continue
        s.changes[f] = (_current(t, f), v, "musicbrainz")
    return s


def form_for(changes: dict) -> dict:
    """{field: value} for overrides.override_for (int fields as int)."""
    out = {}
    for f, (_old, new, _src) in changes.items():
        out[f] = int(new) if f in ("year", "track_no") and str(new).isdigit() else new
    return out


__all__ = ["Suggestion", "weak_fields", "weak_title", "parse_path", "suggest_from_path", "suggest_online", "lookup",
           "candidates", "form_for", "FIELDS", "FIELD_NAMES", "OfflineError"]
