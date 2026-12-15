from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class Track:
    id: int
    path: str                 # deck's rel_path; for deck's local store this is an absolute path
    title: str = ""
    artist: str = ""
    album: str = ""
    genre: str = ""
    year: int | None = None
    duration: float = 0.0
    bpm: float | None = None
    key: str = ""
    rating: int = 0
    added_at: str = ""
    file_format: str = ""
    track_number: int | None = None
    disc_number: int | None = None
    disc_total: int = 0       # the number of discs (the player's own value; the files' totals are read on demand)
    # moum player's own library (player.db, library/overrides.py); never from / to the deck DB
    album_artist: str = ""    # "" = not set (the artist stands in)
    source: str = ""          # purchase source key: bandcamp / beatport / itunes / cd / other
    art_file: str = ""        # replacement cover (an image file in the player's app data)
    deck: tuple | None = field(default=None, repr=False)   # deck's own values while overridden
    deck_added: str | None = field(default=None, repr=False)   # deck's added_at while the player's date shows
    # the player's own songs (P2 import, player.db `library`): not in moum deck's database
    own: bool = False
    tag_album_artist: str = ""   # the file's album artist tag (own songs; deck has no such column)
    missing: bool = False        # own song whose file the last Rescan did not find
    # bpm / key are the player's provisional values (file tag, own analysis), not
    # moum deck's analysis: shown fainter, and replaced as soon as deck has a value
    bpm_prov: bool = False
    key_prov: bool = False
    # purchase details and label / catalog number (player.db only; label / cat# default to the file's tags)
    purchase_date: str = ""      # ISO date
    price: float | None = None
    currency: str = ""           # "" = JPY
    label: str = ""
    catalog_no: str = ""
    tag_label: str = ""          # the file's label tag (own songs)
    tag_catalog_no: str = ""     # the file's catalog number tag (own songs)
    # U-9: composer / comment shown (the player's own value where set, else the file's tag / moum deck's) and the
    # file's (or deck's) own values, which an edit is compared with
    composer: str = ""
    comment: str = ""
    tag_composer: str = ""
    tag_comment: str = ""
    # player.db play_state (theme 2): played / skipped in moum player (library/play_count.py)
    play_count: int = 0
    last_played_at: str = ""
    skip_count: int = 0
    # player.db play_state.rating (theme 3): `rating` is the stars shown (the player's own value when it has one, else
    # moum deck's); `deck_rating` is moum deck's own value while the player's shows (None: deck's value shows)
    deck_rating: int | None = field(default=None, repr=False)
    # derived in LibraryCache (search haystack and sort keys)
    hay: str = field(default="", repr=False)
    sk: tuple = field(default=(), repr=False)

    @property
    def display_title(self) -> str:
        if self.title:
            return self.title
        name = self.path.replace("\\", "/").rsplit("/", 1)[-1]
        return name.rsplit(".", 1)[0] if "." in name else name


@dataclass(slots=True)
class Playlist:
    id: int
    name: str
    created_at: str = ""
    track_ids: list[int] = field(default_factory=list)


@dataclass(slots=True)
class AlbumInfo:
    name: str
    artist: str
    year: int | None
    tracks: list[Track]
    duration: float = 0.0


@dataclass(slots=True)
class ArtistInfo:
    name: str
    tracks: list[Track]            # the artist's own songs
    album_count: int = 0           # albums of the own songs


# status of reading the deck database
OK, MISSING, LOCKED, ERROR = "ok", "missing", "locked", "error"


@dataclass
class LibraryData:
    status: str = MISSING
    message: str = ""
    tracks: list[Track] = field(default_factory=list)
    playlists: list[Playlist] = field(default_factory=list)
    db_path: str = ""
    hidden: int = 0               # deck songs left out because they sit in a skipped folder ("_original")
    hidden_paths: list[str] = field(default_factory=list)   # their paths (to count a file once if player.db has it too)
