"""Hands what moum player queued for moum deck (player.db `deck_outbox`) to moum deck's library while it is closed.

moum player never writes moum deck's database while moum deck runs (R1). What moum deck should learn from the player
- the songs moum player really played (D-2, deck's `play_history` with source 'player') and the stars given in moum
player (D-1, deck's `tracks.rating`) - is queued in player.db as it happens (PlayerDB.queue_deck_change) and handed
over here, the moment moum deck is closed.

The shape of one hand-over is the same as the relink (library/deck_relink.py): only the configured library; a library
that is not the agreed shape gets nothing; the R1 lock check, then SQLite's exclusive lock, a zip backup at most once
a day (the same "auto-backup" name as the relink, so they share the one a day), ONE transaction, `PRAGMA user_version`
never written. Rows are matched to deck's songs by the absolute rel_path (path_key), under the lock.

What each kind of change writes is in WRITERS (one entry per kind), so the statements can be swapped for what moum
deck settles on (D-4: moum deck's own receiving table) without touching the rest. Kinds without a writer here stay
queued in player.db (playlists: only through moum deck 5's own table, see below).

Stars: the side that changed them last wins. moum deck keeps no time for its stars, so the change carries moum deck's
value as moum player last read it (`base`). Under the lock: deck still has `base` -> the new stars are written; deck
already has the new stars -> nothing to write; deck has something else -> moum deck changed them after (deck's value
stays, `Outcome.kept`). Either way the player then lets go of its own value (`Outcome.released`), so deck's shows.

moum deck 5 (D-4) has its own receiving table, `player_changes`, and says so in `deck_capabilities`
('player_changes', 1). With it, nothing above is needed: the changes are added to that table in one short
transaction (busy_timeout, no exclusive lock, no backup, also while moum deck runs) and moum deck takes them in itself,
within seconds while it runs or at its next start. rel_path is moum deck's own tracks.rel_path, as read, and each song
goes once. Stars keep the rule above: before a change is added, deck's stars now are compared with `base`; moum deck
changed them after -> nothing is sent (deck's stay). A sent change stays in player.db, marked with the id of its row
in moum deck's table, until that row is gone (moum deck took it in): only then does the player let go of its own
stars, so they do not go back to deck's old ones while moum deck is closed. moum deck's rule is "the row it takes in
wins", so stars changed in moum deck in the seconds between can still be overwritten (moum deck accepts this as rare).
An older moum deck without the table gets the hand-over above.

Idempotent: a play already in deck's history (same song, same time, source 'player') is not added twice, so a
hand-over whose result could not be settled in player.db (a crash in between) does no harm when it runs again.
This module never touches player.db and never runs in the UI thread; the caller settles `Outcome.done` /
`Outcome.dropped` / `Outcome.failed` with PlayerDB.settle_deck_changes on its own thread. Only a refusal that says this
deck library cannot take the change (LASTING) counts as a failed try; errors are simply tried again later.
"""
from __future__ import annotations

import json
import logging
import os
import sqlite3
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from . import deck_sync
from .deck_relink import KNOWN_DETAILS as _RELINK_DETAILS
from .db_ro import connect_ro
from .deck_relink import (BUSY, D_NODB, D_OTHER, D_SCAN, D_SHAPE, ERROR, NO_DB, NOTHING, REFUSED, _same_file,
                          _user_version, check_database, quick_state)
from .deck_sync import DeckBusy

logger = logging.getLogger(__name__)

DELIVERED = "delivered"
MAX_ATTEMPTS = 3                     # refused this often by a deck that cannot take it: left until next start
PLAYER_SOURCE = "player"             # deck's play_history.source for moum player's plays (deck: HISTORY_SOURCE_PLAYER)

D_HISTORY = "moum deck's library has no play history with a source column (an older moum deck)"
D_RATING = "moum deck's library has no stars column"
D_INBOX = "moum deck's table for moum player's changes is not the shape agreed with moum deck"
KNOWN_DETAILS = (*_RELINK_DETAILS, D_HISTORY, D_RATING, D_INBOX)
INBOX = "player_changes"             # moum deck's receiving table (D-4) and its name in deck_capabilities
INBOX_VERSION = 1
INBOX_COLS = {"id", "kind", "rel_path", "value", "requested_at"}
INBOX_TIMEOUT = 3.0                  # busy_timeout of the short write to moum deck's table
# Refusals that say "this moum deck library cannot take it" (counted towards MAX_ATTEMPTS). Anything else that goes
# wrong (an error, a disk that is full for a while, a database that cannot be opened right now) is tried again later,
# with growing pauses, and never counted (review PC-2).
LASTING = (D_OTHER, D_SHAPE, D_SCAN, D_HISTORY, D_RATING)


@dataclass
class Outcome:
    status: str
    detail: str = ""
    done: list[int] = field(default_factory=list)         # handed over: the outbox rows go
    dropped: list[int] = field(default_factory=list)      # moum deck has no such song (any more): they go too
    failed: list[int] = field(default_factory=list)       # refused by a deck that cannot take them: counted, kept
    kept: list[int] = field(default_factory=list)         # stars moum deck changed after the player: deck's stay
    released: list[tuple[str, int, int]] = field(default_factory=list)   # (path, the player's stars, deck's stars now)
    unknown: list[str] = field(default_factory=list)      # paths of dropped star changes (deck has no such song)
    backup: str = ""
    checked: dict[str, str] = field(default_factory=dict)  # kind looked at -> '' (it can take it) or why it cannot
    inbox: bool = False                                   # handed over through moum deck's table (D-4)
    sent: list[tuple[int, str, str]] = field(default_factory=list)   # (outbox id, its value, the value marked as sent)
    waiting: int = 0                                      # sent changes moum deck has not taken in yet

    @property
    def settled(self) -> list[int]:
        return [*self.done, *self.dropped, *self.kept]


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


def sent_id(change) -> int | None:
    """The id of the row in moum deck's table a star change was added as (D-4), None when not sent yet."""
    if change.kind != "rating":
        return None
    try:
        d = json.loads(change.value) if isinstance(change.value, str) else None
        v = d.get("sent") if isinstance(d, dict) else None
    except ValueError:
        return None
    return v if isinstance(v, int) and not isinstance(v, bool) and v > 0 else None


def _mark_sent(value: str, row_id: int) -> str:
    d = json.loads(value)
    d["sent"] = int(row_id)
    return json.dumps(d)


def rating_value(stars: int, base: int | None) -> str:
    """The queued value of a star change: the new stars and moum deck's stars as moum player last read them."""
    return json.dumps({"stars": int(stars), "base": None if base is None else int(base)})


def read_rating(value) -> tuple[int, int | None] | None:
    """(stars, base) of a queued star change; None when it is not one this version reads."""
    try:
        d = json.loads(value) if isinstance(value, str) else None
        stars, base = d.get("stars"), d.get("base")
    except (ValueError, AttributeError):
        return None
    ok = lambda v: isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= 5   # noqa: E731
    if not ok(stars) or not (base is None or ok(base)):
        return None
    return stars, base


def _stars(v) -> int:
    try:
        return max(0, min(5, int(v or 0)))
    except (TypeError, ValueError):
        return 0


def _check_rating(conn: sqlite3.Connection) -> str:
    return "" if "rating" in {r[1] for r in conn.execute("PRAGMA table_info(tracks)")} else D_RATING


def _write_rating(conn: sqlite3.Connection, track_id: int, change):
    got = read_rating(change.value)
    if got is None:
        return False
    stars, base = got
    row = conn.execute("SELECT rating FROM tracks WHERE id = ?", (track_id,)).fetchone()
    now = _stars(row[0] if row else 0)
    if now == stars:                                    # deck already has them (or a run before this one wrote them)
        return "done", (change.path, stars, now)
    if base is not None and now != base:                # moum deck changed them after moum player read them: deck's stay
        return "kept", (change.path, stars, now)
    conn.execute("UPDATE tracks SET rating = ? WHERE id = ?", (stars, track_id))
    return "done", (change.path, stars, stars)


@dataclass(frozen=True)
class Writer:
    check: Callable[[sqlite3.Connection], str]             # '' when deck's library can take this kind, else why not
    # one change for one deck song: True = done, False = cannot (dropped), or ("done" | "kept", released row)
    write: Callable[[sqlite3.Connection, int, object], object]


WRITERS: dict[str, Writer] = {"play": Writer(_check_play, _write_play), "rating": Writer(_check_rating, _write_rating)}


def handled(change) -> bool:
    return change.kind in WRITERS and change.attempts < MAX_ATTEMPTS


# ---- the hand-over through moum deck's own table (D-4) --------------------------------------------------------------
INBOX_KINDS = ("play", "rating", "playlist", "playlist_delete")
INBOX_ONLY = ("playlist", "playlist_delete")     # no hand-over without moum deck's own table (older moum deck: they wait)
PLAYLIST_TRACKS_MAX = 10_000                     # moum deck throws away more than this, and a value over 1 MB
PLAYLIST_VALUE_MAX = 1_000_000


def playlist_key(pid: int) -> str:
    """The playlist's unchanging id as moum deck knows it (origin_key); renaming never changes it."""
    return f"player-{int(pid)}"


def playlist_value(pid: int, name: str, paths) -> str:
    """The value queued for a playlist: the player's own paths are turned into moum deck's rel_path when handed over."""
    return json.dumps({"key": playlist_key(pid), "name": str(name), "paths": [str(p) for p in paths]},
                      ensure_ascii=False)


def playlist_delete_value(pid: int) -> str:
    return json.dumps({"key": playlist_key(pid)})


def _deck_playlist_value(change, deck: dict) -> str | None:
    """moum deck's value: {"key", "name", "tracks": [rel_path]} - songs in order, each once (the first place), the
    ones moum deck does not have left out. None: unreadable (dropped)."""
    from .player_db import path_key

    try:
        d = json.loads(change.value or "")
    except (TypeError, ValueError):
        return None
    if not isinstance(d, dict) or not isinstance(d.get("key"), str):
        return None
    if change.kind == "playlist_delete":
        return json.dumps({"key": d["key"]})
    tracks, seen = [], set()
    for p in d.get("paths") or []:
        hit = deck.get(path_key(p)) if isinstance(p, str) else None
        if hit is not None and hit[0] not in seen:
            seen.add(hit[0])
            tracks.append(hit[0])
    tracks = tracks[:PLAYLIST_TRACKS_MAX]
    out = {"key": d["key"], "name": str(d.get("name") or ""), "tracks": tracks}
    text = json.dumps(out, ensure_ascii=False)
    while len(text.encode("utf-8")) > PLAYLIST_VALUE_MAX and tracks:
        del tracks[len(tracks) // 2:]                       # far too long for moum deck: the first half
        text = json.dumps(out, ensure_ascii=False)
    return text


def inbox_version(conn: sqlite3.Connection) -> int:
    """moum deck's ('player_changes', n) in deck_capabilities; 0 when it has none (an older moum deck)."""
    try:
        row = conn.execute("SELECT version FROM deck_capabilities WHERE name = ?", (INBOX,)).fetchone()
        v = row[0] if row else 0
        return v if isinstance(v, int) and not isinstance(v, bool) else 0
    except sqlite3.Error:
        return 0


def inbox_ready(db: str | Path) -> bool:
    """True when moum deck's library takes moum player's changes in its own table (also while it runs). Read-only and
    quick (UI thread)."""
    try:
        conn = connect_ro(Path(db), timeout=0.5)
    except sqlite3.Error:
        return False
    try:
        return inbox_version(conn) >= INBOX_VERSION
    finally:
        conn.close()


def _now_utc() -> str:
    return datetime.now(timezone.utc).isoformat()


def _deliver_inbox(path: Path, todo, out: Outcome) -> Outcome:
    """Add `todo` to moum deck's player_changes in one short transaction. Raises sqlite3 errors (the caller turns
    them into BUSY / ERROR)."""
    from .player_db import path_key

    out.inbox = True
    todo = [c for c in todo if c.kind in INBOX_KINDS]
    if not todo:
        return out
    conn = sqlite3.connect(path.resolve().as_uri() + "?mode=rw", uri=True, timeout=INBOX_TIMEOUT, isolation_level=None)
    try:
        cols = {r[1] for r in conn.execute(f"PRAGMA table_info({INBOX})")}
        tcols = {r[1] for r in conn.execute("PRAGMA table_info(tracks)")}
        if not INBOX_COLS <= cols or not {"id", "rel_path"} <= tcols:
            out.status, out.detail = ERROR, D_INBOX           # tried again later (a deck being updated)
            return out
        has_rating = "rating" in tcols
        deck: dict[str, tuple[str, int]] = {}                 # path key -> (deck's rel_path as it is, deck's stars)
        for rel, stars in conn.execute(f"SELECT rel_path, {'rating' if has_rating else '0'} FROM tracks"):
            if isinstance(rel, str) and os.path.isabs(rel):
                deck.setdefault(path_key(rel), (rel, _stars(stars)))
        sent = [i for i in (sent_id(c) for c in todo) if i]
        open_rows = set()
        for i in range(0, len(sent), 500):
            part = sent[i:i + 500]
            open_rows.update(r[0] for r in conn.execute(
                f"SELECT id FROM {INBOX} WHERE id IN ({','.join('?' * len(part))})", part))
        rows: list[tuple[object, str, str, str, str]] = []    # (change, kind, rel_path, value, requested_at)
        plays_seen: set[tuple[str, str]] = set()
        for c in todo:
            if c.kind in INBOX_ONLY:
                value = _deck_playlist_value(c, deck)
                if value is None:
                    out.dropped.append(c.id)
                else:
                    rows.append((c, c.kind, "", value, deck_time(c.created_at) or _now_utc()))
                continue
            hit = deck.get(path_key(c.path)) if c.path else None
            if c.kind == "play":
                at = deck_time(c.value)
                if hit is None or not at:
                    out.dropped.append(c.id)
                elif (hit[0], at) in plays_seen:             # the same play twice: once
                    out.done.append(c.id)
                else:
                    plays_seen.add((hit[0], at))
                    rows.append((c, "played", hit[0], at, deck_time(c.created_at) or _now_utc()))
                continue
            got = read_rating(c.value)                       # "rating"
            if got is None or hit is None or not has_rating:
                out.dropped.append(c.id)
                if c.path and got is not None:
                    out.unknown.append(c.path)
                continue
            stars, base = got
            now = hit[1]
            sid = sent_id(c)
            if sid is not None:
                if sid in open_rows:                         # moum deck has not taken it in yet
                    out.waiting += 1
                else:                                        # taken in: deck's stars are what they are now
                    out.done.append(c.id)
                    out.released.append((c.path, stars, now))
            elif now == stars:
                out.done.append(c.id)
                out.released.append((c.path, stars, now))
            elif base is not None and now != base:           # moum deck changed them after: deck's stay
                out.kept.append(c.id)
                out.released.append((c.path, stars, now))
            else:
                rows.append((c, "rating", hit[0], str(stars), deck_time(c.created_at) or _now_utc()))
        if rows:
            conn.execute("BEGIN IMMEDIATE")
            try:
                for c, kind, rel, value, at in rows:
                    cur = conn.execute(f"INSERT INTO {INBOX} (kind, rel_path, value, requested_at) VALUES (?,?,?,?)",
                                       (kind, rel, value, at))
                    if kind == "rating":
                        out.sent.append((c.id, c.value, _mark_sent(c.value, cur.lastrowid)))
                        out.waiting += 1
                    else:
                        out.done.append(c.id)
                conn.execute("COMMIT")
            except BaseException:
                try:
                    conn.execute("ROLLBACK")
                except sqlite3.Error:
                    pass
                out.done = [i for i in out.done if i not in {r[0].id for r in rows}]
                out.sent, out.waiting = [], 0
                raise
    finally:
        conn.close()
    out.status = DELIVERED if out.done or out.kept or out.sent else NOTHING
    return out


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
    Kinds without a writer are left alone (in no list). Stars that went (written, or deck's newer ones kept) are in
    `released`: the caller lets go of the player's own value (PlayerDB.settle_deck_changes(release=...)).
    `is_running`: the R1 look right before the write (default: the lock file / deck 4 look). `backup`: a zip backup at most once a day. Worker thread; never raises."""
    todo = [c for c in changes if c.kind in WRITERS]
    inbox_todo = [c for c in changes if c.kind in INBOX_KINDS]
    out = Outcome(NOTHING)
    if not inbox_todo:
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
        if inbox_ready(path):                                       # moum deck 5: its own table (D-4)
            try:
                return _deliver_inbox(path, inbox_todo, out)
            except sqlite3.OperationalError as exc:
                if "locked" in str(exc).lower() or "busy" in str(exc).lower():
                    raise DeckBusy(str(exc)) from exc
                raise
        if not todo:                                                # only playlists: they wait for a moum deck 5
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
                done, dropped, kept, released, unknown = [], [], [], [], []
                for c in ready:
                    tid = deck.get(path_key(c.path)) if c.path else None
                    r = WRITERS[c.kind].write(conn, tid, c) if tid is not None else False
                    if isinstance(r, tuple):
                        (kept if r[0] == "kept" else done).append(c.id)
                        released.append(r[1])
                    elif r:
                        done.append(c.id)
                    else:
                        dropped.append(c.id)
                        if c.kind == "rating" and c.path:
                            unknown.append(c.path)
                conn.execute("COMMIT")
            except BaseException:
                try:
                    conn.execute("ROLLBACK")
                except sqlite3.Error:
                    pass
                raise
        finally:
            conn.close()
        out.done, out.dropped, out.failed, out.kept, out.released = done, dropped, not_ready, kept, released
        out.unknown = unknown
        if not_ready:
            out.detail = next(v for v in refused.values() if v)
        if before is not None and _user_version(path) != before:       # we never write it: only a sign of trouble
            logger.warning("moum deck's user_version changed during the hand-over")
        out.status = DELIVERED if done or kept else NOTHING
        return out
    except DeckBusy as exc:
        out.status, out.detail = BUSY, str(exc)
        out.done, out.dropped, out.failed, out.kept, out.released = [], [], [], [], []
        out.sent, out.unknown, out.waiting = [], [], 0
        return out
    except Exception as exc:  # noqa: BLE001 - a worker thread never takes the window down
        logger.warning("moum deck hand-over failed", exc_info=True)
        out.status, out.detail = ERROR, f"{type(exc).__name__}: {exc}"
        out.done, out.dropped, out.failed, out.kept, out.released = [], [], [], [], []   # tried again later (PC-2)
        out.sent, out.unknown, out.waiting = [], [], 0
        return out
