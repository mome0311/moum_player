"""moum deck's auto gain for one song, read-only, for Volume levelling (audio/levelling.py).

What moum deck has: its mixer computes an `auto_gain` (a LINEAR multiplier, 1.0 = unchanged; shown in dB as
20 * log10(auto_gain)) when a song is analysed, so loudness matches across songs. Today that value is not
stored in local_library.db. This reader is ready for the day it is: it looks for a `tracks.auto_gain_db`
column (dB) or a `tracks.auto_gain` column (linear) and uses whichever exists. Without such a column, or for a
song with no value, it answers None and the song simply gets no gain from this source.

Same rules as deck_reader: opened read-only (`mode=ro`, query_only), never writes, never raises.
"""
from __future__ import annotations

import logging
import math
import sqlite3
from pathlib import Path
from typing import Callable

logger = logging.getLogger(__name__)

MAX_DB = 24.0


def linear_to_db(gain) -> float | None:
    """moum deck's linear auto gain -> dB (None when it is not a positive finite number)."""
    try:
        g = float(gain)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(g) or g <= 0:
        return None
    db = 20.0 * math.log10(g)
    return db if abs(db) <= MAX_DB else None


def _row(conn, col: str, rel_path: str, db_path=None):
    """The value of `col` for a song: exact path first, then the same path the way moum player compares paths
    (case, slashes), like deck_rescan does - through a map built once per state of the database (review B19)."""
    row = conn.execute(f"SELECT {col} FROM tracks WHERE rel_path=?", (rel_path,)).fetchone()
    if row is not None:
        return row
    from .deck_paths import rel_path_index
    from .player_db import path_key

    if db_path is None:
        want = path_key(rel_path)
        for rp, val in conn.execute(f"SELECT rel_path, {col} FROM tracks"):
            if isinstance(rp, str) and path_key(rp) == want:
                return (val,)
        return None
    stored = rel_path_index(conn, db_path).get(path_key(rel_path))
    if stored is None or stored == rel_path:
        return None
    return conn.execute(f"SELECT {col} FROM tracks WHERE rel_path=?", (stored,)).fetchone()


def read_deck_gain_db(db_path: str | Path, rel_path: str) -> float | None:
    path = Path(db_path)
    if not path.is_file():
        return None
    conn = None
    try:
        conn = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=1.0)
        conn.execute("PRAGMA query_only=ON")
        cols = {r[1] for r in conn.execute("PRAGMA table_info(tracks)")}
        if "auto_gain_db" in cols:
            row = _row(conn, "auto_gain_db", rel_path, path)
            if row is None or row[0] is None:
                return None
            try:
                db = float(row[0])
            except (TypeError, ValueError):
                return None
            return db if math.isfinite(db) and abs(db) <= MAX_DB else None
        if "auto_gain" in cols:
            row = _row(conn, "auto_gain", rel_path, path)
            return linear_to_db(row[0]) if row else None
        return None
    except sqlite3.Error:
        return None
    finally:
        if conn is not None:
            try:
                conn.close()
            except sqlite3.Error:
                pass


def make_lookup(db_path_getter: Callable[[], str | Path | None]) -> Callable[[str], float | None]:
    def lookup(song_path: str) -> float | None:
        p = db_path_getter()
        return read_deck_gain_db(p, song_path) if p else None

    return lookup
