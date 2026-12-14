"""Small file helpers shared by the library modules (review B24: each used to have its own copy).

No Qt; safe on any thread.
"""
from __future__ import annotations

import hashlib
import os
from collections.abc import Callable

from .player_db import path_key

CHUNK = 1 << 20


def file_size(path: str) -> int | None:
    """The file's size in bytes; None when it cannot be read (missing, no access ...)."""
    try:
        return os.stat(path).st_size
    except OSError:
        return None


def sha256_file(path: str, chunk: int = CHUNK, check: Callable[[], None] | None = None) -> str | None:
    """The file's SHA-256 (hex); None when it cannot be read. `check()` runs before each chunk - it may raise to
    stop (a cancel)."""
    h = hashlib.sha256()
    try:
        with open(path, "rb") as f:
            while True:
                if check is not None:
                    check()
                b = f.read(chunk)
                if not b:
                    break
                h.update(b)
    except OSError:
        return None
    return h.hexdigest()


def is_inside(path: str, root: str, include_root: bool = False) -> bool:
    """Is `path` inside the folder `root`? Compared as path keys (absolute, normalised, case-insensitive on
    Windows); the folder itself counts only with `include_root`. Links are not followed - where a link must not
    lead outside (export to a drive), compare real paths instead."""
    if not root:
        return False
    p, r = path_key(path), path_key(root)
    return (include_root and p == r) or p.startswith(r.rstrip("\\/") + os.sep)


def free_name(target: str, taken=()) -> str:
    """`target`, or "name (2).ext", "name (3).ext" ... - the first name that is neither a file nor in `taken`
    (path keys of names already given out)."""
    base, ext = os.path.splitext(target)
    cand, n = target, 1
    while os.path.exists(cand) or path_key(cand) in taken:
        n += 1
        cand = f"{base} ({n}){ext}"
    return cand
