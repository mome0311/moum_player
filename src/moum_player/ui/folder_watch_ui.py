"""Settings › Library › Watch folders, in the window: a timer that walks the music folders on a worker thread
(library/folder_watch.py), adds the new songs through the import code (library/importer.py), flags missing ones the
way Rescan does and says "3 songs added" in a toast. Off by default; when off, nothing runs at all.
"""
from __future__ import annotations

import dataclasses
import logging
from dataclasses import dataclass, field

from PySide6.QtCore import QTimer

from ..library import deck_link, folder_watch, importer, single_remix
from ..library.fs_util import is_inside
from ..library.player_db import LibRow, PlayerDBError, path_key
from .i18n import tr, trn

logger = logging.getLogger(__name__)


@dataclass
class WatchResult:
    added: list[LibRow] = field(default_factory=list)
    fixes: dict = field(default_factory=dict)
    folders: list[tuple[str, str]] = field(default_factory=list)      # (folder, kind) to remember
    deck_folders: list[str] = field(default_factory=list)
    link: object = None
    flagged: list[LibRow] = field(default_factory=list)               # rows to store: missing / found again
    waiting: int = 0


class WatchController:
    def __init__(self, win):
        self.win = win
        self.state = folder_watch.WatchState()
        self._job = None
        self._timer = QTimer(win)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.poll)
        self.sync()

    # ---- on / off -------------------------------------------------------------------------------------------------
    def enabled(self) -> bool:
        return bool(self.win.settings.get("watch_folders"))

    def sync(self) -> None:
        """Called at start-up and when the setting changes."""
        if self.enabled():
            if not self._timer.isActive() and self._job is None:
                self._timer.start(int(folder_watch.FIRST_SEC * 1000))
        else:
            self._timer.stop()
            if self._job is not None:
                self._job.cancel.set()            # its result is dropped (see _done)
            else:
                self.state.reset()

    def _again(self, waiting: bool) -> None:
        if self.enabled() and not getattr(self.win, "_closing", False):
            self._timer.start(int((folder_watch.BUSY_SEC if waiting else folder_watch.IDLE_SEC) * 1000))

    # ---- one walk -------------------------------------------------------------------------------------------------
    def poll(self):
        """Walk the folders now (the timer calls this). Returns the job, or None when it was skipped."""
        win = self.win
        if not self.enabled() or getattr(win, "_closing", False):
            return None
        if (self._job is not None or win.overlay is not None or win._rescan_job is not None
                or not win.pdb.writable
                or any(w is not None and w.isVisible() for w in (win._convert_win, win._cd_win))
                or getattr(win, "_deck_retrying", False)):
            self._again(False)
            return None
        s = win.settings
        dest = win.import_dest()
        roots = folder_watch.watch_roots(dest, win.music_folders())
        if not roots:
            self._again(False)
            return None
        types, ffmpeg = list(s.get("import_types")), win.ffmpeg_available()
        entries = win.import_index_entries()
        own = [r for r in win._own_rows]
        opts = {"layout": s.get("import_layout"), "dup": s.get("import_duplicates"), "fix": bool(s.get("import_fix_garbled")),
                "remix_dir": single_remix.remix_dir(s),
                "known_albums": importer.album_counts(t for t in win.cache.tracks if t.own),
                "deck": bool(s.get("deck_register")) and win.deck_db_path().is_file(), "deck_db": win.deck_db_path()}
        state = self.state

        def work(_report, cancelled):
            return self._work(state, roots, dest, types, ffmpeg, entries, own, opts, cancelled)

        self._job = win.run_job(work, self._done)
        return self._job

    @staticmethod
    def _work(state, roots, dest, types, ffmpeg, entries, own, opts, cancelled) -> WatchResult:
        out = WatchResult()
        snap = folder_watch.snapshot(roots, types, ffmpeg, cancelled)
        if cancelled():
            return out
        known = {path_key(e[0]) for e in entries}
        poll = state.poll(snap, known, own, roots)
        out.waiting = poll.waiting
        if poll.ready:
            scan_res = importer.scan(poll.ready, types, ffmpeg, importer.LibraryIndex(entries), cancel=cancelled)
            inside = [it for it in scan_res.items if is_inside(it.path, dest)]
            outside = [it for it in scan_res.items if not is_inside(it.path, dest)]
            for items, mode in ((inside, "copy"), (outside, "link")):
                if not items or cancelled():
                    continue
                part = dataclasses.replace(scan_res, items=items)
                res = importer.run(part, mode, dest, opts["layout"], opts["dup"], opts["fix"], cancel=cancelled,
                                    remix_dir=opts.get("remix_dir"), known_albums=opts.get("known_albums"))
                out.added += res.added
                out.fixes.update(res.fixes)
                out.folders += [(f, mode) for f in res.folders]
                if mode == "copy" and res.added and opts["deck"]:
                    out.deck_folders += res.deck_folders
            if out.deck_folders:
                out.link = deck_link.register_folders(opts["deck_db"], out.deck_folders)
            if not cancelled():
                state.mark_done(snap, poll.ready)
        if poll.gone and not cancelled():
            r = importer.rescan(poll.gone, cancel=cancelled)
            out.flagged = r.updated + r.missing
        return out

    def _done(self, r) -> None:
        win = self.win
        self._job = None
        if getattr(win, "_closing", False) or not self.enabled():
            return
        if isinstance(r, Exception):
            logger.info("folder watch failed: %s", r)
            self._again(False)
            return
        changed = False
        try:
            if r.added:
                win.store_import_rows(r.added, r.fixes)
                changed = True
                if r.folders:
                    try:
                        win.pdb.add_folders(r.folders)
                    except PlayerDBError:
                        logger.info("music folders could not be stored", exc_info=True)
                if r.deck_folders:
                    win.note_deck_registration(r.deck_folders, r.link)
            now = {path_key(x.path): x for x in win._own_rows}
            fresh = [f for f in r.flagged                 # only rows that did not change while the walk ran
                     if (c := now.get(path_key(f.path))) is not None and c.missing != f.missing
                     and (not f.missing or (c.size == f.size and c.mtime == f.mtime))]
            if fresh:
                win.pdb.add_library(fresh)
                changed = True
        except PlayerDBError as exc:
            win.show_toast(tr("The changes could not be saved: {detail}", detail=str(exc)))
            self._again(False)
            return
        if changed:
            win._own_changed()
        if r.added:
            win._auto_analyze()
            n = len(r.added)
            win.announce(trn("Added {n} song", "Added {n} songs", n), 5000, dot="ACC")
        self._again(r.waiting > 0)
