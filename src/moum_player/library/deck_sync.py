"""Update moum deck (this PC): write moum player's edits into moum deck's local_library.db.

THE ONE DELIBERATE EXCEPTION to "moum player never writes moum deck's database" besides registering
imported folders (deck_link.py). It only runs when the user asks for it (Export › moum deck on this PC),
after a preview of every change and a confirmation, and:
  * refuses while moum deck is open: the database must take an EXCLUSIVE lock with no waiting
    (any other connection - moum deck, another reader - makes that fail), and a running moum deck
    process is looked for too (`deck_running`, best effort);
  * makes a zip backup of the database first (a consistent SQLite copy, WAL included) next to it:
    local_library.db.backup-<time>.zip, keeping the newest BACKUPS_KEPT;
  * writes in ONE transaction, only the columns in WRITABLE (+ comment when asked), only rows
    matched by id AND rel_path; never ids, rel_path, analysis (bpm, key, cues, grid ...), playlists.

moum deck 4+ (tracks has album_artist / label / catalog_no, DECK_ANSWER_02 R3): those three columns are
written like the others and nothing is appended to the comment; the comment option then only STRIPS a
"[moum player] ..." part an earlier version appended (otherwise comments are left alone). An older deck
has no such columns: its album artist / label / catalog number / source / purchase details are not
written, except - when the user ticks it - as one "[moum player] ..." part of the comment.

Moved files (R4, DECK_ANSWER_02 section 4): a song moved or relinked in the player (Organise, Tidy, Convert,
Find missing files) is recorded in player.db (`moves`); library/deck_relink.py applies those records by itself as
soon as moum deck is closed (this module's `plan` / `apply`, rel_path only); Export > moum deck on this PC still
does it too. `plan(moves=...)` finds the deck rows still at the old path, and
`apply` re-points `tracks.rel_path` / `scan_state.rel_path` of the SAME id with deck's own two statements
(RELINK_TRACK_SQL / RELINK_SCAN_SQL) in the same transaction, so cues, loops, grid, playlists and history
stay attached. Skipped where the new path already has a row in deck.

Running check (R1): moum deck holds `<app data>/moum_deck.lock` (QLockFile, stale time 0) while it runs.
"""
from __future__ import annotations

import os
import re
import sqlite3
import subprocess
import sys
import time
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from .export_common import ExportTrack, info_line
from .db_ro import connect_ro

WRITABLE = ("title", "artist", "album", "genre", "year", "track_number", "added_at")
R3_COLUMNS = ("album_artist", "label", "catalog_no")      # moum deck 4+: written when the columns exist
BACKUPS_KEPT = 5
AUTO_BACKUPS_KEPT = 3            # automatic relinks: their own name, at most one a day (review B8)
AUTO_BACKUP_EVERY_SEC = 24 * 3600
LOCK_NAME = "moum_deck.lock"
_TAG = re.compile(r"\s*\[moum player\][^\[\]]*$")

# deck's own re-pointing statements (DECK_ANSWER_02 section 4), run in ONE transaction with the tag changes
RELINK_TRACK_SQL = ("UPDATE tracks SET rel_path = :new WHERE id = :id AND rel_path = :old "
                    "AND NOT EXISTS (SELECT 1 FROM tracks WHERE rel_path = :new)")
RELINK_SCAN_SQL = ("UPDATE scan_state SET rel_path = :new WHERE rel_path = :old "
                   "AND NOT EXISTS (SELECT 1 FROM scan_state WHERE rel_path = :new)")


class DeckBusy(Exception):
    """moum deck (or something else) has the database open."""


@dataclass
class Change:
    deck_id: int
    rel_path: str
    title: str
    fields: dict[str, tuple] = field(default_factory=dict)     # column -> (deck's value, new value)


DUP_REASON = "the new path already has a song in moum deck"   # a skipped relink that can never apply: forgotten after one look


@dataclass
class Relink:
    """A song moved in the player: deck's row `deck_id` still says `old` (deck's spelling), the file is at `new`."""
    deck_id: int
    old: str                  # deck's rel_path as stored
    new: str                  # the new path, written the way deck writes paths
    title: str
    player_old: str = ""      # the player's old path (the key of its `moves` record)
    reason: str = ""          # set on skipped ones


@dataclass
class SyncPlan:
    db: Path
    changes: list[Change] = field(default_factory=list)
    unchanged: int = 0
    not_in_deck: int = 0
    error: str = ""
    has_columns: bool = False                                    # deck has album_artist / label / catalog_no
    relinks: list[Relink] = field(default_factory=list)          # to be re-pointed
    relink_skipped: list[Relink] = field(default_factory=list)   # new path already in deck / file not found
    relink_settled: list[str] = field(default_factory=list)      # player's old paths deck has no row for (nothing to do)
    relinked: list[Relink] = field(default_factory=list)         # filled by apply: really re-pointed
    stale: list[Change] = field(default_factory=list)            # filled by apply: deck's value changed after the preview

    @property
    def field_count(self) -> int:
        return sum(len(c.fields) for c in self.changes)

    @property
    def forgettable(self) -> list[str]:
        """The player's old paths of skipped relinks that stay skipped for good (deck already has a song at the new
        path): their `moves` record is dropped once they were shown (Forget button / after a sync)."""
        return [r.player_old for r in self.relink_skipped if r.reason == DUP_REASON and r.player_old]

    @property
    def total(self) -> int:
        """Songs that change in any way."""
        return len({c.deck_id for c in self.changes} | {r.deck_id for r in self.relinks})


def _norm(v):
    if isinstance(v, str):
        return v.strip()
    return v


def _same_date(a, b) -> bool:
    """Two added dates are "the same" when they name the same second (deck keeps a UTC offset and
    micro seconds, the player whole local seconds)."""
    return str(a or "")[:19] == str(b or "")[:19]


def plan(db_path: str | Path, tracks: list[ExportTrack], with_comment: bool = False,
         moves: list[tuple[str, str]] | None = None) -> SyncPlan:
    """What would change (read-only). Only deck's own songs (deck_id set) are looked at.
    `moves`: [(old path, new path)] of songs relinked in the player (player.db `moves`)."""
    db = Path(db_path)
    out = SyncPlan(db=db)
    if not db.is_file():
        out.error = "moum deck's library was not found."
        return out
    deck_tracks = [t for t in tracks if t.deck_id is not None]
    out.not_in_deck = len(tracks) - len(deck_tracks)
    try:
        conn = connect_ro(db, timeout=2.0)
    except sqlite3.Error as exc:
        out.error = str(exc)
        return out
    try:
        conn.execute("PRAGMA query_only=ON")
        cols = {r[1] for r in conn.execute("PRAGMA table_info(tracks)")}
        out.has_columns = all(c in cols for c in R3_COLUMNS)
        use = [c for c in WRITABLE if c in cols] + (list(R3_COLUMNS) if out.has_columns else []) \
            + (["comment"] if with_comment and "comment" in cols else [])
        extra = ["file_added_at"] if "file_added_at" in cols else []      # deck shows this one first
        rows: dict[int, tuple] = {}
        ids = [t.deck_id for t in deck_tracks]
        for i in range(0, len(ids), 500):
            chunk = ids[i:i + 500]
            marks = ",".join("?" * len(chunk))
            for r in conn.execute(f"SELECT id, rel_path, {', '.join(use + extra)} FROM tracks WHERE id IN ({marks})", chunk):
                rows[int(r[0])] = r[1:]
        if moves:
            _plan_relinks(conn, moves, out)
    except sqlite3.Error as exc:
        out.error = str(exc)
        return out
    finally:
        conn.close()
    for t in deck_tracks:
        r = rows.get(t.deck_id)
        if r is None:
            out.not_in_deck += 1
            continue
        rel, *vals = r
        if not _same_path(rel, t.src):          # ids can be reassigned: only rows for the same file are touched
            out.not_in_deck += 1
            continue
        cur = dict(zip(use + extra, vals))
        if extra and cur.get("file_added_at"):
            cur["added_at"] = cur["file_added_at"]
        new = {"title": t.title, "artist": t.artist, "album": t.album, "genre": t.genre, "year": t.year,
               "track_number": t.track_number, "added_at": t.added_at, "album_artist": t.album_artist,
               "label": t.label, "catalog_no": t.catalog_no}
        diff: dict[str, tuple] = {}
        for c in use:
            if c == "comment":
                base = _TAG.sub("", str(cur.get("comment") or ""))
                line = "" if out.has_columns else info_line(t)       # deck has the columns: no more appended note
                want = (base + (" " if base else "") + f"[moum player] {line}") if line else base
                if want != (cur.get("comment") or ""):
                    diff[c] = (cur.get("comment") or "", want)
                continue
            if c == "album_artist" and not (new[c] or "").strip():
                continue                                 # empty = "the artist stands in": never blanks deck's value
            old, nv = _norm(cur.get(c)), _norm(new[c])
            if c == "added_at":
                if not nv or _same_date(old, nv):
                    continue
            elif c in ("year", "track_number"):
                old, nv = (old or None), (nv or None)
            else:
                old, nv = old or "", nv or ""
            if old != nv:
                diff[c] = (cur.get(c), new[c])
        if diff:
            out.changes.append(Change(t.deck_id, rel, t.shown_title, diff))
        else:
            out.unchanged += 1
    return out


def _plan_relinks(conn: sqlite3.Connection, moves, out: SyncPlan) -> None:
    """Fill out.relinks / relink_skipped / relink_settled from the player's moves (read-only)."""
    from .deck_link import deck_notation
    from .player_db import path_key

    by_key: dict[str, tuple[int, str, str]] = {}
    for rid, rel, title in conn.execute("SELECT id, rel_path, title FROM tracks"):
        if isinstance(rel, str) and os.path.isabs(rel):          # a relative (USB-style) rel_path has no player path
            by_key[path_key(rel)] = (int(rid), rel, title or "")
    seen: set[int] = set()
    for old, new in moves:
        ok, nk = path_key(old), path_key(new)
        if ok == nk:
            continue
        row = by_key.get(ok)
        if row is None:
            out.relink_settled.append(old)                       # deck has no row at the old path: nothing to move
            continue
        rid, rel, title = row
        r = Relink(rid, rel, deck_notation(new), title or os.path.splitext(os.path.basename(rel))[0], old)
        if nk in by_key:
            r.reason = DUP_REASON
        elif not os.path.exists(new):
            r.reason = "the file is not there"
        elif rid in seen:
            r.reason = "another move of the same song"
        if r.reason:
            out.relink_skipped.append(r)
        else:
            seen.add(rid)
            out.relinks.append(r)


def _same_path(rel: str, src: str) -> bool:
    from .player_db import path_key

    if not os.path.isabs(str(rel)):
        return True                              # a relative rel_path (USB-style): the id match stands
    return path_key(rel) == path_key(src)


def deck_data_dir(db: str | Path | None = None) -> Path:
    """Where moum deck keeps moum_deck.lock: MOUM_DECK_APP_DATA_DIR if set (deck's own rule), else the folder of
    the deck database the player uses, else deck's default app data folder."""
    env = os.environ.get("MOUM_DECK_APP_DATA_DIR")
    if env:
        return Path(env)
    if db is not None:
        return Path(db).parent
    from .. import paths

    return paths.deck_app_data_dir()


def _lock_state(lock: Path) -> bool | None:
    """True = another process holds moum deck's lock, False = nobody does, None = cannot be told.
    QLockFile with stale time 0 (the default 30 s would call a long-running deck's lock stale), tryLock(0),
    and the lock is let go at once. The file is never removed by us except by QLockFile's own unlock when
    WE had just taken it (then deck is not running)."""
    try:
        from PySide6.QtCore import QLockFile
    except ImportError:                                   # pragma: no cover
        return None
    ql = QLockFile(str(lock))
    ql.setStaleLockTime(0)
    if ql.tryLock(0):
        ql.unlock()
        return False
    if ql.error() == QLockFile.LockError.LockFailedError:
        return True
    return None                                           # permission / unknown: fall back to the process look


def deck_running(app_data: str | Path | None = None) -> bool:
    """moum deck is running. moum deck 4+: `<app data>/moum_deck.lock` (see `deck_data_dir`; `app_data`
    names that folder, tests). With no lock file (an older deck): a moum deck process is looked for (best
    effort: the packaged app's exe, or Python running moum_deck). False when it cannot be told."""
    return deck_running_strict(app_data) is True


def deck_running_strict(app_data: str | Path | None = None) -> bool | None:
    """Like `deck_running`, but None when it cannot be told (the process look failed: no PowerShell, a timeout ...).
    The player holds moum deck's songs back unless this is False."""
    lock = (Path(app_data) if app_data is not None else deck_data_dir()) / LOCK_NAME
    if lock.is_file():
        st = _lock_state(lock)
        if st is not None:
            return st
    return _process_state()


def _process_state() -> bool | None:
    """True / False = a moum deck process is / is not running; None = the look itself failed."""
    if sys.platform != "win32":
        try:
            r = subprocess.run(["ps", "-axo", "command"], capture_output=True, text=True, timeout=5)
            return "moum_deck" in r.stdout or "moum deck" in r.stdout.lower()
        except (OSError, subprocess.SubprocessError):
            return None
    try:
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        from ..platform.sysexe import powershell

        r = subprocess.run([powershell(), "-NoProfile", "-NonInteractive", "-Command",
                            "Get-CimInstance Win32_Process | Where-Object { $_.Name -like '*moum*deck*' -or "
                            "$_.CommandLine -like '*moum_deck*' } | Where-Object { $_.CommandLine -notlike "
                            "'*moum_player*' } | Measure-Object | ForEach-Object Count"],
                           capture_output=True, text=True, timeout=15, creationflags=flags)
        return int((r.stdout or "0").strip() or 0) > 0
    except (OSError, subprocess.SubprocessError, ValueError):
        return None


_AUTO = object()


def apply(p: SyncPlan, before_write: Callable[[], None] | None = None,
          is_running=_AUTO, backup: bool = True) -> Path | None:
    """Write the planned changes (and re-point the moved songs, see the module notes). Raises DeckBusy when
    moum deck is open (nothing written, no backup). `is_running`: None = do not look; default = `deck_running`
    for this database's folder. `before_write`: called first - the player closes its own read connections to
    the database there. `backup=False`: no zip backup (not used by the player's own callers).
    Returns the backup's path (None without one); `p.relinked` lists the songs really re-pointed."""
    db = p.db
    p.relinked, p.stale = [], []
    if before_write is not None:
        before_write()
    if is_running is _AUTO:
        if deck_running(deck_data_dir(db)):
            raise DeckBusy("moum deck is running")
    elif is_running is not None and is_running():
        raise DeckBusy("moum deck is running")
    # take the lock first (fails at once if anyone has the file open), back up while holding it
    # mode=rw: a database that is not there (being replaced or moved) is never created as an empty file (review B7)
    try:
        conn = sqlite3.connect(Path(db).resolve().as_uri() + "?mode=rw", uri=True, timeout=0, isolation_level=None)
    except sqlite3.OperationalError as exc:
        raise DeckBusy(str(exc)) from exc
    try:
        try:
            conn.execute("PRAGMA locking_mode=EXCLUSIVE")
            conn.execute("BEGIN EXCLUSIVE")
            conn.execute("SELECT count(*) FROM tracks").fetchone()
            conn.execute("ROLLBACK")
        except sqlite3.OperationalError as exc:
            raise DeckBusy(str(exc)) from exc
        if backup == "auto":            # an automatic relink (rel_path only): a backup at most once a day
            bpath = None if _recent_backup(Path(db), "auto-backup") else \
                backup_locked(conn, Path(db), AUTO_BACKUPS_KEPT, kind="auto-backup")
        else:
            bpath = backup_locked(conn, Path(db)) if backup else None
        cols = {r[1] for r in conn.execute("PRAGMA table_info(tracks)")}
        allowed = set(WRITABLE) | {"comment"} | set(R3_COLUMNS)
        has_scan = bool(conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='scan_state'").fetchone())
        done: list[Relink] = []
        conn.execute("BEGIN EXCLUSIVE")
        try:
            for c in p.changes:                 # first: they match the rows by their OLD rel_path
                if _changed_since_plan(conn, c, cols):
                    p.stale.append(c)           # edited in moum deck after the preview: deck's value is kept (B6)
                    continue
                sets = {k: v[1] for k, v in c.fields.items() if k in allowed and k in cols}
                if "added_at" in sets and "file_added_at" in cols:
                    sets["file_added_at"] = sets["added_at"]
                if not sets:
                    continue
                conn.execute(f"UPDATE tracks SET {', '.join(f'{k}=?' for k in sets)} WHERE id=? AND rel_path=?",
                             [*sets.values(), c.deck_id, c.rel_path])
            for r in p.relinks:
                args = {"new": r.new, "id": r.deck_id, "old": r.old}
                if conn.execute(RELINK_TRACK_SQL, args).rowcount == 1:
                    if has_scan:                # only when the row moved: the scan record follows it
                        conn.execute(RELINK_SCAN_SQL, {"new": r.new, "old": r.old})
                    done.append(r)
            conn.execute("COMMIT")
            p.relinked = done
        except BaseException:
            try:
                conn.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            raise
        return bpath
    finally:
        conn.close()


def _changed_since_plan(conn: sqlite3.Connection, c: Change, cols: set[str]) -> bool:
    """True when deck's row no longer holds the values the preview was made from (read under the write lock)."""
    want = [k for k in c.fields if k in cols]
    extra = ["file_added_at"] if "added_at" in c.fields and "file_added_at" in cols else []
    if not want:
        return False
    row = conn.execute(f"SELECT {', '.join(want + extra)} FROM tracks WHERE id=? AND rel_path=?",
                       (c.deck_id, c.rel_path)).fetchone()
    if row is None:
        return True
    cur = dict(zip(want + extra, row))
    if extra and cur.get("file_added_at"):
        cur["added_at"] = cur["file_added_at"]          # the preview read it the same way
    return any(((cur.get(k) or "") != (c.fields[k][0] or "")) if k == "comment" else cur.get(k) != c.fields[k][0]
               for k in want)                     # the preview keeps an empty comment as ""


def _recent_backup(db: Path, kind: str) -> bool:
    now = time.time()
    try:
        return any(now - q.stat().st_mtime < AUTO_BACKUP_EVERY_SEC for q in db.parent.glob(f"{db.name}.{kind}-*.zip"))
    except OSError:
        return False


def backup_locked(conn: sqlite3.Connection, db: Path, keep: int = BACKUPS_KEPT, kind: str = "backup") -> Path:
    """A consistent copy of the database (SQLite backup, through the connection holding the exclusive
    lock) zipped next to it as <name>.<kind>-<time>.zip; backups of that kind beyond the newest `keep` are
    deleted (the automatic relinks' "auto-backup" ones never push out the backups of a sync the person ran)."""
    stamp = time.strftime("%Y%m%d-%H%M%S")
    zpath = db.with_name(f"{db.name}.{kind}-{stamp}.zip")
    n = 1
    while zpath.exists():
        n += 1
        zpath = db.with_name(f"{db.name}.{kind}-{stamp}-{n}.zip")
    snap = db.with_name(f".{db.name}.snapshot-{stamp}-{os.getpid()}")
    # Written under a temporary name and renamed only when whole (review PC-3): a zip cut off half-way (moum player
    # quitting, a full disk) is never taken for today's backup, and is deleted when the write fails.
    part = db.with_name(f".{db.name}.{kind}-{stamp}-{os.getpid()}.zip.part")
    # Left by a moum player that was killed mid-way: half-written zips of this kind, and whole copies of the
    # database (with their journal) of any kind (review OF-2). Only older than an hour, so a backup another
    # moum player is writing right now is never touched.
    for pattern in (f".{db.name}.{kind}-*.zip.part", f".{db.name}.snapshot-*"):
        for old in db.parent.glob(pattern):
            try:
                if time.time() - old.stat().st_mtime > 3600:
                    old.unlink()
            except OSError:
                pass
    try:
        dst = sqlite3.connect(snap)
        try:
            conn.backup(dst)
        finally:
            dst.close()
        with zipfile.ZipFile(part, "w", zipfile.ZIP_DEFLATED) as z:
            z.write(snap, db.name)
        with zipfile.ZipFile(part) as z:
            if z.testzip() is not None:
                raise OSError("the backup zip is damaged")
        os.replace(part, zpath)
    except BaseException:
        try:
            part.unlink()
        except OSError:
            pass
        raise
    finally:
        try:
            snap.unlink()
        except OSError:
            pass
    olds = sorted(db.parent.glob(f"{db.name}.{kind}-*.zip"), key=lambda q: q.stat().st_mtime, reverse=True)
    for old in olds[keep:]:
        try:
            old.unlink()
        except OSError:
            pass
    return zpath
