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
import re
import sqlite3
import time
import uuid
from dataclasses import dataclass, fields
from pathlib import Path

from . import purchase_sources as psrc
from . import source_icons
from .purchase_sources import BUILTIN_SOURCES

logger = logging.getLogger(__name__)

SCHEMA_VERSION = 9
# the built-in purchase sources (the table `sources` holds these plus the user's own, see purchase_sources.py)
SOURCES = tuple(k for k, _n in BUILTIN_SOURCES)
SOURCE_NAMES = dict(BUILTIN_SOURCES)
TEXT_FIELDS = ("title", "artist", "album_artist", "album", "genre")
INT_FIELDS = ("track_no", "year", "disc_number", "disc_total")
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
    # provisional BPM / key of the player's own songs (file tag, own analysis);
    # moum deck's analysed values win where deck has them (the UI decides, see main_window._merged_tracks)
    3: """
ALTER TABLE library ADD COLUMN bpm REAL;
ALTER TABLE library ADD COLUMN musical_key TEXT NOT NULL DEFAULT '';
ALTER TABLE library ADD COLUMN bpm_origin TEXT
""",
    # the date a song was added, set by the player (e.g. carried over from an earlier library tool);
    # wins over moum deck's added_at like the other overrides
    4: """
ALTER TABLE tracks ADD COLUMN added_at TEXT
""",
    # purchase details (date, price + currency) and label / catalog number per song (player only);
    # the player's own songs also keep the file's label / catalog number tags (`library`)
    5: """
ALTER TABLE tracks ADD COLUMN purchase_date TEXT;
ALTER TABLE tracks ADD COLUMN price REAL;
ALTER TABLE tracks ADD COLUMN currency TEXT;
ALTER TABLE tracks ADD COLUMN label TEXT;
ALTER TABLE tracks ADD COLUMN catalog_no TEXT;
ALTER TABLE library ADD COLUMN label TEXT NOT NULL DEFAULT '';
ALTER TABLE library ADD COLUMN catalog_no TEXT NOT NULL DEFAULT ''
""",
    # files the player moved (Find missing files, Organise): the old place -> the new one, until the next
    # "moum deck on this PC" update re-points moum deck's row (library/deck_sync.py, DECK_ANSWER_02 section 4)
    6: """
CREATE TABLE IF NOT EXISTS moves (
    old_key   TEXT PRIMARY KEY,
    old_path  TEXT NOT NULL,
    new_key   TEXT NOT NULL,
    new_path  TEXT NOT NULL,
    moved_at  TEXT NOT NULL
)
""",
    # user-defined purchase sources: `sources` (key, name, order, built-in?, hidden?) seeded with the five
    # built-ins; tracks.source keeps the KEY, so the fixed CHECK list is dropped (tracks is rebuilt)
    7: """
CREATE TABLE IF NOT EXISTS sources (
    key       TEXT PRIMARY KEY,
    name      TEXT NOT NULL,
    position  INTEGER NOT NULL,
    builtin   INTEGER NOT NULL DEFAULT 0,
    hidden    INTEGER NOT NULL DEFAULT 0
);
INSERT OR IGNORE INTO sources (key, name, position, builtin, hidden) VALUES ('bandcamp', 'Bandcamp', 0, 1, 0);
INSERT OR IGNORE INTO sources (key, name, position, builtin, hidden) VALUES ('beatport', 'Beatport', 1, 1, 0);
INSERT OR IGNORE INTO sources (key, name, position, builtin, hidden) VALUES ('itunes', 'iTunes Store', 2, 1, 0);
INSERT OR IGNORE INTO sources (key, name, position, builtin, hidden) VALUES ('cd', 'CD', 3, 1, 0);
INSERT OR IGNORE INTO sources (key, name, position, builtin, hidden) VALUES ('other', 'Other', 4, 1, 0);
DROP TABLE IF EXISTS tracks_v7;
CREATE TABLE tracks_v7 (
    path_key      TEXT PRIMARY KEY,
    path          TEXT NOT NULL,
    source        TEXT,
    title         TEXT,
    artist        TEXT,
    album_artist  TEXT,
    album         TEXT,
    genre         TEXT,
    track_no      INTEGER,
    year          INTEGER,
    artwork_id    INTEGER REFERENCES artwork(id) ON DELETE SET NULL,
    removed       INTEGER NOT NULL DEFAULT 0,
    updated_at    TEXT NOT NULL,
    added_at      TEXT,
    purchase_date TEXT,
    price         REAL,
    currency      TEXT,
    label         TEXT,
    catalog_no    TEXT
);
INSERT INTO tracks_v7 (path_key, path, source, title, artist, album_artist, album, genre, track_no, year,
    artwork_id, removed, updated_at, added_at, purchase_date, price, currency, label, catalog_no)
  SELECT path_key, path, source, title, artist, album_artist, album, genre, track_no, year,
    CASE WHEN artwork_id IN (SELECT id FROM artwork) THEN artwork_id END, removed, updated_at, added_at,
    purchase_date, price, currency, label, catalog_no FROM tracks;
DROP TABLE tracks;
ALTER TABLE tracks_v7 RENAME TO tracks;
CREATE INDEX IF NOT EXISTS idx_tracks_source ON tracks(source) WHERE source IS NOT NULL
""",
    # a purchase source's icon: NULL = the default, a built-in icon name, or "file:<name>" (an image the user
    # picked, copied into <app data>/source_icons/)
    8: """
ALTER TABLE sources ADD COLUMN icon TEXT
""",
    # the disc number and the number of discs of a song (player only; the disc number shows in the album's disc
    # sections and sorts the album, the total is kept for the tags / the "n discs" line)
    9: """
ALTER TABLE tracks ADD COLUMN disc_number INTEGER;
ALTER TABLE tracks ADD COLUMN disc_total INTEGER
""",
}
CURRENCIES = ("JPY", "USD", "EUR", "GBP")
PURCHASE_FIELDS = ("purchase_date", "price", "currency", "label", "catalog_no")


class PlayerDBError(Exception):
    """A write that could not be done (read-only / unavailable database, disk error). `code` (+ `kw`) names the
    expected source errors so the UI can say them in its own language (purchase_sources.error_text)."""

    def __init__(self, msg: str = "", code: str = "", **kw):
        super().__init__(msg)
        self.code, self.kw = code, kw


_PATH_KEYS: dict[str, str] = {}      # absolute path -> key (a library is keyed again on every reload)
_PATH_KEYS_MAX = 400_000


def path_key(path: str) -> str:
    """normcase(normpath(absolute path)) - deck's sources._norm rule. Absolute paths are remembered
    (the same 50,000 paths are keyed at start-up, on every deck reload, by the overrides ...);
    relative ones depend on the working folder, so they are not."""
    p = path if type(path) is str else str(path)
    k = _PATH_KEYS.get(p)
    if k is not None:
        return k
    if not os.path.isabs(p):
        return os.path.normcase(os.path.normpath(os.path.abspath(p)))
    k = os.path.normcase(os.path.normpath(p))
    if len(_PATH_KEYS) >= _PATH_KEYS_MAX:
        _PATH_KEYS.clear()
    _PATH_KEYS[p] = k
    return k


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
    disc_number: int | None = None      # 0 = emptied on purpose
    disc_total: int | None = None
    artwork_id: int | None = None
    removed: bool = False
    added_at: str | None = None
    purchase_date: str | None = None    # ISO date (YYYY-MM-DD)
    price: float | None = None
    currency: str | None = None         # CURRENCIES; None = JPY
    label: str | None = None            # None = the file's tag (own songs) / nothing
    catalog_no: str | None = None

    def is_empty(self) -> bool:
        return (not self.removed and self.source is None and self.artwork_id is None and not self.added_at
                and all(getattr(self, f) is None for f in TAG_FIELDS + PURCHASE_FIELDS))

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
    bpm: float | None = None         # provisional (moum deck's analysed value wins where it has one)
    musical_key: str = ""
    bpm_origin: str | None = None    # tag | analysis
    label: str = ""                  # the file's label / publisher tag
    catalog_no: str = ""             # the file's catalog number tag
    id: int | None = None

    @property
    def key(self) -> str:
        return path_key(self.path)


_LIB_COLS = ("path", "title", "artist", "album", "album_artist", "genre", "year", "track_number", "disc_number",
             "duration", "file_format", "size", "mtime", "origin", "mode", "missing", "added_at", "scanned_at",
             "bpm", "musical_key", "bpm_origin", "label", "catalog_no")
# a Rescan / re-import keeps the BPM / key the song already has (from a tag or the analysis)
_KEEP = {"added_at": None,
         "bpm": "COALESCE(library.bpm, excluded.bpm)",
         "musical_key": "CASE WHEN library.musical_key <> '' THEN library.musical_key ELSE excluded.musical_key END",
         "bpm_origin": "CASE WHEN library.bpm IS NOT NULL OR library.musical_key <> '' THEN library.bpm_origin "
                       "ELSE excluded.bpm_origin END"}


class PlayerDB:
    def __init__(self, path: str | Path | None = None):
        if path is None:
            from .. import paths

            path = paths.app_data_dir() / "player.db"
        self.path = Path(path)
        self.art_dir = self.path.parent / "artwork"
        self.icon_dir = self.path.parent / "source_icons"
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
        except (sqlite3.OperationalError, _MigrationFailed) as exc:
            # in use, read-only, a disk I/O error (OneDrive, antivirus, a network drive), a full disk, a
            # migration that did not go through: none of these says the file is damaged. Work in memory for
            # this session and leave the file alone (the next start tries again).
            self._fallback(str(exc))
        except (sqlite3.DatabaseError, _Damaged) as exc:        # "malformed", "not a database", quick_check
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
            self._load_sources()
            return
        checked = self._quick_check_due()
        if checked:
            res = c.execute("PRAGMA quick_check").fetchone()
            if not res or res[0] != "ok":
                raise _Damaged(f"quick_check: {res[0] if res else '?'}")
        mode = c.execute("PRAGMA journal_mode=WAL").fetchone()[0]
        if str(mode).lower() != "wal":
            logger.info("player.db journal mode stays %s", mode)
        c.execute("PRAGMA synchronous=NORMAL")
        c.execute("PRAGMA foreign_keys=ON")
        for v in range(ver + 1, SCHEMA_VERSION + 1):
            c.execute("PRAGMA foreign_keys=OFF")          # a table rebuild (7) must not trip over old dangling ids
            c.execute("BEGIN IMMEDIATE")
            try:
                for stmt in _MIGRATIONS[v].split(";"):
                    if stmt.strip() and not self._already(c, v, stmt):                       # re-run safe
                        c.execute(stmt)
                c.execute(f"PRAGMA user_version={v}")
                c.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('schema_' || ?, ?)", (str(v), _now()))
                c.execute("COMMIT")
            except Exception as exc:
                c.execute("ROLLBACK")
                raise _MigrationFailed(f"update to version {v}: {exc}") from exc
            finally:
                c.execute("PRAGMA foreign_keys=ON")
        self._set_meta()
        if checked:
            c.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('quick_check_at', ?)", (str(int(time.time())),))
        self._load_sources()

    QUICK_CHECK_ALWAYS_BYTES = 32 * 1024 * 1024      # a small library is checked at every start (a few ms)
    QUICK_CHECK_EVERY = 7 * 24 * 3600                # a big one once a week: the check reads the whole file

    def _quick_check_due(self) -> bool:
        """Review B19: PRAGMA quick_check reads the whole file, which slowed the start of a big library."""
        try:
            if self.path.stat().st_size < self.QUICK_CHECK_ALWAYS_BYTES:
                return True
            row = self.conn.execute("SELECT value FROM meta WHERE key='quick_check_at'").fetchone()
            return row is None or time.time() - int(row[0]) >= self.QUICK_CHECK_EVERY
        except (OSError, sqlite3.Error, TypeError, ValueError):
            return True

    @classmethod
    def _already(cls, c, v: int, stmt: str) -> bool:
        """A column-adding step whose column is already there (a half-migrated or hand-edited file)."""
        m = re.match(r"\s*ALTER TABLE (\w+) ADD COLUMN (\w+)", stmt)
        return bool(m) and cls._has_column(c, m[1], m[2])

    @staticmethod
    def _has_column(c, table: str, column: str) -> bool:
        return any(r[1] == column for r in c.execute(f"PRAGMA table_info({table})"))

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
        except (sqlite3.Error, _Damaged, _MigrationFailed, OSError) as err:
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
        self._load_sources()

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
            if src is not None and not psrc.is_known(src):
                d["source"] = psrc.FALLBACK_KEY           # a key this version does not know: shown as "Other"
            for k in INT_FIELDS + ("artwork_id",):
                if d.get(k) is not None and not isinstance(d[k], int):
                    try:
                        d[k] = int(d[k])
                    except (TypeError, ValueError):
                        d[k] = None
            for k in TEXT_FIELDS + ("added_at", "purchase_date", "currency", "label", "catalog_no"):
                if d.get(k) is not None and not isinstance(d[k], str):
                    d[k] = str(d[k])
            if d.get("price") is not None:
                try:
                    d["price"] = float(d["price"])
                except (TypeError, ValueError):
                    d["price"] = None
            if d.get("currency") is not None and d["currency"] not in CURRENCIES:
                d["currency"] = None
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
                if o.source is not None and not psrc.is_known(o.source):
                    raise PlayerDBError(f"unknown source {o.source!r}", "unknown")
                if o.is_empty():
                    c.execute("DELETE FROM tracks WHERE path_key=?", (key,))
                    continue
                c.execute(
                    "INSERT INTO tracks (path_key, path, source, title, artist, album_artist, album, genre, track_no, "
                    "year, artwork_id, removed, added_at, purchase_date, price, currency, label, catalog_no, "
                    "disc_number, disc_total, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) "
                    "ON CONFLICT(path_key) DO UPDATE SET path=excluded.path, source=excluded.source, "
                    "title=excluded.title, artist=excluded.artist, album_artist=excluded.album_artist, "
                    "album=excluded.album, genre=excluded.genre, track_no=excluded.track_no, year=excluded.year, "
                    "artwork_id=excluded.artwork_id, removed=excluded.removed, added_at=excluded.added_at, "
                    "purchase_date=excluded.purchase_date, price=excluded.price, currency=excluded.currency, "
                    "label=excluded.label, catalog_no=excluded.catalog_no, disc_number=excluded.disc_number, "
                    "disc_total=excluded.disc_total, updated_at=excluded.updated_at",
                    (key, str(o.path), o.source, o.title, o.artist, o.album_artist, o.album, o.genre, o.track_no,
                     o.year, o.artwork_id, 1 if o.removed else 0, o.added_at or None, o.purchase_date or None,
                     o.price, o.currency if o.currency in CURRENCIES else None, o.label, o.catalog_no,
                     o.disc_number, o.disc_total, now))
            c.execute("COMMIT")
        except Exception as exc:
            try:
                c.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            if isinstance(exc, PlayerDBError):
                raise
            raise PlayerDBError(str(exc)) from exc

    # ---- purchase sources -----------------------------------------------------------------------------------
    def _load_sources(self) -> list[psrc.Source]:
        """Read the `sources` table into the shared registry (purchase_sources) and return it."""
        rows: list[psrc.Source] = []
        if self.conn is not None and self._has("sources"):
            try:
                for k, n, pos, b, h, ic in self.conn.execute(
                        "SELECT key, name, position, builtin, hidden, icon FROM sources ORDER BY position, key"):
                    ic = str(ic or "")
                    rows.append(psrc.Source(str(k), str(n), int(pos or 0), bool(b), bool(h),
                                            ic if psrc.valid_icon_value(ic) else ""))
            except sqlite3.Error:
                rows = []
        psrc.set_sources(rows)
        psrc.set_icon_dir(self.icon_dir)
        return psrc.all_sources()

    def list_sources(self) -> list[psrc.Source]:
        return self._load_sources()

    @staticmethod
    def _clean_source_name(name: str) -> str:
        n = " ".join(str(name or "").split())
        if not n:
            raise PlayerDBError("the source needs a name", "empty")
        if len(n) > psrc.MAX_NAME:
            raise PlayerDBError(f"the name is longer than {psrc.MAX_NAME} characters", "too_long", n=psrc.MAX_NAME)
        return n

    def _source_txn(self, fn):
        """Run fn(conn) in one transaction, then refresh the registry; PlayerDBError / sqlite errors roll back."""
        self._check_writable()
        c = self.conn
        try:
            c.execute("BEGIN IMMEDIATE")
            res = fn(c)
            c.execute("COMMIT")
        except Exception as exc:
            try:
                c.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            if isinstance(exc, PlayerDBError):
                raise
            raise PlayerDBError(str(exc)) from exc
        self._load_sources()
        return res

    def _name_taken(self, c, name: str, except_key: str = "") -> bool:
        low = name.casefold()
        for k, n, b in c.execute("SELECT key, name, builtin FROM sources"):
            if k != except_key and low in psrc.name_variants(str(k), str(n), bool(b)):
                return True
        return False

    def add_source(self, name: str) -> str:
        """A new purchase source (last in the list); returns its stable key. A name already in use is refused."""
        name = self._clean_source_name(name)

        def run(c):
            if self._name_taken(c, name):
                raise PlayerDBError(f"there is already a source named {name!r}", "duplicate", name=name)
            key = "u_" + uuid.uuid4().hex[:10]
            pos = int(c.execute("SELECT COALESCE(MAX(position), -1) + 1 FROM sources").fetchone()[0])
            c.execute("INSERT INTO sources (key, name, position, builtin, hidden) VALUES (?,?,?,0,0)", (key, name, pos))
            return key
        return self._source_txn(run)

    def rename_source(self, key: str, name: str) -> None:
        """Rename a custom source (built-in names are translated, so they stay). Song rows are not touched."""
        name = self._clean_source_name(name)

        def run(c):
            row = c.execute("SELECT builtin FROM sources WHERE key=?", (key,)).fetchone()
            if row is None:
                raise PlayerDBError("unknown source", "unknown")
            if row[0]:
                raise PlayerDBError("a built-in source cannot be renamed", "builtin")
            if self._name_taken(c, name, key):
                raise PlayerDBError(f"there is already a source named {name!r}", "duplicate", name=name)
            c.execute("UPDATE sources SET name=? WHERE key=?", (name, key))
        self._source_txn(run)

    def move_source(self, key: str, delta: int) -> None:
        """Move a source up (-1) or down (+1) in the list (every source, hidden ones too)."""
        def run(c):
            keys = [r[0] for r in c.execute("SELECT key FROM sources ORDER BY position, key")]
            if key not in keys:
                raise PlayerDBError("unknown source", "unknown")
            i = keys.index(key)
            j = max(0, min(len(keys) - 1, i + (1 if delta > 0 else -1)))
            keys.insert(j, keys.pop(i))
            c.executemany("UPDATE sources SET position=? WHERE key=?", [(n, k) for n, k in enumerate(keys)])
        self._source_txn(run)

    def reorder_sources(self, keys: list[str]) -> None:
        """Set the whole order (keys not listed keep their relative order after the listed ones)."""
        def run(c):
            have = [r[0] for r in c.execute("SELECT key FROM sources ORDER BY position, key")]
            order = [k for k in keys if k in have]
            order += [k for k in have if k not in order]
            c.executemany("UPDATE sources SET position=? WHERE key=?", [(n, k) for n, k in enumerate(order)])
        self._source_txn(run)

    def set_source_hidden(self, key: str, hidden: bool) -> None:
        """Hide a source from the sidebar and the Source chips (its songs keep it)."""
        def run(c):
            if c.execute("UPDATE sources SET hidden=? WHERE key=?", (1 if hidden else 0, key)).rowcount == 0:
                raise PlayerDBError("unknown source", "unknown")
        self._source_txn(run)

    def set_source_icon(self, key: str, icon: str | None) -> None:
        """Choose the icon of a source: a built-in icon name, a stored image ("file:<name>", see
        set_source_icon_image) or None / "" for the default. A replaced image's copied file is deleted."""
        icon = icon or ""
        if not psrc.valid_icon_value(icon):
            raise PlayerDBError("unknown icon", "icon_bad")
        if icon.startswith(psrc.FILE_PREFIX) and not (self.icon_dir / icon[len(psrc.FILE_PREFIX):]).is_file():
            raise PlayerDBError("the image is not stored", "icon_bad")
        old: list[str] = []

        def run(c):
            row = c.execute("SELECT icon FROM sources WHERE key=?", (key,)).fetchone()
            if row is None:
                raise PlayerDBError("unknown source", "unknown")
            old.append(row[0] or "")
            c.execute("UPDATE sources SET icon=? WHERE key=?", (icon or None, key))
        self._source_txn(run)
        if old and old[0] != icon:
            self._drop_icon_file(old[0])

    def set_source_icon_image(self, key: str, path) -> str:
        """Use the image file `path` (PNG / JPEG / SVG / ICO, up to 2 MB) as the source's icon: it is copied into
        the player's own folder. Returns the icon value. PlayerDBError (icon_type / icon_big / icon_bad)."""
        self._check_writable()
        if self.unavailable:                         # a memory-only session: a copied file would be left behind
            raise PlayerDBError("player.db is not available")
        if self.conn.execute("SELECT 1 FROM sources WHERE key=?", (key,)).fetchone() is None:
            raise PlayerDBError("unknown source", "unknown")
        try:
            data, ext = source_icons.read_icon_image(path)
            value = source_icons.store_icon(self.icon_dir, data, ext)
        except source_icons.IconError as exc:
            kw = {"n": source_icons.MAX_MB} if exc.code == "icon_big" else {}
            raise PlayerDBError(str(exc), exc.code, **kw) from exc
        try:
            self.set_source_icon(key, value)
        except PlayerDBError:
            if not self._icon_used(value):
                self._drop_icon_file(value)
            raise
        return value

    def _icon_used(self, value: str) -> bool:
        if self.conn is None:
            return False
        try:
            return self.conn.execute("SELECT 1 FROM sources WHERE icon=?", (value,)).fetchone() is not None
        except sqlite3.Error:
            return True          # unsure: keep the file

    def _drop_icon_file(self, value: str) -> None:
        """Delete a copied image when no source uses it any more."""
        if value and value.startswith(psrc.FILE_PREFIX) and not self._icon_used(value):
            source_icons.delete_icon_file(self.icon_dir, value)

    def source_usage(self, key: str) -> int:
        """How many songs have this source."""
        if self.conn is None or not self._has("tracks"):
            return 0
        return int(self.conn.execute("SELECT COUNT(*) FROM tracks WHERE source=?", (key,)).fetchone()[0])

    def delete_source(self, key: str, move_to: str | None = None) -> int:
        """Delete a CUSTOM source; its songs go to `move_to` (another source key) or to no source (None) in the
        same transaction. Returns the number of songs moved. The source's copied icon image goes with it."""
        gone_icon: list[str] = []

        def run(c):
            row = c.execute("SELECT builtin, icon FROM sources WHERE key=?", (key,)).fetchone()
            if row is None:
                raise PlayerDBError("unknown source", "unknown")
            if row[0]:
                raise PlayerDBError("a built-in source cannot be deleted (hide it instead)", "builtin")
            gone_icon.append(row[1] or "")
            if move_to is not None:
                if move_to == key or c.execute("SELECT 1 FROM sources WHERE key=?", (move_to,)).fetchone() is None:
                    raise PlayerDBError("unknown target source", "unknown")
            n = c.execute("UPDATE tracks SET source=?, updated_at=? WHERE source=?", (move_to, _now(), key)).rowcount
            c.execute("DELETE FROM sources WHERE key=?", (key,))
            # a row that only held the deleted source is now empty: drop it like save_overrides does
            c.execute("DELETE FROM tracks WHERE source IS NULL AND removed=0 AND artwork_id IS NULL "
                      "AND COALESCE(added_at,'')='' AND title IS NULL AND artist IS NULL AND album_artist IS NULL "
                      "AND album IS NULL AND genre IS NULL AND track_no IS NULL AND year IS NULL "
                      "AND purchase_date IS NULL AND price IS NULL AND currency IS NULL AND label IS NULL "
                      "AND catalog_no IS NULL AND disc_number IS NULL AND disc_total IS NULL")
            return n
        n = self._source_txn(run)
        for v in gone_icon:
            self._drop_icon_file(v)
        return n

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

    def library_rows(self, keys=None) -> list[LibRow]:
        """All songs of the player's own library, or only those whose path key is in `keys`."""
        if not self._has("library"):
            return []
        cols = self._columns("library")
        want = [c for c in _LIB_COLS if c in cols]
        out = []
        sql = f"SELECT id, {', '.join(want)} FROM library"
        if keys is None or "path_key" not in cols:
            rows = self.conn.execute(sql + " ORDER BY id")
        else:
            keys = list(dict.fromkeys(keys))
            rows = []
            for i in range(0, len(keys), 500):
                part = keys[i:i + 500]
                rows += self.conn.execute(f"{sql} WHERE path_key IN ({', '.join('?' * len(part))})", part).fetchall()
            rows.sort(key=lambda r: r[0])
        for r in rows:
            d = dict(zip(want, r[1:]))
            if not isinstance(d.get("path"), str) or not d["path"]:
                continue
            for k in ("title", "artist", "album", "album_artist", "genre", "file_format", "musical_key", "label",
                      "catalog_no"):
                if k in d or k in ("title", "artist", "album", "album_artist", "genre", "file_format", "musical_key"):
                    d[k] = d.get(k) if isinstance(d.get(k), str) else ""
            b = d.get("bpm")
            d["bpm"] = float(b) if isinstance(b, (int, float)) and b > 0 else None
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
                    ", ".join(f"{k}={_KEEP.get(k) or 'excluded.' + k}" for k in _LIB_COLS if k != "added_at") +
                    " RETURNING id, added_at", (r.key, *vals)).fetchone()
                r.id, r.added_at = int(rid), added
            c.execute("COMMIT")
        except Exception as exc:
            try:
                c.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            raise PlayerDBError(str(exc)) from exc

    def update_library(self, rows: list[LibRow]) -> int:
        """Rescan's results: update only the songs that are still in the library at the same place (same id
        and path key). A song removed, moved or converted while the rescan ran is left as it is now, so it
        does not come back or reappear at its old path (review A5). ONE transaction; returns songs updated."""
        self._check_writable()
        c = self.conn
        cols = [k for k in _LIB_COLS if k not in ("path", "added_at")]
        # the BPM / key the song already has are kept, as in add_library (the right-hand sides see the old row)
        sets = ", ".join(f"{k}=" + ((_KEEP.get(k) or "?").replace("library.", "").replace(f"excluded.{k}", "?"))
                         for k in cols)
        n = 0
        try:
            c.execute("BEGIN IMMEDIATE")
            for r in rows:
                if r.id is None:
                    continue
                vals = [(1 if r.missing else 0) if k == "missing" else getattr(r, k) for k in cols]
                n += c.execute(f"UPDATE library SET {sets} WHERE id=? AND path_key=?", (*vals, r.id, r.key)).rowcount
            c.execute("COMMIT")
        except Exception as exc:
            try:
                c.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            raise PlayerDBError(str(exc)) from exc
        return n

    def relocate(self, moves: list[tuple[str, str]]) -> int:
        """Songs whose file moved (Organise files, Find missing files): [(old path, new path)]. The
        song keeps everything moum player has for it - its library row (id, added date), the edits
        / source / cover / removed flag, the play count. ONE transaction; returns songs moved."""
        self._check_writable()
        c = self.conn
        n = 0
        has = {t: self._has(t) for t in ("library", "tracks", "play_state", "moves")}   # once, not per song (B19)
        try:
            c.execute("BEGIN IMMEDIATE")
            for old, new in moves:
                ok, nk = path_key(old), path_key(new)
                if ok == nk:
                    if old != new:
                        for table in ("library", "tracks"):
                            if has[table]:
                                c.execute(f"UPDATE {table} SET path=? WHERE path_key=?", (str(new), ok))
                    continue
                for table, has_path in (("library", True), ("tracks", True), ("play_state", False)):
                    if not has[table]:
                        continue
                    if c.execute(f"SELECT 1 FROM {table} WHERE path_key=?", (nk,)).fetchone() is not None:
                        if table == "library":
                            raise PlayerDBError(f"another song is already at {new}")
                        c.execute(f"DELETE FROM {table} WHERE path_key=?", (nk,))   # a stale row of the target
                    if has_path:
                        cur = c.execute(f"UPDATE {table} SET path_key=?, path=? WHERE path_key=?", (nk, str(new), ok))
                    else:
                        cur = c.execute(f"UPDATE {table} SET path_key=? WHERE path_key=?", (nk, ok))
                    if table == "library":
                        n += cur.rowcount
                if has["library"]:
                    c.execute("UPDATE library SET missing=0 WHERE path_key=?", (nk,))
                if has["moves"]:
                    self._record_move(old, new, ok, nk)
            c.execute("COMMIT")
        except Exception as exc:
            try:
                c.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            if isinstance(exc, PlayerDBError):
                raise
            raise PlayerDBError(str(exc)) from exc
        return n

    def _record_move(self, old: str, new: str, ok: str, nk: str) -> None:
        """(inside relocate's transaction) remember old -> new for moum deck's row; a chain A -> B -> C is kept as
        A -> C, a move back to the start drops the record."""
        c = self.conn
        cur = c.execute("UPDATE moves SET new_key=?, new_path=?, moved_at=? WHERE new_key=?", (nk, str(new), _now(), ok))
        c.execute("DELETE FROM moves WHERE old_key=new_key")
        if cur.rowcount == 0:
            c.execute("INSERT OR REPLACE INTO moves (old_key, old_path, new_key, new_path, moved_at) VALUES (?,?,?,?,?)",
                      (ok, str(old), nk, str(new), _now()))

    def pending_moves(self) -> list[tuple[str, str]]:
        """[(old path, new path)] of songs moved by the player and not yet re-pointed in moum deck's library."""
        if not self._has("moves"):
            return []
        return [(str(a), str(b)) for a, b in self.conn.execute("SELECT old_path, new_path FROM moves ORDER BY moved_at")]

    def settle_moves(self, done: list[tuple[str, str]]) -> None:
        """moum deck's row was re-pointed old -> new (done: [(old, new)]). The record goes - unless the song moved again
        while that was written: then the record starts at `new` (deck's row is there now); if the move was undone
        meanwhile (record gone), deck's row is at `new` and the file back at `old`: record new -> old. ONE transaction."""
        self._check_writable()
        if not done or not self._has("moves"):
            return
        c = self.conn
        try:
            c.execute("BEGIN IMMEDIATE")
            for old, new in done:
                ok, nk = path_key(old), path_key(new)
                row = c.execute("SELECT new_key FROM moves WHERE old_key=?", (ok,)).fetchone()
                if row is None:
                    c.execute("INSERT OR REPLACE INTO moves (old_key, old_path, new_key, new_path, moved_at) "
                              "VALUES (?,?,?,?,?)", (nk, str(new), ok, str(old), _now()))
                elif row[0] == nk:
                    c.execute("DELETE FROM moves WHERE old_key=?", (ok,))
                else:
                    c.execute("DELETE FROM moves WHERE old_key=?", (nk,))      # a stale record that starts at deck's row
                    c.execute("UPDATE moves SET old_key=?, old_path=? WHERE old_key=?", (nk, str(new), ok))
            c.execute("COMMIT")
        except sqlite3.Error as exc:
            try:
                c.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            raise PlayerDBError(str(exc)) from exc

    def forget_moves(self, old_paths) -> None:
        """Drop the records of these old paths (deck's row was re-pointed, or deck has none)."""
        self._check_writable()
        keys = [path_key(p) for p in old_paths]
        if not keys or not self._has("moves"):
            return
        try:
            self.conn.execute("BEGIN IMMEDIATE")
            self.conn.executemany("DELETE FROM moves WHERE old_key=?", [(k,) for k in keys])
            self.conn.execute("COMMIT")
        except sqlite3.Error as exc:
            try:
                self.conn.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            raise PlayerDBError(str(exc)) from exc

    def play_counts(self) -> dict[str, tuple[int, str | None]]:
        """path key -> (play count, last played) for every song played at least once."""
        if not self._has("play_state"):
            return {}
        return {str(k): (int(n or 0), lp) for k, n, lp in
                self.conn.execute("SELECT path_key, play_count, last_played_at FROM play_state WHERE play_count > 0")}

    def set_library_values(self, values: dict[str, dict]) -> int:
        """Overwrite some columns of the player's own songs: {path key: {column: value}} - bpm,
        musical_key, bpm_origin (BPM analysis). ONE transaction; returns
        the number of songs changed."""
        self._check_writable()
        allowed = {"bpm", "musical_key", "bpm_origin", "title", "artist", "album", "album_artist", "genre", "year",
                   "track_number", "disc_number", "label", "catalog_no",       # the last ones: Undo tag writes
                   "file_format", "size", "mtime", "duration"}                   # Convert: the new file's facts
        c = self.conn
        n = 0
        try:
            c.execute("BEGIN IMMEDIATE")
            for key, vals in values.items():
                cols = [k for k in vals if k in allowed]
                if not cols:
                    continue
                cur = c.execute(f"UPDATE library SET {', '.join(k + '=?' for k in cols)} WHERE path_key=?",
                                (*[vals[k] for k in cols], key))
                n += cur.rowcount
            c.execute("COMMIT")
        except Exception as exc:
            try:
                c.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            raise PlayerDBError(str(exc)) from exc
        return n

    def remove_library(self, keys) -> list[LibRow]:
        """Take songs (by path key) out of the player's library; returns the rows removed (Undo).
        The files are not touched."""
        self._check_writable()
        keys = set(keys)
        gone = [r for r in self.library_rows(keys) if r.key in keys]    # only those rows are read (B19)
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


class _MigrationFailed(Exception):
    """A schema update did not go through (rolled back). Not a sign of damage: the file is left alone."""
