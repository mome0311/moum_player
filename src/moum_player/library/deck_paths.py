"""Find songs in moum deck's `tracks` table the way moum player compares paths (case, slashes: path_key).

`tracks.rel_path` has an index, but only for the exact string; a path that differs in case or slashes, and every
song of moum player's own library (not in moum deck at all), used to cost a pass over the whole table each time a
song played or tags were written (review B19). The {path_key: rel_path} map is built once and reused until the
database file changes. No Qt; safe on any thread (each caller passes its own connection).
"""
from __future__ import annotations

import os
import sqlite3
import threading
from pathlib import Path

from .player_db import path_key

_CACHE: dict[str, tuple[tuple, dict[str, str]]] = {}
_LOCK = threading.Lock()
_MAX_DBS = 4


def _signature(db: Path) -> tuple:
    """Changes whenever moum deck commits (the database file or its write-ahead log changes)."""
    sig = []
    for f in (db, db.with_name(db.name + "-wal")):
        try:
            st = f.stat()
            sig.append((st.st_mtime_ns, st.st_size))
        except OSError:
            sig.append(None)
    return tuple(sig)


def rel_path_index(conn: sqlite3.Connection, db_path) -> dict[str, str]:
    """{path_key: tracks.rel_path exactly as stored} of the deck at `db_path`, read through `conn`."""
    db = Path(db_path)
    key = os.path.normcase(os.path.abspath(str(db)))
    sig = _signature(db)                           # taken before reading: a commit in between rebuilds next time
    with _LOCK:
        hit = _CACHE.get(key)
        if hit is not None and hit[0] == sig:
            return hit[1]
    index: dict[str, str] = {}
    for (rel,) in conn.execute("SELECT rel_path FROM tracks"):
        if not isinstance(rel, str):
            continue
        try:
            k = path_key(rel)
        except Exception:  # noqa: BLE001 - a broken row is skipped, never the whole map
            continue
        index.setdefault(k, rel)
    with _LOCK:
        if key not in _CACHE and len(_CACHE) >= _MAX_DBS:
            _CACHE.clear()
        _CACHE[key] = (sig, index)
    return index


def forget() -> None:
    with _LOCK:
        _CACHE.clear()
