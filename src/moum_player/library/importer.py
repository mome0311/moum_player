"""P2 import: folders / files / an iTunes or Music library -> the player's own library. Qt-free; the
UI (ui/import_panel.py) runs it on a worker thread and shows the progress.

Two steps, each cancellable between files:

  scan()   find the audio files (File types, m4a only with ffmpeg), read their tags (mutagen), and
           sort out the duplicates against the library and within the batch:
             in_library  the same file (normalised path) is already in the library;
             identical   another file with the same tags and length AND the same bytes (size, then
                         SHA-256) is in the library or earlier in this batch;
             same_song   same title, artist, album and length (±1 s), but a different file (another
                         format or rip) - probably the same song.
           Garbled tags (Shift_JIS read as Latin-1 ...) get a suggested repair (library/mojibake.py).
  run()    import the chosen items: "link" keeps each file where it is; "copy" copies it into the
           music folder as <artist>/<album>/<01 title>.<ext> (the folder layout is a setting). A copy
           never changes the original: it is written to a temporary name next to the target and
           renamed when complete; a cancel removes the unfinished file. Names get the characters
           Windows forbids replaced, and " (2)" when the name is taken by a different file (a file
           with the same bytes already at the target is simply used). Rows are handed to `on_rows`
           in batches (the UI thread stores them in player.db, its only connection).

Which folders moum deck should learn about (D6, library/deck_link.py) comes back in the result:
the music folder for copies, else the folders the songs were imported from.
"""
from __future__ import annotations

import hashlib
import logging
import os
import re
import time
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path

from . import mojibake, single_remix, skip_folders
from .player_db import LibRow, path_key
from .tags import FileTags, read_file_tags

logger = logging.getLogger(__name__)

# File types (Settings › Library). m4a (AAC / ALAC) plays only through ffmpeg. ogg = Ogg Vorbis and Opus.
TYPES: dict[str, tuple[str, ...]] = {"flac": (".flac",), "mp3": (".mp3",), "m4a": (".m4a",), "wav": (".wav",),
                                     "aiff": (".aif", ".aiff"), "ogg": (".ogg", ".oga", ".opus")}
DEFAULT_TYPES = ("flac", "mp3", "m4a", "wav", "aiff", "ogg")
FFMPEG_TYPES = ("m4a",)
# audio-like files moum player does not import (counted, so the summary can say so)
OTHER_AUDIO = {".wma", ".ape", ".wv", ".aac", ".alac", ".m4p", ".m4b", ".mp4", ".dsf",
               ".dff", ".mka", ".aifc", ".mpc", ".tta", ".mp2", ".ac3", ".caf"}
_EXT_TYPE = {e: k for k, exts in TYPES.items() for e in exts}

# Folder layouts for "Copy and organise" (decision: artist/album/01 title.ext is the default)
LAYOUTS = {
    "artist_album_track": "{artist}/{album}/{track} {title}",
    "artist_album": "{artist}/{album}/{title}",
    "artist_dash_album": "{artist} - {album}/{track} {title}",
}
DEFAULT_LAYOUT = "artist_album_track"

# Folders nobody keeps music in (recycle bin, macOS metadata ...) - moum deck's scanner skips them too
_SKIP_DIRS = {"$recycle.bin", "system volume information", ".trashes", ".spotlight-v100", ".fseventsd",
              "__macosx", ".trash", ".temporaryitems", "found.000"}
_BAD_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVED = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)), *(f"lpt{i}" for i in range(1, 10))}
MAX_COMPONENT = 100
COPY_CHUNK = 1024 * 1024
PART_SUFFIX = ".moum-part"

IN_LIBRARY, IDENTICAL, SAME_SONG = "in_library", "identical", "same_song"


class Cancelled(Exception):
    pass


def ext_type(path: str | Path) -> str | None:
    return _EXT_TYPE.get(Path(path).suffix.lower())


def iter_files(root: str | Path, pruned: list | None = None):
    """Every file under `root`, without following symlinks / junctions and without the recycle-bin /
    system folders (moum deck's scanner.iter_files). Unreadable folders are skipped. Folders left out because of
    their name (skip_folders) are appended to `pruned` when given."""
    stack = [str(root)]
    while stack:
        current = stack.pop()
        try:
            with os.scandir(current) as it:
                entries = list(it)
        except OSError:
            continue
        entries.sort(key=lambda e: e.name.casefold())
        dirs = []
        for entry in entries:
            try:
                if entry.is_dir(follow_symlinks=False):
                    junction = getattr(entry, "is_junction", None)
                    if entry.name.lower() in _SKIP_DIRS:
                        continue
                    if skip_folders.skipped_dir(entry.name):
                        if pruned is not None:
                            pruned.append(entry.path)
                        continue
                    if not entry.is_symlink() and not (junction is not None and junction()):
                        dirs.append(entry.path)
                elif entry.is_file(follow_symlinks=True):
                    yield entry.path
            except OSError:
                continue
        stack.extend(reversed(dirs))


def _walk_files(root: str):
    """Like iter_files, but for a folder that is only counted: no links / junctions, no system folders, and the
    folder itself must not be a link either."""
    if os.path.islink(root) or (hasattr(os.path, "isjunction") and os.path.isjunction(root)):
        return
    stack = [root]
    while stack:
        try:
            with os.scandir(stack.pop()) as it:
                entries = list(it)
        except OSError:
            continue
        for e in entries:
            try:
                if e.is_dir(follow_symlinks=False):
                    j = getattr(e, "is_junction", None)
                    if e.name.lower() not in _SKIP_DIRS and not e.is_symlink() and not (j is not None and j()):
                        stack.append(e.path)
                elif e.is_file(follow_symlinks=False):
                    yield e.path
            except OSError:
                continue


def _norm_text(s: str) -> str:
    return " ".join((s or "").casefold().split())


def signature(title: str, artist: str, album: str) -> tuple | None:
    t = _norm_text(title)
    return (t, _norm_text(artist), _norm_text(album)) if t else None


def file_digest(path: str, cancel: Callable[[], bool] | None = None) -> str | None:
    h = hashlib.sha256()
    try:
        with open(path, "rb") as f:
            while True:
                if cancel is not None and cancel():
                    raise Cancelled()
                b = f.read(COPY_CHUNK)
                if not b:
                    break
                h.update(b)
    except OSError:
        return None
    return h.hexdigest()


def _size(path: str) -> int | None:
    try:
        return os.stat(path).st_size
    except OSError:
        return None


class LibraryIndex:
    """What is in the library already (deck's songs and the player's own), for duplicate checks:
    entries are (path, title, artist, album, duration)."""

    def __init__(self, entries: Iterable[tuple[str, str, str, str, float]] = ()):
        self.keys: set[str] = set()
        self.by_sig: dict[tuple, list[tuple[str, float]]] = defaultdict(list)
        for path, title, artist, album, dur in entries:
            self.keys.add(path_key(path))
            sig = signature(title, artist, album)
            if sig is not None:
                self.by_sig[sig].append((path, float(dur or 0.0)))

    def matches(self, sig: tuple | None, dur: float) -> list[str]:
        if sig is None:
            return []
        return [p for p, d in self.by_sig.get(sig, ()) if abs(d - dur) <= 1.0 or not d or not dur]


@dataclass
class Item:
    path: str
    key: str
    tags: FileTags
    fixes: dict = field(default_factory=dict)        # field -> (shown, suggested) - garbled tags
    dup: str = ""                                      # "" | in_library | identical | same_song
    dup_of: str = ""
    added_at: str = ""                                 # from the iTunes library ("Date Added")
    root: str = ""                                     # the folder input it was found under ("" = a file)
    digest: str | None = None

    @property
    def name(self) -> str:
        return os.path.basename(self.path)


@dataclass
class ScanResult:
    items: list[Item] = field(default_factory=list)
    skipped_types: Counter = field(default_factory=Counter)   # extension -> files not imported (type off / unknown)
    needs_ffmpeg: int = 0
    skipped_folders: int = 0       # files left out because a folder above them is one to skip ("_original")
    unreadable: list[tuple[str, str]] = field(default_factory=list)
    itunes_missing: int = 0
    itunes_other: int = 0
    itunes_network: int = 0        # songs of the iTunes library on another computer, not looked at
    cancelled: bool = False
    folder_inputs: list[str] = field(default_factory=list)
    file_inputs: list[str] = field(default_factory=list)
    itunes_xml: str = ""
    music_folder: str = ""

    def count(self, dup: str | None = None) -> int:
        return sum(1 for it in self.items if (it.dup == dup if dup is not None else True))

    @property
    def new(self) -> list[Item]:
        return [it for it in self.items if not it.dup]

    @property
    def duplicates(self) -> list[Item]:
        return [it for it in self.items if it.dup]

    @property
    def garbled(self) -> list[Item]:
        return [it for it in self.items if it.fixes]

    @property
    def total_size(self) -> int:
        return sum(it.tags.size for it in self.items)


ProgressFn = Callable[[str, int, int, str], None]


def scan(inputs: list[str], types=DEFAULT_TYPES, ffmpeg: bool = False, index: LibraryIndex | None = None,
         progress: ProgressFn | None = None, cancel: Callable[[], bool] | None = None,
         itunes=None, itunes_xml: str = "") -> ScanResult:
    """`inputs`: folders and files (drag and drop, Add folder…, Add files…). `itunes`: a parsed
    itunes_xml.ITunesLibrary instead (its tracks are the files; its values fill empty tags)."""
    res = ScanResult(itunes_xml=str(itunes_xml or ""))
    index = index or LibraryIndex()
    cancel = cancel or (lambda: False)
    progress = progress or (lambda *_a: None)
    enabled = {t for t in types if t in TYPES and (t not in FFMPEG_TYPES or ffmpeg)}

    # 1. the files
    found: list[tuple[str, str, object]] = []     # (path, root, itunes track)
    seen: set[str] = set()

    skipped_seen: set[str] = set()                 # a skipped file is counted once, however many inputs reach it

    def note_skipped(path: str) -> None:
        skipped_seen.add(path_key(os.path.abspath(path)))
        res.skipped_folders = len(skipped_seen)

    def take(path: str, root: str, extra=None) -> None:
        name = os.path.basename(path)
        if name.startswith("._"):                  # macOS AppleDouble sidecars
            return
        ext = os.path.splitext(name)[1].lower()
        if skip_folders.is_skipped(path):          # "_original": the pre-conversion copy of a song (see skip_folders)
            if ext in _EXT_TYPE or ext in OTHER_AUDIO:
                note_skipped(path)
            return
        kind = _EXT_TYPE.get(ext)
        if kind is None:
            if ext in OTHER_AUDIO:
                res.skipped_types[ext] += 1
            return
        if kind not in enabled:
            if kind in FFMPEG_TYPES and kind in types and not ffmpeg:
                res.needs_ffmpeg += 1
            else:
                res.skipped_types[ext] += 1
            return
        k = path_key(path)
        if k in seen:
            return
        seen.add(k)
        found.append((os.path.abspath(path), root, extra))

    if itunes is not None:
        res.itunes_missing, res.itunes_other = itunes.missing, itunes.other
        res.itunes_network = getattr(itunes, "network", 0)
        res.music_folder = str(itunes.music_folder) if itunes.music_folder else ""
        for n, t in enumerate(itunes.tracks):
            if cancel():
                res.cancelled = True
                return res
            take(str(t.path), "", t)
            if n % 500 == 0:
                progress("finding", len(found), 0, "")
    for inp in inputs:
        p = os.path.abspath(str(inp))
        if os.path.isdir(p):
            res.folder_inputs.append(p)
            pruned: list[str] = []
            for n, f in enumerate(iter_files(p, pruned)):
                if cancel():
                    res.cancelled = True
                    return res
                take(f, p)
                if n % 500 == 0:
                    progress("finding", len(found), 0, "")
            for d in pruned:                       # songs inside the folders left out by name: only counted
                for f in _walk_files(d):
                    if cancel():
                        res.cancelled = True
                        return res
                    if not os.path.basename(f).startswith("._") and (
                            os.path.splitext(f)[1].lower() in _EXT_TYPE or os.path.splitext(f)[1].lower() in OTHER_AUDIO):
                        note_skipped(f)
                progress("finding", len(found), 0, "")
        elif os.path.isfile(p):
            res.file_inputs.append(p)
            take(p, "")
    progress("finding", len(found), 0, "")

    # 2. tags, garbled text, duplicates
    total = len(found)
    batch_sigs: dict[tuple, list[Item]] = defaultdict(list)
    for n, (path, root, xt) in enumerate(found, 1):
        if cancel():
            res.cancelled = True
            break
        tags = read_file_tags(path)
        if tags.error:
            res.unreadable.append((path, tags.error))
            progress("reading", n, total, os.path.basename(path))
            continue
        it = Item(path=path, key=path_key(path), tags=tags, root=root)
        if xt is not None:
            for f, v in (("title", xt.title), ("artist", xt.artist), ("album", xt.album), ("genre", xt.genre),
                         ("album_artist", xt.album_artist)):
                if not getattr(tags, f) and v:
                    setattr(tags, f, v)
            for f, v in (("year", xt.year), ("track_number", xt.track_number), ("disc_number", xt.disc_number)):
                if getattr(tags, f) is None and v is not None:
                    setattr(tags, f, v)
            if not tags.duration and xt.duration_sec:
                tags.duration = xt.duration_sec
            if tags.bpm is None and getattr(xt, "bpm", None):
                tags.bpm = float(xt.bpm)
            it.added_at = xt.date_added
        it.fixes = mojibake.check(tags.text_fields())
        _classify(it, index, batch_sigs, cancel)
        res.items.append(it)
        progress("reading", n, total, it.name)
    return res


def _shown(it: Item, f: str) -> str:
    """The value the song will show: the suggested repair where there is one."""
    fx = it.fixes.get(f)
    return fx[1] if fx else getattr(it.tags, f)


def _classify(it: Item, index: LibraryIndex, batch_sigs: dict, cancel) -> None:
    if it.key in index.keys:
        it.dup, it.dup_of = IN_LIBRARY, it.path
        return
    t = it.tags
    sigs = {signature(t.title, t.artist, t.album), signature(_shown(it, "title"), _shown(it, "artist"),
                                                             _shown(it, "album"))}
    sigs.discard(None)
    for sig in sigs:
        for other in index.matches(sig, t.duration):
            if _size(other) == t.size and t.size:
                if it.digest is None:
                    it.digest = file_digest(it.path, cancel)
                if it.digest is not None and file_digest(other, cancel) == it.digest:
                    it.dup, it.dup_of = IDENTICAL, other
                    return
            if not it.dup:
                it.dup, it.dup_of = SAME_SONG, other
        for prev in batch_sigs.get(sig, ()):
            if abs(prev.tags.duration - t.duration) > 1.0 and prev.tags.duration and t.duration:
                continue
            if prev.tags.size == t.size:
                if it.digest is None:
                    it.digest = file_digest(it.path, cancel)
                if prev.digest is None:
                    prev.digest = file_digest(prev.path, cancel)
                if it.digest is not None and it.digest == prev.digest:
                    it.dup, it.dup_of = IDENTICAL, prev.path
                    return
            if not it.dup:
                it.dup, it.dup_of = SAME_SONG, prev.path
    for sig in sigs:
        batch_sigs[sig].append(it)


# ---- names for "Copy and organise" ---------------------------------------------------------------------------
def safe_component(text: str, fallback: str) -> str:
    """A file / folder name Windows (and macOS) accepts: forbidden characters -> "_", no trailing
    dots or spaces, no device names (CON, NUL ...), at most MAX_COMPONENT characters."""
    s = _BAD_CHARS.sub("_", text or "")
    s = " ".join(s.split())
    s = s.strip().rstrip(". ").lstrip()
    if not s or set(s) <= {"_", "."}:
        s = fallback
    if s.split(".")[0].lower() in _RESERVED:
        s = s + "_"
    if len(s) > MAX_COMPONENT:
        s = s[:MAX_COMPONENT].rstrip(". ")
    return s


def _album_groups(items: list[Item], fixed: bool) -> dict[str, dict]:
    """Per album (casefolded name): its artists and whether it has more than one disc."""
    g: dict[str, dict] = defaultdict(lambda: {"artists": set(), "discs": set(), "count": 0})
    for it in items:
        album = _value(it, "album", fixed)
        if not album:
            continue
        d = g[album.casefold()]
        d["count"] += 1
        d["artists"].add((_value(it, "album_artist", fixed) or _value(it, "artist", fixed)).casefold())
        d["discs"].add(it.tags.disc_number or 1)
    return g


def _value(it: Item, f: str, fixed: bool) -> str:
    return _shown(it, f) if fixed else getattr(it.tags, f)


def remix_values(it: Item, fixed: bool = True) -> dict:
    from .lookup_names import is_various

    v = {f: _value(it, f, fixed) for f in ("title", "artist", "album", "album_artist")}
    v["compilation"] = is_various(v["album_artist"])        # a Various Artists album is a compilation
    return v


def album_counts(tracks) -> Counter:
    """Songs per album (casefolded name) of Track-like objects: what the "only song of its album" rule counts."""
    return Counter((t.album or "").casefold() for t in tracks if getattr(t, "album", ""))


def is_remix_item(it: Item, groups: dict | None = None, fixed: bool = True) -> bool:
    """Is it an unofficial single remix (library/single_remix.py)? `groups`: _album_groups of the batch / library."""
    album = _value(it, "album", fixed)
    g = (groups or {}).get(album.casefold()) if album else None
    return single_remix.is_single_remix(remix_values(it, fixed), g["count"] if g is not None else None)


def relative_target(it: Item, layout: str = DEFAULT_LAYOUT, groups: dict | None = None, fixed: bool = True,
                    remix_dir: str | None = None, is_remix: bool | None = None) -> str:
    """<artist>/<album>/<01 title>.<ext> (by `layout`), each part made safe. With `remix_dir` ("Remix"), an
    unofficial single remix goes to <original artist>/<remix_dir>/<the same file name> instead."""
    pattern = LAYOUTS.get(layout, LAYOUTS[DEFAULT_LAYOUT])
    t = it.tags
    album = _value(it, "album", fixed)
    artist = _value(it, "album_artist", fixed) or _value(it, "artist", fixed)
    g = (groups or {}).get(album.casefold()) if album else None
    if g is not None and not _value(it, "album_artist", fixed) and len(g["artists"]) > 1:
        artist = "Various Artists"
    title = _value(it, "title", fixed) or Path(it.path).stem
    track = ""
    if t.track_number:
        track = f"{t.track_number:02d}"
        if g is not None and len(g["discs"]) > 1 and t.disc_number:
            track = f"{t.disc_number}-{track}"
    ext = Path(it.path).suffix.lower()
    parts = []
    for i, piece in enumerate(pattern.split("/")):
        last = i == len(pattern.split("/")) - 1
        text = piece.format(artist=artist or "", album=album or "", track=track, title=title).strip()
        if not last:
            if "{artist}" in piece and "{album}" in piece:
                text = " - ".join(x for x in (artist, album) if x) or ""
                fb = "Unknown Artist"
            else:
                fb = "Unknown Artist" if "{artist}" in piece else "Unknown Album"
            parts.append(safe_component(text, fb))
        else:
            name = safe_component(text, "Untitled")
            room = MAX_COMPONENT - len(ext)
            parts.append(name[:room].rstrip(". ") + ext)
    if remix_dir and (is_remix_item(it, groups, fixed) if is_remix is None else is_remix):
        folder = safe_component(single_remix.original_artist(remix_values(it, fixed)), "Unknown Artist")
        return os.path.join(folder, safe_component(remix_dir, single_remix.DEFAULT_DIR), parts[-1])
    return os.path.join(*parts)


def _same_bytes(a: str, b: str, cancel) -> bool:
    if _size(a) != _size(b):
        return False
    da = file_digest(a, cancel)
    return da is not None and da == file_digest(b, cancel)


def _inside(path: str, root: str) -> bool:
    """Is `path` inside the folder `root` (normalised, case-insensitive on Windows)?"""
    if not root:
        return False
    p, r = path_key(path), path_key(root)
    return p.startswith(r.rstrip("\\/") + os.sep)


def unique_target(target: str, src: str, taken: set[str], cancel=None) -> tuple[str, bool]:
    """(the path to copy to, True when an identical file is already there). " (2)", " (3)" ... are
    added while the name belongs to a different file or to another song of this import."""
    base, ext = os.path.splitext(target)
    n = 1
    cand = target
    while True:
        k = path_key(cand)
        if k not in taken:
            if not os.path.exists(cand):
                return cand, False
            if os.path.isfile(cand) and _same_bytes(src, cand, cancel):
                return cand, True
        n += 1
        cand = f"{base} ({n}){ext}"


def copy_file(src: str, dst: str, cancel: Callable[[], bool] | None = None) -> None:
    """Copy without touching `src`: into dst + PART_SUFFIX, then renamed; a cancel / error removes
    the partial file. Keeps the modification time (shutil.copystat)."""
    import shutil

    os.makedirs(os.path.dirname(dst), exist_ok=True)
    part = dst + PART_SUFFIX
    try:
        with open(src, "rb") as fi, open(part, "xb") as fo:
            while True:
                if cancel is not None and cancel():
                    raise Cancelled()
                b = fi.read(COPY_CHUNK)
                if not b:
                    break
                fo.write(b)
        try:
            shutil.copystat(src, part)
        except OSError:
            pass
        os.replace(part, dst)
    except BaseException:
        try:
            os.remove(part)
        except OSError:
            pass
        raise


@dataclass
class RunResult:
    added: list[LibRow] = field(default_factory=list)
    reused: int = 0                                  # copy: an identical file was already at the target
    failed: list[tuple[str, str]] = field(default_factory=list)
    skipped: int = 0                                 # duplicates skipped
    cancelled: bool = False
    folders: list[str] = field(default_factory=list)  # for Settings › Library
    deck_folders: list[str] = field(default_factory=list)  # the folders to add to moum deck (D6): not OGG-only ones
    fixes: dict = field(default_factory=dict)        # new path -> {field: repaired value}
    seconds: float = 0.0


def chosen(scan_res: ScanResult, duplicates: str = "skip", mode: str = "link") -> list[Item]:
    """The items to import: duplicates skipped unless asked; a song already in the library is
    never registered again in place."""
    out = []
    for it in scan_res.items:
        if it.dup and duplicates != "import":
            continue
        if it.dup == IN_LIBRARY and mode != "copy":
            continue
        out.append(it)
    return out


def link_folders(scan_res: ScanResult, items: list[Item]) -> list[str]:
    """The folders "Keep in place" imported from: the folders given; for loose files their own
    folders; for an iTunes library its Music Folder (iTunes Media) when the songs are inside it."""
    from .deck_link import collapse, is_under

    out = list(scan_res.folder_inputs)
    mf = scan_res.music_folder
    for it in items:
        if it.root:
            continue
        if mf and is_under(it.path, mf):
            out.append(mf)
        else:
            out.append(os.path.dirname(it.path))
    return collapse(out)


def deck_folders(folders: list[str], paths: list[str]) -> list[str]:
    """The folders worth adding to moum deck: those holding at least one imported song that moum deck can
    play. moum deck does not play OGG (Ogg Vorbis / Opus), so a folder of only OGG songs is left out (O4)."""
    from ..audio.sources import OGG_EXTENSIONS
    from .deck_link import is_under

    playable = [p for p in paths if os.path.splitext(p)[1].lower() not in OGG_EXTENSIONS]
    return [f for f in folders if any(is_under(p, f) for p in playable)]


def run(scan_res: ScanResult, mode: str = "link", dest_root: str | Path = "", layout: str = DEFAULT_LAYOUT,
        duplicates: str = "skip", fix_garbled: bool = True, on_rows: Callable[[list[LibRow], dict], None] | None = None,
        progress: ProgressFn | None = None, cancel: Callable[[], bool] | None = None, batch: int = 250,
        remix_dir: str | None = None, known_albums: Counter | None = None) -> RunResult:
    t0 = time.perf_counter()
    cancel = cancel or (lambda: False)
    progress = progress or (lambda *_a: None)
    res = RunResult()
    items = chosen(scan_res, duplicates, mode)
    res.skipped = len(scan_res.items) - len(items)
    groups = _album_groups(items, fix_garbled) if mode == "copy" else {}
    for album, g in groups.items():               # songs of the album already in the library count too
        g["count"] += (known_albums or {}).get(album, 0)
    taken: set[str] = set()
    pending: list[LibRow] = []
    pending_fix: dict = {}
    dest_root = os.path.abspath(str(dest_root)) if mode == "copy" else ""
    total = len(items)

    def flush():
        if pending and on_rows is not None:
            on_rows(list(pending), dict(pending_fix))
        pending.clear()
        pending_fix.clear()

    for n, it in enumerate(items, 1):
        if cancel():
            res.cancelled = True
            break
        progress("copying" if mode == "copy" else "adding", n - 1, total, it.name)
        final = it.path
        try:
            if mode == "copy" and _inside(it.path, dest_root):
                res.reused += 1                      # already in the library folder: kept where it is
            elif mode == "copy":
                rel = relative_target(it, layout, groups, fix_garbled, remix_dir)
                target, exists = unique_target(os.path.join(dest_root, rel), it.path, taken, cancel)
                taken.add(path_key(target))
                if exists:
                    res.reused += 1
                else:
                    copy_file(it.path, target, cancel)
                final = target
        except Cancelled:
            res.cancelled = True
            break
        except OSError as exc:
            res.failed.append((it.path, exc.strerror or str(exc)))
            continue
        t = it.tags
        try:
            st = os.stat(final)
            size, mtime = int(st.st_size), float(st.st_mtime)
        except OSError:
            size, mtime = t.size, t.mtime
        row = LibRow(path=final, title=t.title, artist=t.artist, album=t.album, album_artist=t.album_artist,
                     genre=t.genre, year=t.year, track_number=t.track_number, disc_number=t.disc_number,
                     duration=t.duration, file_format=t.file_format, size=size, mtime=mtime,
                     origin=it.path if mode == "copy" else None,
                     mode="copy" if mode == "copy" else ("itunes" if scan_res.itunes_xml else "link"),
                     added_at=it.added_at or "", scanned_at=_now(),
                     bpm=t.bpm, musical_key=t.key or "", bpm_origin="tag" if (t.bpm or t.key) else None,
                     label=t.label, catalog_no=t.catalog_no)
        res.added.append(row)
        pending.append(row)
        if fix_garbled and it.fixes:
            fx = {f: s for f, (_shown_v, s) in it.fixes.items()}
            res.fixes[final] = fx
            pending_fix[final] = fx
        if len(pending) >= batch:
            flush()
    flush()
    progress("done", len(res.added), total, "")
    if res.added:
        if mode == "copy":
            res.folders = [dest_root]
        else:
            done = {r.key for r in res.added}
            res.folders = link_folders(scan_res, [it for it in items if it.key in done])
        res.deck_folders = deck_folders(res.folders, [r.path for r in res.added])
    res.seconds = time.perf_counter() - t0
    return res


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S")


# ---- Rescan library ------------------------------------------------------------------------------------------------
@dataclass
class RescanResult:
    updated: list[LibRow] = field(default_factory=list)   # rows whose file changed (tags read again) / came back
    missing: list[LibRow] = field(default_factory=list)   # rows whose file is gone (newly)
    unchanged: int = 0
    checked: int = 0
    cancelled: bool = False


def rescan(rows: list[LibRow], progress: ProgressFn | None = None,
           cancel: Callable[[], bool] | None = None) -> RescanResult:
    """Look at every song of the player's own library: a missing file is flagged, a changed one
    (size or modification time) has its tags read again; unchanged files are not opened."""
    cancel = cancel or (lambda: False)
    progress = progress or (lambda *_a: None)
    res = RescanResult()
    total = len(rows)
    rows = skip_folders.keep(rows, lambda r: r.path)     # songs inside a skipped folder are neither read nor flagged
    total = len(rows)
    for n, r in enumerate(rows, 1):
        if cancel():
            res.cancelled = True
            break
        try:
            st = os.stat(r.path)
        except OSError:
            if not r.missing:
                r2 = LibRow(**{**r.__dict__, "missing": True})
                res.missing.append(r2)
            else:
                res.unchanged += 1
            res.checked += 1
            progress("rescan", n, total, os.path.basename(r.path))
            continue
        if not r.missing and r.size == st.st_size and r.mtime is not None and abs(r.mtime - st.st_mtime) < 1e-3:
            res.unchanged += 1
        else:
            t = read_file_tags(r.path)
            r2 = LibRow(**{**r.__dict__})
            r2.missing = False
            r2.size, r2.mtime = int(st.st_size), float(st.st_mtime)
            if not t.error:
                for f in ("title", "artist", "album", "album_artist", "genre", "year", "track_number", "disc_number",
                          "duration", "file_format", "label", "catalog_no"):
                    setattr(r2, f, getattr(t, f))
                if r2.bpm is None and not r2.musical_key and (t.bpm or t.key):
                    r2.bpm, r2.musical_key, r2.bpm_origin = t.bpm, t.key, "tag"
            r2.scanned_at = _now()
            res.updated.append(r2)
        res.checked += 1
        progress("rescan", n, total, os.path.basename(r.path))
    return res
