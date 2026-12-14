"""An album found by name at the stores (iTunes, Deezer), for the album lookup when MusicBrainz has nothing that fits.
No Qt.

MusicBrainz does not have every release (a Japanese indie CD, a game soundtrack, a fan compilation). The stores often
do. This turns a store album into the same ReleaseMeta the MusicBrainz releases are parsed into, so the album lookup's
ranking, comparison (title, artist, year, genre, track names, track numbers; label for Deezer) and apply flow work
unchanged. A store release has no MusicBrainz id (`mbid` is ""), so nothing of that kind is written into the files.

  search(name, artist, fetcher, ...) -> [ReleaseMeta]   the albums whose title is the name (edition parts ignored)
                                                       and whose artist fits; at most a few per store; never raises
                                                       OfflineError unless nothing at all could be reached (see `errors`).

Only the album name and the artist are sent (the same as the cover search). The store answers are public.
"""
from __future__ import annotations

import logging
import re
import unicodedata

from . import cover_fetch, lookup_names, mb_names
from .cd_meta import ReleaseMeta, TrackMeta
from .online_lookup import Fetcher, OfflineError, get_json, numeric_id

log = logging.getLogger(__name__)

ITUNES_SEARCH = cover_fetch.ITUNES_URL
ITUNES_LOOKUP = cover_fetch.ITUNES_LOOKUP_URL
DEEZER_SEARCH = cover_fetch.DEEZER_SEARCH_URL
DEEZER_ALBUM = "https://api.deezer.com/album/{id}"
DEEZER_TRACKS = "https://api.deezer.com/album/{id}/tracks"
PER_STORE = 3
FORMAT_NAMES = {"itunes": "iTunes", "deezer": "Deezer"}


def _norm(text: str) -> str:
    return re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", text or "").casefold())


def title_fits(found: str, name: str) -> bool:
    """The store's album title is this album: equal once edition parts and spelling are ignored, or one contains the
    other when the shorter has at least 4 letters ("Nurture (Deluxe)" for "Nurture")."""
    a, b = {_norm(found), _norm(lookup_names.strip_edition(found))} - {""}, {_norm(name), _norm(lookup_names.strip_edition(name))} - {""}
    if a & b:
        return True
    return any(len(x) >= 4 and len(y) >= 4 and (x in y or y in x) and min(len(x), len(y)) * 2 >= max(len(x), len(y))
               for x in a for y in b)


def artist_fits(found: str, want: str) -> bool:
    """Loose: no artist (or Various Artists) to compare = fits; else one name contains the other."""
    if not want or lookup_names.is_various(want):
        return True
    got, wnt = _norm(found), _norm(want)
    if not got:
        return True
    return got in wnt or wnt in got or _norm(lookup_names.lead_artist(want)) in got


def _int(v, default=0) -> int:
    try:
        return int(v)
    except (TypeError, ValueError):
        return default


def _year(date: str) -> int | None:
    m = re.match(r"(\d{4})", date or "")
    return int(m.group(1)) if m else None


# ---- iTunes -----------------------------------------------------------------------------------------------------------
def _itunes_release(coll: dict, rows: list[dict]) -> ReleaseMeta | None:
    songs = [r for r in rows if r.get("wrapperType") == "track" and r.get("trackName")]
    if not songs:
        return None
    album_artist = str(coll.get("artistName") or "").strip()
    songs.sort(key=lambda r: (_int(r.get("discNumber"), 1), _int(r.get("trackNumber"))))
    tracks = []
    for i, r in enumerate(songs):
        who = str(r.get("artistName") or "").strip()
        tracks.append(TrackMeta(_int(r.get("trackNumber")) or i + 1, str(r["trackName"]).strip(),
                                who if who and _norm(who) != _norm(album_artist) else "",
                                _int(r.get("trackTimeMillis")) / 1000.0, "", _int(r.get("discNumber"), 1) or 1))
    discs = sorted({t.disc for t in tracks})
    date = str(coll.get("releaseDate") or "")[:10]
    return ReleaseMeta(
        title=str(coll.get("collectionName") or "").strip(), artist=album_artist, year=_year(date),
        genre=str(coll.get("primaryGenreName") or "").strip(), disc_total=max(len(discs), _int(songs[0].get("discCount"), 1), 1),
        mbid="", source="itunes", tracks=tracks, format=FORMAT_NAMES["itunes"], compilation=lookup_names.is_various(album_artist),
        date=date, status="", disc_tracks=[sum(1 for t in tracks if t.disc == d) for d in discs])


def itunes_releases(name: str, artist: str, fetcher: Fetcher, country: str = "", limit: int = PER_STORE, cancel=None) -> list[ReleaseMeta]:
    term = f"{'' if not artist or lookup_names.is_various(artist) else artist} {name}".strip()
    params = {"term": term, "entity": "album", "limit": 10}
    if country:
        params["country"] = country.lower()
    data = get_json(fetcher, ITUNES_SEARCH, params, cancel)
    rows = [r for r in (data.get("results") or []) if isinstance(r, dict) and r.get("collectionId")
            and title_fits(r.get("collectionName", ""), name) and artist_fits(r.get("artistName", ""), artist)]
    out = []
    for r in rows[:limit]:
        look = {"id": r["collectionId"], "entity": "song", "limit": 200}
        if country:
            look["country"] = country.lower()
        got = get_json(fetcher, ITUNES_LOOKUP, look, cancel)
        rel = _itunes_release(r, [x for x in (got.get("results") or []) if isinstance(x, dict)])
        if rel is not None:
            rel.country = country.upper()
            out.append(rel)
    return out


# ---- Deezer -----------------------------------------------------------------------------------------------------------
def deezer_releases(name: str, artist: str, fetcher: Fetcher, limit: int = PER_STORE, cancel=None) -> list[ReleaseMeta]:
    def q(s: str) -> str:
        return s.replace('"', " ")

    a = "" if not artist or lookup_names.is_various(artist) else artist
    query = (f'artist:"{q(a)}" ' if a else "") + f'album:"{q(name)}"'
    data = get_json(fetcher, DEEZER_SEARCH, {"q": query, "limit": 10}, cancel)
    out = []
    for r in (data.get("data") or []) if isinstance(data, dict) else []:
        who = r.get("artist")
        who = who.get("name", "") if isinstance(who, dict) else ""
        rid = numeric_id(r.get("id"))
        if not rid or not title_fits(r.get("title", ""), name) or not artist_fits(who, artist):
            continue
        full = get_json(fetcher, DEEZER_ALBUM.format(id=rid), None, cancel)
        if not isinstance(full, dict) or not full.get("id"):
            continue
        rows = (full.get("tracks") or {}).get("data") or []
        if _int(full.get("nb_tracks")) > len(rows):
            more = get_json(fetcher, DEEZER_TRACKS.format(id=rid), {"limit": 200}, cancel)
            rows = (more.get("data") or rows) if isinstance(more, dict) else rows
        album_artist = str((full.get("artist") or {}).get("name") or who).strip()
        tracks = []
        for i, t in enumerate(rows):
            title = str(t.get("title") or "").strip()
            if not title:
                continue
            ta = t.get("artist")
            ta = str(ta.get("name") or "").strip() if isinstance(ta, dict) else ""
            tracks.append(TrackMeta(_int(t.get("track_position")) or i + 1, title, ta if ta and _norm(ta) != _norm(album_artist) else "",
                                    float(t.get("duration") or 0), "", _int(t.get("disk_number"), 1) or 1))
        if not tracks:
            continue
        discs = sorted({t.disc for t in tracks})
        genres = [g.get("name", "") for g in (full.get("genres") or {}).get("data") or [] if isinstance(g, dict)]
        date = str(full.get("release_date") or "")[:10]
        out.append(ReleaseMeta(
            title=str(full.get("title") or "").strip(), artist=album_artist, year=_year(date), genre=next((g for g in genres if g), ""),
            label=str(full.get("label") or "").strip(), disc_total=len(discs), barcode=cover_fetch.clean_barcode(full.get("upc") or ""),
            mbid="", source="deezer", tracks=tracks, format=FORMAT_NAMES["deezer"],
            compilation=lookup_names.is_various(album_artist), date=date, disc_tracks=[sum(1 for t in tracks if t.disc == d) for d in discs]))
        if len(out) >= limit:
            break
    return out


# ---- both -------------------------------------------------------------------------------------------------------------
def search(name: str, artist: str, fetcher: Fetcher, cancel=None, errors: list | None = None) -> list[ReleaseMeta]:
    """The albums iTunes (the default store, and the Japanese store for a Japanese name or artist) and Deezer have under
    this name. A store that cannot be reached adds its error text to `errors` (when given) and nothing else; a name
    the stores do not know is simply []. Only the name and artist are sent."""
    out: list[ReleaseMeta] = []
    jp = mb_names.has_kana(name) or mb_names.has_kana(artist or "") or bool(re.search(r"[一-鿿]", name + (artist or "")))
    jobs = [("itunes", "")] + ([("itunes", "jp")] if jp else []) + [("deezer", "")]
    for kind, cc in jobs:
        if cancel is not None and cancel():
            break
        try:
            got = itunes_releases(name, artist, fetcher, cc, cancel=cancel) if kind == "itunes" \
                else deezer_releases(name, artist, fetcher, cancel=cancel)
        except LookupError:
            continue
        except OfflineError as exc:
            log.info("store album search (%s) failed: %s", kind, exc)
            if errors is not None and (cancel is None or not cancel()):
                errors.append(str(exc))
            continue
        except (KeyError, TypeError, ValueError, AttributeError) as exc:        # a malformed answer
            log.info("store album search (%s) gave an unusable answer: %s", kind, exc)
            continue
        for rel in got:
            if not any(x.source == rel.source and _norm(x.title) == _norm(rel.title) and len(x.tracks) == len(rel.tracks)
                       and x.year == rel.year for x in out):
                out.append(rel)
    return out
