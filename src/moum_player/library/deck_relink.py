"""Automatic re-pointing of moum deck's rows after moum player moved a file (DECK_ANSWER_02 section 4, R4).

moum player moves files (Organise files, Tidy single remixes, Convert, Find missing files); every move is
recorded in player.db (`moves`, PlayerDB.relocate). This module applies those records to moum deck's library
the moment moum deck is closed, so moum deck follows moum player without a trip to Export > moum deck on this PC.
It adds no SQL of its own: it plans with `deck_sync.plan(moves=...)` and writes with `deck_sync.apply`, i.e. deck's
own two statements (RELINK_TRACK_SQL / RELINK_SCAN_SQL) in ONE transaction under the exclusive lock, after the
R1 lock check (`moum_deck.lock`, QLockFile, stale time 0) and - unless asked not to - a zip backup (at most one
a day, named .auto-backup-, so they never push out the backups of a sync the person ran).

Rules this module adds:
  * only the configured library: the database written is the one the caller names as configured (a changed path
    between the decision and the write refuses);
  * a database that is not the agreed shape (tracks without id / rel_path, scan_state without rel_path) gets
    nothing; `PRAGMA user_version` is never written and is checked to be unchanged afterwards;
  * bounded and idempotent: rows are matched by id AND the old rel_path, the new path must be free (deck's NOT EXISTS
    guard); a record whose deck row is already gone is simply forgotten; failures are counted by the caller
    (`MAX_ATTEMPTS`) and then left alone;
  * this module never touches player.db and never runs in the UI thread: it is a plain function for a worker
    thread; the caller forgets the records in `Outcome.forget` on its own thread.
"""
from __future__ import annotations

import logging
import os
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path

from . import deck_sync
from .deck_sync import DUP_REASON, DeckBusy, Relink

logger = logging.getLogger(__name__)

MAX_ATTEMPTS = 3                       # a batch that fails (not "moum deck is open") this often is left alone
POLL_SEC = 45.0                        # how often the player looks whether moum deck has closed

APPLIED, NOTHING, BUSY, REFUSED, ERROR, NO_DB = "applied", "nothing", "busy", "refused", "error", "no_db"

CHANGED_REASON = "moum deck's row changed in the meantime"
D_OTHER = "not the moum deck library moum player is set to use"
D_NODB = "moum deck's library was not found"
D_SHAPE = "this is not a moum deck library (tracks has no id / rel_path)"
D_SCAN = "scan_state has no rel_path"
KNOWN_DETAILS = (D_OTHER, D_NODB, D_SHAPE, D_SCAN)       # shown translated; other details (SQLite's own words) as they are


@dataclass
class Outcome:
    status: str
    detail: str = ""
    relinked: list[Relink] = field(default_factory=list)      # rows really re-pointed
    conflicts: list[Relink] = field(default_factory=list)     # the new path already has a deck row: never applies
    retry: list[Relink] = field(default_factory=list)         # skipped for now (file not there, row changed ...)
    forget: list[str] = field(default_factory=list)           # old paths whose `moves` record can be dropped (not the relinked)
    attempted: list[str] = field(default_factory=list)        # old paths of the batch (for failure counting)
    backup: str = ""


def quick_state(db: str | Path) -> bool | None:
    """True = moum deck is running, False = it is not, None = cannot be told quickly. Cheap enough for the UI thread:
    the lock file(s) and, with none, a read-only look at the library's columns.
    False needs: no lock held in moum deck's app-data folder, that folder IS the library's own folder (a library
    kept elsewhere has its lock elsewhere), and a deck 4+ library (deck 4+ keeps the lock while it runs). That last
    point is an inference about moum deck (docs/DECK_REQUEST_04.md asks deck to confirm it)."""
    from .. import paths

    app = paths.deck_app_data_dir()                        # where moum deck really keeps its lock (env override or default)
    seen = []
    for folder in (deck_sync.deck_data_dir(db), app):
        lock = folder / deck_sync.LOCK_NAME
        if lock.is_file():
            seen.append(deck_sync._lock_state(lock))
    if True in seen:
        return True
    if seen and all(st is False for st in seen):
        return False                                       # a lock file nobody holds (a crash left it): closed
    if seen:
        return None                                        # a lock file that cannot be told
    try:
        same = os.path.normcase(os.path.abspath(app)) == os.path.normcase(os.path.abspath(Path(db).parent))
    except (OSError, ValueError):
        same = False
    if same and _is_deck4(db):
        return False          # moum deck 4+ holds the lock the whole time it runs: no lock held = it is closed
    return None               # a library kept elsewhere, or an older deck: cannot be told quickly


def _is_deck4(db: str | Path) -> bool:
    """The library has the R3 columns (moum deck 4+, DECK_ANSWER_02): that deck keeps moum_deck.lock while it runs."""
    try:
        conn = sqlite3.connect(Path(db).resolve().as_uri() + "?mode=ro", uri=True, timeout=0.5)
    except sqlite3.Error:
        return False
    try:
        cols = {r[1] for r in conn.execute("PRAGMA table_info(tracks)")}
        return all(c in cols for c in deck_sync.R3_COLUMNS)
    except sqlite3.Error:
        return False
    finally:
        conn.close()


def check_database(db: str | Path) -> str:
    """'' when moum deck's library has the shape the relink needs, else why not. Read-only."""
    path = Path(db)
    try:
        conn = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=2.0)
    except sqlite3.Error as exc:
        return str(exc)
    try:
        conn.execute("PRAGMA query_only=ON")
        cols = {r[1] for r in conn.execute("PRAGMA table_info(tracks)")}
        if not {"id", "rel_path"} <= cols:
            return D_SHAPE
        scan = {r[1] for r in conn.execute("PRAGMA table_info(scan_state)")}
        if scan and "rel_path" not in scan:
            return D_SCAN
        int(conn.execute("PRAGMA user_version").fetchone()[0])
        return ""
    except (sqlite3.Error, TypeError, ValueError) as exc:
        return str(exc)
    finally:
        conn.close()


def _user_version(db: Path) -> int | None:
    try:
        conn = sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True, timeout=2.0)
    except sqlite3.Error:
        return None
    try:
        return int(conn.execute("PRAGMA user_version").fetchone()[0])
    except (sqlite3.Error, TypeError, ValueError):
        return None
    finally:
        conn.close()


def _same_file(a: str | Path, b: str | Path) -> bool:
    try:
        return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))
    except (OSError, ValueError):
        return False


def apply_pending(db: str | Path, configured: str | Path, moves: list[tuple[str, str]], roots=(), register: bool = False,
                  is_running=None, backup: bool | str = "auto") -> Outcome:
    """Re-point moum deck's rows for `moves` ([(old path, new path)], player.db `moves`). Worker thread.
    `configured`: the moum deck library the player is set to use - `db` must be that file. `roots`/`register`: folders
    the player keeps music in; with `register` the folders of relinked songs are added to deck's library sources
    (the same opt-in as importing). `is_running`: see deck_sync.apply (the lock is looked at again there, right
    before the write). Never raises."""
    olds = [a for a, _b in moves]
    out = Outcome(NOTHING, attempted=olds)
    try:
        path = Path(db)
        if not _same_file(path, configured):
            out.status, out.detail = REFUSED, D_OTHER
            return out
        if not path.is_file():
            out.status, out.detail = NO_DB, D_NODB
            return out
        why = check_database(path)
        if why:
            out.status, out.detail = REFUSED, why
            return out
        p = deck_sync.plan(path, [], moves=list(moves))
        if p.error:
            out.status, out.detail = ((BUSY if "locked" in p.error.lower() else ERROR), p.error)
            return out
        out.forget = list(p.relink_settled) + list(p.forgettable)       # deck has no row any more / never will
        out.conflicts = [r for r in p.relink_skipped if r.reason == DUP_REASON]
        out.retry = [r for r in p.relink_skipped if r.reason != DUP_REASON]
        for r in out.conflicts:
            logger.info("moum deck relink skipped (%s): %s -> %s", r.reason, r.old, r.new)
        if not p.relinks:
            return out
        if is_running is None:        # the lock file / deck 4 look (no slow process look); SQLite's exclusive lock backs it up
            def is_running():
                return bool(quick_state(path))
        before = _user_version(path)
        try:
            bpath = deck_sync.apply(p, is_running=is_running, backup=backup)
        except DeckBusy as exc:
            out.status, out.detail = BUSY, str(exc)
            out.forget = []                                                # nothing was written: keep every record
            out.conflicts, out.retry = [], []
            return out
        out.backup = str(bpath) if bpath else ""
        out.relinked = list(p.relinked)
        done = {id(r) for r in p.relinked}
        for r in p.relinks:
            if id(r) not in done:
                r.reason = CHANGED_REASON
                out.retry.append(r)
                logger.info("moum deck relink skipped (%s): %s -> %s", r.reason, r.old, r.new)
        # the records of the re-pointed songs are settled by the caller (PlayerDB.settle_moves): a move made while this
        # ran must not be lost
        if before is not None and _user_version(path) != before:           # we never write it: only a sign of trouble
            logger.warning("moum deck's user_version changed during the relink")
        if register and out.relinked:
            try:
                from . import deck_link

                dirs = [os.path.dirname(r.new) for r in out.relinked
                        if any(deck_link.is_under(r.new, root) for root in roots if root)]
                deck_link.register_folders(path, dirs)
            except Exception:  # noqa: BLE001 - the re-pointing is done; the folder can be added in moum deck
                logger.info("moum deck folder registration after the relink failed", exc_info=True)
        out.status = APPLIED if out.relinked else NOTHING
        return out
    except Exception as exc:  # noqa: BLE001 - a worker thread never takes the window down
        logger.warning("moum deck relink failed", exc_info=True)
        out.status, out.detail = ERROR, f"{type(exc).__name__}: {exc}"
        out.forget = []
        return out
