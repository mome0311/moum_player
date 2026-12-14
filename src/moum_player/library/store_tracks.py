"""Official song titles from the stores (iTunes, Deezer), looked up by the release's barcode. No Qt.

MusicBrainz style moves "featuring X" out of a track title into the artist credit ("360" by "Charli xcx featuring
robyn & yung lean"); the stores keep the title as released ("360 featuring robyn & yung lean"), and that is what
people who bought the album have in their files. So the album lookup and the CD import can offer the store's titles.

  fetch_lists(barcode, fetcher, countries)   -> [StoreList]  iTunes (each store country, the default store last), Deezer
  match(mb_tracks, store)                    -> {index in mb_tracks: StoreTrack}   only what is confident
  titles(mb_tracks, lists, source)           -> {index: title}   one source (the lists of that source, in order)
  best_source(mb_tracks, lists)              -> "itunes" | "deezer" | ""

Only TITLES are taken: never the artists (Deezer answers with localized artist names, e.g. katakana in Japan).

Matching a store track with a MusicBrainz track: the same (disc, track number) confirmed by the length (within 3 s;
when a length is unknown the titles must agree, ignoring "feat. ..." and brackets); the tracks left over are paired by
title (both stripped) and length. A list that matches fewer than half of the tracks is not used at all (another edition
of the album); a track without a confident match gets no store title.
"""
from __future__ import annotations

import logging
import re
import unicodedata
from dataclasses import dataclass, field

from . import cover_fetch
from .online_lookup import Fetcher, get_json, numeric_id

log = logging.getLogger(__name__)

SOURCES = ("itunes", "deezer")
SOURCE_NAMES = {"musicbrainz": "MusicBrainz", "itunes": "iTunes", "deezer": "Deezer"}
LENGTH_TOLERANCE = 3.0               # seconds
DEEZER_TRACKS_URL = "https://api.deezer.com/album/{id}/tracks"
MIN_COVERAGE = 0.5                   # of the MusicBrainz tracks a list must match to be used

_BRACKETS = re.compile(r"\s*[\(\[（【][^\)\]）】]*[\)\]）】]")
_FEAT_TAIL = re.compile(r"\s+(?:feat\.?|featuring|ft\.?|with)\s+.*$", re.IGNORECASE)


def strip_feat(title: str) -> str:
    """A title without its bracketed parts and its "feat. / featuring / ft. / with ..." tail (for comparing only)."""
    return _FEAT_TAIL.sub("", _BRACKETS.sub("", title or "")).strip()


def _norm(text: str) -> str:
    return re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", text or "").casefold())


def title_keys(title: str) -> set[str]:
    """The comparable forms of a title: as it is, and without the feat. / bracketed parts."""
    return {_norm(title), _norm(strip_feat(title))} - {""}


def titles_agree(a: str, b: str) -> bool:
    ka, kb = title_keys(a), title_keys(b)
    return bool(ka & kb) or any(len(x) >= 4 and len(y) >= 4 and (x.startswith(y) or y.startswith(x))
                                for x in ka for y in kb)


@dataclass
class StoreTrack:
    disc: int                        # 0 = the list has no disc numbers (Deezer)
    number: int                      # the number on its disc; for a list without discs: the position (1-based)
    title: str
    seconds: float = 0.0             # 0 = unknown


@dataclass
class StoreList:
    source: str                      # "itunes" | "deezer"
    country: str = ""                # iTunes store country ("" = the default store)
    tracks: list[StoreTrack] = field(default_factory=list)
    collection: str = ""             # iTunes: one barcode can be several albums (editions); each is its own list


# ---- fetching ---------------------------------------------------------------------------------------------------------
def itunes_lists(barcode: str, fetcher: Fetcher, country: str = "", cancel=None) -> list[StoreList]:
    """The songs iTunes has for the barcode, one list per album (collection) it answers with: a barcode can belong to
    two editions of the album (35 and 34 songs), and their numbers must not be mixed."""
    bc = cover_fetch.clean_barcode(barcode)
    if not bc:
        return []
    params = {"upc": bc, "entity": "song", "limit": 200}
    if country:
        params["country"] = country.lower()
    data = get_json(fetcher, cover_fetch.ITUNES_LOOKUP_URL, params, cancel)
    by_coll: dict[str, list[StoreTrack]] = {}
    for r in (data.get("results") or []) if isinstance(data, dict) else []:
        if r.get("wrapperType") != "track" or not r.get("trackName"):
            continue
        try:
            by_coll.setdefault(str(r.get("collectionId") or ""), []).append(
                StoreTrack(int(r.get("discNumber") or 1), int(r.get("trackNumber") or 0), str(r["trackName"]).strip(),
                           float(r.get("trackTimeMillis") or 0) / 1000.0))
        except (TypeError, ValueError):
            continue
    return [StoreList("itunes", country.lower(), tr, cid) for cid, tr in by_coll.items() if tr]


def deezer_list(barcode: str, fetcher: Fetcher, cancel=None) -> StoreList | None:
    bc = cover_fetch.clean_barcode(barcode)
    if not bc:
        return None
    data = get_json(fetcher, cover_fetch.DEEZER_UPC_URL.format(upc=bc), None, cancel)
    if not isinstance(data, dict) or not numeric_id(data.get("id")):
        return None
    rows = ((data.get("tracks") or {}).get("data") or [])
    if int(data.get("nb_tracks") or 0) > len(rows):               # the album answer lists the first 25 songs only
        more = get_json(fetcher, DEEZER_TRACKS_URL.format(id=numeric_id(data["id"])), {"limit": 200}, cancel)
        rows = (more.get("data") or rows) if isinstance(more, dict) else rows
    out = []
    for i, r in enumerate(rows):
        title = str(r.get("title") or "").strip()
        if title:
            out.append(StoreTrack(0, i + 1, title, float(r.get("duration") or 0)))
    return StoreList("deezer", "", out) if out else None


def fetch_lists(barcode: str, fetcher: Fetcher, countries=("",), cancel=None) -> list[StoreList]:
    """iTunes in each store country (the release's own store first, then the default store "" ), then Deezer. A service
    that cannot be reached or does not know the barcode adds nothing (this never raises)."""
    out: list[StoreList] = []
    if not cover_fetch.clean_barcode(barcode):
        return out
    jobs = [("itunes", cc) for cc in dict.fromkeys(countries or ("",))] + [("deezer", "")]
    for kind, cc in jobs:
        if cancel is not None and cancel():
            break
        try:
            got = itunes_lists(barcode, fetcher, cc, cancel) if kind == "itunes" else [deezer_list(barcode, fetcher, cancel)]
        except Exception as exc:                                # LookupError, OfflineError, a malformed answer
            log.info("store titles (%s) not available: %s", kind, exc)
            continue
        out += [lst for lst in got if lst is not None]
    return out


def countries_for(release_country: str) -> list[str]:
    cc = (release_country or "").strip().lower()
    # MusicBrainz's "XW" (worldwide), "XE" (Europe) ... are not stores
    return ([cc] if len(cc) == 2 and cc.isalpha() and not cc.startswith("x") else []) + [""]


# ---- matching -----------------------------------------------------------------------------------------------------------
def _length_ok(a: float, b: float) -> bool | None:
    """True / False when both lengths are known, None when one is not."""
    if not a or not b:
        return None
    return abs(a - b) <= LENGTH_TOLERANCE


def match(mb_tracks, store: StoreList) -> dict[int, StoreTrack]:
    """{index in mb_tracks: its store track}; {} when the list is not this release (see the module docstring).
    mb_tracks: objects with .disc, .number, .title, .seconds (cd_meta.TrackMeta)."""
    order = sorted(range(len(mb_tracks)), key=lambda i: (mb_tracks[i].disc, mb_tracks[i].number))
    seq = {i: n + 1 for n, i in enumerate(order)}               # the position over all discs (for a list without discs)
    has_disc = any(t.disc for t in store.tracks)
    # a list without discs is by position over the whole release; one disc after the first (the CD import reads a
    # single medium) cannot be told from the positions: titles and lengths decide
    positional = has_disc or min((t.disc for t in mb_tracks), default=1) == 1
    by_key = {((t.disc, t.number) if has_disc else (0, t.number)): t for t in store.tracks}
    used: set[int] = set()
    got: dict[int, StoreTrack] = {}

    def agrees(mt, st) -> bool:
        return titles_agree(st.title, mt.title)

    for i in order:
        mt = mb_tracks[i]
        st = by_key.get((mt.disc, mt.number) if has_disc else (0, seq[i])) if positional else None
        if st is None or id(st) in used:
            continue
        ok = _length_ok(mt.seconds, st.seconds)
        if ok is True or (ok is None and agrees(mt, st)):
            got[i] = st
            used.add(id(st))
    for i in order:                                             # what is left: by title (and the length when known)
        if i in got:
            continue
        mt = mb_tracks[i]
        for st in store.tracks:
            if id(st) in used or not agrees(mt, st) or _length_ok(mt.seconds, st.seconds) is False:
                continue
            got[i] = st
            used.add(id(st))
            break
    if len(got) < max(1, MIN_COVERAGE * len(mb_tracks)):
        return {}
    return got


def _per_store(mb_tracks, lists: list[StoreList], source: str) -> list[dict[int, StoreTrack]]:
    """For each store of `source` (in order) the matches of its best album: the one matching most tracks, then the one
    whose song count is closest to the release's (an edition with extra songs loses to the exact one)."""
    stores: dict[str, list[StoreList]] = {}
    for lst in lists:
        if lst.source == source:
            stores.setdefault(lst.country, []).append(lst)
    out = []
    for group in stores.values():
        scored = [(match(mb_tracks, lst), lst) for lst in group]
        scored = [(m, lst) for m, lst in scored if m]
        if scored:
            out.append(min(scored, key=lambda x: (-len(x[0]), abs(len(x[1].tracks) - len(mb_tracks))))[0])
    return out


def titles(mb_tracks, lists: list[StoreList], source: str) -> dict[int, str]:
    """{index: store title} from the lists of `source` (in order: the release's own store first, then the default
    store). The title is the store's, as given: no script-based override."""
    per_list = _per_store(mb_tracks, lists, source)
    out: dict[int, str] = {}
    for i in range(len(mb_tracks)):
        found = [m[i].title for m in per_list if i in m]
        if found:
            out[i] = found[0]
    return out


def best_source(mb_tracks, lists: list[StoreList]) -> str:
    """The first store (iTunes before Deezer) with confident titles for this release; "" when none."""
    for src in SOURCES:
        if titles(mb_tracks, lists, src):
            return src
    return ""


def sources_with_titles(mb_tracks, lists: list[StoreList]) -> list[str]:
    return [s for s in SOURCES if titles(mb_tracks, lists, s)]
