"""Find missing files (Edit › Find missing files…): songs of the player's own library whose file is
not where moum player has it - marked missing by Rescan, or gone right now.

`propose` looks through a folder the user picks: a file with the same name (and, where several
have it, the same size, then the same length) is the match; without a same-named file, a file of
the same size and type is. Applying is PlayerDB.relocate (the song keeps its id, added date,
edits, play count). moum deck's songs are deck's: they are not relinked here.
"""
from __future__ import annotations

import os
from dataclasses import dataclass

from . import skip_folders
from .player_db import LibRow

AUDIO_EXT = {".flac", ".mp3", ".m4a", ".wav", ".aiff", ".aif", ".ogg", ".opus", ".alac", ".aac", ".wma"}


@dataclass
class Proposal:
    row: LibRow
    new_path: str | None = None          # None: not found
    how: str = ""                        # "name" | "name+size" | "size"


def missing_rows(rows: list[LibRow]) -> list[LibRow]:
    return [r for r in rows if (r.missing or not os.path.exists(r.path)) and not skip_folders.is_skipped(r.path)]


def _audio_files(folder: str, cancelled=None):
    """The same walk as the import (review B21): no recycle bin / system folders, no symlinks or junctions."""
    from .importer import iter_files

    for p in iter_files(folder):
        if cancelled is not None and cancelled():
            return
        if os.path.splitext(p)[1].lower() in AUDIO_EXT:
            yield p


def _size(p: str) -> int | None:
    try:
        return os.path.getsize(p)
    except OSError:
        return None


def propose(missing: list[LibRow], folder: str, taken: set[str] | None = None,
            duration_of=None, cancelled=None) -> list[Proposal]:
    """One Proposal per missing row (new_path None where nothing fits). `taken`: path keys already
    in the library (never proposed). `duration_of(path)` breaks ties between same-named files."""
    from .player_db import path_key

    taken = set(taken or ())
    by_name: dict[str, list[str]] = {}
    by_size: dict[tuple[int, str], list[str]] = {}
    for p in _audio_files(folder, cancelled):
        if path_key(p) in taken:
            continue
        by_name.setdefault(os.path.basename(p).casefold(), []).append(p)
        s = _size(p)
        if s is not None:
            by_size.setdefault((s, os.path.splitext(p)[1].lower()), []).append(p)
    out, used = [], set()
    for r in missing:
        name = os.path.basename(r.path).casefold()
        cands = [p for p in by_name.get(name, []) if path_key(p) not in used]
        pick, how = None, ""
        if len(cands) == 1:
            pick, how = cands[0], "name"
        elif cands:
            same = [p for p in cands if r.size and _size(p) == r.size]
            if len(same) >= 1:
                pick, how = same[0], "name+size"
            elif duration_of is not None and r.duration:
                pick = min(cands, key=lambda p: abs((duration_of(p) or 0) - r.duration))
                how = "name"
            else:
                pick, how = cands[0], "name"
        elif r.size:
            same = [p for p in by_size.get((r.size, os.path.splitext(r.path)[1].lower()), [])
                    if path_key(p) not in used]
            if len(same) == 1:
                pick, how = same[0], "size"
        if pick is not None:
            used.add(path_key(pick))
        out.append(Proposal(r, pick, how))
    return out
