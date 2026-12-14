"""Find duplicate songs in the shown library (Edit › Find duplicates…).

Two kinds of group:
  * "same file"  - identical content: same size and the same SHA-256 (only files sharing a size
                   are hashed, so a big library costs one stat per file);
  * "same song"  - the same artist + title after normalising (NFKC, case, spaces, punctuation)
                   and a length within DURATION_TOLERANCE seconds, in different files (e.g. a FLAC
                   and a WAV of one song).
In each group one song is suggested to keep: one moum deck knows (it may carry cues / analysis),
then the better format, the bigger file, the one added first. Nothing here changes anything;
the UI hides the others (player override `removed`) or, for the player's own songs only, moves
their files to the Recycle Bin.
"""
from __future__ import annotations

import hashlib
import os
import re
import unicodedata
from dataclasses import dataclass, field

from . import skip_folders
from .models import Track

SAME_FILE, SAME_SONG = "same_file", "same_song"
DURATION_TOLERANCE = 2.0
_FORMAT_RANK = {"flac": 5, "wav": 4, "aiff": 4, "aif": 4, "alac": 4, "m4a": 2, "aac": 2, "ogg": 2, "mp3": 1}
_PUNCT = re.compile(r"[\s\W_]+", re.UNICODE)


@dataclass
class DupGroup:
    kind: str                                     # SAME_FILE | SAME_SONG
    tracks: list[Track] = field(default_factory=list)   # the suggested keeper first
    keep: Track | None = None


def norm(text: str) -> str:
    """'Ｐｏｒｔｅｒ　Robinson ' -> 'porterrobinson' (width, case, spaces and punctuation ignored)."""
    t = unicodedata.normalize("NFKC", text or "").casefold()
    return _PUNCT.sub("", t)


def _size(path: str) -> int | None:
    try:
        return os.path.getsize(path)
    except OSError:
        return None


def file_hash(path: str, chunk: int = 1 << 20) -> str | None:
    h = hashlib.sha256()
    try:
        with open(path, "rb") as f:
            while True:
                b = f.read(chunk)
                if not b:
                    break
                h.update(b)
    except OSError:
        return None
    return h.hexdigest()


def _ext(t: Track) -> str:
    return (t.file_format or os.path.splitext(t.path)[1].lstrip(".")).lower()


def _order(ts: list[Track], sizes: dict[int, int | None]) -> list[Track]:
    """The suggested keeper first: a song moum deck knows, the better format, the bigger file, the
    one added first, the lower id."""
    return sorted(ts, key=lambda t: (t.own, -_FORMAT_RANK.get(_ext(t), 0), -(sizes.get(t.id) or 0),
                                     t.added_at or "9999", t.id))


def find(tracks: list[Track], progress=None, hash_fn=file_hash, cancelled=None) -> list[DupGroup]:
    """Duplicate groups among `tracks` (missing files are left out). `progress(done, total)` is
    called while sizing (one stat per song) and hashing. `cancelled()` is polled between files; when it
    says yes the search stops and the groups found so far (identical files) are returned."""
    stop = cancelled or (lambda: False)
    present = [t for t in tracks if not getattr(t, "missing", False) and not skip_folders.is_skipped(t.path)]
    sizes: dict[int, int | None] = {}
    for t in present:
        if stop():
            return []
        sizes[t.id] = _size(t.path)
    present = [t for t in present if sizes[t.id] is not None]

    # 1. identical content
    by_size: dict[int, list[Track]] = {}
    for t in present:
        by_size.setdefault(sizes[t.id], []).append(t)
    todo = [ts for ts in by_size.values() if len(ts) > 1]
    total, done = sum(len(ts) for ts in todo), 0
    groups: list[DupGroup] = []
    for ts in todo:
        by_hash: dict[str, list[Track]] = {}
        for t in ts:
            if stop():
                return groups
            h = hash_fn(t.path)
            done += 1
            if progress is not None:
                progress(done, total)
            if h is not None:
                by_hash.setdefault(h, []).append(t)
        for same in by_hash.values():
            # one file can show twice only through two paths to it; distinct paths are what we want
            if len({os.path.normcase(os.path.abspath(t.path)) for t in same}) > 1:
                g = DupGroup(SAME_FILE, _order(same, sizes))
                g.keep = g.tracks[0]
                groups.append(g)

    # 2. same song (artist + title + length), in different files; identical copies are already a group
    #    of their own, so only their keeper stands in for them here (a song is never listed twice)
    extra = {t.id for g in groups for t in g.tracks if t is not g.keep}
    by_song: dict[tuple[str, str], list[Track]] = {}
    for t in present:
        if t.id in extra:
            continue
        a, ti = norm(t.artist), norm(t.title)
        if ti:
            by_song.setdefault((a, ti), []).append(t)
    for ts in by_song.values():
        if len(ts) < 2:
            continue
        ts = sorted(ts, key=lambda t: t.duration or 0)
        clusters: list[list[Track]] = []
        for t in ts:
            if clusters and abs((t.duration or 0) - (clusters[-1][-1].duration or 0)) <= DURATION_TOLERANCE:
                clusters[-1].append(t)
            else:
                clusters.append([t])
        for c in clusters:
            if len(c) < 2:
                continue
            g = DupGroup(SAME_SONG, _order(c, sizes))
            g.keep = g.tracks[0]
            groups.append(g)
    return groups
