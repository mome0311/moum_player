"""Look up the info of an album you already have on MusicBrainz and compare it with what the library shows. No Qt.

The flow (ui/online_tools.open_album_lookup drives it):

  1. make_context(...)       the album as the library has it: each song's tags (the shown values, which of them you
                             edited yourself, track / disc totals and the ids from the file) and the album's MusicBrainz
                             release id / barcode when the files carry them.
  2. find_candidates(...)    that id or barcode if there is one (exact), else a search by album artist + album name;
                             the best few releases are looked up in full and ranked by track count and track-length
                             closeness. Network: online_lookup.Fetcher (generic User-Agent, 1 request a second).
  3. build_diff(ctx, rel)    per field: current vs proposed, with the default tick: only changed values; an empty current
                             value is ticked; a value you edited by hand is shown but not ticked. A song title that is
                             already there is not ticked unless the setting lookup_tick_titles is on (the same for the album name and
                             lookup_tick_album, see album_default_tick) (see
                             title_default_tick).
  4. plan_changes(diff)      the ticked values -> per song: what goes into player.db (an override) and what goes into
                             the file (tag_writer values, with the MusicBrainz ids so a later lookup is exact).

The release data is parsed by library/cd_meta.parse_full_release - the same code the Import CD window uses - so the
titles are exactly as MusicBrainz (or the chosen store) gives them.
"""
from __future__ import annotations

import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, field

from . import cd_meta, lookup_names, store_albums, store_tracks, tag_suggest, tag_writer
from .cd_meta import ReleaseMeta, TrackMeta
from .online_lookup import Fetcher, OfflineError, get_json, mb_quote

MB_RELEASE_URL = "https://musicbrainz.org/ws/2/release/"
MB_RECORDING_URL = "https://musicbrainz.org/ws/2/recording/"
MIN_SEARCH_SCORE = 60                # a search hit below this MusicBrainz score is dropped
TRACK_SEARCH_TITLES = 3              # the song titles asked when the album name finds nothing that fits
MAX_CANDIDATES = 5
SEARCH_LIMIT = 15

# the album-level fields, in the order they are shown, and the song-level ones
ALBUM_FIELDS = ("album", "album_artist", "year", "genre", "label", "catalog_no")
TRACK_FIELDS = ("title", "artist", "track_no", "disc_no")
FIELD_NAMES = {"album": "Album", "album_artist": "Album artist", "year": "Year", "genre": "Genre", "label": "Label",
               "catalog_no": "Catalog #", "title": "Title", "artist": "Artist", "track_no": "Track #",
               "disc_no": "Disc #"}
# what player.db can hold (overrides.override_for); the disc number / total are added from the disc_no field
_OVERRIDE_KEYS = ("title", "artist", "album", "album_artist", "genre", "year", "label", "catalog_no", "track_no")


def _s(v) -> str:
    return unicodedata.normalize("NFC", str(v if v is not None else "")).strip()


def _norm(text: str) -> str:
    return re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", text or "").casefold())


strip_feat = store_tracks.strip_feat
_title_keys = store_tracks.title_keys


# ---- the album as the library has it ------------------------------------------------------------------------------
@dataclass
class LocalTrack:
    track: object                    # the library's Track
    path: str
    title: str = ""
    artist: str = ""
    album: str = ""
    album_artist: str = ""
    year: int | None = None
    genre: str = ""
    label: str = ""
    catalog_no: str = ""
    track_no: int | None = None
    track_total: int = 0             # from the file (0 = none)
    disc_no: int | None = None
    disc_total: int = 0
    duration: float = 0.0
    hand: frozenset = frozenset()    # the fields you edited by hand in moum player (an override is set)
    mb_release_id: str = ""          # from the file
    mb_group_id: str = ""
    barcode: str = ""
    compilation: bool = False


@dataclass
class AlbumContext:
    key: str
    name: str
    artist: str
    tracks: list[LocalTrack] = field(default_factory=list)
    mb_release_id: str = ""
    mb_group_id: str = ""
    barcode: str = ""

    @property
    def search_artist(self) -> str:
        return next((t.album_artist for t in self.tracks if t.album_artist), "") or self.artist


def local_view(t, ov=None, fv: dict | None = None) -> LocalTrack:
    """One song: the values the library shows (overrides applied), which of them are overrides (hand-edited), and what
    the file adds (totals, ids; `fv` = tag_writer.read_values or {})."""
    fv = fv or {}
    hand = set()
    if ov is not None:
        for f in ("title", "artist", "album", "album_artist", "genre", "year", "label", "catalog_no", "track_no"):
            if getattr(ov, f, None) is not None:
                hand.add(f)
        if getattr(ov, "disc_number", None) is not None:
            hand.add("disc_no")
    return LocalTrack(
        track=t, path=t.path, title=t.title or "", artist=t.artist or "", album=t.album or "",
        album_artist=t.album_artist or "", year=t.year or None, genre=t.genre or "", label=t.label or "",
        catalog_no=t.catalog_no or "", track_no=t.track_number or None, track_total=int(fv.get("track_total") or 0),
        disc_no=t.disc_number or None, disc_total=int(getattr(t, "disc_total", 0) or 0) or int(fv.get("disc_total") or 0), duration=float(t.duration or 0.0),
        hand=frozenset(hand), mb_release_id=fv.get("mb_release_id", "") or "", mb_group_id=fv.get("mb_group_id", "") or "",
        barcode=fv.get("barcode", "") or "", compilation=bool(fv.get("compilation")))


def make_context(key: str, name: str, artist: str, tracks, overrides: dict | None = None, key_of=None,
                 read=tag_writer.read_values) -> AlbumContext:
    """tracks: the library's Track objects of the album. overrides: {key: Override}; key_of(track) -> its key. `read`
    reads a file's values (tests / no file: a function returning {}); a file that cannot be read adds nothing."""
    views = []
    for t in tracks:
        try:
            fv = read(t.path) if tag_writer.can_write(t.path) else {}
        except (tag_writer.TagWriteError, OSError):
            fv = {}
        ov = (overrides or {}).get(key_of(t)) if key_of is not None else None
        views.append(local_view(t, ov, fv))
    ctx = AlbumContext(key, name, artist, views)
    for attr in ("mb_release_id", "mb_group_id", "barcode"):
        vals = Counter(getattr(v, attr) for v in views if getattr(v, attr))
        if vals:
            setattr(ctx, attr, vals.most_common(1)[0][0])
    return ctx


# ---- matching the songs with the release's tracks -----------------------------------------------------------------
def _by_title(local: list[LocalTrack], rel_tracks: list[TrackMeta]) -> list[tuple[LocalTrack, TrackMeta | None]]:
    """Songs with no usable numbers and a different count (a bought-online single, a part of an album): a song is the
    release's track with the same title
    (a title that only continues the other one counts when it is at least 4 letters). Each track is used once."""
    used: set[int] = set()
    out = []
    for lt in local:
        keys = _title_keys(lt.title)
        found = None
        full = _norm(lt.title)
        for t in rel_tracks:                      # the whole title first ("Stay" is not "Stay With Me")
            if full and id(t) not in used and full == _norm(t.title):
                found = t
                break
        if keys and found is None:
            for t in rel_tracks:
                if id(t) in used:
                    continue
                names = _title_keys(t.title)
                if keys & names or any(len(n) >= 4 and len(k) >= 4 and (n.startswith(k) or k.startswith(n))
                                       for n in names for k in keys):
                    found = t
                    break
        if found is not None:
            used.add(id(found))
        out.append((lt, found))
    return out


def match_tracks(local: list[LocalTrack], rel_tracks: list[TrackMeta]) -> list[tuple[LocalTrack, TrackMeta | None]]:
    """Each song with the release's track it is: by (disc, track number) when the songs carry them (most of them
    matching), else by order when the counts are the same, else by title. A song with no counterpart gets None."""
    by_key = {(t.disc, t.number): t for t in rel_tracks}
    keyed = [(lt, by_key.get((lt.disc_no or 1, lt.track_no))) if lt.track_no else (lt, None) for lt in local]
    seen = {id(m) for _l, m in keyed if m is not None}
    if len(seen) == len([1 for _l, m in keyed if m is not None]) and sum(1 for _l, m in keyed if m) * 2 >= len(local):
        return keyed
    if len(local) == len(rel_tracks):                      # no (usable) numbers: the order of the files
        order = sorted(local, key=lambda x: (x.disc_no or 1, x.track_no or 0, x.path.casefold()))
        pairs = dict(zip((id(x) for x in order), rel_tracks))
        return [(lt, pairs[id(lt)]) for lt in local]
    return _by_title(local, rel_tracks)


# ---- ranking ---------------------------------------------------------------------------------------------------------
@dataclass
class Candidate:
    release: ReleaseMeta
    score: float = 0.0
    exact: bool = False              # found by the id / barcode the files carry
    search_score: int = 0
    matched: int = 0                 # songs that have a counterpart
    stores: list = field(default_factory=list)     # store_tracks.StoreList: iTunes / Deezer titles by the barcode

    same_editions: int = 0           # other candidates that look exactly like this one (collapsed into it)
    source: str = "musicbrainz"      # musicbrainz | itunes | deezer (the album's own data comes from there)
    via: str = ""                    # how it was found: id | barcode | name | name-loose | tracks | store
    confidence: str = ""             # high | medium | low (confidence(): how sure the match is, shown on the card)

    def label(self) -> str:
        r = self.release
        return " - ".join(x for x in (r.artist, r.title) if x) or r.title

    def signature(self) -> tuple:
        """Everything the candidate card shows (but the release id): two candidates with the same signature cannot
        be told apart by the user."""
        r = self.release
        return ((r.date or (str(r.year) if r.year else "")).strip(), r.country.strip().upper(), r.label.strip().casefold(),
                cd_meta.sane_catalog(r.catalog_no, r.barcode).strip().casefold(), r.barcode, r.format.strip().casefold(),
                tuple(r.disc_tracks) or (r.track_count,), (r.status or "").strip().casefold(), _norm(r.title))


def collapse_identical(cands: list[Candidate]) -> list[Candidate]:
    """Candidates that are identical in everything the card shows become one (the best-scored, i.e. the first of a
    best-first list, stays; it counts the others in `same_editions`). The order is kept."""
    out: list[Candidate] = []
    seen: dict[tuple, Candidate] = {}
    for c in cands:
        c.same_editions = 0
        first = seen.get(c.signature())
        if first is None:
            seen[c.signature()] = c
            out.append(c)
        else:
            first.same_editions += 1
    return out


def _durations_score(ctx: AlbumContext, rel: ReleaseMeta) -> float:
    pairs = [(lt.duration, m.seconds) for lt, m in match_tracks(ctx.tracks, rel.tracks)
             if m is not None and lt.duration and m.seconds]
    if not pairs:
        return 0.5                                          # unknown: neither for nor against
    return sum(max(0.0, 1.0 - abs(a - b) / 10.0) for a, b in pairs) / len(pairs)


def _layout_score(ctx: AlbumContext, rel: ReleaseMeta) -> float:
    """How well the songs' (disc, track number) fit the release's discs: a song whose number exists counts half, and
    fully when the title also agrees (feat. parts ignored). 0.5 when no song carries a track number. This tells a
    16 + 18 track double CD from a 11 + 11 + 12 track triple vinyl edition with the same 34 tracks."""
    by_key = {(t.disc, t.number): t for t in rel.tracks}
    vals = []
    for lt in ctx.tracks:
        if not lt.track_no:
            continue
        m = by_key.get((lt.disc_no or 1, lt.track_no))
        if m is None:
            vals.append(0.0)
        else:
            names = _title_keys(m.title)
            vals.append(1.0 if _title_keys(lt.title) & names else 0.5)
    return sum(vals) / len(vals) if vals else 0.5


def _name_keys(name: str) -> set[str]:
    """The comparable forms of an album name: as it is, and without edition / disc parts."""
    return {_norm(name), _norm(lookup_names.strip_edition(name))} - {""}


def name_agrees(ctx: AlbumContext, rel: ReleaseMeta) -> bool:
    """The release's title is the album's name, edition / disc parts ignored."""
    want = _name_keys(ctx.name)
    return bool(want & _name_keys(rel.title))


def name_identical(ctx: AlbumContext, rel: ReleaseMeta) -> bool:
    """The names are the same as written (width, case and punctuation ignored), with no edition part stripped on either
    side: "X" and "X (Instrumental Version)" are not."""
    want = _norm(ctx.name)
    return bool(want) and want == _norm(rel.title)


def count_fit(ctx: AlbumContext, rel: ReleaseMeta) -> float:
    """1.0 for the same number of songs, 0.85 when the album is one disc of the release (a split double CD), else a
    fraction by how far apart the counts are."""
    a, b = len(ctx.tracks), rel.track_count
    if a == b:
        return 1.0
    discs = [n for n in rel.disc_tracks if n]
    if len(discs) > 1 and a in discs:
        return 0.85
    return 0.5 * max(0.0, 1.0 - abs(a - b) / max(a, b, 1))


def score_release(ctx: AlbumContext, rel: ReleaseMeta, search_score: int = 0) -> float:
    """Track count (the same number is the strongest sign), track-length closeness, the disc layout, the album name,
    the search score."""
    name = 1.0 if name_agrees(ctx, rel) else 0.0
    return (4.0 * count_fit(ctx, rel) + 3.0 * _durations_score(ctx, rel) + 2.0 * _layout_score(ctx, rel) + 1.0 * name
            + 0.5 * (search_score / 100.0))


CONFIDENCE_ORDER = {"high": 0, "medium": 1, "low": 2}


def _latin(text: str) -> bool:
    return all(not c.isalpha() or unicodedata.name(c, "").startswith("LATIN") for c in text)


def _other_artist(ctx: AlbumContext, rel: ReleaseMeta) -> bool:
    """The release is credited to an artist that is none of the album's (album artist, song artists). Only judged when
    both sides are Latin script: a Japanese name and its romanisation cannot be compared by letters."""
    names = [ctx.search_artist] + [t.artist for t in ctx.tracks]
    names = [x for x in names if x]
    if not names or not rel.artist or lookup_names.is_various(ctx.search_artist):
        return False
    if not all(_latin(x) for x in names + [rel.artist]):
        return False
    return not any(store_albums.artist_fits(rel.artist, x) for x in names)


def confidence(ctx: AlbumContext, cand: Candidate) -> str:
    """How sure it is that this release is the album, from what can be checked (never from the search score alone):
      high    the same number of songs (or the album is one disc of it) and the same name, lengths not far off;
      medium  the same number of songs and the same name, or the same count and lengths that fit (a different name:
              another language / edition), or the same name and most songs found in it (a part of the release);
      low     anything else: a possible match to check by hand.
    A release found by the id in the files is high."""
    if cand.exact:
        return "high"
    rel = cand.release
    n = max(len(ctx.tracks), 1)
    if not rel.compilation and _other_artist(ctx, rel):
        return "low"                                          # the same name by another artist
    same_count = count_fit(ctx, rel) >= 0.85
    name = name_agrees(ctx, rel)
    dur = _durations_score(ctx, rel)
    if same_count and name and dur >= 0.5:
        return "high" if name_identical(ctx, rel) else "medium"      # the same only after stripping an edition part
    if (same_count and (name or dur >= 0.8)) or (name and cand.matched / n >= 0.8 and dur >= 0.5
                                                 and _layout_score(ctx, rel) >= 0.75):
        return "medium"
    return "low"


def _hit_tracks(hit: dict) -> int:
    return sum(int(m.get("track-count") or 0) for m in hit.get("media") or []) or int(hit.get("track-count") or 0)


@dataclass
class LookupNotes:
    """What find_candidates did, for the window and for diagnosis: the searches made, what failed, and why a hit was
    dropped. A network / rate-limit error is never an empty result: with nothing found it is raised, with something
    found the result is marked partial."""
    queries: list = field(default_factory=list)      # (kind, text): the searches sent (MusicBrainz query / store term)
    errors: list = field(default_factory=list)       # OfflineError texts (503, timeout ...)
    dropped: list = field(default_factory=list)      # (title, reason): a hit that was seen but not offered
    stores_searched: bool = False                    # iTunes / Deezer were asked by name (MusicBrainz had nothing sure)

    @property
    def partial(self) -> bool:
        return bool(self.errors)


def _siblings(ask, group_id: str, known: set) -> list[dict]:
    """The search hits of the other releases of a release group (editions: countries, formats, reissues)."""
    data = ask(MB_RELEASE_URL, {"query": f"rgid:{group_id}", "fmt": "json", "limit": SEARCH_LIMIT})
    return [h for h in (data or {}).get("releases") or [] if h.get("id") and h["id"] not in known]


def _release_queries(ctx: AlbumContext) -> list[tuple[str, str]]:
    """The MusicBrainz searches by name, best first: (kind, query). The name as it is, then without edition / disc parts;
    each with the artist, with its lead name, and with none ("V.A." is searched as Various Artists); last a looser one
    where every word of the name is in the title."""
    out: list[tuple[str, str]] = []
    for nv in lookup_names.name_variants(ctx.name):
        for av in lookup_names.artist_variants(ctx.search_artist):
            q = f"release:{mb_quote(nv)}" + (f" AND artist:{mb_quote(av)}" if av else "")
            if ("name", q) not in out:
                out.append(("name", q))
    words = lookup_names.loose_words(lookup_names.strip_edition(ctx.name))
    if len(words) >= 2:
        out.append(("name-loose", "release:(" + " AND ".join(mb_quote(w) for w in words) + ")"))
    return out


def find_candidates(ctx: AlbumContext, fetcher: Fetcher, limit: int = MAX_CANDIDATES,
                    cancel=None, notes: LookupNotes | None = None, stores: bool = True) -> list[Candidate]:
    """The releases that may be this album, best first ([] = nothing found). The release id the files carry decides
    (one exact candidate); else the barcode; else searches by album name (edition / disc parts stripped, the artist, its
    lead name or none, then a looser one); when MusicBrainz still has nothing sure, a search by song titles, then the
    iTunes / Deezer albums by name. Each candidate carries its `confidence`. `cancel()` -> True stops asking (what was
    found so far is ranked and returned). Raises OfflineError when a request failed and nothing was found (a failed
    request after something was found marks `notes.partial`); the first failure stops further asking."""
    notes = notes if notes is not None else LookupNotes()
    inc = {"inc": cd_meta.DISCID_INC, "fmt": "json"}
    out: list[Candidate] = []
    failed = False

    def stopped() -> bool:
        return failed or (cancel is not None and cancel())

    def ask(url: str, params: dict | None = None) -> dict | None:
        nonlocal failed
        if stopped():
            return None
        try:
            return get_json(fetcher, url, params, cancel)
        except LookupError:
            return None
        except OfflineError as exc:
            if cancel is None or not cancel():             # a Stop is not an error
                notes.errors.append(str(exc))
            failed = True
            return None

    def full(mbid: str, search_score: int = 0, exact: bool = False, via: str = "") -> None:
        if any(c.release.mbid == mbid for c in out):
            return
        data = ask(MB_RELEASE_URL + mbid, inc)
        if data is None:
            return
        rel = cd_meta.parse_full_release(data)
        if not rel.mbid:
            rel.mbid = mbid
        out.append(Candidate(rel, 0.0, exact, search_score, via=via))

    def rank() -> None:
        for c in out:
            c.score = score_release(ctx, c.release, c.search_score) + (10.0 if c.exact and len(out) == 1 else 0.0)
            c.matched = sum(1 for _l, m in match_tracks(ctx.tracks, c.release.tracks) if m is not None)
            c.confidence = confidence(ctx, c)

    def sure() -> bool:
        rank()
        return any(c.confidence != "low" for c in out)

    n = len(ctx.tracks)
    if ctx.mb_release_id:
        full(ctx.mb_release_id, 100, True, "id")
    if not out:
        queries: list[tuple[str, str]] = []
        if ctx.barcode:
            queries.append(("barcode", f"barcode:{mb_quote(ctx.barcode)}"))
        if ctx.name:
            queries += _release_queries(ctx)
        for kind, q in queries:
            if stopped():
                break
            notes.queries.append((kind, q))
            data = ask(MB_RELEASE_URL, {"query": q, "fmt": "json", "limit": SEARCH_LIMIT})
            hits = []
            for h in (data or {}).get("releases") or []:
                if not h.get("id"):
                    continue
                if int(h.get("score", 0) or 0) < MIN_SEARCH_SCORE:
                    notes.dropped.append((h.get("title", ""), f"search score {h.get('score', 0)} is under {MIN_SEARCH_SCORE}"))
                else:
                    hits.append(h)
            if hits:
                hits.sort(key=lambda h: (_hit_tracks(h) != n, -int(h.get("score", 0) or 0)))
                for h in hits[:limit]:
                    full(h["id"], int(h.get("score", 0) or 0), kind == "barcode", kind)
                if len(out) < limit:                             # the other editions of the best match's release group
                    gid = next(((h.get("release-group") or {}).get("id") for h in hits
                                if (h.get("release-group") or {}).get("id")), "")
                    sibs = _siblings(ask, gid, {h["id"] for h in hits}) if gid else []
                    sibs.sort(key=lambda h: (_hit_tracks(h) != n, -int(h.get("score", 0) or 0)))
                    for h in sibs[:limit - len(out)]:
                        full(h["id"], 60, False, kind)
                if sure():
                    break
        if not sure():
            _by_song_titles(ctx, ask, full, notes, limit)
        if stores and not stopped() and not sure():
            notes.stores_searched = True
            _store_candidates(ctx, fetcher, out, notes, cancel, limit, rank)
    rank()
    if not out and notes.errors:
        raise OfflineError(notes.errors[0])
    out.sort(key=lambda c: (CONFIDENCE_ORDER.get(c.confidence, 2), -c.score))
    return out[:limit]


def _by_song_titles(ctx: AlbumContext, ask, full, notes: LookupNotes, limit: int) -> None:
    """MusicBrainz has nothing sure under the album's name (a misspelt or renamed album, a compilation with another
    title): ask for the recordings of a few of the songs and offer the releases that hold the most of them. The release
    must come up for at least two of the titles asked (one when only one could be asked)."""
    if len(ctx.tracks) < 3:
        return
    titles: list[str] = []
    for lt in sorted(ctx.tracks, key=lambda t: -len(t.title or "")):
        t = lookup_names.width(store_tracks.strip_feat(lt.title))
        if len(t) >= 3 and not tag_suggest.weak_title(lt.title, lt.path) and t.casefold() not in {x.casefold() for x in titles}:
            titles.append(t)
        if len(titles) >= TRACK_SEARCH_TITLES:
            break
    if not titles:
        return
    artist = ctx.search_artist
    artist = "" if lookup_names.is_various(artist) else lookup_names.lead_artist(artist)
    n = len(ctx.tracks)
    seen: dict[str, dict] = {}
    for t in titles:
        q = f"recording:{mb_quote(t)}" + (f" AND artist:{mb_quote(artist)}" if artist else "")
        notes.queries.append(("musicbrainz-recording", q))
        data = ask(MB_RECORDING_URL, {"query": q, "fmt": "json", "limit": 50})
        ids = set()
        for rec in (data or {}).get("recordings") or []:
            if int(rec.get("score", 0) or 0) < MIN_SEARCH_SCORE:
                continue
            for r in rec.get("releases") or []:
                if r.get("id") and r["id"] not in ids:
                    ids.add(r["id"])
                    e = seen.setdefault(r["id"], {"n": 0, "tracks": _hit_tracks(r)})
                    e["n"] += 1
    need = 2 if len(titles) >= 2 else 1
    best = sorted(((i, e) for i, e in seen.items() if e["n"] >= need), key=lambda x: (-x[1]["n"], x[1]["tracks"] != n))
    for mbid, _e in best[:limit]:
        full(mbid, 60, False, "tracks")


def _store_candidates(ctx: AlbumContext, fetcher: Fetcher, out: list, notes: LookupNotes, cancel, limit: int, rank) -> None:
    """iTunes / Deezer albums by name, offered when they are at least a medium match (a store hit that is only a
    possibility is dropped, with its reason in the notes). The store data goes through the same ranking and comparison."""
    artist = ctx.search_artist
    artist = "" if lookup_names.is_various(artist) else artist
    name = lookup_names.strip_edition(ctx.name) or ctx.name
    notes.queries.append(("store", f"{artist} {name}".strip()))
    for rel in store_albums.search(name, artist, fetcher, cancel, notes.errors):
        c = Candidate(rel, 0.0, False, 0, source=rel.source, via="store")
        c.score = score_release(ctx, rel, 0)
        c.matched = sum(1 for _l, m in match_tracks(ctx.tracks, rel.tracks) if m is not None)
        c.confidence = confidence(ctx, c)
        if c.confidence == "low":
            notes.dropped.append((rel.title, f"{rel.format}: {rel.track_count} tracks, not a close match"))
        else:
            out.append(c)
    rank()


STORE_CANDIDATES = 3                 # the best releases whose barcode is asked at the stores


def attach_stores(cands: list[Candidate], fetcher: Fetcher, limit: int = STORE_CANDIDATES, cancel=None) -> None:
    """Fetch the store song lists (iTunes in the release's country store and the default store, then Deezer) by the
    barcode of the best `limit` candidates (one request set per barcode). Never raises; a candidate without a barcode,
    or with a barcode the stores do not know, keeps stores == []."""
    seen: dict[str, list] = {}
    for c in cands[:limit]:
        bc = c.release.barcode
        if not bc:
            continue
        if bc not in seen:
            if cancel is not None and cancel():
                break
            seen[bc] = store_tracks.fetch_lists(bc, fetcher, store_tracks.countries_for(c.release.country), cancel)
        c.stores = seen[bc]


# ---- the comparison ---------------------------------------------------------------------------------------------------
@dataclass
class FieldDiff:
    key: str                         # album, album_artist, year, ... / title, artist, track_no, disc_no
    current: object                  # str / int / (n, total) / None
    proposed: object
    changed: bool = False
    empty_current: bool = False
    hand: bool = False               # edited by hand in moum player
    ticked: bool = False             # the default; the window changes it

    @property
    def name(self) -> str:
        return FIELD_NAMES[self.key]


@dataclass
class TrackDiff:
    local: LocalTrack
    mb: TrackMeta | None
    fields: list[FieldDiff] = field(default_factory=list)


@dataclass
class AlbumDiff:
    ctx: AlbumContext
    release: ReleaseMeta
    album: list[FieldDiff] = field(default_factory=list)
    tracks: list[TrackDiff] = field(default_factory=list)
    sources: list[str] = field(default_factory=lambda: ["musicbrainz"])    # where the song titles can come from
    source: str = "musicbrainz"                                            # the one the comparison uses

    def ticked_count(self) -> int:
        return sum(1 for f in self.album if f.ticked) + sum(1 for t in self.tracks for f in t.fields if f.ticked)


def show(v) -> str:
    """A value as the window shows it ("" for none; (3, 16) as "3/16")."""
    if isinstance(v, tuple):
        n, total = v
        return "" if not n else (f"{n}/{total}" if total else str(n))
    return "" if v in (None, 0) else str(v)


def _empty(v) -> bool:
    return not show(v)


def _equal(key: str, a, b) -> bool:
    if isinstance(a, tuple) or isinstance(b, tuple):
        return tuple(a or (0, 0)) == tuple(b or (0, 0))
    if key in ("year",):
        return (a or 0) == (b or 0)
    return _s(a) == _s(b)


def _mk(key: str, current, proposed, hand: bool, changed: bool | None = None) -> FieldDiff:
    ch = (not _equal(key, current, proposed)) if changed is None else changed
    empty = _empty(current)
    return FieldDiff(key, current, proposed, ch, empty, hand, ch and (empty or not hand))


def _mode(values):
    vals = [v for v in values if not _empty(v)]
    return Counter(vals).most_common(1)[0][0] if vals else (values[0] if values else "")


def title_default_tick(lt: LocalTrack, tick_titles: bool = False) -> bool:
    """Whether a changed song title is ticked by default. A title the song already has is kept (MusicBrainz moves
    "featuring X" into the artist credit, and a store title is what the user owns). Ticked only when the title is empty
    or file-name-like.
    `tick_titles` (the setting lookup_tick_titles): every changed title is ticked (a hand-edited one is not: the caller)."""
    return bool(tick_titles or tag_suggest.weak_title(lt.title, lt.path))


_PLACEHOLDER_ALBUMS = {"unknown album", "不明なアルバム"}


def album_default_tick(cur, tracks, tick_album: bool = False) -> bool:
    """Whether a changed album name is ticked by default. A name the songs already have is kept (it may carry edition
    text such as "- 10th Anniversary Edition"). Ticked when the name is empty or a placeholder ("Unknown Album"). The
    folder's name is deliberately not a reason: a library kept as Artist/Album/ has the real name there.
    `tick_album` (the setting lookup_tick_album): every changed name is ticked (a hand-edited one is not: the caller)."""
    if tick_album or _empty(cur):
        return True
    return " ".join(str(cur).split()).casefold() in _PLACEHOLDER_ALBUMS


def _album_has_gap(f: "FieldDiff", tracks) -> bool:
    """Some songs have no album name at all (the shown value is the most common of the others)."""
    return f.empty_current or any(_empty(t.album) for t in tracks)


def retick_album(diff: AlbumDiff, tick_album: bool) -> None:
    """Set the default tick of the album name again (the setting changed while the comparison is open)."""
    for f in diff.album:
        if f.key == "album":
            f.ticked = f.changed and (_album_has_gap(f, diff.ctx.tracks) or (not f.hand and album_default_tick(f.current, diff.ctx.tracks, tick_album)))


def retick_titles(diff: AlbumDiff, tick_titles: bool) -> None:
    """Set the default ticks of the song titles again (the setting changed while the comparison is open)."""
    for td in diff.tracks:
        for f in td.fields:
            if f.key == "title":
                weak = tag_suggest.weak_title(td.local.title, td.local.path)
                f.ticked = f.changed and (weak or (not f.hand and title_default_tick(td.local, tick_titles)))


def default_source(rel: ReleaseMeta, stores: list | None) -> str:
    """Store titles when a store answered for the release's barcode and its tracks match, else MusicBrainz."""
    return store_tracks.best_source(rel.tracks, stores or []) or "musicbrainz"


def build_diff(ctx: AlbumContext, rel: ReleaseMeta, stores: list | None = None,
               source: str | None = None, tick_titles: bool = False, tick_album: bool = False) -> AlbumDiff:
    """Current vs proposed for the album's fields and each song's. The ticks: changed values only; an empty current
    value is ticked; a value you edited by hand is shown but not ticked. Song titles are the exception: see
    title_default_tick (an existing title is kept unless ticked by the user).
    `stores`: the store song lists of the release (store_tracks.StoreList); `source`: where the proposed titles come from
    (musicbrainz | itunes | deezer; None = default_source). Artists always come from MusicBrainz. `tick_titles`: tick every
    changed song title (not a hand-edited one). `tick_album`: the same for the album name; off, an existing album name is
    kept unless it is empty, a placeholder or missing on some songs (album_default_tick)."""
    stores = stores or []
    d = AlbumDiff(ctx, rel)
    d.sources = ["musicbrainz"] + store_tracks.sources_with_titles(rel.tracks, stores)
    d.source = source if source in d.sources else default_source(rel, stores)
    store_titles = store_tracks.titles(rel.tracks, stores, d.source) if d.source != "musicbrainz" else {}
    index = {id(t): i for i, t in enumerate(rel.tracks)}
    proposals = {"album": rel.title, "album_artist": rel.artist, "year": rel.year, "genre": rel.genre,
                 "label": rel.label,
                 "catalog_no": cd_meta.sane_catalog(rel.catalog_no, rel.barcode or ctx.barcode)}
    for k in ALBUM_FIELDS:
        prop = proposals[k]
        if _empty(prop):
            continue                                          # MusicBrainz has nothing for this field
        vals = [getattr(t, k) for t in ctx.tracks]
        cur = _mode(vals) if vals else ""
        changed = any(not _equal(k, v, prop) for v in vals) if vals else True
        fd = _mk(k, cur, prop, any(k in t.hand for t in ctx.tracks), changed)
        if changed and _empty(cur):
            fd.empty_current = True
        if k == "album":
            fd.ticked = changed and (_album_has_gap(fd, ctx.tracks) or (not fd.hand and album_default_tick(cur, ctx.tracks, tick_album)))
        d.album.append(fd)
    totals: Counter = Counter(t.disc for t in rel.tracks)
    for lt, mb in match_tracks(ctx.tracks, rel.tracks):
        td = TrackDiff(lt, mb)
        d.tracks.append(td)
        if mb is None:
            continue
        proposed = mb.title
        if d.source != "musicbrainz":
            proposed = store_titles.get(index[id(mb)], "")
            if not proposed and tag_suggest.weak_title(lt.title, lt.path):
                proposed = mb.title                               # nothing better for a song with no title of its own
        if proposed:
            tf = _mk("title", lt.title, proposed, "title" in lt.hand)
            weak = tag_suggest.weak_title(lt.title, lt.path)        # a title edited by hand is kept, unless it is empty
            tf.ticked = tf.changed and (weak or (not tf.hand and title_default_tick(lt, tick_titles)))
            td.fields.append(tf)
        td.fields.append(_mk("artist", lt.artist, mb.artist or rel.artist, "artist" in lt.hand))
        td.fields.append(_mk("track_no", (lt.track_no or 0, lt.track_total), (mb.number, totals[mb.disc]),
                             "track_no" in lt.hand))
        single = rel.disc_total <= 1 and (lt.disc_no or 1) == 1 and lt.disc_total in (0, 1)
        if not single:
            td.fields.append(_mk("disc_no", (lt.disc_no or 0, lt.disc_total), (mb.disc, rel.disc_total),
                                 "disc_no" in lt.hand))
        td.fields = [f for f in td.fields if f.changed]           # only what would change is listed
    return d


# ---- what is applied --------------------------------------------------------------------------------------------------
@dataclass
class TrackChange:
    track: object                    # the library's Track
    override_form: dict = field(default_factory=dict)      # overrides.override_for's form
    file_values: dict = field(default_factory=dict)        # tag_writer values
    old: dict = field(default_factory=dict)                # what was shown before: {field: value}

    @property
    def empty(self) -> bool:
        return not self.override_form and not self.file_values


def plan_changes(diff: AlbumDiff, write_ids: bool = True) -> list[TrackChange]:
    """The ticked values per song. Album fields go to every song of the album, a song's own fields to that song. The
    files also get the MusicBrainz ids / barcode of the release (when anything is applied), so that a later lookup is
    exact, and the compilation flag when the album artist is Various Artists."""
    rel = diff.release
    out = []
    ticked_album = {f.key: f.proposed for f in diff.album if f.ticked}
    own = {id(td.local): td for td in diff.tracks}
    for lt in diff.ctx.tracks:
        ch = TrackChange(lt.track)
        form: dict = dict(ticked_album)
        disc_form: dict = {}
        td = own.get(id(lt))
        for f in (td.fields if td else []):
            if not f.ticked:
                continue
            if f.key == "track_no":
                n, total = f.proposed
                form["track_no"] = n
                ch.file_values["track_total"] = total
            elif f.key == "disc_no":
                n, total = f.proposed
                ch.file_values["disc_no"] = n
                ch.file_values["disc_total"] = total
                disc_form = {"disc_no": n, "disc_total": total}      # player.db keeps them too (deck songs show the disc)
            else:
                form[f.key] = f.proposed
        ch.override_form = {k: v for k, v in form.items() if k in _OVERRIDE_KEYS} | disc_form
        ch.file_values.update({k: v for k, v in form.items()})
        ch.old = {"title": lt.title, "artist": lt.artist, "album": lt.album, "album_artist": lt.album_artist,
                  "year": lt.year, "genre": lt.genre, "label": lt.label, "catalog_no": lt.catalog_no,
                  "track_no": lt.track_no}
        if ch.empty:
            out.append(ch)
            continue
        if write_ids:
            ch.file_values.update({k: v for k, v in (("mb_release_id", rel.mbid), ("mb_group_id", rel.group_mbid),
                                                     ("barcode", rel.barcode)) if v})      # never erase a tag with ""
        final_aa = form.get("album_artist", lt.album_artist)
        if "album_artist" in form and (tag_writer.is_various(final_aa) or rel.compilation):
            ch.file_values["compilation"] = True
        out.append(ch)
    return [c for c in out if not c.empty]
