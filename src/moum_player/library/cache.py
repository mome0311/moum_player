"""In-memory library: search, sort and the album / artist / playlist groupings.

Search is a case-insensitive AND of whitespace-separated terms over title + artist + album + key.
Each track carries a precomputed lower-case haystack, so a 20,000-track scan is a single
list comprehension; typing one more character re-filters only the previous result.
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict

from . import artist_credit
from .artist_credit import ArtistRules, clean_name, name_key
from .models import AlbumInfo, ArtistInfo, LibraryData, Playlist, Track
from .purchase_sources import source_rank, source_search_text

VARIOUS = "Various Artists"
ARTIST_MODES = ("main", "album_artist", "tag")      # Settings > Library > Group artists by
_NUM = re.compile(r"(\d+)")

# sortable columns -> index into Track.sk
SORT_KEYS = ("title", "artist", "album", "duration", "added", "year", "bpm", "album_order", "key", "number", "source",
             "label", "catalog", "purchased", "price", "plays", "played", "skips", "rating",
             "genre", "albumartist", "composer", "comment", "format")
_SK_INDEX = {k: i for i, k in enumerate(SORT_KEYS)}
_BIG = 10 ** 6


_NAT: dict[str, tuple] = {}         # text -> natural sort key (artists / albums repeat; reloads reuse all)
_NAT_MAX = 300_000


def _natural(s: str) -> tuple:
    """Casefolded with digit runs compared numerically ("Track 2" < "Track 10")."""
    k = _NAT.get(s)
    if k is None:
        k = tuple((0, int(p)) if p.isdecimal() else (1, p) for p in _NUM.split(s.casefold()) if p != "")
        if len(_NAT) >= _NAT_MAX:
            _NAT.clear()
        _NAT[s] = k
    return k


def album_key(t: Track) -> str:
    return t.album.casefold().strip()


# the one parser (library/artist_credit.py) serves this page's "main artist" and the Artists page
main_artist = artist_credit.main_artist


def _majority(names: list[str], total: int) -> str:
    """The (casefold-equal) name held by more than half of `total` tracks, in its commonest spelling."""
    groups: dict[str, Counter] = {}
    for n in names:
        groups.setdefault(n.casefold(), Counter())[n] += 1
    for c in groups.values():
        if sum(c.values()) * 2 > total:
            return c.most_common(1)[0][0]
    return ""


def album_display_artist(ts: list[Track]) -> str:
    """The artist shown for an album (display only, never written anywhere):
    album artist if any; else the credit that covers most tracks, else the main artist
    (before feat. / & / , ...) covering most tracks, else Various Artists."""
    aa = Counter(t.album_artist.strip() for t in ts if t.album_artist.strip())
    if aa:
        return aa.most_common(1)[0][0]
    names = [t.artist.strip() for t in ts if t.artist.strip()]
    if not names:
        return ""
    total = len(names)
    full = _majority(names, total)
    if full:
        return full
    main = (_majority([main_artist(n, True) for n in names], total)
            or _majority([main_artist(n) for n in names], total))
    return main or VARIOUS


def _prep(t: Track) -> None:
    src = f"\x00{source_search_text(t.source)}" if t.source else ""      # purchase source: key -> name
    t.hay = f"{t.display_title}\x00{t.artist}\x00{t.album}\x00{t.album_artist}\x00{t.key}\x00{t.label}\x00{t.catalog_no}\x00{t.genre}\x00{t.composer}\x00{t.year or ""}{src}".casefold()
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
        (t.source == "", source_rank(t.source), artist, album, *in_album, title),   # unset last
        (t.label == "", t.label.casefold(), album, *in_album, title),           # label / cat# / date: unset last
        (t.catalog_no == "", _natural(t.catalog_no), *in_album, title),
        (t.purchase_date == "", t.purchase_date, album, *in_album, title),
        (t.price is None, t.currency or "JPY", t.price or 0.0, album, *in_album, title),
        (t.play_count, t.last_played_at, artist, album, *in_album, title),      # plays: fewest first
        (t.last_played_at, artist, album, *in_album, title),       # never played first (newest last)
        (t.skip_count, artist, album, *in_album, title),
        (t.rating or 0, artist, album, *in_album, title),          # stars: fewest first
        (t.genre == "", t.genre.casefold(), artist, album, *in_album, title),            # unset last
        (t.album_artist == "", _natural(t.album_artist), album, *in_album, title),
        (t.composer == "", _natural(t.composer), artist, album, *in_album, title),
        (t.comment == "", t.comment.casefold(), artist, album, *in_album, title),
        (t.file_format == "", t.file_format.casefold(), artist, album, *in_album, title),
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
        self._artist_by_key: dict[str, ArtistInfo] = {}
        self.artist_mode = "main"
        self.rules = ArtistRules()
        self._evidence = False            # rules.set_library() done for the current tracks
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
        self._artist_by_key = {}
        self._evidence = False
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

    def stats_changed(self, tracks) -> None:
        """Play / skip counts or the stars of `tracks` changed while the library is shown: their sort keys follow, and
        the library-wide sorts by those values are made again when next asked for."""
        for t in tracks:
            _prep(t)
        for ck in [ck for ck in self._sorted if ck[0] in ("plays", "played", "skips", "rating")]:
            del self._sorted[ck]

    def sorted_all(self, key: str = "title", desc: bool = False) -> list[Track]:
        ck = (key, desc)
        if ck not in self._sorted:
            self._sorted[ck] = self.sort(self.tracks, key, desc)
        return self._sorted[ck]

    # ---- groupings --------------------------------------------------------------------
    def _prepare_rules(self) -> None:
        """One library-wide pass per rebuild: which names stand alone (see ArtistRules.resolve)."""
        if not self._evidence:
            self.rules.set_library({t.artist for t in self.tracks})
            artist_credit.set_active_rules(self.rules)
            self._evidence = True

    def albums(self) -> list[AlbumInfo]:
        self._prepare_rules()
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
                artist = album_display_artist(ts)
                years = [t.year for t in ts if t.year]
                a = AlbumInfo(name, artist, min(years) if years else None, ts, sum(t.duration for t in ts))
                out.append(a)
                by_key[key] = a
            out.sort(key=lambda a: (a.name == "", _natural(a.name)))
            self._albums = out
            self._album_by_key = by_key
        return self._albums

    def album_count(self) -> int:
        """len(albums()) without building the groupings (the sidebar count at start-up)."""
        if self._albums is not None:
            return len(self._albums)
        return len({album_key(t) for t in self.tracks})

    # ---- artists: grouped by Settings > Library > Group artists by -------------------------------------------------
    def set_artist_grouping(self, mode: str, dont_split=(), also_split=()) -> bool:
        """Group artists by "main" (main artist + featured), "album_artist" or "tag". The exceptions also steer the
        album page's main-artist rule. True when something changed (the groupings are rebuilt on the next use)."""
        mode = mode if mode in ARTIST_MODES else "main"
        rules = ArtistRules(dont_split, also_split)
        if mode == self.artist_mode and rules.dont_split == self.rules.dont_split \
                and rules.also_split == self.rules.also_split:
            return False
        self.artist_mode, self.rules = mode, rules
        artist_credit.set_active_rules(rules)
        self._albums, self._album_by_key = None, {}
        self._artists, self._artist_by_key = None, {}
        self._evidence = False
        return True

    def _credit(self, artist: str, album_artist: str = "") -> tuple[str, str, list[tuple[str, str]]]:
        """(key, name, [(key, name) of the other credited artists]) of one song under the current mode. The song is
        the own song of every one of them (a "feat." guest or a "&" collaborator is credited like the lead)."""
        if self.artist_mode == "tag":
            n = clean_name(artist)
            return n.casefold(), n, []
        if self.artist_mode == "album_artist":
            aa = clean_name(album_artist)
            if aa:
                return aa.casefold(), aa, []
        self._prepare_rules()
        c = self.rules.resolve(artist)
        feats = [] if self.artist_mode == "album_artist" else [(name_key(f), f) for f in c.featured]
        return name_key(c.main), c.main, feats

    def artist_count(self) -> int:
        if self._artists is not None:
            return len(self._artists)
        if self.artist_mode == "tag":
            return len({name_key(t.artist) for t in self.tracks})
        keys: set[str] = set()
        for pair in {(t.artist, t.album_artist if self.artist_mode == "album_artist" else "") for t in self.tracks}:
            k, _n, feats = self._credit(*pair)
            keys.add(k)
            keys.update(fk for fk, _ in feats)
        return len(keys)

    def group_artists(self, tracks: list[Track]) -> list[ArtistInfo]:
        """The artist entries of `tracks` under the current mode (the whole library: artists())."""
        own: dict[str, list[Track]] = defaultdict(list)
        names: dict[str, Counter] = defaultdict(Counter)
        credit = self._credit
        for t in tracks:
            k, n, feats = credit(t.artist, t.album_artist)
            own[k].append(t)
            names[k][n] += 1
            for fk, fn in feats:                   # a guest / collaborator: the song is theirs too
                own[fk].append(t)
                names[fk][fn] += 1
        oi = _SK_INDEX["album_order"]
        out = []
        for k in names:
            ts = own[k]
            ts.sort(key=lambda t: t.sk[oi])
            out.append(ArtistInfo(names[k].most_common(1)[0][0], ts, len({a for a in map(album_key, ts) if a})))
        out.sort(key=lambda a: (a.name == "", _natural(a.name)))
        return out

    def album_of(self, t: Track) -> AlbumInfo | None:
        self.albums()
        return self._album_by_key.get(album_key(t))

    def album_by_key(self, key: str) -> AlbumInfo | None:
        self.albums()
        return self._album_by_key.get(key)

    def artists(self) -> list[ArtistInfo]:
        if self._artists is None:
            self._artists = self.group_artists(self.tracks)
            self._artist_by_key = {name_key(a.name): a for a in self._artists}
        return self._artists

    def artist_entry(self, name: str) -> ArtistInfo | None:
        self.artists()
        return self._artist_by_key.get(name_key(name))

    def artist_tracks(self, name: str) -> list[Track]:
        """The artist's own songs."""
        a = self.artist_entry(name)
        return a.tracks if a else []

    def artist_name_of(self, t: Track) -> str:
        """The name of the artist entry the song belongs to (for "Go to artist")."""
        k, n, _f = self._credit(t.artist, t.album_artist)
        a = self.artist_entry(n)
        return a.name if a else n

    def playlist_tracks(self, playlist: Playlist) -> list[Track]:
        return [self.by_id[i] for i in playlist.track_ids if i in self.by_id]

    def playlist_by_id(self, pid: int) -> Playlist | None:
        return next((p for p in self.playlists if p.id == pid), None)
