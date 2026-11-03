"""Read-only reader for moum deck's local_library.db.

Rules (docs/P0_PROPOSAL.md section 3, phased A):
  * opened with `file:...?mode=ro` + `PRAGMA query_only=ON`; never creates, alters or writes;
  * deck's LibraryStore is NOT used (it runs executescript(SCHEMA) / ALTER on open);
  * everything is read with one short fetchall per table and the connection is closed;
  * columns are checked with PRAGMA table_info, so an older or newer deck schema never raises
    for a missing optional column;
  * a missing / locked / foreign file yields a LibraryData with a status + message, not an exception.

Change detection (DeckChangeWatcher): moum deck keeps local_library.db in WAL mode, where a
commit does not touch the main file's mtime / size, so the watcher compares SQLite's
PRAGMA data_version on one long-lived read-only connection instead (docs/DECK_CHANGES_PROPOSAL.md
D2 / section 5).
"""
from __future__ import annotations

import logging
import os
import sqlite3
from pathlib import Path

from .models import ERROR, LOCKED, MISSING, OK, LibraryData, Playlist, Track

logger = logging.getLogger(__name__)

BUSY_TIMEOUT_SEC = 1.0
# tracks columns we want; (name, default). id + rel_path are required, the rest optional.
_TRACK_COLUMNS = [
    ("id", None), ("rel_path", None), ("title", ""), ("artist", ""), ("album", ""), ("genre", ""),
    ("year", None), ("duration_sec", 0.0), ("bpm", None), ("musical_key", ""), ("rating", 0),
    ("added_at", ""), ("file_format", ""), ("track_number", None), ("disc_number", None),
]


def _ro_uri(path: Path) -> str:
    return path.resolve().as_uri() + "?mode=ro"


def _columns(conn: sqlite3.Connection, table: str) -> set[str]:
    return {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}


def _s(v) -> str:
    return v if isinstance(v, str) else ("" if v is None else str(v))


def _num(v, cast, default):
    try:
        return cast(v) if v is not None else default
    except (TypeError, ValueError):
        return default


def read_library(db_path: str | Path) -> LibraryData:
    path = Path(db_path)
    out = LibraryData(db_path=str(path))
    if not path.is_file():
        out.status, out.message = MISSING, "moum deck library not found"
        return out
    conn = None
    try:
        conn = sqlite3.connect(_ro_uri(path), uri=True, timeout=BUSY_TIMEOUT_SEC)
        conn.execute("PRAGMA query_only=ON")
        tcols = _columns(conn, "tracks")
        if not {"id", "rel_path"} <= tcols:
            out.status, out.message = ERROR, "not a moum deck library"
            return out
        wanted = [(c, d) for c, d in _TRACK_COLUMNS if c in tcols]
        sql = "SELECT " + ", ".join(c for c, _ in wanted) + " FROM tracks"
        rows = conn.execute(sql).fetchall()
        pl_rows = pt_rows = []
        if {"id", "name"} <= _columns(conn, "playlists"):
            pl_cols = _columns(conn, "playlists")
            pl_rows = conn.execute(
                "SELECT id, name, " + ("created_at" if "created_at" in pl_cols else "''") + " FROM playlists"
            ).fetchall()
            if {"playlist_id", "track_id", "position"} <= _columns(conn, "playlist_tracks"):
                pt_rows = conn.execute(
                    "SELECT playlist_id, track_id FROM playlist_tracks ORDER BY playlist_id, position"
                ).fetchall()
    except sqlite3.OperationalError as exc:
        msg = str(exc).lower()
        if "locked" in msg or "busy" in msg:
            out.status, out.message = LOCKED, "moum deck library is busy; try again"
        else:
            out.status, out.message = ERROR, f"could not read the library: {exc}"
        logger.info("deck library read failed: %s", exc)
        return out
    except sqlite3.DatabaseError as exc:
        out.status, out.message = ERROR, f"could not read the library: {exc}"
        return out
    finally:
        if conn is not None:
            try:
                conn.close()
            except sqlite3.Error:
                pass

    idx = {c: i for i, (c, _) in enumerate(wanted)}

    def get(row, col, default):
        i = idx.get(col)
        return row[i] if i is not None else default

    tracks = out.tracks
    for r in rows:
        rel = r[idx["rel_path"]]
        if not isinstance(rel, str) or not rel:
            continue
        tracks.append(Track(
            id=int(r[idx["id"]]), path=rel,
            title=_s(get(r, "title", "")), artist=_s(get(r, "artist", "")), album=_s(get(r, "album", "")),
            genre=_s(get(r, "genre", "")), year=_num(get(r, "year", None), int, None),
            duration=_num(get(r, "duration_sec", 0.0), float, 0.0), bpm=_num(get(r, "bpm", None), float, None),
            key=_s(get(r, "musical_key", "")), rating=_num(get(r, "rating", 0), int, 0),
            added_at=_s(get(r, "added_at", "")), file_format=_s(get(r, "file_format", "")),
            track_number=_num(get(r, "track_number", None), int, None),
            disc_number=_num(get(r, "disc_number", None), int, None),
        ))
    by_id = {p[0]: Playlist(id=p[0], name=_s(p[1]), created_at=_s(p[2])) for p in pl_rows}
    known = {t.id for t in tracks}
    for pid, tid in pt_rows:
        pl = by_id.get(pid)
        if pl is not None and tid in known:
            pl.track_ids.append(tid)
    out.playlists = sorted(by_id.values(), key=lambda p: p.name.casefold())
    out.status = OK
    return out


def _file_identity(path: Path) -> tuple | None:
    """Which file sits at `path` right now (None: nothing). A deleted-and-recreated or
    swapped-in database gets a different identity even when its size happens to match."""
    try:
        st = os.stat(path)
    except OSError:
        return None
    return (st.st_dev, st.st_ino, getattr(st, "st_birthtime_ns", None))


class DeckChangeWatcher:
    """Tells whether another process (moum deck) committed to the deck database since the
    last arm(), without reading the library.

    Usage: `if watcher.poll(): watcher.arm(); data = read_library(path)` - arm() takes the
    baseline *before* the read, so a commit racing with the read only causes one extra read
    later, never a missed change.

    * PRAGMA data_version is per connection, so one connection is kept open between polls:
      `mode=ro` URI + `PRAGMA query_only=ON`, autocommit, every statement fully fetched - it
      never holds a read transaction while idle, so deck's wal_checkpoint(TRUNCATE) at close is
      not blocked. Our own reads (read_library uses its own short connection) never move it.
    * Never waits: busy_timeout is 0; a locked file answers "no change yet" and the next poll
      looks again.
    * The file vanishing / being replaced (other identity) closes the connection and reports
      a change; an unusable connection (no -shm possible, damaged file, ...) is closed and the
      watcher stays unarmed - poll() then answers True each time so the caller keeps retrying,
      exactly like the old mtime-based reader did while the library was not readable.
    * Nothing here writes: no journal_mode, no schema, no user_version.
    """

    def __init__(self, db_path: str | Path):
        self.path = Path(db_path)
        self._conn: sqlite3.Connection | None = None
        self._ident: tuple | None = None
        self._version: int | None = None

    @property
    def armed(self) -> bool:
        return self._conn is not None and self._version is not None

    def arm(self) -> bool:
        """Record the current state as the baseline (opening the connection if needed).
        False when the file is missing / unreadable right now (the watcher stays unarmed)."""
        ident = _file_identity(self.path)
        if ident is None:
            self.close()
            return False
        if self._conn is not None and ident != self._ident:
            self.close()
        try:
            if self._conn is None:
                self._conn = sqlite3.connect(_ro_uri(self.path), uri=True, timeout=0, isolation_level=None)
                self._conn.execute("PRAGMA query_only=ON").fetchall()
            self._version = self._data_version()
        except sqlite3.Error as exc:
            logger.info("deck library change watch unavailable: %s", exc)
            self.close()
            return False
        self._ident = ident
        return True

    def poll(self) -> bool:
        """True when the library should be read again. Cheap and non-blocking."""
        if not self.armed:
            return True
        if _file_identity(self.path) != self._ident:          # deleted or swapped for another file
            self.close()
            return True
        try:
            version = self._data_version()
        except sqlite3.OperationalError as exc:
            msg = str(exc).lower()
            if "locked" in msg or "busy" in msg:
                return False                                   # skip this round; never wait
            self.close()
            return True
        except sqlite3.Error:
            self.close()
            return True
        return version != self._version

    def close(self) -> None:
        conn, self._conn = self._conn, None
        self._version = self._ident = None
        if conn is not None:
            try:
                conn.close()
            except sqlite3.Error:
                pass

    def _data_version(self) -> int:
        # fetchall: the statement runs to completion, so no read transaction stays open
        return int(self._conn.execute("PRAGMA data_version").fetchall()[0][0])
