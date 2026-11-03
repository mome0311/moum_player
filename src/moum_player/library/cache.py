"""In-memory library: search, sort and the album / artist / playlist groupings.

Search is a case-insensitive AND of whitespace-separated terms over title + artist + album + key.
Each track carries a precomputed lower-case haystack, so a 20,000-track scan is a single
list comprehension; typing one more character re-filters only the previous result.
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict

from .models import AlbumInfo, ArtistInfo, LibraryData, Playlist, Track

VARIOUS = "Various Artists"
_NUM = re.compile(r"(\d+)")

# sortable columns -> index into Track.sk
SORT_KEYS = ("title", "artist", "album", "duration", "added", "year", "bpm", "album_order", "key", "number", "source")
_SK_INDEX = {k: i for i, k in enumerate(SORT_KEYS)}
_BIG = 10 ** 6
_SOURCE_ORDER = {k: i for i, k in enumerate(("bandcamp", "beatport", "itunes", "cd", "other"))}


def _natural(s: str) -> tuple:
    """Casefolded with digit runs compared numerically ("Track 2" < "Track 10")."""
    return tuple((0, int(p)) if p.isdecimal() else (1, p) for p in _NUM.split(s.casefold()) if p != "")


def album_key(t: Track) -> str:
    return t.album.casefold().strip()


def _prep(t: Track) -> None:
    t.hay = f"{t.display_title}\x00{t.artist}\x00{t.album}\x00{t.key}".casefold()
    title, artist, album = _natural(t.display_title), _natural(t.artist), _natural(t.album)
    in_album = (t.disc_number or 1, t.track_number or _BIG)
    t.sk = (
        title,
        (artist, album, *in_album, title),          # mock-up: artist, then album, then track number
        (album, *in_album, title),                  # mock-up: album, then track number
        t.duration, t.added_at, (t.year or 0, album, title),
        (t.bpm if t.bpm is not None else -1.0),
        (album, *in_album, title),
        (t.key == "", _natural(t.key), title),      # tracks without a key last
        (t.track_number or _BIG, album, title),
        (t.source == "", _SOURCE_ORDER.get(t.source, 9), artist, album, *in_album, title),   # unset last
    )


class LibraryCache:
    def __init__(self, data: LibraryData | None = None):
        self.status = "missing"
        self.message = ""
        self.tracks: list[Track] = []
        self.by_id: dict[int, Track] = {}
        self.playlists: list[Playlist] = []
        self._last_query = ""
        self._last_result: list[Track] = []
        self._albums: list[AlbumInfo] | None = None
        self._album_by_key: dict[str, AlbumInfo] = {}
        self._artists: list[ArtistInfo] | None = None
        self._sorted: dict[tuple, list[Track]] = {}
        self._art_path: dict[str, str] = {}
        if data is not None:
            self.load(data)

    def load(self, data: LibraryData) -> None:
        self.status, self.message = data.status, data.message
        for t in data.tracks:
            _prep(t)
        self.playlists = data.playlists
        self._set_tracks(data.tracks)

    def update(self, tracks: list[Track], changed=()) -> None:
        """A new visible list after an edit / removal in the player's own library: only `changed`
        tracks get new search / sort keys; groupings and sorted lists are rebuilt lazily."""
        for t in changed:
            _prep(t)
        self._set_tracks(tracks)

    def _set_tracks(self, tracks: list[Track]) -> None:
        art: dict[str, str] = {}
        replaced: set[str] = set()
        for t in tracks:
            k = album_key(t)
            if not k:
                continue
            if t.art_file and k not in replaced:          # a replacement cover wins for the album
                art[k] = t.art_file
                replaced.add(k)
            elif k not in art:
                art[k] = t.path
        self.tracks = tracks
        self.by_id = {t.id: t for t in self.tracks}
        self._last_query, self._last_result = "", self.tracks
        self._albums = self._artists = None
        self._album_by_key = {}
        self._sorted = {}
        self._art_path = art

    # ---- artwork ------------------------------------------------------------------------
    def art_path(self, t: Track) -> str:
        """The file whose cover stands for `t`'s album (one per album, so a 20,000-track list
        reads a few hundred covers, not 20,000). Tracks without an album use their own file."""
        if t.art_file:
            return t.art_file
        return self._art_path.get(album_key(t)) or t.path

    # ---- search ---------------------------------------------------------------------
    def search(self, query: str, within: list[Track] | None = None) -> list[Track]:
        terms = query.casefold().split()
        base = self.tracks if within is None else within
        if not terms:
            return list(base)
        if within is None:
            q = " ".join(terms)
            if self._last_query and q.startswith(self._last_query) and self._last_query.split():
                base = self._last_result
        res = base
        for term in terms:
            res = [t for t in res if term in t.hay]
        if within is None:
            self._last_query, self._last_result = " ".join(terms), res
        return res

    # ---- sort -----------------------------------------------------------------------
    def sort(self, tracks: list[Track], key: str = "title", desc: bool = False) -> list[Track]:
        i = _SK_INDEX.get(key, 0)
        return sorted(tracks, key=lambda t: t.sk[i], reverse=desc)

    def sorted_all(self, key: str = "title", desc: bool = False) -> list[Track]:
        ck = (key, desc)
        if ck not in self._sorted:
            self._sorted[ck] = self.sort(self.tracks, key, desc)
        return self._sorted[ck]

    # ---- groupings --------------------------------------------------------------------
    def albums(self) -> list[AlbumInfo]:
        if self._albums is None:
            groups: dict[str, list[Track]] = defaultdict(list)
            for t in self.tracks:
                groups[album_key(t)].append(t)
            out = []
            by_key = {}
            for key, ts in groups.items():
                name = Counter(t.album for t in ts if t.album).most_common(1)
                name = name[0][0] if name else ""
                ts.sort(key=lambda t: t.sk[_SK_INDEX["album_order"]])
                artists = Counter(t.album_artist or t.artist for t in ts if t.album_artist or t.artist)
                artist = "" if not artists else (next(iter(artists)) if len(artists) == 1 else VARIOUS)
                years = [t.year for t in ts if t.year]
                a = AlbumInfo(name, artist, min(years) if years else None, ts, sum(t.duration for t in ts))
                out.append(a)
                by_key[key] = a
            out.sort(key=lambda a: (a.name == "", _natural(a.name)))
            self._albums = out
            self._album_by_key = by_key
        return self._albums

    def album_of(self, t: Track) -> AlbumInfo | None:
        self.albums()
        return self._album_by_key.get(album_key(t))

    def album_by_key(self, key: str) -> AlbumInfo | None:
        self.albums()
        return self._album_by_key.get(key)

    def artists(self) -> list[ArtistInfo]:
        if self._artists is None:
            groups: dict[str, list[Track]] = defaultdict(list)
            for t in self.tracks:
                groups[t.artist.casefold().strip()].append(t)
            out = []
            for ts in groups.values():
                name = Counter(t.artist for t in ts if t.artist).most_common(1)
                name = name[0][0] if name else ""
                ts.sort(key=lambda t: t.sk[_SK_INDEX["album_order"]])
                out.append(ArtistInfo(name, ts, len({t.album.casefold() for t in ts if t.album})))
            out.sort(key=lambda a: (a.name == "", _natural(a.name)))
            self._artists = out
        return self._artists

    def artist_tracks(self, name: str) -> list[Track]:
        key = name.casefold().strip()
        return [t for t in self.tracks if t.artist.casefold().strip() == key]

    def playlist_tracks(self, playlist: Playlist) -> list[Track]:
        return [self.by_id[i] for i in playlist.track_ids if i in self.by_id]

    def playlist_by_id(self, pid: int) -> Playlist | None:
        return next((p for p in self.playlists if p.id == pid), None)
