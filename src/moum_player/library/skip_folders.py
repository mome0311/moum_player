"""Folders moum player never reads songs from: any path with a folder segment of one of these names (any depth,
any case) is left out of imports, rescans, the folder watch, the iTunes import - and hidden if it is already in
the library (moum player's own songs and moum deck's). Default: "_original", where an older converter parked
the pre-conversion file next to the converted one; the same song would show twice.

Settings "skip_folder_names". Only folder names are matched (not the file name), whole names only: "Originals"
or "original_mix" are not "_original". Display / import filter only - no file and no database is changed."""
from __future__ import annotations

import re
from typing import Iterable

DEFAULT_NAMES: tuple[str, ...] = ("_original",)
MAX_NAMES = 50
MAX_LEN = 100
_BAD = re.compile(r'[<>:"/\\|?*\x00-\x1f]')

_names: frozenset[str] = frozenset(n.casefold() for n in DEFAULT_NAMES)


def clean(v) -> list[str]:
    """A stored list made safe: trimmed single names, no blanks / path characters / '.' '..', no repeats."""
    names, _bad = validate(v if isinstance(v, (list, tuple)) else [])
    return names


def validate(lines: Iterable) -> tuple[list[str], list[str]]:
    """(valid names without repeats - at most MAX_NAMES, the lines that are not a folder name)."""
    out, bad, _extra = _check(lines)
    return out, bad


def too_many(lines: Iterable) -> bool:
    """More than MAX_NAMES different valid names?"""
    return _check(lines)[2] > 0


def _check(lines: Iterable) -> tuple[list[str], list[str], int]:
    out: list[str] = []
    bad: list[str] = []
    seen: set[str] = set()
    extra = 0
    for x in lines:
        if not isinstance(x, str):
            continue
        n = " ".join(x.split())
        if not n:
            continue
        if n in (".", "..") or _BAD.search(n) or len(n) > MAX_LEN or n.endswith("."):
            bad.append(n)
            continue
        if n.casefold() not in seen:
            seen.add(n.casefold())
            if len(out) >= MAX_NAMES:
                extra += 1
            else:
                out.append(n)
    return out, bad, extra


def label(names, limit: int = 40, each: int = 24) -> str:
    """Names for a message: joined with ' / ', each name and the whole line shortened with '…'."""
    out: list[str] = []
    used = 0
    names = clean(names) or list(DEFAULT_NAMES)
    for i, n in enumerate(names):
        n = n if len(n) <= each else n[: each - 1] + "…"
        if out and used + len(n) + 3 > limit:
            out.append("…")
            break
        out.append(n)
        used += len(n) + 3
    return " / ".join(out)


def configure(names) -> None:
    """Set the names in force (settings at start-up and when they change)."""
    global _names
    if not isinstance(names, (list, tuple)):
        names = list(DEFAULT_NAMES)
    _names = frozenset(n.casefold() for n in clean(names))


def current() -> tuple[str, ...]:
    return tuple(sorted(_names))


def skipped_dir(name: str, names=None) -> bool:
    """Is a folder called `name` one to skip?"""
    return name.casefold() in (_names if names is None else {n.casefold() for n in names})


def is_skipped(path, names=None) -> bool:
    """Does `path` have a folder segment (not the file name itself) that is a skipped name?"""
    ns = _names if names is None else names if isinstance(names, frozenset) else frozenset(n.casefold() for n in names)
    if not ns:
        return False
    low = str(path).casefold()
    if not any(n in low for n in ns):                 # cheap exit for nearly every path
        return False
    parts = re.split(r"[\\/]+", str(path))
    return any(p.casefold() in ns for p in parts[:-1])


def keep(items, path_of=lambda x: x, names=None) -> list:
    return [x for x in items if not is_skipped(path_of(x), names)]
