"""Edit > Convert...: turn songs into another audio format, in place of the old file.

Pure logic (no Qt): `plan` decides per song what happens (or why it is skipped), `run` (worker thread: files
only, never player.db) encodes with library/transcode.py and then deals with the original - moved to the
backup folder (same relative path as inside the library) or sent to the Recycle Bin - and `apply` (UI thread)
re-points player.db: PlayerDB.relocate keeps the song's row, edits ("overrides"), play count / resume and, for
songs moum deck has, records the move that the automatic relink (R4, ui/deck_relink_ui.py) uses to re-point
deck's row and keep its cues. moum deck's own database is never opened here.

A file is converted completely or not at all: when the original cannot be put away, the new file is removed
again and the song stays as it was.
"""
from __future__ import annotations

import logging
import os
import shutil
from dataclasses import dataclass, field
from pathlib import Path

from . import transcode as T
from .player_db import PlayerDBError, path_key

logger = logging.getLogger(__name__)

SKIP_SAME, SKIP_MISSING, SKIP_UNSUPPORTED, SKIP_FFMPEG, SKIP_EXISTS, SKIP_PLAYING, SKIP_PATH, SKIP_DUP = (
    "same", "missing", "unsupported", "ffmpeg", "exists", "playing", "path", "duplicate")
SKIP_TEXT = {
    SKIP_SAME: "Already in this format",
    SKIP_MISSING: "The file is missing",
    SKIP_UNSUPPORTED: "This format cannot be converted",
    SKIP_FFMPEG: "Needs ffmpeg to be read",
    SKIP_EXISTS: "A file with the new name already exists",
    SKIP_PLAYING: "Playing now",
    SKIP_PATH: "Not a file on this PC",
    SKIP_DUP: "Another song would get the same new name",
}
_READABLE = {".wav", ".aiff", ".aif", ".flac", ".mp3", ".ogg", ".oga", ".opus"}
_NEEDS_FFMPEG = {".m4a", ".alac", ".aac"}
DECK_NOTE = ("moum deck: its song locations are updated automatically when moum deck is closed (cues are kept; "
             "lossy formats can shift cue positions slightly).")


def ext_of(path: str) -> str:
    e = Path(path).suffix.lower()
    return ".aiff" if e == ".aif" else e


@dataclass
class Item:
    track: object                  # a library Track (path, own, title ...)
    src: str
    dst: str = ""
    skip: str = ""                 # "" = will be converted, else a SKIP_* code

    @property
    def from_ext(self) -> str:
        return ext_of(self.src)


@dataclass
class Result:
    item: Item
    ok: bool = False
    error: str = ""
    backup: str = ""               # where the original went (backup on)
    recycled: bool = False         # the original is in the Recycle Bin (backup off)


# ---- planning ------------------------------------------------------------------------------------------------
def plan(tracks, fmt: str, playing: str = "", ffmpeg: bool | None = None, taken: set | None = None) -> list[Item]:
    """One Item per song, in order. Nothing is touched. `playing`: the song playing now (Windows keeps it
    open, so it is left alone)."""
    target_ext = T.FORMATS[fmt].ext
    have_ff = T.find_ffmpeg() is not None if ffmpeg is None else ffmpeg
    playing_key = path_key(playing) if playing else ""
    out: list[Item] = []
    claimed: set[str] = set()
    taken = set(taken or ())                      # path keys of songs the library already has (relocate refuses them)
    for t in tracks:
        src = t.path
        it = Item(t, src, str(Path(src).with_suffix(target_ext)))
        e = ext_of(src)
        if not os.path.isabs(src):
            it.skip = SKIP_PATH
        elif e == target_ext:
            it.skip = SKIP_SAME
        elif e not in _READABLE and e not in _NEEDS_FFMPEG:
            it.skip = SKIP_UNSUPPORTED
        elif e in _NEEDS_FFMPEG and not have_ff:
            it.skip = SKIP_FFMPEG
        elif not os.path.isfile(src):
            it.skip = SKIP_MISSING
        elif playing_key and path_key(src) == playing_key:
            it.skip = SKIP_PLAYING
        elif os.path.exists(it.dst) or path_key(it.dst) in taken:
            it.skip = SKIP_EXISTS
        elif path_key(it.dst) in claimed:
            it.skip = SKIP_DUP
        if not it.skip:
            claimed.add(path_key(it.dst))
        out.append(it)
    return out


# ---- the backup folder ---------------------------------------------------------------------------------------
def _norm(p: str) -> str:
    return os.path.normcase(os.path.normpath(os.path.abspath(p)))


def _inside(path: str, root: str) -> bool:
    p, r = _norm(path), _norm(root)
    return p == r or p.startswith(r.rstrip("\\/") + os.sep)


def library_roots(*groups) -> list[str]:
    """The library folders (the import folder, folders added to the player, folders moum deck scans), without
    duplicates and empties."""
    out: list[str] = []
    seen: set[str] = set()
    for g in groups:
        for r in ([g] if isinstance(g, str) else g):
            if r and _norm(r) not in seen:
                seen.add(_norm(r))
                out.append(str(r))
    return out


def backup_problem(backup_dir: str, roots: list[str]) -> str:
    """"" when `backup_dir` can be used, else why not (shown to the user). It must be outside the library:
    neither inside a library folder, nor holding one."""
    if not backup_dir or not backup_dir.strip():
        return "Choose a backup folder."
    if not os.path.isabs(backup_dir):
        return "The backup folder must be a full path."
    for r in roots:
        if _inside(backup_dir, r):
            return "The backup folder is inside the library. Choose a folder outside it."
        if _inside(r, backup_dir):
            return "The backup folder contains the library. Choose a folder outside it."
    return ""


def backup_target(src: str, backup_dir: str, roots: list[str]) -> str:
    """<backup>/<path of src relative to the library folder holding it>; a song outside every library folder
    keeps its whole path (without the drive) so that two such songs never meet."""
    best = ""
    for r in roots:
        if _inside(src, r) and len(_norm(r)) > len(_norm(best) if best else ""):
            best = r
    if best:
        rel = os.path.relpath(_norm_keep_case(src), _norm_keep_case(best))
    else:
        drive, tail = os.path.splitdrive(os.path.abspath(src))
        rel = os.path.join(drive.strip(":\\/").replace("\\", "_").replace("/", "_") or "_", tail.lstrip("\\/"))
    return os.path.join(backup_dir, rel)


def _norm_keep_case(p: str) -> str:
    return os.path.normpath(os.path.abspath(p))


def _unique(path: str) -> str:
    if not os.path.exists(path):
        return path
    stem, ext = os.path.splitext(path)
    n = 2
    while os.path.exists(f"{stem} ({n}){ext}"):
        n += 1
    return f"{stem} ({n}){ext}"


# ---- running (worker thread) ---------------------------------------------------------------------------------
@dataclass
class Outcome:
    results: list[Result] = field(default_factory=list)
    cancelled: bool = False
    total: int = 0

    @property
    def done(self) -> list[Result]:
        return [r for r in self.results if r.ok]

    @property
    def failed(self) -> list[Result]:
        return [r for r in self.results if not r.ok]


def run(items: list[Item], fmt: str, quality: dict | None, backup_dir: str | None, roots: list[str],
        cancel=None, progress=None, recycle_fn=None) -> Outcome:
    """Convert the items without a skip reason. `backup_dir` None = no backup (the original goes to the
    Recycle Bin). `cancel()` is polled between files and inside the encoder; `progress(i, n)`. Files only:
    nothing here touches player.db. Each result is complete or untouched."""
    todo = [i for i in items if not i.skip]
    out = Outcome(total=len(todo))
    if backup_dir is not None:
        problem = backup_problem(backup_dir, roots)
        if problem:
            raise T.TranscodeError(problem)
    from ..platform.recycle import can_recycle
    if recycle_fn is None:
        from ..platform.recycle import recycle as recycle_fn
    for n, it in enumerate(todo):
        if cancel is not None and cancel():
            out.cancelled = True
            break
        if progress is not None:
            progress(n, len(todo))
        res = Result(it)
        out.results.append(res)
        try:
            if os.path.exists(it.dst):                 # appeared since the preview: never overwrite
                res.error = SKIP_TEXT[SKIP_EXISTS]
                continue
            if backup_dir is None and not can_recycle(it.src):
                res.error = "This drive has no Recycle Bin. Turn on the backup, or move the file first."
                continue
            try:
                T.encode_file(Path(it.src), Path(it.dst), fmt, quality, True, cancel)
            except T.TranscodeCancelled:
                out.results.pop()
                out.cancelled = True
                break
            err = _put_original_away(res, backup_dir, roots, recycle_fn)
            if err:
                try:
                    os.remove(it.dst)                  # all or nothing: the song stays as it was
                except OSError:
                    pass
                res.error = err
                res.backup, res.recycled = "", False
                continue
            res.ok = True
        except T.TranscodeError as exc:
            res.error = str(exc)
        except Exception as exc:  # noqa: BLE001 - a bad file never stops the others
            logger.warning("convert failed: %s", it.src, exc_info=True)
            res.error = str(exc) or exc.__class__.__name__
    if progress is not None:
        progress(len(out.results), len(todo))
    return out


def _put_original_away(res: Result, backup_dir, roots, recycle_fn) -> str:
    src = res.item.src
    if backup_dir is not None:
        target = _unique(backup_target(src, backup_dir, roots))
        try:
            os.makedirs(os.path.dirname(target), exist_ok=True)
            shutil.move(src, target)
        except OSError as exc:
            try:
                if os.path.exists(src) and os.path.exists(target):
                    os.remove(target)                  # a half-copied backup
            except OSError:
                pass
            return f"The original could not be moved to the backup folder: {exc.strerror or exc}"
        res.backup = target
        return ""
    done, failed = recycle_fn([src])
    if failed or os.path.exists(src):
        return "The original could not be sent to the Recycle Bin (it may be in use)."
    res.recycled = True
    return ""


# ---- applying (UI thread) ------------------------------------------------------------------------------------
def apply(pdb, results: list[Result]) -> int:
    """Point player.db at the new files: PlayerDB.relocate for every converted song (own and moum deck's: the
    song keeps its library row / added date, edits, play count and cover; the move is recorded for deck's
    row), then the new file's format / size / modified time on the library row. Returns songs updated.
    Raises PlayerDBError (nothing changed in player.db; the caller puts the files back with `rollback`)."""
    ok = [r for r in results if r.ok]
    if not ok:
        return 0
    n = pdb.relocate([(r.item.src, r.item.dst) for r in ok])
    facts = {}
    for r in ok:
        try:
            st = os.stat(r.item.dst)
            facts[path_key(r.item.dst)] = {"file_format": ext_of(r.item.dst).lstrip("."), "size": st.st_size,
                                           "mtime": st.st_mtime}
        except OSError:
            pass
    try:
        pdb.set_library_values(facts)
    except PlayerDBError:
        logger.warning("convert: library facts not updated", exc_info=True)       # a Rescan fixes them
    return len(ok)


def rollback(results: list[Result]) -> list[Result]:
    """Undo the file part of results whose player.db update failed: the new file is removed and a backed-up
    original goes back. An original in the Recycle Bin cannot be restored from here: it is returned."""
    stuck: list[Result] = []
    for r in results:
        if not r.ok:
            continue
        if r.backup and os.path.exists(r.backup) and not os.path.exists(r.item.src):
            try:
                shutil.move(r.backup, r.item.src)
                os.remove(r.item.dst)
            except OSError:
                stuck.append(r)
        else:
            stuck.append(r)
    return stuck
