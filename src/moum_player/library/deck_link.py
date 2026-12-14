"""The one thing moum player writes into moum deck's database: the folders of imported songs, as
deck library sources (docs/DECK_CHANGES_PROPOSAL.md D6). moum deck notices the new source (its
PRAGMA data_version watch) and scans the folder itself, so its tracks are made the deck's way.

The SQL is exactly deck's own `LibraryStore.upsert_source` for a folder:
    INSERT OR IGNORE INTO library_sources (kind, path) VALUES ('folder', ?)

Rules (DECK_CHANGES_PROPOSAL.md §5 - this is the player's first write to the deck database):
  * no schema change, no user_version, no journal_mode: nothing but that INSERT;
  * a missing database is never created (`mode=rw` URI: SQLite refuses to create the file);
  * the table / its columns are checked first (PRAGMA table_info) - an older deck without
    library_sources gets nothing, and the caller tells the user;
  * one short transaction (BEGIN IMMEDIATE ... COMMIT), busy_timeout 5000 ms; when the database
    stays locked, a few short retries, then "locked" - the caller keeps the folders as pending in
    player.db and tries again later;
  * its own connection - never the read-only watch connection (deck_reader.DeckChangeWatcher) -
    closed right after use;
  * paths are written the way deck writes them (`str(Path(folder))` of the absolute, normalised
    folder: deck's sources.normalise_folder) and compared the way deck compares them (normcase +
    normpath, deck's sources._norm), so the same folder in another spelling, or a folder already
    inside a registered one, is not added twice. The stored text keeps its case: deck builds its
    tracks' rel_path from it when it scans, and an all-lower-case root would give every file a
    second, differently spelled row in deck.
"""
from __future__ import annotations

import logging
import os
import sqlite3
import time
from dataclasses import dataclass, field
from pathlib import Path

logger = logging.getLogger(__name__)

BUSY_TIMEOUT_MS = 5000
RETRY_DELAYS = (0.25, 0.75, 1.5)          # after the busy timeout ran out: wait, then try again

# outcome of register_folders
ADDED, ALREADY, NO_DB, OLD_SCHEMA, LOCKED, ERROR = "added", "already", "no_db", "old_schema", "locked", "error"

INSERT_SQL = "INSERT OR IGNORE INTO library_sources (kind, path) VALUES ('folder', ?)"


def deck_notation(folder: str | os.PathLike) -> str:
    """How moum deck writes a folder source: str(Path(...)) of the absolute, normalised path."""
    return str(Path(os.path.normpath(os.path.abspath(str(folder)))))


def norm(path: str) -> str:
    """deck's sources._norm: normcase + normpath."""
    return os.path.normcase(os.path.normpath(path))


def _prefix(folder: str) -> str:
    n = norm(folder)
    return n if n.endswith(os.sep) else n + os.sep


def is_under(path: str, folder: str) -> bool:
    return norm(path).startswith(_prefix(folder))


def collapse(folders) -> list[str]:
    """Deck notation, one per folder (whatever the spelling), without folders that lie inside
    another one of the list; in a stable order."""
    seen: dict[str, str] = {}
    for f in folders:
        if not f:
            continue
        d = deck_notation(f)
        seen.setdefault(norm(d), d)
    items = sorted(seen.items(), key=lambda kv: (len(kv[0]), kv[0]))
    out: list[str] = []
    for _n, d in items:
        if not any(is_under(d, o) for o in out):
            out.append(d)
    return out


@dataclass
class LinkResult:
    status: str
    added: list[str] = field(default_factory=list)       # newly written source rows (deck notation)
    covered: list[str] = field(default_factory=list)     # already there (same folder or inside one)
    detail: str = ""

    @property
    def ok(self) -> bool:
        return self.status in (ADDED, ALREADY)


def _uri(path: Path) -> str:
    return path.resolve().as_uri() + "?mode=rw"


def _is_busy(exc: Exception) -> bool:
    m = str(exc).lower()
    return "locked" in m or "busy" in m


def register_folders(deck_db: str | Path, folders, busy_timeout_ms: int = BUSY_TIMEOUT_MS,
                     retry_delays=RETRY_DELAYS, sleep=time.sleep) -> LinkResult:
    """Add `folders` as deck folder sources. Never raises; see the module notes."""
    wanted = collapse(folders)
    path = Path(deck_db)
    if not wanted:
        return LinkResult(ALREADY)
    if not path.is_file():
        return LinkResult(NO_DB, detail=str(path))
    attempts = 1 + len(tuple(retry_delays))
    last = ""
    for attempt in range(attempts):
        if attempt:
            sleep(tuple(retry_delays)[attempt - 1])
        try:
            return _register_once(path, wanted, busy_timeout_ms)
        except sqlite3.OperationalError as exc:
            if not _is_busy(exc):
                logger.info("deck source registration failed: %s", exc)
                return LinkResult(ERROR, detail=str(exc))
            last = str(exc)
            logger.info("moum deck database busy (%s); attempt %d of %d", exc, attempt + 1, attempts)
        except sqlite3.DatabaseError as exc:
            logger.info("deck source registration failed: %s", exc)
            return LinkResult(ERROR, detail=str(exc))
    return LinkResult(LOCKED, detail=last or "database is locked")


def _register_once(path: Path, wanted: list[str], busy_timeout_ms: int) -> LinkResult:
    conn = sqlite3.connect(_uri(path), uri=True, timeout=busy_timeout_ms / 1000, isolation_level=None)
    try:
        conn.execute(f"PRAGMA busy_timeout={int(busy_timeout_ms)}")
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        if "tracks" not in tables:
            return LinkResult(ERROR, detail="not a moum deck library")
        if "library_sources" not in tables:
            return LinkResult(OLD_SCHEMA, detail="no library_sources table (moum deck is older than 2.1)")
        cols = {r[1] for r in conn.execute("PRAGMA table_info(library_sources)").fetchall()}
        if not {"kind", "path"} <= cols:
            return LinkResult(OLD_SCHEMA, detail="library_sources has no kind / path column")
        conn.execute("BEGIN IMMEDIATE")
        try:
            existing = [r[0] for r in conn.execute(
                "SELECT path FROM library_sources WHERE kind = 'folder'").fetchall() if isinstance(r[0], str)]
            added, covered = [], []
            for d in wanted:
                if any(norm(d) == norm(e) or is_under(d, e) for e in existing):
                    covered.append(d)
                    continue
                conn.execute(INSERT_SQL, (d,))
                added.append(d)
                existing.append(d)
            conn.execute("COMMIT")
        except BaseException:
            try:
                conn.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            raise
        return LinkResult(ADDED if added else ALREADY, added, covered)
    finally:
        conn.close()


def deck_folders(deck_db: str | Path) -> list[str]:
    """The folders moum deck scans (library_sources, kind 'folder'), as deck stores them. Read-only
    (mode=ro + query_only); [] when the database is missing / older / unreadable."""
    path = Path(deck_db)
    if not path.is_file():
        return []
    conn = None
    try:
        conn = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=0.5)
        conn.execute("PRAGMA query_only=ON")
        cols = {r[1] for r in conn.execute("PRAGMA table_info(library_sources)").fetchall()}
        if not {"kind", "path"} <= cols:
            return []
        return [str(r[0]) for r in conn.execute("SELECT path FROM library_sources WHERE kind = 'folder' ORDER BY path")
                if isinstance(r[0], str) and r[0]]
    except sqlite3.Error:
        return []
    finally:
        if conn is not None:
            conn.close()


def deck_has_sources_table(deck_db: str | Path) -> bool | None:
    """True / False when the database could be looked at, None when it is missing / unreadable.
    Read-only (mode=ro + query_only)."""
    path = Path(deck_db)
    if not path.is_file():
        return None
    conn = None
    try:
        conn = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=0.5)
        conn.execute("PRAGMA query_only=ON")
        cols = {r[1] for r in conn.execute("PRAGMA table_info(library_sources)").fetchall()}
        return {"kind", "path"} <= cols
    except sqlite3.Error:
        return None
    finally:
        if conn is not None:
            conn.close()
