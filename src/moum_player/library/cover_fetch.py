"""Covers for albums: which albums have none (or, on request, which have one), candidates from iTunes (by
barcode, then by name), Deezer (by barcode, then by name) and MusicBrainz + Cover Art Archive, ordered by
`order_candidates` (exact barcode matches first), and (optionally) embedding the chosen picture into the
player's own songs' files.

No Qt here. Network goes through online_lookup.Fetcher (a fake one in tests). The chosen image is
stored by the UI like a replacement cover from Edit album (player.db artwork + overrides), so moum
deck's database and deck's files are never touched.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from pathlib import Path

from . import artwork
from .online_lookup import Fetcher, OfflineError, mb_quote, mbid

logger = logging.getLogger(__name__)

ITUNES_URL = "https://itunes.apple.com/search"
ITUNES_LOOKUP_URL = "https://itunes.apple.com/lookup"
DEEZER_SEARCH_URL = "https://api.deezer.com/search/album"
DEEZER_UPC_URL = "https://api.deezer.com/album/upc:{upc}"
MB_RELEASE_URL = "https://musicbrainz.org/ws/2/release/"
CAA_URL = "https://coverartarchive.org/release/{id}/front-{size}"
FULL_SIZE = 1000            # iTunes picture size asked for (px)


ALT = "alt_"


@dataclass
class CoverCandidate:
    source: str              # "itunes" | "deezer" | "musicbrainz"
    full_url: str
    thumb_url: str
    title: str = ""
    artist: str = ""
    year: str = ""
    thumb: bytes | None = None          # filled in by fetch_thumbs
    kind: str = ""                      # "itunes_upc" | "deezer_upc" | "itunes" | "deezer" | "group" | "release" | "file"
    #                                     (a store match found through another edition of the album: "alt_" + the kind)
    full: bytes | None = None           # CD import: the big picture, once fetched
    group_mbid: str = ""                # MusicBrainz candidates: the release group of the release
    size: tuple[int, int] | None = None   # (width, height) of the big picture; see size_approx
    size_approx: bool = False           # the size is the source's usual one, not measured

    @property
    def other_edition(self) -> bool:
        return self.kind.startswith(ALT)


@dataclass
class AlbumNeed:
    """An album without a cover: its key (cache.album_key), name, artist, the songs' paths."""
    key: str
    name: str
    artist: str
    paths: list[str] = field(default_factory=list)
    own_paths: list[str] = field(default_factory=list)
    candidates: list[CoverCandidate] = field(default_factory=list)
    error: str = ""
    art_path: str = ""       # the file whose picture is the album's current cover ("" = no cover)
    picked: str = ""         # the panel's choice kept across list rebuilds: a candidate's full_url, or "skip"
    barcode: str = ""        # from the files' BARCODE / UPC tag, when they carry one (read when looking up)
    current_size: tuple[int, int] | None = None   # (w, h) of the current cover (re-find), measured when looking up
    better: str = ""         # full_url of the candidate that is clearly better than the current cover ("" = none)

    @property
    def has_cover(self) -> bool:
        return bool(self.art_path)


# ---- which albums have no cover ---------------------------------------------------------------------------------
def cover_source(paths: list[str], art_file: str = "", limit: int = 3) -> str:
    """The file whose picture is the album's cover: a replacement cover from the player, or an embedded / folder
    image in one of the first files. "" = no cover."""
    if art_file:
        return art_file
    for p in paths[:limit]:
        if artwork.find_artwork(p):
            return p
    return ""


def has_cover(paths: list[str], art_file: str = "", limit: int = 3) -> bool:
    return bool(cover_source(paths, art_file, limit))


def albums_for_covers(albums, include_covered: bool = False, cancelled=lambda: False, progress=None) -> list[AlbumNeed]:
    """albums: cache AlbumInfo list (with .tracks). The albums without a cover; with `include_covered` also those
    that have one (AlbumNeed.art_path says where the current picture is). Albums with no name are skipped (nothing
    to look up)."""
    from .cache import album_key

    out: list[AlbumNeed] = []
    total = len(albums)
    for i, a in enumerate(albums):
        if cancelled():
            break
        if progress is not None and i % 25 == 0:
            progress(i, total)
        if not a.name or not a.tracks:
            continue
        ts = a.tracks
        art = cover_source([t.path for t in ts], next((t.art_file for t in ts if t.art_file), ""))
        if art and not include_covered:
            continue
        out.append(AlbumNeed(album_key(ts[0]), a.name, a.artist or ts[0].artist, [t.path for t in ts],
                             [t.path for t in ts], art_path=art))
    return out


def albums_without_cover(albums, cancelled=lambda: False, progress=None) -> list[AlbumNeed]:
    return albums_for_covers(albums, False, cancelled, progress)


# ---- barcode ----------------------------------------------------------------------------------------------------
def clean_barcode(text) -> str:
    """A UPC / EAN as digits only (spaces and hyphens dropped); "" unless it then has 12 or 13 digits."""
    digits = re.sub(r"[\s-]+", "", str(text or ""))
    return digits if digits.isascii() and digits.isdigit() and len(digits) in (12, 13) else ""


def read_barcode(path: str | Path) -> str:
    """The BARCODE / UPC tag of a file (ID3 TXXX, MP4 freeform atom, Vorbis comment), cleaned; "" when there is
    none. Never raises."""
    try:
        import mutagen

        audio = mutagen.File(path)
        tags = getattr(audio, "tags", None)
        if tags is None:
            return ""
        values: list[str] = []
        for k in list(tags.keys()):
            if str(k).startswith("TXXX"):                           # ID3: TXXX:BARCODE
                name = str(k).split(":", 1)[-1]
            else:                                                    # MP4 "----:com.apple.iTunes:BARCODE", Vorbis
                name = str(k).rsplit(":", 1)[-1]
            if name.upper() not in ("BARCODE", "UPC", "EAN"):
                continue
            v = tags[k]
            vals = getattr(v, "text", None) or (v if isinstance(v, (list, tuple)) else [v])
            values += [x.decode("utf-8", "ignore") if isinstance(x, (bytes, bytearray)) else str(x) for x in vals]
        for v in values:
            bc = clean_barcode(v)
            if bc:
                return bc
    except Exception:  # noqa: BLE001 - odd files / tags are just "no barcode"
        logger.debug("barcode could not be read from %s", path, exc_info=True)
    return ""


# ---- candidates -------------------------------------------------------------------------------------------------
_ITUNES_SIZE = re.compile(r"/\d+x\d+(bb|cc|-\d+)?\.(jpg|png)$")


def _itunes_url(url: str, size: int) -> str:
    return _ITUNES_SIZE.sub(f"/{size}x{size}bb.jpg", url) if url else url


def _norm(s: str) -> str:
    import unicodedata

    return re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", s or "").casefold())


def _title_matches(found: str, album: str) -> bool:
    """The service's album title is ours: same start ("Nurture (Deluxe)"), or ours inside it
    ("Thomas Bangalter: Mythologies") for names long enough not to match by chance."""
    got, want = _norm(found), _norm(album)
    if not want or not got:
        return False
    return got.startswith(want) or (len(want) >= 4 and want in got) or (want.startswith(got) and len(got) >= 3)


def itunes_candidates(artist: str, album: str, fetcher: Fetcher, limit: int = 4,
                      country: str = "") -> list[CoverCandidate]:
    """`country`: a two-letter store ("jp"); empty = the API's default store."""
    term = f"{artist} {album}".strip()
    params = {"term": term, "entity": "album", "limit": 10}
    if country:
        params["country"] = country.lower()
    data = fetcher.get_json(ITUNES_URL, params)
    out = []
    want = _norm(album)
    rows = data.get("results") or []

    # iTunes ranks by popularity and fills up with the artist's other albums: only the album itself
    rows = [r for r in rows if _title_matches(r.get("collectionName", ""), album)]
    for r in rows:
        art = r.get("artworkUrl100") or ""
        if not art:
            continue
        out.append(CoverCandidate("itunes", _itunes_url(art, FULL_SIZE), _itunes_url(art, 200),
                                  r.get("collectionName", ""), r.get("artistName", ""),
                                  (r.get("releaseDate") or "")[:4], kind="itunes"))
        if len(out) >= limit:
            break
    return out


def itunes_upc_candidates(barcode: str, fetcher: Fetcher, country: str = "") -> list[CoverCandidate]:
    """The iTunes lookup by barcode (UPC / EAN): an exact match, no title check. `country`: a two-letter store
    ("jp"); empty = the API's default store. [] for a barcode that is not 12 / 13 digits (nothing is sent)."""
    bc = clean_barcode(barcode)
    if not bc:
        return []
    params = {"upc": bc, "entity": "album"}
    if country:
        params["country"] = country.lower()
    data = fetcher.get_json(ITUNES_LOOKUP_URL, params)
    out = []
    for r in data.get("results") or []:
        art = r.get("artworkUrl100") or ""
        if not art or r.get("wrapperType", "collection") != "collection":
            continue
        out.append(CoverCandidate("itunes", _itunes_url(art, FULL_SIZE), _itunes_url(art, 200),
                                  r.get("collectionName", ""), r.get("artistName", ""),
                                  (r.get("releaseDate") or "")[:4], kind="itunes_upc"))
    return out


def _artist_matches(found: str, want: str) -> bool:
    """A loose artist match: one name contains the other once spelling is normalised (case, width, punctuation).
    No artist to compare = a match; "Various Artists" matches anything."""
    got, wnt = _norm(found), _norm(want)
    if not wnt or wnt in ("variousartists", "va") or not got:
        return True
    return got in wnt or wnt in got


def _deezer_candidate(r: dict, kind: str) -> CoverCandidate | None:
    xl, medium = r.get("cover_xl") or "", r.get("cover_medium") or r.get("cover_big") or ""
    if "/cover//" in xl or "/cover//" in medium or not (xl or medium):      # Deezer's address for "no picture"
        return None
    who = r.get("artist")
    return CoverCandidate("deezer", xl or medium, medium or xl, r.get("title", ""),
                          who.get("name", "") if isinstance(who, dict) else "", (r.get("release_date") or "")[:4],
                          kind=kind)


def deezer_upc_candidates(barcode: str, fetcher: Fetcher) -> list[CoverCandidate]:
    """Deezer's album by barcode (public API, no key); an unknown barcode is an answer with an "error": []."""
    bc = clean_barcode(barcode)
    if not bc:
        return []
    data = fetcher.get_json(DEEZER_UPC_URL.format(upc=bc))
    c = _deezer_candidate(data, "deezer_upc") if isinstance(data, dict) and data.get("id") else None
    return [c] if c else []


def deezer_candidates(artist: str, album: str, fetcher: Fetcher, limit: int = 4) -> list[CoverCandidate]:
    """Deezer's album search: the album title must match (as for iTunes) and the artist loosely."""
    def q(s: str) -> str:
        return s.replace('"', " ")

    query = (f'artist:"{q(artist)}" ' if artist else "") + f'album:"{q(album)}"'
    data = fetcher.get_json(DEEZER_SEARCH_URL, {"q": query, "limit": 10})
    out = []
    for r in (data.get("data") or []) if isinstance(data, dict) else []:
        who = r.get("artist")
        if not _title_matches(r.get("title", ""), album) or not _artist_matches(
                who.get("name", "") if isinstance(who, dict) else "", artist):
            continue
        c = _deezer_candidate(r, "deezer")
        if c:
            out.append(c)
        if len(out) >= limit:
            break
    return out


# ---- ordering ---------------------------------------------------------------------------------------------------
# Barcode matches are exact; then the name matches; the Cover Art Archive last (its fronts are often scans or photos
# of the disc, the store artwork is clean). "file" (the user's own pick in the CD import) is never gathered.
KIND_ORDER = ("itunes_upc", "deezer_upc", "itunes", "deezer", "alt_itunes_upc", "alt_deezer_upc", "alt_itunes",
              "alt_deezer", "group", "release")


def order_candidates(cands: list) -> list:
    """Barcode matches (iTunes, Deezer), then text matches (iTunes, Deezer), then the same two through another
    edition of the album (barcode, then text), then the Cover Art Archive's release-group front, then the release
    front; stable inside a kind, unknown kinds last."""
    rank = {k: i for i, k in enumerate(KIND_ORDER)}
    return sorted(cands, key=lambda c: rank.get(c.kind, len(rank)))


def default_candidate(cands: list):
    """The candidate to show first, or None."""
    ordered = order_candidates(cands)
    return ordered[0] if ordered else None


def _try(fn, *args, errors: list, **kw) -> list:
    """fn(...) or [] when the service has nothing (404), cannot be reached (its message goes to `errors`) or answers
    in an odd shape."""
    try:
        return fn(*args, **kw)
    except OfflineError as exc:
        logger.warning("%s failed: %s", fn.__name__, exc)
        errors.append(str(exc))
    except LookupError:
        pass
    except (ValueError, AttributeError, TypeError, KeyError) as exc:
        logger.info("%s gave an unusable answer: %s", fn.__name__, exc)
    return []


def store_candidates(artist: str, album: str, fetcher: Fetcher, barcode: str = "", countries=("",),
                     itunes_limit: int = 4, deezer_limit: int = 4, errors: list | None = None) -> list[CoverCandidate]:
    """iTunes and Deezer: by barcode (a valid one only; iTunes in each store country, Deezer once), then by name
    (iTunes in each store country). Unordered: use order_candidates. A service that cannot be reached adds its
    message to `errors` and is skipped."""
    errors = errors if errors is not None else []
    out: list[CoverCandidate] = []
    bc = clean_barcode(barcode)
    if bc:
        for cc in countries:
            out += _try(itunes_upc_candidates, bc, fetcher, cc, errors=errors)
        out += _try(deezer_upc_candidates, bc, fetcher, errors=errors)
    if album:
        for cc in countries:
            out += _try(itunes_candidates, artist, album, fetcher, errors=errors, limit=itunes_limit, country=cc)
        out += _try(deezer_candidates, artist, album, fetcher, errors=errors, limit=deezer_limit)
    return out


# ---- picture sizes and "clearly better" ---------------------------------------------------------------------------------
KNOWN_FULL = {"itunes": FULL_SIZE, "deezer": 1000, "musicbrainz": 1200}     # the size each source's full address gives
BETTER_FACTOR = 1.5          # a candidate must be at least this much wider than the current cover ...
SQUARE_TOLERANCE = 0.05      # ... be square-ish (width and height within 5 %) ...
HEADER_BYTES = 128 * 1024    # ... and its size is read from this much of the picture's start


def image_size(data: bytes | None) -> tuple[int, int] | None:
    """(width, height) of a PNG / JPEG from its header bytes (the start of the file is enough); None when unknown."""
    if not data:
        return None
    if data[:8] == b"\x89PNG\r\n\x1a\n" and len(data) >= 24:
        return int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")
    if data[:2] != b"\xff\xd8":
        return None
    i, n = 2, len(data)
    while i + 4 <= n:
        if data[i] != 0xFF:
            i += 1
            continue
        marker = data[i + 1]
        if marker == 0xFF:
            i += 1
            continue
        if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
            i += 2
            continue
        seg = int.from_bytes(data[i + 2:i + 4], "big")
        if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF) and i + 9 <= n:
            return int.from_bytes(data[i + 7:i + 9], "big"), int.from_bytes(data[i + 5:i + 7], "big")
        i += 2 + seg
    return None


def known_size(c: CoverCandidate) -> tuple[int, int]:
    """What the candidate's source usually gives for its full address (approximate)."""
    n = KNOWN_FULL.get(c.source, 0)
    return (n, n)


def size_text(size: tuple[int, int] | None) -> str:
    return f"{size[0]}×{size[1]}" if size and size[0] and size[1] else ""


def probe_sizes(cands: list[CoverCandidate], fetcher: Fetcher, cancel=None) -> None:
    """Fill in `size` of each candidate: from the full picture when it is there (c.full), else from the first bytes of
    its full address (a cheap ranged request; the picture is not downloaded), else the source's known size marked
    approximate. A full address that is not there (404) gives the thumbnail's own size. Never raises."""
    for c in cands:
        if c.size is not None:
            continue
        if cancel is not None and cancel():
            break
        sz = image_size(c.full)
        if sz is None and c.full_url:
            try:
                sz = image_size(fetcher.get_head(c.full_url, HEADER_BYTES))
            except LookupError:
                sz = image_size(c.thumb)
            except (OfflineError, AttributeError, OSError, ValueError):
                sz = None
        if sz is not None:
            c.size, c.size_approx = sz, False
        else:
            c.size, c.size_approx = known_size(c), True


def match_kind(c: CoverCandidate, album: str, artist: str) -> str:
    """"barcode" (found by the album's barcode), "exact" (the title and the artist are the album's, spelling aside),
    "" (anything else: a loose name match or another edition)."""
    if c.kind in ("itunes_upc", "deezer_upc"):
        return "barcode"
    if c.kind in ("itunes", "deezer", "release", "group") and _norm(c.title) == _norm(album) and _norm(album):
        who, want = _norm(c.artist), _norm(artist)
        if (want and who == want) or want in ("variousartists", "va"):
            return "exact"
    return ""


def clearly_better(c: CoverCandidate, current: tuple[int, int] | None, album: str, artist: str) -> bool:
    """A candidate that may replace a cover the album already has: at least BETTER_FACTOR times as wide, square-ish and
    from a confident match (barcode, or exact title + artist)."""
    if not current or not current[0] or c.size is None or not c.size[0] or not c.size[1] or c.size_approx:
        return False                      # only a measured size counts (a guessed one never replaces a cover)
    w, h = c.size
    return (w >= BETTER_FACTOR * current[0] and abs(w - h) / max(w, h) <= SQUARE_TOLERANCE
            and bool(match_kind(c, album, artist)))


def pick_better(cands: list[CoverCandidate], current: tuple[int, int] | None, album: str, artist: str):
    """The candidate to pre-select over the current cover, or None (keep the current one). Among the ones that are
    clearly better: barcode matches first, then the larger picture; ties keep the list order."""
    ok = [c for c in cands if clearly_better(c, current, album, artist)]
    if not ok:
        return None
    return min(ok, key=lambda c: (match_kind(c, album, artist) != "barcode", -c.size[0]))


def current_cover_size(art_path: str) -> tuple[int, int] | None:
    """The pixel size of an album's current cover (an image file or the picture of an audio file); None when unknown."""
    if not art_path:
        return None
    try:
        return image_size(artwork.find_artwork(art_path))
    except Exception:                                            # noqa: BLE001 - odd files are just "unknown"
        return None


# ---- other editions of the album ----------------------------------------------------------------------------------------
# A disc is one pressing (a Japanese CD, say); the stores often only have the album under another edition's barcode
# or title (the original / worldwide release, a digital release). MusicBrainz lists them as the releases of the same
# release group.
SIBLING_LIMIT = 5                       # releases asked about at most
SIBLING_TITLES = 2                      # other titles searched by name at most


@dataclass
class Sibling:
    mbid: str
    title: str = ""
    artist: str = ""
    barcode: str = ""
    country: str = ""
    status: str = ""
    format: str = ""
    date: str = ""

    def score(self) -> int:
        """Official, with a barcode, worldwide or digital: the editions the stores sell are these."""
        return ((4 if self.status.lower() == "official" else 0) + (6 if self.barcode else 0)
                + (3 if self.country.upper() == "XW" else 0) + (2 if "digital" in self.format.lower() else 0))


def _credit_name(parts) -> str:
    return "".join((c.get("name") or (c.get("artist") or {}).get("name") or "") + (c.get("joinphrase") or "")
                   for c in parts or []).strip()


def sibling_releases(group_mbid: str, fetcher: Fetcher, exclude_mbid: str = "", exclude_barcode: str = "",
                     limit: int = SIBLING_LIMIT) -> list[Sibling]:
    """The other releases of the release group (one MusicBrainz request), the likeliest first (official, with a
    barcode, worldwide / digital, then the earliest), at most `limit`. Releases with the disc's own barcode are left
    out (already searched)."""
    if not group_mbid:
        return []
    data = fetcher.get_json(MB_RELEASE_URL, {"release-group": group_mbid, "inc": "artist-credits+media", "fmt": "json",
                                              "limit": 100})
    own_bc = clean_barcode(exclude_barcode)
    out = []
    for r in data.get("releases") or []:
        rid = r.get("id") or ""
        bc = clean_barcode(r.get("barcode"))
        if not rid or rid == exclude_mbid or (bc and bc == own_bc):
            continue
        fmts = " ".join(str(m.get("format") or "") for m in r.get("media") or [])
        out.append(Sibling(rid, r.get("title") or "", _credit_name(r.get("artist-credit")), bc,
                           str(r.get("country") or ""), str(r.get("status") or ""), fmts, str(r.get("date") or "")))
    out.sort(key=lambda s: (-s.score(), s.date or "9999"))
    return out[:limit]


def _as_alt(cands: list) -> list:
    for c in cands:
        if not c.kind.startswith(ALT):
            c.kind = ALT + c.kind
    return cands


def sibling_candidates(group_mbid: str, artist: str, album: str, fetcher: Fetcher, exclude_mbid: str = "",
                       own_barcode: str = "", errors: list | None = None, itunes_limit: int = 2,
                       deezer_limit: int = 2) -> list[CoverCandidate]:
    """Store matches through the other editions of the release group, marked "alt_<kind>": their barcodes first
    (iTunes and Deezer by UPC, the first edition that has a match is enough), else their titles when those differ
    from `album` (iTunes and Deezer by name, with the artist). At most SIBLING_LIMIT editions, SIBLING_TITLES names:
    the request count stays small (one MusicBrainz request, then store requests)."""
    errors = errors if errors is not None else []
    sibs = _try(sibling_releases, group_mbid, fetcher, errors=errors, exclude_mbid=exclude_mbid,
                exclude_barcode=own_barcode)
    out: list[CoverCandidate] = []
    for s in sibs:
        if not s.barcode:
            continue
        out += _try(itunes_upc_candidates, s.barcode, fetcher, "", errors=errors)
        out += _try(deezer_upc_candidates, s.barcode, fetcher, errors=errors)
        if out:
            return _as_alt(out)
    seen = {_norm(album)}
    done = 0
    for s in sibs:
        key = _norm(s.title)
        if not key or key in seen or done >= SIBLING_TITLES:
            continue
        seen.add(key)
        done += 1
        who = s.artist or artist
        out += _try(itunes_candidates, who, s.title, fetcher, errors=errors, limit=itunes_limit)
        out += _try(deezer_candidates, who, s.title, fetcher, errors=errors, limit=deezer_limit)
    return _as_alt(out)


def musicbrainz_candidates(artist: str, album: str, fetcher: Fetcher, limit: int = 4) -> list[CoverCandidate]:
    q = f"release:{mb_quote(album)}" + (f" AND artist:{mb_quote(artist)}" if artist else "")
    data = fetcher.get_json(MB_RELEASE_URL, {"query": q, "fmt": "json", "limit": 8})
    out, seen = [], set()
    for r in data.get("releases") or []:
        rid = mbid(r.get("id"))
        if not rid or int(r.get("score", 0) or 0) < 60 or not _title_matches(r.get("title", ""), album):
            continue
        group = (r.get("release-group") or {}).get("id") or rid
        if group in seen:                         # one per release group (editions share covers)
            continue
        seen.add(group)
        credit = " ".join((c.get("name") or "") + (c.get("joinphrase") or "") for c in r.get("artist-credit") or [])
        out.append(CoverCandidate("musicbrainz", CAA_URL.format(id=rid, size=1200), CAA_URL.format(id=rid, size=250),
                                  r.get("title", ""), credit.strip(), (r.get("date") or "")[:4], kind="release",
                                  group_mbid=(r.get("release-group") or {}).get("id") or ""))
        if len(out) >= limit:
            break
    return out


def find_candidates(artist: str, album: str, fetcher: Fetcher, limit: int = 8, barcode: str = "",
                    group_mbid: str = "") -> list[CoverCandidate]:
    """iTunes and Deezer (by barcode first, when there is one, then by name), then MusicBrainz / Cover Art
    Archive, in the order of order_candidates, the same picture address once. When the stores have nothing, the other
    editions of the album's MusicBrainz release group (`group_mbid`, else the one of the MusicBrainz match) are tried
    (sibling_candidates). OfflineError when no service answered; [] when they answered with nothing."""
    errors: list[str] = []
    out = store_candidates(artist, album, fetcher, barcode, itunes_limit=3, deezer_limit=2, errors=errors)
    mb = _try(musicbrainz_candidates, artist, album, fetcher, errors=errors)
    out += mb
    if not any(c.source in ("itunes", "deezer") for c in out):
        group = group_mbid or next((c.group_mbid for c in mb if c.group_mbid), "")
        if group:
            out += sibling_candidates(group, artist, album, fetcher, "", barcode, errors)
    if not out and errors:
        raise OfflineError(errors[0])
    seen, uniq = set(), []
    for c in order_candidates(out):
        if c.full_url not in seen:
            seen.add(c.full_url)
            uniq.append(c)
    return uniq[:limit]


def fetch_thumbs(cands: list[CoverCandidate], fetcher: Fetcher) -> list[CoverCandidate]:
    """Download the small pictures; candidates whose picture is not there (CAA 404) are dropped."""
    keep = []
    for c in cands:
        try:
            c.thumb = fetcher.get_bytes(c.thumb_url)
        except (LookupError, OfflineError):
            continue
        if c.thumb:
            keep.append(c)
    return keep


def fetch_full(c: CoverCandidate, fetcher: Fetcher) -> bytes:
    """The picture to store. Falls back to the thumbnail when the big one cannot be had."""
    try:
        return fetcher.get_bytes(c.full_url)
    except (LookupError, OfflineError):
        if c.thumb:
            return c.thumb
        raise


# ---- embedding (every song's file, when ticked / Settings > write changes into the music files) -------------------------------------------------------
def _mime(data: bytes) -> str:
    return "image/png" if data[:8] == b"\x89PNG\r\n\x1a\n" else "image/jpeg"


def embed_cover(path: str | Path, data: bytes) -> bool:
    """Put `data` into the file as its front cover (library/tag_writer.py: every supported format, other
    tags kept). False when the format is not supported or the write failed."""
    from .tag_writer import TagWriteError, write_tags

    try:
        write_tags(path, {}, cover=data)
        return True
    except TagWriteError as exc:
        logger.info("cover not embedded into %s: %s", path, exc)
        return False


def remove_cover(path: str | Path) -> bool:
    """Undo of embed_cover (the album had no cover before): take the front cover out again."""
    from .tag_writer import TagWriteError, write_tags

    try:
        write_tags(path, {}, drop_cover=True)
        return True
    except TagWriteError as exc:
        logger.info("cover not removed from %s: %s", path, exc)
        return False
