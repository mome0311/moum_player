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
import re
import sqlite3
import threading
from dataclasses import dataclass, field
from pathlib import Path

from . import skip_folders
from .models import ERROR, LOCKED, MISSING, OK, LibraryData, Playlist, Track
from .db_ro import connect_ro

logger = logging.getLogger(__name__)

BUSY_TIMEOUT_SEC = 1.0
# tracks columns we want; (name, default). id + rel_path are required, the rest optional.
_TRACK_COLUMNS = [
    ("id", None), ("rel_path", None), ("title", ""), ("artist", ""), ("album", ""), ("genre", ""),
    ("year", None), ("duration_sec", 0.0), ("bpm", None), ("musical_key", ""), ("rating", 0),
    ("added_at", ""), ("file_format", ""), ("track_number", None), ("disc_number", None),
    # moum deck 4 (tag_schema 4): the file's album artist / label / catalog number; older decks lack them
    ("album_artist", ""), ("label", ""), ("catalog_no", ""),
    # the file's comment as moum deck read it (U-9; moum player's own "[moum player] ..." note is left out), and the
    # composer where a deck has the column
    ("comment", ""), ("composer", ""),
]
_PLAYER_NOTE = re.compile(r"\s*\[moum player\][^\[\]]*$")     # deck_sync._TAG: the note moum player appends


def _columns(conn: sqlite3.Connection, table: str) -> set[str]:
    return {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}


def _s(v) -> str:
    return v if isinstance(v, str) else ("" if v is None else str(v))


def _num(v, cast, default):
    try:
        return cast(v) if v is not None else default
    except (TypeError, ValueError):
        return default


_prefetched: dict[str, tuple[tuple, tuple, LibraryData]] = {}


def _signature(path: Path) -> tuple:
    """What changes when deck commits: the database file and its WAL (size + time)."""
    out = []
    for p in (path, path.with_name(path.name + "-wal")):
        try:
            st = os.stat(p)
            out.append((st.st_size, st.st_mtime_ns))
        except OSError:
            out.append(None)
    return tuple(out)


def prefetch(db_path: str | Path) -> None:
    """Start-up (main.py): read the library early - while the window is not built yet - so the window's
    first read_library() of the same file returns it at once, provided the file did not change since."""
    path = Path(db_path)
    sig = _signature(path)
    data = read_library(path)
    if data.status == OK:
        _prefetched[str(path)] = (sig, skip_folders.current(), data)


def read_library(db_path: str | Path, skip_names=None) -> LibraryData:
    """`skip_names`: folder names whose songs are left out (None = the settings' list; () = none). deck's database
    is only read - songs it indexed inside e.g. "_original" are hidden here, not removed there."""
    path = Path(db_path)
    skip = skip_folders.current() if skip_names is None else tuple(skip_names)
    hit = _prefetched.pop(str(path), None)
    if hit is not None and hit[0] == _signature(path) and hit[1] == skip:
        return hit[2]
    out = LibraryData(db_path=str(path))
    if not path.is_file():
        out.status, out.message = MISSING, "moum deck library not found"
        return out
    conn = None
    try:
        conn = connect_ro(path, timeout=BUSY_TIMEOUT_SEC, isolation_level=None)
        conn.execute("BEGIN")             # one read transaction: songs and playlists from the same commit (B22)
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
        conn.execute("COMMIT")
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

    # every wanted column at a fixed position (a missing optional one reads as its default): the
    # conversion below is the hot loop of start-up (50,000 rows x 15 columns), so it avoids per-field
    # lookups and only calls the converters when a value is not already of the expected type
    pos = {c: i for i, (c, _) in enumerate(wanted)}
    defaults = tuple(d for _c, d in _TRACK_COLUMNS)
    order = tuple(pos.get(c, -1) for c, _d in _TRACK_COLUMNS)
    if any(i < 0 for i in order):
        rows = [tuple(r[i] if i >= 0 else d for i, d in zip(order, defaults)) for r in rows]
    else:
        rows = [tuple(r[i] for i in order) for r in rows] if order != tuple(range(len(order))) else rows
    str_t, int_t, float_t = str, int, float

    def S(v):
        return v if type(v) is str_t else _s(v)

    def I(v, d):
        return v if type(v) is int_t or v is None and d is None else _num(v, int, d)

    def F(v, d):
        return v if type(v) is float_t else (d if v is None else _num(v, float, d))

    tracks = out.tracks
    append = tracks.append
    skipset = frozenset(n.casefold() for n in skip)
    for (tid, rel, title, artist, album, genre, year, dur, bpm, key, rating, added, fmt, tno, dno,
         aart, lab, cat, cmt, comp) in rows:
        if type(rel) is not str_t or not rel:
            continue
        if skipset and skip_folders.is_skipped(rel, skipset):
            out.hidden += 1
            out.hidden_paths.append(rel)
            continue
        aart, lab, cat = S(aart).strip(), S(lab).strip(), S(cat).strip()      # NULL / spaces = empty
        cmt, comp = (S(cmt), S(comp).strip()) if cmt or comp else ("", "")
        if cmt:
            if "[moum player]" in cmt:
                cmt = _PLAYER_NOTE.sub("", cmt)
            cmt = cmt.strip()
        append(Track(
            album_artist=aart, tag_album_artist=aart, label=lab, tag_label=lab, catalog_no=cat, tag_catalog_no=cat,
            comment=cmt, tag_comment=cmt, composer=comp, tag_composer=comp,
            id=int(tid), path=rel, title=S(title), artist=S(artist), album=S(album), genre=S(genre),
            year=I(year, None), duration=F(dur, 0.0), bpm=F(bpm, None), key=S(key), rating=I(rating, 0),
            added_at=S(added), file_format=S(fmt), track_number=I(tno, None), disc_number=I(dno, None),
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


@dataclass
class TrackMarks:
    """What moum deck set on one song: hot cues (number 1-8, seconds, colour, name) and loops
    (start, end, name). Shown on the seek bar; edited in moum deck only."""
    cues: list[tuple[int, float, str, str]] = field(default_factory=list)
    loops: list[tuple[float, float, str]] = field(default_factory=list)


def read_marks(db_path: str | Path, track_id: int) -> TrackMarks:
    """deck's cue points and loops of one song: one short read-only connection (like read_library);
    a missing / locked / older database gives empty marks, never an exception."""
    out = TrackMarks()
    path = Path(db_path)
    if not path.is_file():
        return out
    conn = None
    try:
        conn = connect_ro(path, timeout=BUSY_TIMEOUT_SEC)
        cc = _columns(conn, "cue_points")
        if {"track_id", "position_sec"} <= cc:
            sel = ", ".join(c if c in cc else d for c, d in (("idx", "0"), ("position_sec", "0"),
                                                             ("color", "''"), ("name", "''")))
            for i, pos, color, name in conn.execute(
                    f"SELECT {sel} FROM cue_points WHERE track_id=? ORDER BY position_sec", (int(track_id),)):
                p = _num(pos, float, None)
                if p is not None and p >= 0:
                    out.cues.append((_num(i, int, 0), p, _s(color), _s(name)))
        lc = _columns(conn, "loops")
        if {"track_id", "start_sec", "end_sec"} <= lc:
            name = "name" if "name" in lc else "''"
            for a, b, n in conn.execute(
                    f"SELECT start_sec, end_sec, {name} FROM loops WHERE track_id=? ORDER BY start_sec", (int(track_id),)):
                a, b = _num(a, float, None), _num(b, float, None)
                if a is not None and b is not None and b > a >= 0:
                    out.loops.append((a, b, _s(n)))
    except sqlite3.Error as exc:
        logger.info("deck cue points not read: %s", exc)
        return TrackMarks()
    finally:
        if conn is not None:
            try:
                conn.close()
            except sqlite3.Error:
                pass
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
        self._lock = threading.RLock()        # the player's own writes (own_write_*) come from a worker thread

    @property
    def armed(self) -> bool:
        return self._conn is not None and self._version is not None

    def arm(self) -> bool:
        """Record the current state as the baseline (opening the connection if needed).
        False when the file is missing / unreadable right now (the watcher stays unarmed)."""
        with self._lock:
            return self._arm()

    def _arm(self) -> bool:
        ident = _file_identity(self.path)
        if ident is None:
            self.close()
            return False
        if self._conn is not None and ident != self._ident:
            self.close()
        try:
            if self._conn is None:
                self._conn = connect_ro(self.path, timeout=0, isolation_level=None,
                                        check_same_thread=False)           # always used under self._lock
            self._version = self._data_version()
        except sqlite3.Error as exc:
            logger.info("deck library change watch unavailable: %s", exc)
            self.close()
            return False
        self._ident = ident
        return True

    def poll(self) -> bool:
        """True when the library should be read again. Cheap and non-blocking (while the player's own write
        holds the lock, "no change yet": the next poll looks again, after that write was accounted for)."""
        if not self._lock.acquire(blocking=False):
            return False
        try:
            return self._poll()
        finally:
            self._lock.release()

    def _poll(self) -> bool:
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
        with self._lock:
            conn, self._conn = self._conn, None
            self._version = self._ident = None
            if conn is not None:
                try:
                    conn.close()
                except sqlite3.Error:
                    pass

    # ---- the player's own writes (rescan requests) -------------------------------------------------------------
    def own_write_begin(self) -> int | None:
        """Call while holding the write lock of the deck database (after BEGIN IMMEDIATE), before COMMIT; always
        pair with own_write_end(). Takes this watcher's lock (poll() answers "no change yet" meanwhile).
        Returns the data_version when no one else has committed since the baseline - nobody can commit while we
        hold the write lock, so this is exact - else None (a deck change is pending: it must still be seen)."""
        self._lock.acquire()
        try:
            if not self.armed or _file_identity(self.path) != self._ident:
                return None
            v = self._data_version()
            return v if v == self._version else None
        except sqlite3.Error:
            return None

    def own_write_end(self, token: int | None, committed: bool, nobody_else=None) -> None:
        """Releases the lock taken by own_write_begin(). After a commit that began from an unchanged baseline the
        baseline moves past that commit. data_version only says "changed", not how often, so the writer's own
        connection vouches that no one else committed: `nobody_else()` must be True when called AFTER the watcher
        has taken its new reading (a writer connection's data_version does not move for its own commits, only
        for other connections'). Without that proof the baseline stays put and the next poll reloads."""
        try:
            if token is not None and committed and nobody_else is not None and self.armed:
                try:
                    v = self._data_version()
                    if v != token and nobody_else():
                        self._version = v
                except sqlite3.Error:
                    return
        finally:
            self._lock.release()

    def _data_version(self) -> int:
        # fetchall: the statement runs to completion, so no read transaction stays open
        return int(self._conn.execute("PRAGMA data_version").fetchall()[0][0])
