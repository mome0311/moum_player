"""Export to a drive (or folder) the way moum deck reads a USB: the music files plus the drive's own
library database `<root>/.moum_deck/library.db` (moum deck F-16: track paths relative to the drive,
so cue points / loops / grids / playlists travel with it to another PC or OS).

How it matches moum deck (read from moum deck's source, library/db.py + scanner.py + paths.py):
  * the database is created with moum deck's own CREATE statements (copied from this PC's
    local_library.db, so the schema is exactly deck's; a built-in copy is used when there is no local
    library). PRAGMA user_version is never written (deck sets it itself); an existing store's is left
    alone. Rollback journal (deck keeps USB stores out of WAL).
  * tracks.rel_path = the file's path relative to the drive root, written the way deck's scanner
    writes it on this OS (str(path.relative_to(root))) - so a later scan in moum deck finds the
    same rows instead of adding a second copy of every song;
  * scan_state gets each copied file's mtime and meta.tag_schema deck's tag-reader version, so
    deck's scanner treats the rows as already read and keeps the metadata written here (the
    edits made in moum player) instead of re-reading the files' tags;
  * analysis (hot cues, saved loops, beat grid, waveform cache) comes from moum deck's local
    library, read-only. A song the local library has no analysis for keeps whatever the drive
    already had (e.g. cues set in moum deck while playing from the drive).

Sync (the mock-up's SYNC): "add" copies new and changed files and leaves everything else alone;
"mirror" also removes songs this export put on the drive earlier and that are no longer exported
(only those - files the export never wrote are never touched; the list lives in
`.moum_deck/moum_player_export.json`). New / changed / unchanged = file missing / size or mtime
different (2 s tolerance: FAT keeps 2 s) / same.

Never writes moum deck's local library; nothing outside `root` is written.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import sqlite3
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from .export_common import DeckExtras, ExportPlaylist, ExportTrack, camelot, safe_part
from .player_db import path_key

STORE_DIR = ".moum_deck"
STORE_DB = "library.db"
SIDECAR = "moum_player_export.json"
LOG_FILE = "moum_player_export.log"
MUSIC_DIR = "Music"
MTIME_SLACK = 2.0
DEFAULT_TAG_SCHEMA = "4"                  # moum deck 4: tracks has album_artist / label / catalog_no (DECK_ANSWER_02 R3)
CHUNK = 1024 * 1024

NEW, CHANGED, UNCHANGED, MISSING = "new", "changed", "unchanged", "missing"

# moum deck's schema (library/db.py SCHEMA + INDEXES, with the additive columns already in) - only used
# when this PC has no moum deck library to copy the exact statements from. deck adds anything newer
# itself the first time it opens the drive.
FALLBACK_SCHEMA = """
CREATE TABLE IF NOT EXISTS tracks (
    id INTEGER PRIMARY KEY AUTOINCREMENT, rel_path TEXT UNIQUE NOT NULL, title TEXT DEFAULT '',
    artist TEXT DEFAULT '', album TEXT DEFAULT '', genre TEXT DEFAULT '', year INTEGER,
    duration_sec REAL DEFAULT 0, bpm REAL, musical_key TEXT DEFAULT '', rating INTEGER DEFAULT 0,
    comment TEXT DEFAULT '', added_at TEXT NOT NULL, file_format TEXT DEFAULT '', bitrate INTEGER,
    has_artwork INTEGER DEFAULT 0, track_number INTEGER, disc_number INTEGER, file_added_at TEXT,
    album_artist TEXT DEFAULT '', label TEXT DEFAULT '', catalog_no TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS cue_points (
    id INTEGER PRIMARY KEY AUTOINCREMENT, track_id INTEGER NOT NULL REFERENCES tracks(id) ON DELETE CASCADE,
    idx INTEGER NOT NULL, position_sec REAL NOT NULL, color TEXT DEFAULT '#3B82F6', name TEXT DEFAULT '',
    UNIQUE(track_id, idx));
CREATE TABLE IF NOT EXISTS loops (
    id INTEGER PRIMARY KEY AUTOINCREMENT, track_id INTEGER NOT NULL REFERENCES tracks(id) ON DELETE CASCADE,
    start_sec REAL NOT NULL, end_sec REAL NOT NULL, name TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS beatgrid (
    track_id INTEGER PRIMARY KEY REFERENCES tracks(id) ON DELETE CASCADE, bpm REAL NOT NULL,
    first_beat_sec REAL NOT NULL, analysis_version INTEGER DEFAULT 1, analysed_bpm REAL,
    analysed_first_beat_sec REAL);
CREATE TABLE IF NOT EXISTS waveform_cache (
    track_id INTEGER PRIMARY KEY REFERENCES tracks(id) ON DELETE CASCADE, bucket_size INTEGER NOT NULL,
    samplerate INTEGER NOT NULL, peaks BLOB NOT NULL);
CREATE TABLE IF NOT EXISTS playlists (
    id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT);
CREATE TABLE IF NOT EXISTS playlist_tracks (
    playlist_id INTEGER NOT NULL REFERENCES playlists(id) ON DELETE CASCADE,
    track_id INTEGER NOT NULL REFERENCES tracks(id) ON DELETE CASCADE, position INTEGER NOT NULL,
    PRIMARY KEY (playlist_id, track_id));
CREATE TABLE IF NOT EXISTS play_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT, track_id INTEGER NOT NULL REFERENCES tracks(id) ON DELETE CASCADE,
    played_at TEXT NOT NULL, source TEXT DEFAULT 'deck');
CREATE TABLE IF NOT EXISTS scan_state (rel_path TEXT PRIMARY KEY, mtime REAL NOT NULL);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS library_sources (
    id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL, path TEXT NOT NULL, last_scanned TEXT DEFAULT '',
    UNIQUE(kind, path));
CREATE TABLE IF NOT EXISTS source_tracks (
    source_id INTEGER NOT NULL REFERENCES library_sources(id) ON DELETE CASCADE,
    track_id INTEGER NOT NULL REFERENCES tracks(id) ON DELETE CASCADE, PRIMARY KEY (source_id, track_id));
CREATE INDEX IF NOT EXISTS idx_tracks_title ON tracks(title);
CREATE INDEX IF NOT EXISTS idx_tracks_artist ON tracks(artist);
CREATE INDEX IF NOT EXISTS idx_tracks_album ON tracks(album);
CREATE INDEX IF NOT EXISTS idx_tracks_added_at ON tracks(added_at);
CREATE INDEX IF NOT EXISTS idx_playlist_tracks_order ON playlist_tracks(playlist_id, position);
CREATE INDEX IF NOT EXISTS idx_playlist_tracks_track ON playlist_tracks(track_id);
CREATE INDEX IF NOT EXISTS idx_history_played ON play_history(played_at);
CREATE INDEX IF NOT EXISTS idx_history_track ON play_history(track_id);
CREATE INDEX IF NOT EXISTS idx_loops_track ON loops(track_id);
CREATE INDEX IF NOT EXISTS idx_source_tracks_track ON source_tracks(track_id);
"""


class Cancelled(Exception):
    pass


@dataclass
class Item:
    track: ExportTrack
    rel: str                      # relative to the root, this OS's separators (deck's rel_path)
    status: str = NEW
    size: int = 0

    @property
    def copies(self) -> bool:
        return self.status in (NEW, CHANGED)


@dataclass
class Plan:
    root: Path
    items: list[Item] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)      # rels this export wrote before, not exported now
    mode: str = "add"
    rekeyed: dict[str, str] = field(default_factory=dict)  # old source path key -> new, found by id (review B4)

    def count(self, status: str) -> int:
        return sum(1 for i in self.items if i.status == status)

    @property
    def bytes_to_copy(self) -> int:
        return sum(i.size for i in self.items if i.copies)


@dataclass
class Options:
    music: bool = True
    art: bool = True
    playlists: bool = True
    analysis: bool = True
    player_db: bool = False                 # "Library database & settings" (Backup / Another PC)
    verify: bool = True
    player_files: list[str] = field(default_factory=list)   # player.db, settings.json ... for player_db
    artwork_dir: str = ""                   # the player's replacement covers folder (for player_db)


@dataclass
class Result:
    copied: int = 0
    unchanged: int = 0
    removed: int = 0
    failed: list[tuple[str, str]] = field(default_factory=list)
    verified: int = 0
    verified_uncached: int = 0               # of those, read back from the drive itself (not the OS cache)
    retried: int = 0                         # copies that failed the check once and were made again
    mismatched: list[str] = field(default_factory=list)   # sources whose copy still did not match
    ejected: bool = False
    eject_state: str = ""                   # platform/eject: ejected / written / in_use / denied / failed ("" = not tried)
    eject_failed: bool = False
    cancelled: bool = False
    log: list[str] = field(default_factory=list)
    store: Path | None = None


def store_path(root: str | Path) -> Path:
    return Path(root) / STORE_DIR / STORE_DB


def _sidecar(root: Path) -> dict:
    """The drive's record of the player's songs on it. A record cut short (the drive unplugged while it was
    written) falls back to the one before it (review B5)."""
    for name in (SIDECAR, SIDECAR + ".bak"):
        try:
            d = json.loads((root / STORE_DIR / name).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(d, dict):
            return d
    return {}


def _write_sidecar(root: Path, side: dict) -> None:
    """Written to a temp file, flushed and put in place in one step; the previous record is kept as .bak."""
    d = root / STORE_DIR
    path, tmp = d / SIDECAR, d / (SIDECAR + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(json.dumps(side, ensure_ascii=False, indent=1))
        f.flush()
        os.fsync(f.fileno())
    if path.is_file():
        try:
            shutil.copyfile(path, d / (SIDECAR + ".bak"))
        except OSError:
            pass
    os.replace(tmp, path)


def _sidecar_ids(side: dict) -> dict[str, list]:
    """uid -> [drive path, file size]: finds a song again after its file moved in the player (review B4)."""
    d = side.get("ids")
    return d if isinstance(d, dict) else {}


def _file_size(path: str) -> int | None:
    try:
        return os.stat(path).st_size
    except OSError:
        return None


def _safe_rel(root: Path, rel) -> bool:
    if not isinstance(rel, str) or not rel or os.path.isabs(rel) or rel.startswith(("/", "\\")) or ":" in rel:
        return False
    if ".." in rel.replace("\\", "/").split("/"):
        return False
    return _inside(root / _native(rel), root)


def _inside(path: Path, root: Path) -> bool:
    try:
        return os.path.normcase(os.path.realpath(path)).startswith(os.path.normcase(os.path.realpath(root)) + os.sep)
    except OSError:
        return False


# ---- planning ---------------------------------------------------------------------------------------------------------
def layout_rel(t: ExportTrack, layout: str, roots: list[str] | None = None) -> str:
    """The file's place under the root (forward slashes). deck = Music/Artist/Album/01 Title.ext,
    aa = Music/Artist/Album/<file name>, keep = the path under its library folder (Music/<folder>/...)."""
    ext = t.ext
    if layout == "keep":
        best = ""
        sk = path_key(t.src)
        for r in roots or []:
            rk = path_key(r)
            if sk.startswith(rk.rstrip("\\/") + os.sep) and len(rk) > len(best):
                best = r
        if best:
            rel = os.path.relpath(t.src, best)
            parts = [safe_part(Path(best).name or "Library")] + [safe_part(x) for x in Path(rel).parts]
        else:
            p = Path(t.src)
            parts = [safe_part(x) for x in p.parts[1:]] or [safe_part(p.name)]
        return "/".join([MUSIC_DIR, *parts])
    artist = safe_part(t.album_artist or t.artist, "Unknown Artist")
    album = safe_part(t.album, "Unknown Album")
    if layout == "aa":
        name = safe_part(Path(t.src).stem, "Track") + ext
    else:
        num = ""
        if t.track_number:
            num = f"{t.track_number:02d}"
            if t.disc_number and t.disc_number > 1:
                num = f"{t.disc_number}-{num}"
        name = safe_part(" ".join(x for x in (num, t.shown_title) if x), "Track") + ext
    return "/".join([MUSIC_DIR, artist, album, name])


def _native(rel: str) -> str:
    """A relative path (either separator, e.g. from a sidecar or a store written elsewhere) in this OS's form."""
    return str(Path(*rel.replace("\\", "/").split("/")))


def _migrate_separators(conn: sqlite3.Connection) -> None:
    """Rows written with the other separator (earlier versions wrote "/" on every OS) get this OS's form, in place:
    ids stay, so cues / loops / playlists are kept. A row whose target spelling is already taken is left alone."""
    for table in ("tracks", "scan_state"):
        have = [r[0] for r in conn.execute(f"SELECT rel_path FROM {table}") if isinstance(r[0], str)]
        taken = set(have)
        for rel in have:
            new = _native(rel) if rel else rel
            if new == rel or new in taken:
                continue
            conn.execute(f"UPDATE {table} SET rel_path=? WHERE rel_path=?", (new, rel))
            taken.discard(rel)
            taken.add(new)


def is_drive_root(path: str | Path) -> bool:
    """True when `path` is the top of a drive / volume (E:\\, /Volumes/USB, /media/user/USB). moum deck only reads a
    USB's store from there, so a sub folder is fine for staging but deck will not find it."""
    s = str(path or "").strip()
    if not s:
        return False
    from pathlib import PurePosixPath

    p = PurePosixPath(s) if s.startswith("/") else Path(os.path.abspath(s))    # a Mac / Linux mount point, or this OS's path
    if p == p.parent:                                          # E:\ or /
        return True
    parts = p.parts
    if parts[:1] != ("/",):
        return False
    mounts = {("Volumes",): 1, ("mnt",): 1, ("media",): 2, ("run", "media"): 2}      # base -> folders below it
    return any(parts[1:1 + len(b)] == b and len(parts) == 1 + len(b) + n for b, n in mounts.items()) or \
        (parts[1:2] == ("media",) and len(parts) == 3)                                # /media/<vol> (older distros)


def plan(tracks: list[ExportTrack], root: str | Path, layout: str = "deck", mode: str = "add",
         roots: list[str] | None = None, progress: Callable[[int, int], None] | None = None,
         cancel: Callable[[], bool] | None = None) -> Plan:
    """Where each song goes and whether it has to be copied. A song exported before keeps its place
    on the drive (the sidecar remembers it), so an edit in moum player does not copy it again.
    It stats every file (slow on a USB stick / network drive): call it from a worker thread.
    progress(done, total) after each song; cancel() true -> raises Cancelled."""
    root = Path(root)
    side = _sidecar(root)
    before: dict[str, str] = dict(side.get("files", {})) if isinstance(side.get("files"), dict) else {}
    out = Plan(root=root, mode=mode)
    mine = {path_key(t.src) for t in tracks}
    # a song whose file moved in the player (Organise, Convert, Find missing files) is found by its id: it keeps
    # its place on the drive instead of a second copy (and, when mirroring, its cues and loops on the drive)
    ids, owner = _sidecar_ids(side), {}
    for k, v in before.items():
        if isinstance(v, str):
            owner.setdefault(v.casefold(), k)
    for t in tracks:
        k = path_key(t.src)
        if k in before:
            continue
        was = ids.get(str(t.uid))
        if not (isinstance(was, list) and len(was) == 2 and isinstance(was[0], str)):
            continue
        old_key = owner.get(was[0].casefold())
        if old_key is None or old_key in mine or was[1] != _file_size(t.src):
            continue                             # the place is someone else's now, or not the same file
        before[k] = before.pop(old_key)
        out.rekeyed[old_key] = k
    taken = {v.casefold() for k, v in before.items() if isinstance(v, str) and k not in mine}
    total = len(tracks)
    for n_done, t in enumerate(tracks):
        if cancel is not None and cancel():
            raise Cancelled()
        if progress is not None:
            progress(n_done, total)
        k = path_key(t.src)
        rel = before.get(k)
        if rel and not _safe_rel(root, rel):        # the sidecar lives on the drive: never trust it
            rel = None
        rel = rel or layout_rel(t, layout, roots)
        base, ext = os.path.splitext(rel)
        n, cand = 1, rel
        owned = before.get(k, "").casefold() == cand.casefold()
        while cand.casefold() in taken or (not owned and (root / _native(cand)).exists()):
            owned = False
            n += 1
            cand = f"{base} ({n}){ext}"
        taken.add(cand.casefold())
        it = Item(t, _native(cand))
        try:
            st = os.stat(t.src)
        except OSError:
            it.status = MISSING
            out.items.append(it)
            continue
        it.size = st.st_size
        dst = root / it.rel
        try:
            dt = os.stat(dst)
            same = dt.st_size == st.st_size and abs(dt.st_mtime - st.st_mtime) <= MTIME_SLACK
            it.status = UNCHANGED if same else CHANGED
        except OSError:
            it.status = NEW
        out.items.append(it)
    if progress is not None:
        progress(total, total)
    if mode == "mirror":
        now = {path_key(i.track.src) for i in out.items}
        used = {i.rel.casefold() for i in out.items}
        out.removed = sorted({_native(r) for k, r in before.items() if k not in now and _safe_rel(root, r)
                              and _native(r).casefold() not in used})
    return out


# ---- copying ----------------------------------------------------------------------------------------------------------
def _hash_file(path, cancel: Callable[[], bool]) -> tuple[int, str]:
    """(size, blake2b hex) of a file, read once in chunks; a cancel raises Cancelled."""
    h = hashlib.blake2b(digest_size=16)
    n = 0
    with open(path, "rb") as f:
        while True:
            if cancel():
                raise Cancelled()
            b = f.read(CHUNK)
            if not b:
                break
            h.update(b)
            n += len(b)
    return n, h.hexdigest()


def _hash_uncached(path, cancel: Callable[[], bool]):
    """(size, hash) read from the drive itself, past the OS file cache; None when that is not possible here
    (not Windows, or the drive refuses unbuffered reads): the caller then uses _hash_file and says so."""
    from ..platform import uncached

    def check() -> None:
        if cancel():
            raise Cancelled()
    return uncached.hash_file(path, lambda: hashlib.blake2b(digest_size=16), check, CHUNK)


class VerifyFailed(OSError):
    """The copy does not match its source (size or hash), also after the one retry."""


def _copy_once(src: str, part: Path, cancel: Callable[[], bool], on_bytes: Callable[[int], None],
               want_hash: bool) -> tuple[int, str]:
    """Copy src to `part`; (size, hash of what was read from the source) - the hash only when asked for."""
    h = hashlib.blake2b(digest_size=16) if want_hash else None
    n = 0
    with open(src, "rb") as fi, open(part, "wb") as fo:
        while True:
            if cancel():
                raise Cancelled()
            b = fi.read(CHUNK)
            if not b:
                break
            fo.write(b)
            n += len(b)
            if h is not None:
                h.update(b)
            on_bytes(len(b))
        if want_hash:
            fo.flush()
            os.fsync(fo.fileno())        # on the drive before the copy is read back
    return n, (h.hexdigest() if h is not None else "")


def _copy(src: str, dst: Path, cancel: Callable[[], bool], on_bytes: Callable[[int], None],
          verify: bool = False, on_verify: Callable[[], None] | None = None, retries: int = 1) -> tuple[int, bool]:
    """Copy `src` to `dst` through dst + ".moum-part"; returns (how many times the copy had to be repeated, whether the
    final check read the copy from the drive itself instead of the file cache).
    verify: the source is hashed while it is copied (one read of the source), the copy is read back once and its
    size and hash compared; a mismatch repeats the copy `retries` times, then raises VerifyFailed. The copy only
    replaces `dst` when it is good, and the source is never touched."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    part = dst.with_name(dst.name + ".moum-part")
    try:
        part.unlink()
    except OSError:
        pass
    redone = 0
    uncached = False
    added = [0]
    try:
        while True:
            added[0] = 0

            def count(k: int) -> None:
                added[0] += k
                on_bytes(k)
            size, digest = _copy_once(src, part, cancel, count, verify)
            if not verify:
                break
            if on_verify is not None:
                on_verify()
            back = _hash_uncached(part, cancel)
            uncached = back is not None
            got_size, got = back if back is not None else _hash_file(part, cancel)
            if got_size == size and got == digest:
                break
            on_bytes(-added[0])               # the bytes of this attempt do not count (progress goes back)
            added[0] = 0
            if redone >= retries:
                raise VerifyFailed("the copy does not match the original")
            redone += 1
        shutil.copystat(src, part)
        os.replace(part, dst)
        return redone, uncached
    except BaseException:
        if added[0]:
            on_bytes(-added[0])               # an attempt that did not finish does not count either
            added[0] = 0
        try:
            part.unlink()
        except OSError:
            pass
        raise


# ---- the drive's library database ------------------------------------------------------------------------------------
class UnknownTrigger(OSError):
    """The drive's library database has a trigger that moum deck's own schema does not have (a drive from someone
    else could make writes to it change other data): the export does not touch the drive."""


def _norm_sql(sql: str) -> str:
    return " ".join(str(sql or "").split()).lower()


def _unknown_triggers(conn: sqlite3.Connection, extras: DeckExtras) -> list[str]:
    known = {_norm_sql(x) for x in extras.schema_sql if _norm_sql(x).startswith("create trigger")}
    return [str(n) for n, sql in conn.execute("SELECT name, sql FROM sqlite_master WHERE type = 'trigger'")
            if _norm_sql(sql) not in known]


def _refuse_unknown(names: list[str], extras: DeckExtras) -> None:
    if names:
        exc = UnknownTrigger("the moum deck library on the drive has triggers moum player does not know "
                             f"({', '.join(names[:3])}); nothing was changed on the drive")
        exc.no_schema = not extras.schema_sql        # this PC's deck library could not be read: nothing to compare
        raise exc


def check_store(root: str | Path, extras: DeckExtras) -> None:
    """Before anything is copied: raise UnknownTrigger when the drive's library has a trigger deck does not make."""
    db = store_path(root)
    if not db.is_file():
        return
    try:
        conn = sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True, timeout=5.0)
    except sqlite3.Error:
        return                                       # unreadable: _create reports it as before
    try:
        conn.execute("PRAGMA trusted_schema = OFF")
        names = _unknown_triggers(conn, extras)
    except sqlite3.Error:
        return
    finally:
        conn.close()
    _refuse_unknown(names, extras)


def _create(db: Path, extras: DeckExtras) -> sqlite3.Connection:
    db.parent.mkdir(parents=True, exist_ok=True)
    fresh = not db.exists()
    conn = sqlite3.connect(db, timeout=5.0)
    conn.execute("PRAGMA trusted_schema = OFF")      # a view or trigger on the drive may not call unsafe functions
    if not fresh:
        try:
            _refuse_unknown(_unknown_triggers(conn, extras), extras)
        except UnknownTrigger:
            conn.close()
            raise
    conn.execute("PRAGMA foreign_keys = ON")
    if fresh:
        stmts = [s for s in extras.schema_sql if s.lstrip().upper().startswith("CREATE")]
        if stmts:
            for s in stmts:
                s2 = s.replace("CREATE TABLE ", "CREATE TABLE IF NOT EXISTS ", 1) if "IF NOT EXISTS" not in s.upper() else s
                s2 = s2.replace("CREATE INDEX ", "CREATE INDEX IF NOT EXISTS ", 1) if "IF NOT EXISTS" not in s2.upper() else s2
                s2 = s2.replace("CREATE UNIQUE INDEX ", "CREATE UNIQUE INDEX IF NOT EXISTS ", 1) \
                    if "IF NOT EXISTS" not in s2.upper() else s2
                conn.execute(s2)
        else:
            conn.executescript(FALLBACK_SCHEMA)
        conn.commit()                                # no PRAGMA user_version: deck owns it (0 until deck opens the store)
    else:
        conn.executescript(FALLBACK_SCHEMA)          # an older drive: the tables we write must be there
    return conn


def _tcols(conn: sqlite3.Connection, table: str) -> set[str]:
    return {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}


def _now() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).isoformat()


def write_store(root: Path, items: list[Item], playlists: list[ExportPlaylist], extras: DeckExtras,
                opts: Options, removed: list[str], old_playlists: list[str], mirror: bool = False) -> tuple[Path, dict]:
    """Write `.moum_deck/library.db` for the songs now on the drive (one transaction)."""
    db = store_path(root)
    conn = _create(db, extras)
    try:
        cols = _tcols(conn, "tracks")
        for col in ("album_artist", "label", "catalog_no"):      # a store made from an older deck's schema: the same
            if col not in cols:                                   # additive columns moum deck 4 adds itself
                conn.execute(f"ALTER TABLE tracks ADD COLUMN {col} TEXT DEFAULT ''")
        cols = _tcols(conn, "tracks")
        conn.execute("BEGIN")
        _migrate_separators(conn)                 # deck's scanner writes str(path.relative_to(root)): this OS's separators
        for rel in removed:
            rel = _native(rel)
            conn.execute("DELETE FROM tracks WHERE rel_path=?", (rel,))
            conn.execute("DELETE FROM scan_state WHERE rel_path=?", (rel,))
        ids: dict[int, int] = {}
        for it in items:
            t = it.track
            drel = _native(it.rel)
            col = extras.columns.get(t.deck_id, {}) if t.deck_id is not None else {}
            vals = {"title": t.title, "artist": t.artist, "album": t.album, "genre": t.genre, "year": t.year,
                    "duration_sec": t.duration, "track_number": t.track_number, "disc_number": t.disc_number,
                    "file_format": t.ext.lstrip("."), "rating": int(t.rating or 0),
                    "comment": col.get("comment") or "", "bitrate": col.get("bitrate"),
                    "has_artwork": int(bool(col.get("has_artwork")) or bool(t.art_file)),
                    "album_artist": t.album_artist or "", "label": t.label or "", "catalog_no": t.catalog_no or "",
                    "file_added_at": (t.added_at or col.get("file_added_at")) or None}   # deck shows file_added_at first
            if opts.analysis:
                if t.bpm:
                    vals["bpm"] = t.bpm
                if t.key:
                    vals["musical_key"] = camelot(t.key) or t.key
            vals = {k: v for k, v in vals.items() if k in cols}
            row = conn.execute("SELECT id FROM tracks WHERE rel_path=?", (drel,)).fetchone()
            if row is None:
                v2 = dict(vals, rel_path=drel, added_at=t.added_at or _now())
                names = list(v2)
                cur = conn.execute(f"INSERT INTO tracks ({', '.join(names)}) VALUES ({', '.join('?' * len(names))})",
                                   [v2[n] for n in names])
                tid = int(cur.lastrowid)
            else:
                tid = int(row[0])
                if not opts.analysis:
                    vals.pop("bpm", None)
                    vals.pop("musical_key", None)
                v2 = dict(vals, added_at=t.added_at) if t.added_at else vals
                conn.execute(f"UPDATE tracks SET {', '.join(f'{k}=?' for k in v2)} WHERE id=?", [*v2.values(), tid])
            ids[t.uid] = tid
            try:
                conn.execute("INSERT OR REPLACE INTO scan_state (rel_path, mtime) VALUES (?, ?)",
                             (drel, os.stat(root / it.rel).st_mtime))
            except OSError:
                pass
            if opts.analysis and t.deck_id is not None:
                _copy_analysis(conn, tid, t.deck_id, extras)
        names_now: list[str] = []
        if opts.playlists:
            for p in playlists:
                pids = [ids[u] for u in p.uids if u in ids]
                if not pids:
                    continue
                names_now.append(p.name)
                r = conn.execute("SELECT id FROM playlists WHERE name=? ORDER BY id LIMIT 1", (p.name,)).fetchone()
                pcols = _tcols(conn, "playlists")
                if r is None:
                    if "updated_at" in pcols:
                        cur = conn.execute("INSERT INTO playlists (name, created_at, updated_at) VALUES (?,?,?)",
                                           (p.name, p.created_at or _now(), _now()))
                    else:
                        cur = conn.execute("INSERT INTO playlists (name, created_at) VALUES (?,?)",
                                           (p.name, p.created_at or _now()))
                    plid = int(cur.lastrowid)
                else:
                    plid = int(r[0])
                    if "updated_at" in pcols:
                        conn.execute("UPDATE playlists SET updated_at=? WHERE id=?", (_now(), plid))
                conn.execute("DELETE FROM playlist_tracks WHERE playlist_id=?", (plid,))
                seen = set()
                for pos, tid in enumerate(pids):
                    if tid in seen:
                        continue
                    seen.add(tid)
                    conn.execute("INSERT INTO playlist_tracks (playlist_id, track_id, position) VALUES (?,?,?)",
                                 (plid, tid, pos))
        if mirror and opts.playlists:                    # mirror: playlists this export made before, gone now
            for name in old_playlists:
                if name not in names_now:
                    conn.execute("DELETE FROM playlists WHERE name=?", (name,))
        r = conn.execute("SELECT value FROM meta WHERE key='tag_schema'").fetchone()
        # this PC's deck value, never below the default (4: the three R3 columns above hold the values), or deck
        # re-reads the tags
        try:
            want = str(max(int(extras.tag_schema or 0), int(DEFAULT_TAG_SCHEMA)))
        except ValueError:
            want = DEFAULT_TAG_SCHEMA
        try:
            if r is None or int(r[0] or 0) < int(want):
                conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('tag_schema', ?)", (want,))
        except ValueError:
            pass
        conn.execute("COMMIT")
    except BaseException:
        try:
            conn.execute("ROLLBACK")
        except sqlite3.Error:
            pass
        raise
    finally:
        conn.close()
    return db, ids


def _copy_analysis(conn: sqlite3.Connection, tid: int, deck_id: int, ex: DeckExtras) -> None:
    cues, loops = ex.cues.get(deck_id), ex.loops.get(deck_id)
    if cues:
        conn.execute("DELETE FROM cue_points WHERE track_id=?", (tid,))
        cc = _tcols(conn, "cue_points") - {"id", "track_id"}
        for c in cues:
            d = {k: v for k, v in c.items() if k in cc}
            conn.execute(f"INSERT INTO cue_points (track_id, {', '.join(d)}) VALUES (?, {', '.join('?' * len(d))})",
                         [tid, *d.values()])
    if loops:
        conn.execute("DELETE FROM loops WHERE track_id=?", (tid,))
        lc = _tcols(conn, "loops") - {"id", "track_id"}
        for lp in loops:
            d = {k: v for k, v in lp.items() if k in lc}
            conn.execute(f"INSERT INTO loops (track_id, {', '.join(d)}) VALUES (?, {', '.join('?' * len(d))})",
                         [tid, *d.values()])
    for table, row in (("beatgrid", ex.grids.get(deck_id)), ("waveform_cache", ex.waveforms.get(deck_id))):
        if not row:
            continue
        tc = _tcols(conn, table) - {"track_id"}
        d = {k: v for k, v in row.items() if k in tc}
        conn.execute(f"INSERT OR REPLACE INTO {table} (track_id, {', '.join(d)}) VALUES (?, {', '.join('?' * len(d))})",
                     [tid, *d.values()])


# ---- the whole run ----------------------------------------------------------------------------------------------------
def run(p: Plan, playlists: list[ExportPlaylist], extras: DeckExtras, opts: Options,
        progress: Callable[[str, int, int, int, int, str], None] | None = None,
        cancel: Callable[[], bool] | None = None) -> Result:
    """Copy, (mirror: remove), write the drive's library. progress(phase, done, total, bytes_done,
    bytes_total, name); phase: copy / verify / remove / library. A cancel stops copying and still
    writes the library for what is on the drive, so the drive is always consistent."""
    cancel = cancel or (lambda: False)
    prog = progress or (lambda *a: None)
    res = Result()
    root = p.root
    check_store(root, extras)                        # before anything on the drive changes
    root.mkdir(parents=True, exist_ok=True)
    log = res.log
    log.append(f"{time.strftime('%Y-%m-%d %H:%M:%S')} moum player export to {root} ({p.mode})")
    todo = [i for i in p.items if i.copies] if opts.music else []
    total_b = sum(i.size for i in todo)
    done_b = [0]
    present: list[Item] = [i for i in p.items if i.status == UNCHANGED]
    res.unchanged = len(present)
    covers: set[Path] = set()
    for n, it in enumerate(todo, start=1):
        if cancel():
            res.cancelled = True
            break
        dst = root / it.rel
        prog("copy", n - 1, len(todo), done_b[0], total_b, Path(it.rel).name)
        try:
            redone, uncached = _copy(it.track.src, dst, cancel, lambda k: done_b.__setitem__(0, done_b[0] + k),
                           verify=opts.verify,
                           on_verify=lambda: prog("verify", n - 1, len(todo), done_b[0], total_b, Path(it.rel).name))
        except Cancelled:
            res.cancelled = True
            break
        except VerifyFailed:
            res.failed.append((it.track.src, "verify failed"))
            res.mismatched.append(it.track.src)
            res.retried += 1
            log.append(f"VERIFY FAILED {it.rel} (size or checksum differs after a second copy; not kept)")
            continue
        except OSError as exc:
            res.failed.append((it.track.src, str(exc)))
            log.append(f"FAILED {it.track.src}: {exc}")
            continue
        if opts.verify:
            res.verified += 1
            res.verified_uncached += int(uncached)
            if redone:
                res.retried += redone
                log.append(f"VERIFY RETRY {it.rel} (the first copy did not match; the second does)")
        res.copied += 1
        present.append(it)
        log.append(f"{it.status.upper():9} {it.rel}")
    if not opts.music:          # music not copied: only the songs already on the drive go into its library
        present = [i for i in p.items if i.status in (UNCHANGED, CHANGED)]
    for it in p.items:
        if it.status == MISSING:
            res.failed.append((it.track.src, "file not found"))
            log.append(f"MISSING   {it.track.src}")
    if opts.art and not res.cancelled:
        for it in present:
            a = it.track.art_file
            folder = (root / it.rel).parent
            if a and os.path.isfile(a) and folder not in covers:
                covers.add(folder)
                try:
                    shutil.copy2(a, folder / ("cover" + Path(a).suffix.lower()))
                except OSError as exc:
                    log.append(f"cover not copied to {folder}: {exc}")
    removed: list[str] = []
    if p.mode == "mirror" and not res.cancelled:
        for k, rel in enumerate(p.removed):
            prog("remove", k, len(p.removed), done_b[0], total_b, Path(rel).name)
            f = root / rel
            if _inside(f, root):
                try:
                    f.unlink()
                except FileNotFoundError:
                    pass
                except OSError as exc:
                    log.append(f"not removed {rel}: {exc}")
                    continue
                removed.append(rel)
                log.append(f"REMOVED   {rel}")
                _prune_dirs(f.parent, root / MUSIC_DIR)
        res.removed = len(removed)
    prog("library", 0, 1, done_b[0], total_b, STORE_DB)
    side = _sidecar(root)
    files = side.get("files", {}) if isinstance(side.get("files"), dict) else {}
    ids = _sidecar_ids(side)
    for old_key in p.rekeyed:                    # songs found again by id: their old path is gone
        files.pop(old_key, None)
    for rel in removed:
        for k in [k for k, v in files.items() if _native(v) == rel]:
            files.pop(k, None)
        for u in [u for u, v in ids.items() if isinstance(v, list) and v and _native(str(v[0])) == rel]:
            ids.pop(u, None)
    now = {it.rel.replace(os.sep, "/").casefold(): path_key(it.track.src) for it in present}
    for k in [k for k, v in files.items() if isinstance(v, str) and now.get(v.casefold(), k) != k]:
        files.pop(k, None)                       # one place on the drive belongs to one song
    for it in present:
        rel = it.rel.replace(os.sep, "/")
        files[path_key(it.track.src)] = rel
        ids[str(it.track.uid)] = [rel, _file_size(it.track.src)]
    db, _ids = write_store(root, present, playlists, extras, opts, removed, side.get("playlists", []),
                           mirror=p.mode == "mirror" and not res.cancelled)
    res.store = db
    if opts.player_db and not res.cancelled:
        _copy_player_data(root, opts, log)
    side = {"files": files, "ids": ids, "playlists": [pl.name for pl in playlists], "exported_at": _now(),
            "mode": p.mode}
    try:
        _write_sidecar(root, side)
    except OSError as exc:
        log.append(f"the record of exported songs was not saved: {exc}")
    log.append(f"copied {res.copied}, unchanged {res.unchanged}, removed {res.removed}, failed {len(res.failed)}"
               + (" (cancelled)" if res.cancelled else ""))
    try:
        with open(root / STORE_DIR / LOG_FILE, "a", encoding="utf-8") as f:
            f.write("\n".join(log) + "\n\n")
    except OSError:
        pass
    prog("done", 1, 1, done_b[0], total_b, "")
    return res


def _prune_dirs(folder: Path, stop: Path) -> None:
    """Remove empty folders from `folder` up to (not including) `stop`."""
    try:
        stop_k = os.path.normcase(os.path.realpath(stop))
        while os.path.normcase(os.path.realpath(folder)).startswith(stop_k + os.sep):
            if any(folder.iterdir()):
                return
            folder.rmdir()
            folder = folder.parent
    except OSError:
        return


def _backup_db(src_path: Path, target: Path) -> None:
    """A consistent copy of a SQLite file (review B20): read-only source opened by a proper file: URI (a # ? % in the
    path is not taken as URI syntax), the copy written next to the target and put in place only when complete (a
    failure leaves the previous copy whole), and both connections closed whatever happens (no file stays open on
    the drive, so it can be ejected)."""
    from contextlib import closing

    tmp = target.with_name(target.name + ".part")
    try:
        with closing(sqlite3.connect(src_path.resolve().as_uri() + "?mode=ro", uri=True)) as src, \
                closing(sqlite3.connect(tmp)) as dst:
            src.backup(dst)
        os.replace(tmp, target)
    finally:
        try:
            tmp.unlink()
        except OSError:
            pass


def _copy_player_data(root: Path, opts: Options, log: list[str]) -> None:
    """Backup / Another PC: player.db (a consistent copy, WAL included), settings.json, the covers."""
    dest = root / ".moum_player"
    dest.mkdir(parents=True, exist_ok=True)
    for f in opts.player_files:
        fp = Path(f)
        if not fp.is_file():
            continue
        try:
            if fp.suffix == ".db":
                _backup_db(fp, dest / fp.name)
            else:
                shutil.copy2(fp, dest / fp.name)
            log.append(f"PLAYER    {fp.name}")
        except (OSError, sqlite3.Error) as exc:
            log.append(f"player data not copied ({fp.name}): {exc}")
    if opts.artwork_dir and os.path.isdir(opts.artwork_dir):
        try:
            shutil.copytree(opts.artwork_dir, dest / "artwork", dirs_exist_ok=True)
        except OSError as exc:
            log.append(f"covers not copied: {exc}")
