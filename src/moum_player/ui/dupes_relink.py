"""Edit › Find duplicates… / Find missing files… (and the same buttons in Settings › Library): open
the clean-up panels on the main window and apply what they return. Kept out of main_window.py;
everything goes through the window's own helpers (overrides, player.db, toasts, overlay)."""
from __future__ import annotations

import logging
import os
from functools import partial

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QFileDialog

from ..library import duplicates as dup
from ..library import relink
from ..library.player_db import PlayerDBError, path_key
from .i18n import tr, trn

logger = logging.getLogger(__name__)


def _back_to_settings(win):
    """The Settings section to go back to, and the close function of a panel opened from it."""
    from .bg_job import leave

    back_to = getattr(win, "_settings_sec", None)
    return back_to, partial(leave, win, back_to)


# ---- duplicates -------------------------------------------------------------------------------------------------------
def open_duplicates(win, tracks=None):
    """The search (sizes, then hashes of same-sized files) runs on a worker thread behind a progress panel
    with Cancel (bg_job); the panel with the groups opens when it is done. Returns the job."""
    from .bg_job import run_in_overlay
    from .dupes_relink_panels import DuplicatesPanel

    back_to, closed = _back_to_settings(win)
    songs = list(tracks if tracks is not None else win.cache.tracks)

    def work(step, cancelled):
        return dup.find(songs, step, cancelled=cancelled)

    def done(groups, cancelled):
        if isinstance(groups, Exception):
            win.show_toast(tr("The duplicates could not be searched: {detail}", detail=str(groups)))
            return
        if not groups:
            win.show_toast(tr("Stopped. No duplicates were found so far.") if cancelled
                           else tr("No duplicates were found."), 5000, dot="ACC")
            return
        panel = DuplicatesPanel(groups, read_only_reason=win._read_only_reason())
        panel.closed.connect(closed)
        panel.apply_requested.connect(lambda hide, rec: _apply_then_close(win, hide, rec, groups, closed))
        win.close_overlay()                                    # the progress panel (finished)
        win._open_overlay(panel, tr("Find duplicates"))
        panel.action_btn.setFocus()
        if cancelled:
            win.show_toast(tr("Stopped. These are the duplicates found so far."), 5000, dot="ACC")

    return run_in_overlay(win, tr("Find duplicates"), tr("Looking for the same songs…"), work, done, back_to)


def _same_file(a: str, b: str) -> bool:
    """Do two paths reach one file (a UNC path and a mapped drive, a junction, subst, an 8.3 name ...)?
    When it cannot be told (a stat fails), say yes: the caller then keeps the file."""
    if path_key(a) == path_key(b):
        return True
    try:
        return os.path.samefile(a, b)
    except OSError:
        return os.path.exists(a) and os.path.exists(b)


def binnable(hide: list, groups: list | None = None) -> tuple[list, list, list]:
    """Which of the player's own songs in `hide` may go to the Recycle Bin: (binnable, shared, no_bin).
    `shared`: the file is also reached by a song that stays (or by a moum deck song), so binning it
    would delete that song's file too. `no_bin`: the drive has no Recycle Bin (network, many USB
    drives), where Windows would delete for good without asking; those are only hidden."""
    from ..platform.recycle import can_recycle

    hidden = {id(t) for t in hide}
    deck_hidden = [t for t in hide if not t.own]
    mates: dict[int, list] = {}                  # song -> the other songs of its groups that keep their file
    for g in groups or []:
        for t in g.tracks:
            mates.setdefault(id(t), []).extend(o for o in g.tracks
                                               if o is not t and (id(o) not in hidden or not o.own))
    ok, shared, no_bin = [], [], []
    for t in (t for t in hide if t.own):
        others = mates.get(id(t), []) + deck_hidden
        if any(_same_file(t.path, o.path) for o in others):
            shared.append(t)
        elif os.path.exists(t.path) and not can_recycle(t.path):
            no_bin.append(t)
        else:
            ok.append(t)
    return ok, shared, no_bin


def _apply_then_close(win, hide, recycle, groups, closed) -> None:
    """The panel's Apply. With the Recycle Bin option the work runs behind its own progress panel, which
    replaces this one and goes back to Settings by itself; otherwise the panel is closed here."""
    if apply_duplicates(win, hide, recycle, groups) is True and recycle:
        return
    closed()


def apply_duplicates(win, hide: list, recycle: bool, groups: list | None = None):
    """Hide `hide` (player override removed, Undo in the toast). With `recycle`, the player's OWN
    songs among them (songs moum deck does not have) also go to the Recycle Bin and leave the
    player's library; moum deck's files are never deleted. A file another song still uses (the same
    file under another path, `groups`) and a file on a drive without a Recycle Bin are only hidden:
    nothing is ever deleted for good.

    With `recycle`, the file checks (same file under another path, drives without a Recycle Bin: slow on
    network drives) and the move to the Recycle Bin run on a worker thread behind a progress panel, and the
    library is changed when they are done; returns True when that started. Without it, everything is done
    here and the result (True when the songs were hidden) is returned."""
    from .bg_job import refuse_if_busy, run_in_overlay

    if not hide or refuse_if_busy(win):
        return False
    if not recycle:
        return _finish_duplicates(win, hide, [], [], [], [])

    def work(step, cancelled):
        own, shared, no_bin = binnable(hide, groups)
        if cancelled():
            return None                                # nothing was moved yet
        binned, failed = [], []
        if own:
            from ..platform.recycle import recycle as to_bin

            step(0, len(own))
            done, failed = to_bin([t.path for t in own])
            done_keys = {path_key(p) for p in done}
            binned = [t for t in own if path_key(t.path) in done_keys]
        return binned, failed, shared, no_bin

    def done(result, cancelled):
        if isinstance(result, Exception):
            win.show_toast(tr("The duplicates could not be removed: {detail}", detail=str(result)), dot="WARN")
            return
        if result is None:
            win.show_toast(tr("Stopped. Nothing was hidden or moved."), 5000, dot="ACC")
            return
        _finish_duplicates(win, hide, *result)

    return run_in_overlay(win, tr("Find duplicates"), tr("Checking the files…"), work, done) is not None


def _finish_duplicates(win, hide, binned, failed, shared, no_bin) -> bool:
    if binned:
        try:
            win.pdb.remove_library({path_key(t.path) for t in binned})
        except PlayerDBError as exc:
            win.show_toast(tr("The changes could not be saved: {detail}", detail=str(exc)))
            return False
        win._own_changed()
    rest = [t for t in hide if t not in binned]
    if rest and not win._set_removed(rest, True):
        return False
    win._refresh_sidebar()
    win.refresh()
    win._refresh_queue()
    n = len(hide)
    if binned:
        text = trn("Hid {n} duplicate. {b} file went to the Recycle Bin (restore it from there).",
                   "Hid {n} duplicates. {b} files went to the Recycle Bin (restore them from there).", n, b=len(binned))
    else:
        text = trn("Hid {n} duplicate from the library. The file and moum deck are not changed.",
                   "Hid {n} duplicates from the library. The files and moum deck are not changed.", n)
    if failed:
        text += " " + tr("{n} file(s) could not be moved to the Recycle Bin.", n=len(failed))
    if no_bin:
        text += " " + tr("{n} file(s) are on a drive without a Recycle Bin, so they were only hidden and not deleted.",
                         n=len(no_bin))
    if shared:
        text += " " + tr("{n} file(s) are also used by a song you kept, so they were only hidden and not deleted.",
                         n=len(shared))
    warn = bool(failed or no_bin or shared)
    actions = [("Undo", lambda ts=list(rest): win.undo_remove(ts), True)] if rest else []
    win.show_toast(text, 9000, actions=actions, dot="WARN" if warn else "ACC", kind="removed")
    return True


# ---- missing files ----------------------------------------------------------------------------------------------------
def open_relink(win):
    from .bg_job import leave, make_room
    from .dupes_relink_panels import RelinkPanel

    ok, back_to = make_room(win)
    if not ok:
        return None
    closed = partial(leave, win, back_to)
    missing = relink.missing_rows(list(win._own_rows))
    if not missing:
        win.show_toast(tr("No missing files: every song added to moum player is where it should be."), 5000, dot="ACC")
        if back_to:
            win.open_settings(back_to)
        return None
    # a first guess without asking: the library folder and the folders added to moum player
    props = [relink.Proposal(r) for r in missing]
    panel = RelinkPanel(props, read_only_reason=win._read_only_reason())
    taken = {r.key for r in win._own_rows}
    roots = [win.import_dest()] + [p for p, _k in win.pdb.folders()]
    for root in dict.fromkeys(x for x in roots if x and os.path.isdir(x)):
        panel.set_proposals(relink.propose(missing, root, taken))

    def search():
        start = win.settings.get("last_import_dir") or win.import_dest()
        d = QFileDialog.getExistingDirectory(win, tr("Search folder"), start)
        if not d:
            return
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            todo = [r.prop.row for r in panel.rows if not r.prop.new_path]
            panel.set_proposals(relink.propose(todo, d, taken))
        finally:
            QApplication.restoreOverrideCursor()
        win.show_toast(trn("Found {n} of the missing files.", "Found {n} of the missing files.", panel.found()),
                       4000, dot="ACC")

    def locate(row):
        old = row.prop.row.path
        start = os.path.dirname(old) if os.path.isdir(os.path.dirname(old)) else (win.import_dest() or "")
        ext = os.path.splitext(old)[1]
        f, _ = QFileDialog.getOpenFileName(win, tr("Locate"), start,
                                           f"{os.path.basename(old)} (*{ext});;Audio (*.flac *.mp3 *.m4a *.wav *.aiff *.aif *.ogg *.oga *.opus)")
        if f:
            if path_key(f) in taken:
                win.show_toast(tr("That file is already another song of the library."))
                return
            row.set_new(f, "manual")
            panel._sync()

    panel.closed.connect(closed)
    panel.search_requested.connect(search)
    panel.locate_requested.connect(locate)
    panel.apply_requested.connect(lambda moves: (apply_relink(win, moves), closed()))
    win._open_overlay(panel, tr("Find missing files"))
    (panel.action_btn if panel.found() else panel.search_btn).setFocus()
    return panel


def apply_relink(win, moves: list[tuple[str, str]]) -> bool:
    if not moves:
        return False
    try:
        n = win.pdb.relocate(moves)
    except PlayerDBError as exc:
        win.show_toast(tr("The changes could not be saved: {detail}", detail=str(exc)))
        return False
    win._ov = win.pdb.load_overrides()             # overrides moved with their songs
    win._own_changed()
    win._refresh_sidebar()
    win.refresh()
    win.deck_relink.announce_move(moves, trn("Relinked {n} song. Its edits, added date and play count are kept.",
                                             "Relinked {n} songs. Their edits, added dates and play counts are kept.",
                                             n), 6000, (), "ACC", "")
    return True
