"""Watch folders (Settings › Library): new music files in the library folder and the other music folders of
moum player are added on their own; files that went away are flagged as missing (never deleted).

Why a periodic scan and not QFileSystemWatcher: a library has thousands of folders, and the OS watchers do not
scale to that (handle limits, lost events on network drives). So this is a cheap walk - os.scandir only, no file is
opened - run on a worker thread: every IDLE_SEC while nothing is going on, every BUSY_SEC while some new file is
still being debounced. A new file is added only after DEBOUNCE_SEC with an unchanged size and modification time, so
a file that is still being copied is not read half-way. The import itself is library/importer.py (the same
scan / run the Import screen uses), so file types, duplicates, "repair garbled tags" and the library folder rules
are the ones of Settings › Library.

This module has no Qt: `poll` takes the clock and the file listing as arguments (tests fake both).
"""
from __future__ import annotations

import os
import time
from dataclasses import dataclass, field
from typing import Callable

from . import importer, skip_folders
from .player_db import LibRow, path_key

IDLE_SEC = 60.0          # between two walks while nothing new is pending
BUSY_SEC = 5.0           # between two walks while a new file is being debounced
FIRST_SEC = 10.0         # the first walk after "Watch folders" was turned on
DEBOUNCE_SEC = 5.0       # a file counts as finished when its size / time did not change for this long

Snapshot = dict          # path key -> (path, size, mtime)


def watch_roots(dest: str, folders: list[tuple[str, str]]) -> list[str]:
    """The folders to watch: the library folder and the other music folders of moum player (existing ones only,
    none inside another)."""
    from .deck_link import collapse

    cand = [p for p in [dest, *(p for p, _k in folders)] if p and os.path.isdir(p)]
    return [p for p in collapse(cand) if os.path.isdir(p)] if cand else []


def snapshot(roots: list[str], types, ffmpeg: bool = False,
             cancel: Callable[[], bool] | None = None) -> Snapshot:
    """{path key: (path, size, mtime)} of the importable music files under `roots` (no tag is read)."""
    exts = {e for t in types if t in importer.TYPES and (t not in importer.FFMPEG_TYPES or ffmpeg)
            for e in importer.TYPES[t]}
    out: Snapshot = {}
    stack = list(roots)
    while stack:
        if cancel is not None and cancel():
            break
        current = stack.pop()
        try:
            with os.scandir(current) as it:
                entries = list(it)
        except OSError:
            continue
        for e in entries:
            try:
                if e.is_dir(follow_symlinks=False):
                    junction = getattr(e, "is_junction", None)
                    if (e.name.lower() not in importer._SKIP_DIRS and not skip_folders.skipped_dir(e.name)
                            and not e.is_symlink() and not (junction is not None and junction())):
                        stack.append(e.path)
                elif (not e.name.startswith("._") and os.path.splitext(e.name)[1].lower() in exts
                      and e.is_file(follow_symlinks=True)):
                    st = e.stat()
                    out[path_key(e.path)] = (e.path, int(st.st_size), float(st.st_mtime))
            except OSError:
                continue
    return out


@dataclass
class Poll:
    ready: list[str] = field(default_factory=list)       # new files that stopped changing: to add now
    waiting: int = 0                                      # new files still changing (poll again soon)
    gone: list[LibRow] = field(default_factory=list)      # library rows under the roots whose file is gone / came back


class WatchState:
    """What the watcher remembers between two walks (memory only)."""

    def __init__(self, debounce: float = DEBOUNCE_SEC):
        self.debounce = debounce
        self._seen: dict[str, tuple[int, float, float]] = {}    # key -> (size, mtime, when it last changed)
        self._done: dict[str, tuple[int, float]] = {}           # key -> (size, mtime) already dealt with (added / skipped / unreadable)

    def reset(self) -> None:
        self._seen.clear()
        self._done.clear()

    def poll(self, snap: Snapshot, known_keys: set[str], own_rows: list[LibRow], roots: list[str],
             now: float | None = None) -> Poll:
        """`known_keys`: every song the library has (also the ones you removed): those are never added again.
        `own_rows`: moum player's own songs (the ones that can be flagged missing)."""
        now = time.monotonic() if now is None else now
        out = Poll()
        fresh: dict[str, tuple[int, float, float]] = {}
        for key, (path, size, mtime) in snap.items():
            if key in known_keys:
                continue
            if self._done.get(key) == (size, mtime):
                continue
            prev = self._seen.get(key)
            since = prev[2] if prev is not None and prev[:2] == (size, mtime) else now
            fresh[key] = (size, mtime, since)
            if now - since >= self.debounce and prev is not None and prev[:2] == (size, mtime):
                out.ready.append(path)
            else:
                out.waiting += 1
        self._seen = fresh
        from .deck_link import is_under

        for r in own_rows:
            if not any(is_under(r.path, root) for root in roots):
                continue
            here = path_key(r.path) in snap
            if (not here and not r.missing and not os.path.exists(r.path)) or (here and r.missing):
                out.gone.append(r)                       # flagged / un-flagged by importer.rescan, which looks again
        return out

    def mark_done(self, snap: Snapshot, paths: list[str]) -> None:
        """These files were dealt with (added, skipped as duplicates, unreadable): not tried again unless they change."""
        for p in paths:
            k = path_key(p)
            if k in snap:
                self._done[k] = snap[k][1:]
                self._seen.pop(k, None)
