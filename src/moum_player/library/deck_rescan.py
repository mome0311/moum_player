"""Ask moum deck to re-read the tags of files moum player just wrote (docs/DECK_ANSWER_02.md §2, R2).

One short transaction on THIS PC's moum deck library (the DB the player reads; never a USB store):

    INSERT OR REPLACE INTO rescan_requests (rel_path, requested_at, source) VALUES (?, ?, 'player')

  * only when the table exists (an old deck has none: nothing is written, nothing is created);
  * only for files that are deck songs: rel_path is the string stored in tracks.rel_path, matched by path_key;
  * never raises; a locked / read-only / missing DB -> 0. Never creates tables, never ALTERs, never touches
    another table. Works while moum deck is running (that is the point).
No Qt; safe on a worker thread (its own connection).
"""
from __future__ import annotations

import datetime
import logging
import os
import sqlite3
from pathlib import Path

from .player_db import path_key

logger = logging.getLogger(__name__)

BUSY_TIMEOUT_MS = 2000


def _deck_rel_paths(conn: sqlite3.Connection, wanted: dict[str, str], db_path=None) -> list[str]:
    """wanted: {path_key: file path} -> the tracks.rel_path strings (exactly as stored) of the deck songs."""
    if db_path is not None:                       # a map built once per state of the database (review B19)
        from .deck_paths import rel_path_index

        index = rel_path_index(conn, db_path)
        return list(dict.fromkeys(index[k] for k in wanted if k in index))
    found: dict[str, str] = {}
    names = {os.path.basename(p).lower() for p in wanted.values()}
    # one pass over the table; a cheap file-name test first, the real test is path_key
    for (rel,) in conn.execute("SELECT rel_path FROM tracks"):
        if not isinstance(rel, str) or os.path.basename(rel).lower() not in names:
            continue
        try:
            k = path_key(rel)
        except Exception:
            continue
        if k in wanted and k not in found:
            found[k] = rel
    return list(found.values())


def _data_version(conn: sqlite3.Connection):
    try:
        return conn.execute("PRAGMA data_version").fetchall()[0][0]
    except sqlite3.Error:
        return None                               # None != a number: "somebody else may have committed"


def request_rescan(db_path, paths, busy_ms: int | None = None, watcher=None) -> int:
    """Write a rescan request for each of `paths` that is a deck song. -> the number of requests written.
    busy_ms: how long to wait for a lock (default BUSY_TIMEOUT_MS; a short one on the UI thread).
    watcher: the player's DeckChangeWatcher for this database. Our own commit is not a deck change: the watcher's
    baseline moves past it, but only when it was unchanged just before (checked while holding the write lock) and
    the commit is the only one since - a concurrent deck change is still reported."""
    try:
        busy = BUSY_TIMEOUT_MS if busy_ms is None else int(busy_ms)
        paths = [str(p) for p in paths if p]
        if not paths or not db_path:
            return 0
        db = Path(db_path)
        if not db.is_file():
            return 0
        wanted = {path_key(p): p for p in paths}
        conn = sqlite3.connect(db.resolve().as_uri() + "?mode=rw", uri=True, timeout=busy / 1000,
                               isolation_level=None)
        try:
            conn.execute(f"PRAGMA busy_timeout = {busy}")
            have = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
            if "rescan_requests" not in have or "tracks" not in have:
                return 0
            rels = _deck_rel_paths(conn, wanted, db)
            if not rels:
                return 0
            now = datetime.datetime.now(datetime.timezone.utc).isoformat()
            conn.execute("BEGIN IMMEDIATE")
            token, committed, dv0 = None, False, None
            try:
                if watcher is not None:
                    token = watcher.own_write_begin()
                    dv0 = _data_version(conn)
                conn.executemany("INSERT OR REPLACE INTO rescan_requests (rel_path, requested_at, source) "
                                 "VALUES (?, ?, 'player')", [(r, now) for r in rels])
                conn.execute("COMMIT")
                committed = True
            except BaseException:
                try:
                    conn.execute("ROLLBACK")
                except sqlite3.Error:
                    pass
                raise
            finally:
                if watcher is not None:
                    # a writer connection's data_version moves for other connections' commits only (not its own)
                    watcher.own_write_end(token, committed, lambda: dv0 is not None and _data_version(conn) == dv0)
            return len(rels)
        finally:
            conn.close()
    except Exception as exc:                      # locked, read-only, corrupt ...: the next Rescan finds it anyway
        logger.info("rescan request for moum deck not written: %s", exc)
        return 0
