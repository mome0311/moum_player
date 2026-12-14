"""The library health check (定期的な健康診断): counts what the clean-up tools would find, without
changing anything - missing files, duplicates, garbled tags, artist-name variants, albums without a
cover. Runs on a worker thread (ui/health_check_ui.py schedules it after start-up and once a day).

No Qt here. Cheap by design:
  * duplicates: identical content is told by size + a hash of the file's first and last 256 KiB
    (count only - the Find duplicates tool hashes whole files before anything is hidden);
  * covers: one look per album at the first files' embedded / folder picture;
  * every step checks `cancelled()` between songs / albums.
"""
from __future__ import annotations

import hashlib
import os
import time
from dataclasses import asdict, dataclass, field

# issue key -> (label, explanation) - the order of the Library check panel
ISSUES = (
    ("missing", "Missing files", "Songs added to moum player whose file is not where it was."),
    ("duplicates", "Duplicates", "The same file, or the same song, more than once in the library."),
    ("garbled", "Garbled tags", "Japanese text read with the wrong encoding."),
    ("variants", "Artist name variants", "One artist written in several ways (case, full-width, spaces)."),
    ("no_cover", "Albums without a cover", "Albums with no embedded, folder or moum player cover."),
)
EDGE = 256 * 1024


@dataclass
class HealthReport:
    checked_at: str = ""            # ISO time of the check
    songs: int = 0
    albums: int = 0
    missing: int = 0                # the player's own songs (deck's songs are deck's)
    duplicates: int = 0             # groups
    garbled: int = 0                # songs
    variants: int = 0               # artist groups
    no_cover: int = 0               # albums
    seconds: float = 0.0
    cancelled: bool = False
    skipped: list[str] = field(default_factory=list)

    def counts(self) -> dict[str, int]:
        return {k: int(getattr(self, k)) for k, _l, _h in ISSUES}

    @property
    def total(self) -> int:
        return sum(self.counts().values())

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d) -> "HealthReport | None":
        if not isinstance(d, dict) or not d.get("checked_at"):
            return None
        known = {k: v for k, v in d.items() if k in cls.__dataclass_fields__}
        try:
            r = cls(**known)
        except TypeError:
            return None
        for k, _l, _h in ISSUES:
            if not isinstance(getattr(r, k), int):
                setattr(r, k, 0)
        return r


def edge_hash(path: str) -> str | None:
    """sha256 of the size + the first and last 256 KiB (enough to tell copies apart from different files
    of the same size, at a fraction of the cost of a whole-file hash)."""
    try:
        size = os.path.getsize(path)
        h = hashlib.sha256(str(size).encode())
        with open(path, "rb") as f:
            h.update(f.read(EDGE))
            if size > 2 * EDGE:
                f.seek(size - EDGE)
                h.update(f.read(EDGE))
    except OSError:
        return None
    return h.hexdigest()


def _garbled(t) -> bool:
    from . import mojibake

    vals = {"title": t.title, "artist": t.artist, "album": t.album, "album_artist": t.album_artist,
            "genre": t.genre}
    return bool(mojibake.check(vals))


def run(tracks, own_rows, albums=(), cancelled=lambda: False, check_covers: bool = True) -> HealthReport:
    """tracks: the visible library (Track); own_rows: player.db library rows (LibRow); albums: cache
    AlbumInfo list (for the cover check)."""
    t0 = time.monotonic()
    from . import skip_folders

    tracks = skip_folders.keep(tracks, lambda t: t.path)          # never "missing songs" for the "_original" copies
    own_rows = skip_folders.keep(own_rows, lambda r: r.path)
    r = HealthReport(checked_at=time.strftime("%Y-%m-%dT%H:%M:%S"), songs=len(tracks), albums=len(albums))

    def stop() -> bool:
        if cancelled():
            r.cancelled = True
            return True
        return False

    # 1. missing files (the player's own songs: those Find missing files can relink)
    from .relink import missing_rows

    r.missing = len(missing_rows(list(own_rows)))
    if stop():
        return r
    # 2. garbled tags
    n = 0
    for i, t in enumerate(tracks):
        if i % 500 == 0 and stop():
            return r
        n += _garbled(t)
    r.garbled = n
    # 3. artist name variants
    from .artist_variants import find_groups

    r.variants = len(find_groups(tracks))
    if stop():
        return r
    # 4. duplicates (cheap: edge hashes)
    from . import duplicates

    calls = [0]

    def hash_fn(path):
        calls[0] += 1
        if calls[0] % 50 == 0 and cancelled():
            raise _Stop
        return edge_hash(path)

    try:
        r.duplicates = len(duplicates.find(tracks, hash_fn=hash_fn))
    except _Stop:
        r.cancelled = True
        return r
    # 5. albums without a cover (one look per album)
    if check_covers and albums:
        try:
            from .cover_fetch import has_cover
        except ImportError:                       # the cover tool is not there: say so, do not guess
            r.skipped.append("no_cover")
        else:
            n = 0
            for a in albums:
                if stop():
                    return r
                if not a.name or not a.tracks:
                    continue
                ts = a.tracks
                if not has_cover([t.path for t in ts], next((t.art_file for t in ts if t.art_file), ""), limit=1):
                    n += 1
            r.no_cover = n
    r.seconds = round(time.monotonic() - t0, 2)
    return r


class _Stop(Exception):
    pass
