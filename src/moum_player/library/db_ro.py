"""Open another program's SQLite database (moum deck's library, a drive's export database) read-only.

`file:<path>?mode=ro` (the path escaped by Path.as_uri, so "#", "?" or "%" in a folder name stay part of the path)
never creates the file, and `PRAGMA query_only=ON` refuses every write on the connection. One helper for the
places that used to spell it out each time (review B24). No Qt.
"""
from __future__ import annotations

import sqlite3
from pathlib import Path


def ro_uri(path) -> str:
    return Path(path).resolve().as_uri() + "?mode=ro"


def connect_ro(path, timeout: float = 2.0, **kwargs) -> sqlite3.Connection:
    """A read-only connection to the database file at `path`. Raises sqlite3.Error (the connection is closed)."""
    conn = sqlite3.connect(ro_uri(path), uri=True, timeout=timeout, **kwargs)
    try:
        conn.execute("PRAGMA query_only=ON").fetchall()
    except BaseException:
        conn.close()
        raise
    return conn
