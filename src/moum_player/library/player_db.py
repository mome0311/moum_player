"""moum player's own database: <MOUM_PLAYER_APP_DATA_DIR>/player.db (docs/UI_U0_PLAN.md section 4).

What it holds (none of it is in moum deck's database, and nothing here ever touches that one):
  * per song, keyed by the normalised file path (`path_key`, the same rule as deck's
    sources._norm), so the data survives a missing or replaced deck database: the purchase
    source, tag overrides from Edit properties (title / artist / album artist / album / genre /
    track # / year), a replacement cover, and "removed from the library";
  * replacement covers: the image files live in <app data>/artwork/<sha256>.<ext>;
  * play state (play count, last played, resume position) and the session (key / value);
  * (version 2, P2 import) the player's OWN songs - imported with Add folder / files / iTunes, kept
    where they are or copied into the music folder - with the tags read from the files (`library`),
    the music folders added to moum player (`folders`), and the folders still to be registered as
    moum deck library sources because deck's database was busy (`deck_pending`).

Display rule: the player's value wins where it is set (not NULL); otherwise deck's value shows.
A text override of '' means "empty on purpose"; for the numbers that is 0.

Robustness:
  * WAL, synchronous=NORMAL, foreign keys, busy timeout 2 s;
  * schema version in PRAGMA user_version, migrated step by step (each step one transaction);
  * a file from a NEWER moum player is opened read-only (query_only): shown, never written;
    unknown tables / columns are ignored;
  * a damaged file is renamed to player.db.broken-<time> (with its -wal / -shm) and a new one
    is created (`recovered_from` says so, the UI tells the user);
  * a file held by another process: the session works on an in-memory database (`unavailable`)
    and nothing is saved.
"""
from __future__ import annotations

import hashlib
import logging
import os
import sqlite3
import time
from dataclasses import dataclass, fields
from pathlib import Path

logger = logging.getLogger(__name__)

SCHEMA_VERSION = 2
SOURCES = ("bandcamp", "beatport", "itunes", "cd", "other")
SOURCE_NAMES = {"bandcamp": "Bandcamp", "beatport": "Beatport", "itunes": "iTunes Store", "cd": "CD", "other": "Other"}
TEXT_FIELDS = ("title", "artist", "album_artist", "album", "genre")
INT_FIELDS = ("track_no", "year")
TAG_FIELDS = TEXT_FIELDS + INT_FIELDS

_MIGRATIONS: dict[int, str] = {
    1: """
CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT
);
CREATE TABLE IF NOT EXISTS artwork (
    id          INTEGER PRIMARY KEY,
    sha256      TEXT UNIQUE NOT NULL,
    file        TEXT NOT NULL,
    width       INTEGER,
    height      INTEGER,
    created_at  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS tracks (
    path_key      TEXT PRIMARY KEY,
    path          TEXT NOT NULL,
    source        TEXT CHECK (source IN ('bandcamp','beatport','itunes','cd','other')),
    title         TEXT,
    artist        TEXT,
    album_artist  TEXT,
    album         TEXT,
    genre         TEXT,
    track_no      INTEGER,
    year          INTEGER,
    artwork_id    INTEGER REFERENCES artwork(id) ON DELETE SET NULL,
    removed       INTEGER NOT NULL DEFAULT 0,
    updated_at    TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_tracks_source ON tracks(source) WHERE source IS NOT NULL;
CREATE TABLE IF NOT EXISTS play_state (
    path_key        TEXT PRIMARY KEY,
    resume_pos      REAL,
    play_count      INTEGER NOT NULL DEFAULT 0,
    last_played_at  TEXT
);
CREATE TABLE IF NOT EXISTS session (
    key   TEXT PRIMARY KEY,
    value TEXT
);
""",
    # P2 import: the player's own songs, the music folders added to it, deck registrations to retry
    2: """
CREATE TABLE IF NOT EXISTS library (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    path_key      TEXT UNIQUE NOT NULL,
    path          TEXT NOT NULL,
    title         TEXT NOT NULL DEFAULT '',
    artist        TEXT NOT NULL DEFAULT '',
    album         TEXT NOT NULL DEFAULT '',
    album_artist  TEXT NOT NULL DEFAULT '',
    genre         TEXT NOT NULL DEFAULT '',
    year          INTEGER,
    track_number  INTEGER,
    disc_number   INTEGER,
    duration      REAL NOT NULL DEFAULT 0,
    file_format   TEXT NOT NULL DEFAULT '',
    size          INTEGER,
    mtime         REAL,
    origin        TEXT,
    mode          TEXT NOT NULL DEFAULT 'link',
    missing       INTEGER NOT NULL DEFAULT 0,
    added_at      TEXT NOT NULL,
    scanned_at    TEXT
);
CREATE TABLE IF NOT EXISTS folders (
    path_key  TEXT PRIMARY KEY,
    path      TEXT NOT NULL,
    kind      TEXT NOT NULL DEFAULT 'link',
    added_at  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS deck_pending (
    path_key    TEXT PRIMARY KEY,
    path        TEXT NOT NULL,
    reason      TEXT NOT NULL DEFAULT '',
    attempts    INTEGER NOT NULL DEFAULT 0,
    last_try    TEXT,
    created_at  TEXT NOT NULL
);
""",
}


class PlayerDBError(Exception):
    """A write that could not be done (read-only / unavailable database, disk error)."""


def path_key(path: str) -> str:
    """normcase(normpath(absolute path)) - deck's sources._norm rule."""
    p = str(path)
    if not os.path.isabs(p):
        p = os.path.abspath(p)
    return os.path.normcase(os.path.normpath(p))


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S")


@dataclass
class Override:
    """One song's row. None = not set (deck's value shows)."""
    path: str
    source: str | None = None
    title: str | None = None
    artist: str | None = None
    album_artist: str | None = None
    album: str | None = None
    genre: str | None = None
    track_no: int | None = None
    year: int | None = None
    artwork_id: int | None = None
    removed: bool = False

    def is_empty(self) -> bool:
        return (not self.removed and self.source is None and self.artwork_id is None
                and all(getattr(self, f) is None for f in TAG_FIELDS))

    def copy(self) -> "Override":
        return Override(**{f.name: getattr(self, f.name) for f in fields(self)})


@dataclass
class LibRow:
    """One song of the player's own library (table `library`): the file's own tags, as read."""
    path: str
    title: str = ""
    artist: str = ""
    album: str = ""
    album_artist: str = ""
    genre: str = ""
    year: int | None = None
    track_number: int | None = None
    disc_number: int | None = None
    duration: float = 0.0
    file_format: str = ""
    size: int | None = None
    mtime: float | None = None
    origin: str | None = None        # copied: the file it was copied from
    mode: str = "link"               # link (kept where it is) | copy | itunes
    missing: bool = False            # the last Rescan did not find the file
    added_at: str = ""
    scanned_at: str | None = None
    id: int | None = None

    @property
    def key(self) -> str:
        return path_key(self.path)


_LIB_COLS = ("path", "title", "artist", "album", "album_artist", "genre", "year", "track_number", "disc_number",
             "duration", "file_format", "size", "mtime", "origin", "mode", "missing", "added_at", "scanned_at")


class PlayerDB:
    def __init__(self, path: str | Path | None = None):
        if path is None:
            from .. import paths

            path = paths.app_data_dir() / "player.db"
        self.path = Path(path)
        self.art_dir = self.path.parent / "artwork"
        self.read_only = False              # written by a newer moum player
        self.unavailable = ""               # could not be opened (in use / no disk): in-memory session
        self.recovered_from: Path | None = None
        self.conn: sqlite3.Connection | None = None
        self._open()

    # ---- opening ----------------------------------------------------------------------------------------
    def _connect(self, target) -> sqlite3.Connection:
        conn = sqlite3.connect(target, timeout=2.0, isolation_level=None)
        conn.execute("PRAGMA busy_timeout=2000")
        return conn

    def _open(self) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.conn = self._connect(str(self.path))
            self._prepare()
            return
        except sqlite3.OperationalError as exc:
            msg = str(exc).lower()
            if "locked" in msg or "busy" in msg or "unable to open" in msg or "readonly" in msg:
                self._fallback(str(exc))
                return
            self._recover(exc)
        except (sqlite3.DatabaseError, _Damaged) as exc:
            self._recover(exc)
        except OSError as exc:
            self._fallback(str(exc))

    def _prepare(self) -> None:
        c = self.conn
        ver = int(c.execute("PRAGMA user_version").fetchone()[0])
        if ver > SCHEMA_VERSION:
            self.read_only = True
            c.execute("PRAGMA query_only=ON")
            logger.info("player.db is version %s (this app: %s): read-only", ver, SCHEMA_VERSION)
            return
        res = c.execute("PRAGMA quick_check").fetchone()
        if not res or res[0] != "ok":
            raise _Damaged(f"quick_check: {res[0] if res else '?'}")
        mode = c.execute("PRAGMA journal_mode=WAL").fetchone()[0]
        if str(mode).lower() != "wal":
            logger.info("player.db journal mode stays %s", mode)
        c.execute("PRAGMA synchronous=NORMAL")
        c.execute("PRAGMA foreign_keys=ON")
        for v in range(ver + 1, SCHEMA_VERSION + 1):
            c.execute("BEGIN IMMEDIATE")
            try:
                for stmt in _MIGRATIONS[v].split(";"):
                    if stmt.strip():
                        c.execute(stmt)
                c.execute(f"PRAGMA user_version={v}")
                c.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('schema_' || ?, ?)", (str(v), _now()))
                c.execute("COMMIT")
            except Exception:
                c.execute("ROLLBACK")
                raise
        self._set_meta()

    def _set_meta(self) -> None:
        try:
            from .. import __version__ as ver
        except ImportError:  # pragma: no cover
            ver = "?"
        c = self.conn
        if c.execute("SELECT 1 FROM meta WHERE key='created_by'").fetchone() is None:
            c.execute("INSERT INTO meta (key, value) VALUES ('created_by', ?)", (f"moum player {ver}",))
        c.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('last_opened_by', ?)", (f"moum player {ver}",))

    def _recover(self, exc: Exception) -> None:
        """Damaged file: keep it aside (never delete user data) and start a new one."""
        logger.warning("player.db is damaged (%s); starting a new one", exc)
        self._close_conn()
        stamp = time.strftime("%Y%m%d-%H%M%S")
        target = self.path.with_name(f"{self.path.name}.broken-{stamp}")
        n = 1
        while target.exists():
            n += 1
            target = self.path.with_name(f"{self.path.name}.broken-{stamp}-{n}")
        try:
            os.replace(self.path, target)
            for suffix in ("-wal", "-shm"):
                side = self.path.with_name(self.path.name + suffix)
                if side.exists():
                    os.replace(side, target.with_name(target.name + suffix))
        except OSError as err:
            self._fallback(f"damaged and cannot be moved aside: {err}")
            return
        self.recovered_from = target
        try:
            self.conn = self._connect(str(self.path))
            self._prepare()
        except (sqlite3.Error, _Damaged, OSError) as err:
            self._fallback(str(err))

    def _fallback(self, why: str) -> None:
        logger.warning("player.db unavailable (%s): edits are kept for this session only", why)
        self._close_conn()
        self.unavailable = why or "unavailable"
        self.conn = self._connect(":memory:")
        for v in range(1, SCHEMA_VERSION + 1):
            for stmt in _MIGRATIONS[v].split(";"):
                if stmt.strip():
                    self.conn.execute(stmt)

    def _close_conn(self) -> None:
        if self.conn is not None:
            try:
                self.conn.close()
            except sqlite3.Error:
                pass
        self.conn = None

    def close(self) -> None:
        self._close_conn()

    @property
    def writable(self) -> bool:
        return not self.read_only and self.conn is not None

    def _check_writable(self) -> None:
        if not self.writable:
            raise PlayerDBError("player.db was written by a newer moum player and is read-only")

    def _columns(self, table: str) -> set[str]:
        return {r[1] for r in self.conn.execute(f"PRAGMA table_info({table})")}

    # ---- songs ---------------------------------------------------------------------------------------------
    def load_overrides(self) -> dict[str, Override]:
        """All song rows, by path_key. Unknown columns (newer schema) are ignored."""
        if self.conn is None:
            return {}
        cols = self._columns("tracks")
        want = [f.name for f in fields(Override) if f.name in cols] + ["path_key"]
        if "path_key" not in cols or "path" not in cols:
            return {}
        out: dict[str, Override] = {}
        for row in self.conn.execute(f"SELECT {', '.join(want)} FROM tracks"):
            d = dict(zip(want, row))
            key = d.pop("path_key")
            src = d.get("source")
            if src not in SOURCES:
                d["source"] = None
            for k in INT_FIELDS + ("artwork_id",):
                if d.get(k) is not None and not isinstance(d[k], int):
                    try:
                        d[k] = int(d[k])
                    except (TypeError, ValueError):
                        d[k] = None
            for k in TEXT_FIELDS:
                if d.get(k) is not None and not isinstance(d[k], str):
                    d[k] = str(d[k])
            d["removed"] = bool(d.get("removed") or 0)
            out[key] = Override(**d)
        return out

    def save_overrides(self, rows: list[Override]) -> None:
        """Write (or delete, when empty) the given songs' rows in ONE transaction."""
        self._check_writable()
        c = self.conn
        now = _now()
        try:
            c.execute("BEGIN IMMEDIATE")
            for o in rows:
                key = path_key(o.path)
                if o.source is not None and o.source not in SOURCES:
                    raise PlayerDBError(f"unknown source {o.source!r}")
                if o.is_empty():
                    c.execute("DELETE FROM tracks WHERE path_key=?", (key,))
                    continue
                c.execute(
                    "INSERT INTO tracks (path_key, path, source, title, artist, album_artist, album, genre, track_no, "
                    "year, artwork_id, removed, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?) "
                    "ON CONFLICT(path_key) DO UPDATE SET path=excluded.path, source=excluded.source, "
                    "title=excluded.title, artist=excluded.artist, album_artist=excluded.album_artist, "
                    "album=excluded.album, genre=excluded.genre, track_no=excluded.track_no, year=excluded.year, "
                    "artwork_id=excluded.artwork_id, removed=excluded.removed, updated_at=excluded.updated_at",
                    (key, str(o.path), o.source, o.title, o.artist, o.album_artist, o.album, o.genre, o.track_no,
                     o.year, o.artwork_id, 1 if o.removed else 0, now))
            c.execute("COMMIT")
        except Exception as exc:
            try:
                c.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            if isinstance(exc, PlayerDBError):
                raise
            raise PlayerDBError(str(exc)) from exc

    # ---- replacement covers ------------------------------------------------------------------------------
    def add_artwork(self, data: bytes, width: int | None = None, height: int | None = None) -> int:
        """Store an image (kept as given, in <app data>/artwork/<sha256>.<ext>); returns its id."""
        self._check_writable()
        sha = hashlib.sha256(data).hexdigest()
        row = self.conn.execute("SELECT id, file FROM artwork WHERE sha256=?", (sha,)).fetchone()
        ext = "png" if data[:8] == b"\x89PNG\r\n\x1a\n" else "jpg"
        name = f"{sha}.{ext}"
        try:
            self.art_dir.mkdir(parents=True, exist_ok=True)
            target = self.art_dir / name
            if not target.exists():
                tmp = target.with_suffix(".tmp")
                tmp.write_bytes(data)
                os.replace(tmp, target)
        except OSError as exc:
            raise PlayerDBError(f"the cover could not be stored: {exc}") from exc
        if row is not None:
            return int(row[0])
        try:
            cur = self.conn.execute("INSERT INTO artwork (sha256, file, width, height, created_at) VALUES (?,?,?,?,?)",
                                    (sha, name, width, height, _now()))
        except sqlite3.Error as exc:
            raise PlayerDBError(str(exc)) from exc
        return int(cur.lastrowid)

    def artwork_files(self) -> dict[int, str]:
        """id -> absolute image path (only files that exist)."""
        if self.conn is None:
            return {}
        out = {}
        try:
            rows = self.conn.execute("SELECT id, file FROM artwork").fetchall()
        except sqlite3.Error:
            return {}
        for aid, name in rows:
            p = self.art_dir / str(name)
            if p.is_file():
                out[int(aid)] = str(p)
        return out

    # ---- play state / session ------------------------------------------------------------------------------
    def record_play(self, path: str) -> None:
        if not self.writable:
            return
        try:
            self.conn.execute(
                "INSERT INTO play_state (path_key, play_count, last_played_at) VALUES (?, 1, ?) "
                "ON CONFLICT(path_key) DO UPDATE SET play_count=play_count+1, last_played_at=excluded.last_played_at",
                (path_key(path), _now()))
        except sqlite3.Error:
            logger.debug("record_play failed", exc_info=True)

    def save_resume(self, path: str, pos: float | None) -> None:
        if not self.writable:
            return
        try:
            self.conn.execute(
                "INSERT INTO play_state (path_key, resume_pos) VALUES (?, ?) "
                "ON CONFLICT(path_key) DO UPDATE SET resume_pos=excluded.resume_pos", (path_key(path), pos))
        except sqlite3.Error:
            logger.debug("save_resume failed", exc_info=True)

    def play_state(self, path: str) -> tuple[float | None, int, str | None]:
        if self.conn is None:
            return None, 0, None
        row = self.conn.execute("SELECT resume_pos, play_count, last_played_at FROM play_state WHERE path_key=?",
                                (path_key(path),)).fetchone()
        return (row[0], int(row[1] or 0), row[2]) if row else (None, 0, None)

    def set_session(self, values: dict[str, str]) -> None:
        if not self.writable:
            return
        try:
            self.conn.execute("BEGIN IMMEDIATE")
            for k, v in values.items():
                self.conn.execute("INSERT OR REPLACE INTO session (key, value) VALUES (?, ?)", (k, v))
            self.conn.execute("COMMIT")
        except sqlite3.Error:
            try:
                self.conn.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            logger.debug("set_session failed", exc_info=True)

    def session(self, key: str) -> str | None:
        if self.conn is None:
            return None
        row = self.conn.execute("SELECT value FROM session WHERE key=?", (key,)).fetchone()
        return row[0] if row else None

    # ---- the player's own songs (version 2) ----------------------------------------------------------------
    def _has(self, table: str) -> bool:
        return self.conn is not None and bool(self._columns(table))

    def library_rows(self) -> list[LibRow]:
        if not self._has("library"):
            return []
        cols = self._columns("library")
        want = [c for c in _LIB_COLS if c in cols]
        out = []
        for r in self.conn.execute(f"SELECT id, {', '.join(want)} FROM library ORDER BY id"):
            d = dict(zip(want, r[1:]))
            if not isinstance(d.get("path"), str) or not d["path"]:
                continue
            for k in ("title", "artist", "album", "album_artist", "genre", "file_format"):
                d[k] = d.get(k) if isinstance(d.get(k), str) else ""
            d["missing"] = bool(d.get("missing") or 0)
            d["duration"] = float(d.get("duration") or 0.0)
            out.append(LibRow(id=int(r[0]), **d))
        return out

    def add_library(self, rows: list[LibRow]) -> None:
        """Insert or update (same file = same path key) the given songs in ONE transaction; their
        `id` is filled in. Existing songs keep their id and their first added_at."""
        self._check_writable()
        c = self.conn
        now = _now()
        try:
            c.execute("BEGIN IMMEDIATE")
            for r in rows:
                vals = [getattr(r, k) for k in _LIB_COLS]
                vals[_LIB_COLS.index("missing")] = 1 if r.missing else 0
                if not r.added_at:
                    vals[_LIB_COLS.index("added_at")] = now
                rid, added = c.execute(
                    f"INSERT INTO library (path_key, {', '.join(_LIB_COLS)}) VALUES ({', '.join('?' * (len(_LIB_COLS) + 1))}) "
                    "ON CONFLICT(path_key) DO UPDATE SET " +
                    ", ".join(f"{k}=excluded.{k}" for k in _LIB_COLS if k not in ("added_at",)) +
                    " RETURNING id, added_at", (r.key, *vals)).fetchone()
                r.id, r.added_at = int(rid), added
            c.execute("COMMIT")
        except Exception as exc:
            try:
                c.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            raise PlayerDBError(str(exc)) from exc

    def remove_library(self, keys) -> list[LibRow]:
        """Take songs (by path key) out of the player's library; returns the rows removed (Undo).
        The files are not touched."""
        self._check_writable()
        keys = set(keys)
        gone = [r for r in self.library_rows() if r.key in keys]
        try:
            self.conn.execute("BEGIN IMMEDIATE")
            for r in gone:
                self.conn.execute("DELETE FROM library WHERE id=?", (r.id,))
            self.conn.execute("COMMIT")
        except sqlite3.Error as exc:
            try:
                self.conn.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            raise PlayerDBError(str(exc)) from exc
        return gone

    # ---- music folders ---------------------------------------------------------------------------------------
    def folders(self) -> list[tuple[str, str]]:
        """(path, kind) of the music folders added to moum player, oldest first. kind: link | copy."""
        if not self._has("folders"):
            return []
        return [(str(p), str(k)) for p, k in self.conn.execute("SELECT path, kind FROM folders ORDER BY added_at, path")]

    def add_folders(self, items: list[tuple[str, str]]) -> None:
        self._check_writable()
        now = _now()
        try:
            self.conn.execute("BEGIN IMMEDIATE")
            for p, kind in items:
                self.conn.execute("INSERT OR IGNORE INTO folders (path_key, path, kind, added_at) VALUES (?,?,?,?)",
                                  (path_key(p), str(p), kind, now))
            self.conn.execute("COMMIT")
        except sqlite3.Error as exc:
            try:
                self.conn.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            raise PlayerDBError(str(exc)) from exc

    def remove_folder(self, path: str) -> None:
        self._check_writable()
        try:
            self.conn.execute("DELETE FROM folders WHERE path_key=?", (path_key(path),))
        except sqlite3.Error as exc:
            raise PlayerDBError(str(exc)) from exc

    # ---- moum deck registrations still to do (deck's database was busy) ------------------------------------
    def deck_pending(self) -> list[str]:
        if not self._has("deck_pending"):
            return []
        return [str(r[0]) for r in self.conn.execute("SELECT path FROM deck_pending ORDER BY created_at, path")]

    def add_deck_pending(self, paths, reason: str) -> None:
        if not self.writable:
            return
        now = _now()
        try:
            self.conn.execute("BEGIN IMMEDIATE")
            for p in paths:
                self.conn.execute(
                    "INSERT INTO deck_pending (path_key, path, reason, attempts, last_try, created_at) "
                    "VALUES (?,?,?,1,?,?) ON CONFLICT(path_key) DO UPDATE SET reason=excluded.reason, "
                    "attempts=attempts+1, last_try=excluded.last_try", (path_key(p), str(p), reason, now, now))
            self.conn.execute("COMMIT")
        except sqlite3.Error:
            try:
                self.conn.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            logger.debug("add_deck_pending failed", exc_info=True)

    def clear_deck_pending(self, paths) -> None:
        if not self.writable:
            return
        try:
            self.conn.execute("BEGIN IMMEDIATE")
            for p in paths:
                self.conn.execute("DELETE FROM deck_pending WHERE path_key=?", (path_key(p),))
            self.conn.execute("COMMIT")
        except sqlite3.Error:
            try:
                self.conn.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            logger.debug("clear_deck_pending failed", exc_info=True)


class _Damaged(Exception):
    pass
