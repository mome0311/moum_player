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
    # moum player's own library (player.db, library/overrides.py); never from / to the deck DB
    album_artist: str = ""    # "" = not set (the artist stands in)
    source: str = ""          # purchase source key: bandcamp / beatport / itunes / cd / other
    art_file: str = ""        # replacement cover (an image file in the player's app data)
    deck: tuple | None = field(default=None, repr=False)   # deck's own values while overridden
    # the player's own songs (P2 import, player.db `library`): not in moum deck's database
    own: bool = False
    tag_album_artist: str = ""   # the file's album artist tag (own songs; deck has no such column)
    missing: bool = False        # own song whose file the last Rescan did not find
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
    tracks: list[Track]
    album_count: int = 0


# status of reading the deck database
OK, MISSING, LOCKED, ERROR = "ok", "missing", "locked", "error"


@dataclass
class LibraryData:
    status: str = MISSING
    message: str = ""
    tracks: list[Track] = field(default_factory=list)
    playlists: list[Playlist] = field(default_factory=list)
    db_path: str = ""
