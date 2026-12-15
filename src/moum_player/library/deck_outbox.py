"""Hands what moum player queued for moum deck (player.db `deck_outbox`) to moum deck's library while it is closed.

moum player never writes moum deck's database while moum deck runs (R1). What moum deck should learn from the player
- for now: the songs moum player really played (D-2, deck's `play_history` with source 'player') - is queued in
player.db as it happens (PlayerDB.queue_deck_change) and handed over here, the moment moum deck is closed.

The shape of one hand-over is the same as the relink (library/deck_relink.py): only the configured library; a library
that is not the agreed shape gets nothing; the R1 lock check, then SQLite's exclusive lock, a zip backup at most once
a day (the same "auto-backup" name as the relink, so they share the one a day), ONE transaction, `PRAGMA user_version`
never written. Rows are matched to deck's songs by the absolute rel_path (path_key), under the lock.

What each kind of change writes is in WRITERS (one entry per kind), so the statements can be swapped for what moum
deck settles on (D-4: moum deck's own receiving table) without touching the rest. Kinds without a writer here stay
queued in player.db (ratings and playlists: later themes).

Idempotent: a play already in deck's history (same song, same time, source 'player') is not added twice, so a
hand-over whose result could not be settled in player.db (a crash in between) does no harm when it runs again.
This module never touches player.db and never runs in the UI thread; the caller settles `Outcome.done` /
`Outcome.dropped` / `Outcome.failed` with PlayerDB.settle_deck_changes on its own thread. Only a refusal that says this
deck library cannot take the change (LASTING) counts as a failed try; errors are simply tried again later.
"""
from __future__ import annotations

import logging
import os
import sqlite3
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from . import deck_sync
from .deck_relink import KNOWN_DETAILS as _RELINK_DETAILS
from .deck_relink import (BUSY, D_NODB, D_OTHER, D_SCAN, D_SHAPE, ERROR, NO_DB, NOTHING, REFUSED, _same_file,
                          _user_version, check_database, quick_state)
from .deck_sync import DeckBusy

logger = logging.getLogger(__name__)

DELIVERED = "delivered"
MAX_ATTEMPTS = 3                     # refused this often by a deck that cannot take it: left until next start
PLAYER_SOURCE = "player"             # deck's play_history.source for moum player's plays (deck: HISTORY_SOURCE_PLAYER)

D_HISTORY = "moum deck's library has no play history with a source column (an older moum deck)"
KNOWN_DETAILS = (*_RELINK_DETAILS, D_HISTORY)
# Refusals that say "this moum deck library cannot take it" (counted towards MAX_ATTEMPTS). Anything else that goes
# wrong (an error, a disk that is full for a while, a database that cannot be opened right now) is tried again later,
# with growing pauses, and never counted (review PC-2).
LASTING = (D_OTHER, D_SHAPE, D_SCAN, D_HISTORY)


@dataclass
class Outcome:
    status: str
    detail: str = ""
    done: list[int] = field(default_factory=list)         # handed over: the outbox rows go
    dropped: list[int] = field(default_factory=list)      # moum deck has no such song (any more): they go too
    failed: list[int] = field(default_factory=list)       # refused by a deck that cannot take them: counted, kept
    backup: str = ""
    checked: dict[str, str] = field(default_factory=dict)  # kind looked at -> '' (it can take it) or why it cannot

    @property
    def settled(self) -> list[int]:
        return [*self.done, *self.dropped]


def deck_time(stamp: str) -> str:
    """A queued time as moum deck writes its history: UTC ISO 8601 with the offset. Plays are queued in UTC already
    (review PC-5); a time without a zone (queued by v1.3.16 or earlier) is this PC's local time."""
    try:
        t = datetime.fromisoformat(str(stamp))
    except ValueError:
        return ""
    if t.tzinfo is None:
        t = t.astimezone()                                  # a time without a zone is this PC's local time
    return t.astimezone(timezone.utc).isoformat()


# ---- writers: one per kind ------------------------------------------------------------------------------------------
def _check_play(conn: sqlite3.Connection) -> str:
    cols = {r[1] for r in conn.execute("PRAGMA table_info(play_history)")}
    return "" if {"track_id", "played_at", "source"} <= cols else D_HISTORY


PLAY_SQL = ("INSERT INTO play_history (track_id, played_at, source) SELECT :id, :at, :src "
            "WHERE NOT EXISTS (SELECT 1 FROM play_history WHERE track_id = :id AND played_at = :at AND source = :src)")


def _write_play(conn: sqlite3.Connection, track_id: int, change) -> bool:
    at = deck_time(change.value)
    if not at:
        return False
    conn.execute(PLAY_SQL, {"id": track_id, "at": at, "src": PLAYER_SOURCE})
    return True


@dataclass(frozen=True)
class Writer:
    check: Callable[[sqlite3.Connection], str]             # '' when deck's library can take this kind, else why not
    write: Callable[[sqlite3.Connection, int, object], bool]   # one change for one deck song; False = cannot (dropped)


WRITERS: dict[str, Writer] = {"play": Writer(_check_play, _write_play)}


def handled(change) -> bool:
    return change.kind in WRITERS and change.attempts < MAX_ATTEMPTS


# ---- the hand-over --------------------------------------------------------------------------------------------------
def _deck_ids(conn: sqlite3.Connection) -> dict[str, int]:
    from .player_db import path_key

    out: dict[str, int] = {}
    for rid, rel in conn.execute("SELECT id, rel_path FROM tracks"):
        if isinstance(rel, str) and os.path.isabs(rel):         # a relative (USB-style) rel_path has no player path
            out[path_key(rel)] = int(rid)
    return out


def deliver(db: str | Path, configured: str | Path, changes, is_running=None, backup: bool = True) -> Outcome:
    """Hand `changes` (PlayerDB.deck_changes rows) to moum deck's library `db`, which must be the `configured` one.
    Kinds without a writer are left alone (in no list). `is_running`: the R1 look right before the write (default:
    the lock file / deck 4 look). `backup`: a zip backup at most once a day. Worker thread; never raises."""
    todo = [c for c in changes if c.kind in WRITERS]
    out = Outcome(NOTHING)
    if not todo:
        return out
    ids = [c.id for c in todo]
    try:
        path = Path(db)
        if not _same_file(path, configured):
            out.status, out.detail, out.failed = REFUSED, D_OTHER, ids
            return out
        if not path.is_file():
            out.status, out.detail = NO_DB, D_NODB                 # no library (yet): kept, not counted
            return out
        why = check_database(path)
        if why and "locked" in why.lower():                         # someone holds the database: wait, not a failure
            out.status, out.detail = BUSY, why
            return out
        if why:
            out.status, out.detail = (REFUSED, why) if why in LASTING else (ERROR, why)
            out.failed = ids if why in LASTING else []
            return out
        if is_running is None:
            def is_running():
                return bool(quick_state(path))
        if is_running():
            out.status, out.detail = BUSY, "moum deck is running"
            return out
        before = _user_version(path)
        try:
            conn = sqlite3.connect(path.resolve().as_uri() + "?mode=rw", uri=True, timeout=0, isolation_level=None)
        except sqlite3.OperationalError as exc:
            out.status, out.detail = BUSY, str(exc)
            return out
        try:
            try:
                conn.execute("PRAGMA locking_mode=EXCLUSIVE")
                conn.execute("BEGIN EXCLUSIVE")
                conn.execute("SELECT count(*) FROM tracks").fetchone()
                conn.execute("ROLLBACK")
            except sqlite3.OperationalError as exc:
                raise DeckBusy(str(exc)) from exc
            refused = {}
            for kind in {c.kind for c in todo}:
                refused[kind] = WRITERS[kind].check(conn)
            ready = [c for c in todo if not refused[c.kind]]
            not_ready = [c.id for c in todo if refused[c.kind]]
            out.checked = dict(refused)
            if not ready:
                out.status, out.failed = REFUSED, not_ready
                out.detail = next(v for v in refused.values() if v)
                return out
            if backup and not deck_sync._recent_backup(path, "auto-backup"):
                out.backup = str(deck_sync.backup_locked(conn, path, deck_sync.AUTO_BACKUPS_KEPT, kind="auto-backup"))
            from .player_db import path_key

            conn.execute("BEGIN EXCLUSIVE")
            try:
                deck = _deck_ids(conn)
                done, dropped = [], []
                for c in ready:
                    tid = deck.get(path_key(c.path)) if c.path else None
                    if tid is None or not WRITERS[c.kind].write(conn, tid, c):
                        dropped.append(c.id)
                    else:
                        done.append(c.id)
                conn.execute("COMMIT")
            except BaseException:
                try:
                    conn.execute("ROLLBACK")
                except sqlite3.Error:
                    pass
                raise
        finally:
            conn.close()
        out.done, out.dropped, out.failed = done, dropped, not_ready
        if not_ready:
            out.detail = next(v for v in refused.values() if v)
        if before is not None and _user_version(path) != before:       # we never write it: only a sign of trouble
            logger.warning("moum deck's user_version changed during the hand-over")
        out.status = DELIVERED if done else NOTHING
        return out
    except DeckBusy as exc:
        out.status, out.detail = BUSY, str(exc)
        out.done, out.dropped, out.failed = [], [], []
        return out
    except Exception as exc:  # noqa: BLE001 - a worker thread never takes the window down
        logger.warning("moum deck hand-over failed", exc_info=True)
        out.status, out.detail = ERROR, f"{type(exc).__name__}: {exc}"
        out.done, out.dropped, out.failed = [], [], []       # tried again later, not counted (PC-2)
        return out
