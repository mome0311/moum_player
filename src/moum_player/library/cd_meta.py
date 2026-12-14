"""What an audio CD is called: the MusicBrainz Disc ID from the table of contents, a lookup of the releases that
have this disc, and the cover from the Cover Art Archive. No Qt.

* disc_id(toc) - SHA-1 over the first / last audio track number and the 100 offsets (sector + 150), written in
  MusicBrainz's base64 variant ("+" -> ".", "/" -> "_", "=" -> "-"); the same as libdiscid.
* gather_covers(release, fetcher) - cover candidates: iTunes and Deezer by the release's barcode (exact), iTunes
  (artist + album, also in the release's store country) and Deezer by name; when the stores know none of these, the
  other editions of the release group (cover_fetch.sibling_candidates: their barcodes, then their titles); the
  release-group front, the release front (cover_fetch.order_candidates is the one place that orders them). A disc that
  only has CD-Text (source "blank") gets the stores' name search with the CD-Text artist and album. The stores get
  the barcode, artist, album and country only.
* parse_release / parse_full_release are the one parser (the Import CD window and the album lookup,
  library/album_lookup.py, both use them). Titles, the album name and artist names are exactly as MusicBrainz prints
  them for the release (the track title, the release title, the credited artist name); nothing is swapped.
* lookup(toc, fetcher, online) - the releases (JSON, musicbrainz.org/ws/2/discid) through online_lookup.Fetcher:
  generic User-Agent, one request a second, https only. MusicBrainz gets the Disc ID only (a hash of the track
  lengths); no user, machine or library details. The answer is cached for the session. `online` is the
  "Look up covers and tags online" setting: off = no request at all.
  No match, no network or the setting off give a LookupResult with no releases: the window then shows blank
  metadata to fill in (blank_release).
* fetch_cover(release, fetcher) - the front cover (bytes), None when there is none; CoverFetchError when the
  fetch itself failed (network / TLS / timeout), so the window can offer a retry.
Tests give a fake Fetcher (no network in the test suite).
"""
from __future__ import annotations

import base64
import hashlib
import logging
import re
from dataclasses import dataclass, field

from . import cover_fetch, store_tracks
from .cdrom import PREGAP, CdText, Toc
from .online_lookup import Fetcher, OfflineError

DISCID_URL = "https://musicbrainz.org/ws/2/discid/{id}"
DISCID_INC = "artists+recordings+labels+release-groups+genres+tags+artist-credits"
VARIOUS_ARTISTS_MBID = "89ad4ac3-39f7-470e-963a-56509c546377"
CAA_RELEASE = "https://coverartarchive.org/release/{id}/front-500"
CAA_GROUP = "https://coverartarchive.org/release-group/{id}/front-500"

log = logging.getLogger(__name__)

OK, NONE, OFFLINE, DISABLED = "ok", "none", "offline", "disabled"


def toc_offsets(toc: Toc) -> tuple[int, int, list[int]]:
    """(first audio track, last audio track, [lead-out, track 1 ... track 99 offsets, 0 for unused]) - sectors + 150."""
    audio = toc.audio_tracks
    if not audio:
        raise ValueError("no audio tracks")
    first, last = audio[0].number, audio[-1].number
    offs = [0] * 100
    offs[0] = audio[-1].end + PREGAP          # an enhanced CD's lead-out is the end of its audio session
    for t in audio:
        if 1 <= t.number <= 99:
            offs[t.number] = t.start + PREGAP
    return first, last, offs


def disc_id(toc: Toc) -> str:
    first, last, offs = toc_offsets(toc)
    h = hashlib.sha1()
    h.update(f"{first:02X}".encode("ascii"))
    h.update(f"{last:02X}".encode("ascii"))
    for o in offs:
        h.update(f"{o:08X}".encode("ascii"))
    return base64.b64encode(h.digest()).decode("ascii").replace("+", ".").replace("/", "_").replace("=", "-")


def toc_string(toc: Toc) -> str:
    """The "1 11 242457 150 44942 ..." form MusicBrainz shows (first, last, lead-out, offsets)."""
    first, last, offs = toc_offsets(toc)
    return " ".join(str(x) for x in [first, last, offs[0], *offs[first:last + 1]])


# ---- the metadata -----------------------------------------------------------------------------------------------------
@dataclass
class TrackMeta:
    number: int                      # the track's number (on its disc)
    title: str = ""
    artist: str = ""                 # "" = the release's artist
    seconds: float = 0.0             # CD import: the disc's length; album lookup: MusicBrainz's length (0 = unknown)
    mbid: str = ""                   # the recording's MBID
    disc: int = 1


@dataclass
class ReleaseMeta:
    title: str = ""
    artist: str = ""                 # the release's artist (album artist)
    year: int | None = None
    genre: str = ""
    label: str = ""
    catalog_no: str = ""
    disc_number: int = 1
    disc_total: int = 1
    country: str = ""
    barcode: str = ""                # the release's UPC / EAN as MusicBrainz has it ("" = none)
    mbid: str = ""
    group_mbid: str = ""
    has_cover: bool | None = None    # None = not known
    source: str = "blank"            # musicbrainz | blank (CD-Text, when the disc has some, fills a blank one in)
    tracks: list[TrackMeta] = field(default_factory=list)
    format: str = ""                 # the medium's format ("CD", "Digital Media" ...)
    compilation: bool = False        # the album artist is Various Artists (the compilation flag is written)
    date: str = ""                   # the release date as MusicBrainz has it ("2024-06-07", "2024-06", "2024" or "")
    status: str = ""                 # MusicBrainz's release status ("Official", "Promotion", "Bootleg" ...; "" = unknown)
    disc_tracks: list[int] = field(default_factory=list)   # the number of tracks on each disc (medium)
    title_source: str = ""           # "iTunes" / "Deezer" when the song titles are the store's (by barcode), else ""

    @property
    def track_count(self) -> int:
        return len(self.tracks)

    def summary(self) -> str:
        """One line for the release picker."""
        bits = [x for x in (str(self.year) if self.year else "", self.country, self.label) if x]
        head = " - ".join(x for x in (self.artist, self.title) if x) or self.title
        return head + (f" ({', '.join(bits)})" if bits else "")


@dataclass
class LookupResult:
    status: str                      # ok | none | offline | disabled
    releases: list[ReleaseMeta] = field(default_factory=list)
    detail: str = ""
    did: str = ""


def blank_release(toc: Toc) -> ReleaseMeta:
    """Nothing known: empty fields and one row per audio track (the length is the disc's)."""
    return ReleaseMeta(tracks=[TrackMeta(t.number, seconds=t.seconds) for t in toc.audio_tracks])


def apply_cdtext(rel: ReleaseMeta, text: CdText | None) -> ReleaseMeta:
    """The disc's own CD-Text fills what `rel` leaves empty: album, album artist, track titles and artists.
    MusicBrainz wins wherever it has a value; a track artist is taken only for a track MusicBrainz has no title for
    (an empty MusicBrainz artist means "the album artist"). Returns `rel` (changed in place)."""
    if text is None:
        return rel
    rel.title = rel.title or text.album
    rel.artist = rel.artist or text.album_artist
    have = {t.number: t for t in rel.tracks}
    for n in sorted(set(text.titles) | set(text.artists)):
        t = have.get(n)
        if t is None:
            continue
        had_title = bool(t.title)
        t.title = t.title or text.titles.get(n, "")
        art = text.artists.get(n, "")
        if not had_title and not t.artist and art and art != rel.artist:
            t.artist = art
    return rel


def _credit(parts) -> str:
    """A whole artist credit as text: each credited name (else the artist's name) with its join phrase, as printed."""
    out = []
    for c in parts or []:
        out.append((c.get("name") or (c.get("artist") or {}).get("name") or "") + (c.get("joinphrase") or ""))
    return "".join(out).strip()


def _year(date) -> int | None:
    s = str(date or "")[:4]
    return int(s) if s.isdigit() and int(s) > 0 else None


def _barcode(value) -> str:
    from .cover_fetch import clean_barcode

    return clean_barcode(value)


def sane_catalog(cat: str, barcode: str = "") -> str:
    """The catalog number, or "" when it is really the barcode: MusicBrainz sometimes lists the UPC / EAN as the
    catalog number. Equal to the barcode (spaces / hyphens aside, a leading 0 more or less) or only 12-13 digits that
    match it -> "" (never proposed)."""
    cat = (cat or "").strip()
    digits = re.sub(r"[\s-]", "", cat)
    bc = re.sub(r"\D", "", barcode or "")
    if cat and bc and (cat == barcode or (digits.isdigit() and len(digits) in (12, 13)
                                          and digits.lstrip("0") == bc.lstrip("0"))):
        return ""
    return cat


def _top_voted(items) -> str:
    best = ""
    top = -1
    for g in items or []:
        name = str(g.get("name") or "").strip()
        votes = int(g.get("count") or 0)
        if name and votes > top:
            best, top = name, votes
    return best


def top_genre(rel: dict, group: dict) -> str:
    """The most voted genre of the release and its release group (MusicBrainz `genres`), else the most voted tag.
    "" when there is none. Title-cased as before ("hip hop" -> "Hip Hop")."""
    name = (_top_voted((rel.get("genres") or []) + (group.get("genres") or []))
            or _top_voted((rel.get("tags") or []) + (group.get("tags") or [])))
    return name.title()


def _is_compilation(rel: dict, group: dict, release_artist: str) -> bool:
    """A compilation by various artists (the album artist is Various Artists): players group it as one album when the
    compilation flag (TCMP / cpil / COMPILATION) is set. A single artist's "greatest hits" is not."""
    from .tag_writer import is_various

    ids = {(c.get("artist") or {}).get("id") for c in rel.get("artist-credit") or []}
    return VARIOUS_ARTISTS_MBID in ids or is_various(release_artist)


def _track_meta(mt: dict, release_artist: str) -> tuple[str, str, str, float]:
    """(title, artist, recording MBID, length in seconds) of one medium track. The artist is ""
    when it is the release's artist; a different one (a compilation, a guest) is kept with its join phrases."""
    rec = mt.get("recording") or {}
    title = mt.get("title") or rec.get("title") or ""
    artist = _credit(mt.get("artist-credit")) or _credit(rec.get("artist-credit"))
    length = (mt.get("length") or rec.get("length") or 0) / 1000.0
    return title, artist if artist and artist != release_artist else "", rec.get("id") or "", length


def _release_head(rel: dict) -> ReleaseMeta:
    """Everything of a release but its tracks and its disc numbers."""
    release_artist = _credit(rel.get("artist-credit"))
    li = (rel.get("label-info") or [{}])
    label = next(((x.get("label") or {}).get("name", "") for x in li if (x.get("label") or {}).get("name")), "")
    barcode = _barcode(rel.get("barcode"))
    cat = next((c for x in li if (c := sane_catalog(x.get("catalog-number") or "", barcode))), "")
    group = rel.get("release-group") or {}
    caa = rel.get("cover-art-archive") or {}
    return ReleaseMeta(
        title=rel.get("title") or "", artist=release_artist,
        year=_year(rel.get("date") or group.get("first-release-date")),
        genre=top_genre(rel, group), label=label, catalog_no=cat,
        country=rel.get("country") or "", barcode=barcode, mbid=rel.get("id") or "",
        date=str(rel.get("date") or ""), status=str(rel.get("status") or ""),
        group_mbid=group.get("id") or "", has_cover=bool(caa["front"]) if "front" in caa else None,
        source="musicbrainz", compilation=_is_compilation(rel, group, release_artist))


def parse_release(rel: dict, did: str, toc: Toc) -> ReleaseMeta | None:
    """One release of the discid answer -> ReleaseMeta for the medium that has this disc (else the medium whose
    track count matches the audio tracks). None when no medium fits."""
    audio = toc.audio_tracks
    media = rel.get("media") or []
    medium = next((m for m in media if any(d.get("id") == did for d in m.get("discs") or [])), None)
    if medium is None:
        medium = next((m for m in media if len(m.get("tracks") or []) == len(audio)), None)
    if medium is None:
        return None
    mb_tracks = medium.get("tracks") or []
    out = _release_head(rel)
    out.disc_number, out.disc_total = int(medium.get("position") or 1), max(1, len(media))
    out.format = medium.get("format") or ""
    for i, t in enumerate(audio):
        title, artist, mbid, _len = _track_meta(mb_tracks[i] if i < len(mb_tracks) else {}, out.artist)
        out.tracks.append(TrackMeta(t.number, title, artist, t.seconds, mbid, out.disc_number))
    return out


def parse_full_release(rel: dict) -> ReleaseMeta:
    """A release looked up by itself (no disc): every medium's tracks, each with its disc number and MusicBrainz's
    length. disc_total = the number of media; `format` lists the media's formats."""
    out = _release_head(rel)
    media = rel.get("media") or []
    out.disc_total = max(1, len(media))
    out.disc_tracks = [len(m.get("tracks") or []) for m in media]
    out.format = " + ".join(dict.fromkeys(m.get("format") or "" for m in media if m.get("format")))
    for mi, medium in enumerate(media):
        disc = int(medium.get("position") or mi + 1)
        for ti, mt in enumerate(medium.get("tracks") or []):
            title, artist, mbid, length = _track_meta(mt, out.artist)
            pos = mt.get("position")
            num = int(pos) if isinstance(pos, int) or str(pos or "").isdigit() else ti + 1
            out.tracks.append(TrackMeta(num, title, artist, length, mbid, disc))
    return out


def parse_discid_response(data: dict, did: str, toc: Toc) -> list[ReleaseMeta]:
    out = []
    for rel in data.get("releases") or []:
        r = parse_release(rel, did, toc)
        if r is not None:
            out.append(r)
    return out


_cache: dict[str, dict | None] = {}          # Disc ID -> MusicBrainz's answer (None = it does not know the disc)
_cover_cache: dict[str, bytes | None] = {}
_store_cache: dict[str, dict] = {}           # Disc ID -> {barcode: [StoreList]}


def apply_store_titles(rel: ReleaseMeta, lists: list | None) -> ReleaseMeta:
    """The song titles as the stores print them (iTunes, then Deezer; the lists come from the release's barcode): a track
    that matches confidently (disc + number + length, see library/store_tracks) takes the store's title; the others keep
    MusicBrainz's.
    Only titles: artists and everything else stay MusicBrainz's. Returns `rel` (changed in place)."""
    src = store_tracks.best_source(rel.tracks, lists or [])
    if not src:
        return rel
    for i, title in store_tracks.titles(rel.tracks, lists, src).items():
        rel.tracks[i].title = title
    rel.title_source = store_tracks.SOURCE_NAMES[src]
    return rel


def _result(data: dict | None, did: str, toc: Toc, stores: dict | None = None) -> LookupResult:
    rels = parse_discid_response(data, did, toc) if data else []
    for r in rels:
        apply_store_titles(r, (stores or {}).get(r.barcode))
    return LookupResult(OK if rels else NONE, rels, did=did)


STORE_BARCODES = 3                           # the releases whose barcode is asked at the stores, at most


def _fetch_stores(data: dict, did: str, toc: Toc, fetcher: Fetcher) -> dict:
    """The store song lists for the barcodes of the answer's releases (none is an empty dict); never raises."""
    rels = parse_discid_response(data, did, toc) if data else []
    out: dict = {}
    for r in rels:
        if r.barcode and r.barcode not in out and len(out) < STORE_BARCODES:
            lists = store_tracks.fetch_lists(r.barcode, fetcher, store_tracks.countries_for(r.country))
            if lists:
                out[r.barcode] = lists
    return out


def lookup(toc: Toc, fetcher: Fetcher | None, online: bool = True, use_cache: bool = True) -> LookupResult:
    """Never raises: a problem is a status. See the module docstring. The song titles of a release that has a barcode
    the stores know are the stores' (apply_store_titles)."""
    if not online:
        return LookupResult(DISABLED)
    try:
        did = disc_id(toc)
    except ValueError:
        return LookupResult(NONE)
    if use_cache and did in _cache:
        return _result(_cache[did], did, toc, _store_cache.get(did))
    if fetcher is None:
        from .online_lookup import default_fetcher

        fetcher = default_fetcher()
    try:
        data = fetcher.get_json(DISCID_URL.format(id=did) + "?inc=" + DISCID_INC + "&fmt=json")
    except LookupError:                      # 404: MusicBrainz does not know this disc
        data = None
    except OfflineError as exc:
        return LookupResult(OFFLINE, detail=str(exc))      # not cached: try again next time
    _cache[did] = data
    stores = _fetch_stores(data, did, toc, fetcher) if data else {}
    _store_cache[did] = stores
    return _result(data, did, toc, stores)


def clear_cache() -> None:
    _cache.clear()
    _store_cache.clear()
    _cover_cache.clear()


class CoverFetchError(Exception):
    """The cover could not be fetched (network, TLS, timeout); not the same as "there is no cover"."""


def fetch_cover(rel: ReleaseMeta, fetcher: Fetcher | None) -> bytes | None:
    """The front cover of the release (or of its release group). None when there is none (404 / not listed);
    raises CoverFetchError when the fetch failed (the failure is logged with its reason, and not cached)."""
    if rel.source != "musicbrainz" or rel.has_cover is False:
        return None
    if fetcher is None:
        from .online_lookup import default_fetcher

        fetcher = default_fetcher()
    urls = [CAA_RELEASE.format(id=rel.mbid)] if rel.mbid else []
    if rel.group_mbid:
        urls.append(CAA_GROUP.format(id=rel.group_mbid))
    for url in urls:
        if url in _cover_cache:
            if _cover_cache[url]:
                return _cover_cache[url]
            continue
        try:
            data = fetcher.get_bytes(url)
        except LookupError:
            _cover_cache[url] = None
            continue
        except OfflineError as exc:
            log.warning("cover fetch failed (%s): %s", url, exc)
            raise CoverFetchError(str(exc)) from exc
        _cover_cache[url] = data or None
        if data:
            return data
    return None


# ---- cover candidates -----------------------------------------------------------------------------------------------
# A release's front in the Cover Art Archive is often a scan or a photo of the disc; the store artwork is clean.
# So the CD import gathers several candidates; cover_fetch.order_candidates puts them in order (barcode matches
# first, see there).
CAA_GROUP_THUMB = "https://coverartarchive.org/release-group/{id}/front-250"
CAA_RELEASE_THUMB = "https://coverartarchive.org/release/{id}/front-250"
KIND_ORDER = cover_fetch.KIND_ORDER
order_candidates = cover_fetch.order_candidates
default_candidate = cover_fetch.default_candidate


def _store_countries(rel: ReleaseMeta) -> list[str]:
    cc = (rel.country or "").strip().lower()
    out = [cc] if len(cc) == 2 and cc.isalpha() else []     # the release's own store ("JP" -> jp), then the default
    out.append("")
    return out


def gather_covers(rel: ReleaseMeta, fetcher: Fetcher | None) -> list:
    """Cover candidates for the release with their pictures fetched (thumb + full), best first.
    A missing picture (404 / not listed) is dropped silently. [] = none exists. CoverFetchError = nothing could
    be fetched because requests failed (network / TLS / timeout). Never caches a failure."""
    cf = cover_fetch

    mb = rel.source == "musicbrainz"
    if not mb and not (rel.source == "blank" and rel.title.strip()):      # CD-Text only: the stores by name
        return []
    if fetcher is None:
        from .online_lookup import default_fetcher

        fetcher = default_fetcher()
    errors: list[str] = []
    cands: list = cf.store_candidates(rel.artist, rel.title, fetcher, rel.barcode, _store_countries(rel),
                                      itunes_limit=2, deezer_limit=2, errors=errors)
    if mb and not cands and rel.group_mbid:       # the disc's own edition has no store match: its siblings may
        cands += cf.sibling_candidates(rel.group_mbid, rel.artist, rel.title, fetcher, rel.mbid, rel.barcode, errors)
    if mb and rel.group_mbid and rel.has_cover is not False:
        cands.append(cf.CoverCandidate("musicbrainz", CAA_GROUP.format(id=rel.group_mbid),
                                       CAA_GROUP_THUMB.format(id=rel.group_mbid), rel.title, rel.artist,
                                       str(rel.year or ""), kind="group"))
    if mb and rel.mbid and rel.has_cover is not False:
        cands.append(cf.CoverCandidate("musicbrainz", CAA_RELEASE.format(id=rel.mbid),
                                       CAA_RELEASE_THUMB.format(id=rel.mbid), rel.title, rel.artist,
                                       str(rel.year or ""), kind="release"))
    kept, seen_urls, seen_pics = [], set(), set()
    for c in order_candidates(cands):
        if c.full_url in seen_urls:
            continue
        seen_urls.add(c.full_url)
        try:
            c.thumb = fetcher.get_bytes(c.thumb_url)
            try:
                c.full = fetcher.get_bytes(c.full_url) if c.full_url != c.thumb_url else c.thumb
            except LookupError:
                c.full = c.thumb                             # no big picture: the small one will do
        except LookupError:
            continue                                         # nothing there: dropped silently
        except OfflineError as exc:
            log.warning("cover fetch failed (%s): %s", c.full_url, exc)
            errors.append(str(exc))
            continue
        pic = c.full or c.thumb
        if not pic or hashlib.sha1(pic).digest() in seen_pics:   # the same picture under another address
            continue
        seen_pics.add(hashlib.sha1(pic).digest())
        c.size, c.size_approx = cf.image_size(pic), False      # measured on the picture itself
        kept.append(c)
    if not kept and errors:
        raise CoverFetchError(errors[0])
    return kept
