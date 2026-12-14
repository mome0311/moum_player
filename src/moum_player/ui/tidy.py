"""整理・掃除 actions on the main window: Merge artist names, Organise files.

Kept out of main_window.py (which only adds the menu items / Settings rows): each function takes the
MainWindow. Nothing here writes moum deck's database; files are touched only by Organise files
(moves inside the library folder; a file moum deck knows is moved too and moum deck's row follows, see
deck_relink_ui.py) and, when ticked, by the tag writing of Merge artist names (any song).
"""
from __future__ import annotations

import logging

from ..library import artist_variants, deck_relink as R, deck_sync, organise, overrides, single_remix, tag_writer
from ..library.player_db import Override, PlayerDBError, path_key
from .i18n import tr, trn

logger = logging.getLogger(__name__)


def _refresh(win) -> None:
    win._refresh_sidebar()
    win.refresh()
    win._refresh_queue()
    win._update_now_playing()


def _open(win, panel, name: str):
    from .bg_job import busy

    if busy(win):                                  # a job is running: do not cancel it by opening another panel
        win.show_toast(tr("Another task is still running. Wait for it or cancel it first."), 4000, dot="WARN")
        return None
    back_to = win._settings_sec
    win.close_overlay()
    if win.overlay is not None:
        return None

    def closed():
        win.close_overlay()
        if back_to:
            win.open_settings(back_to)

    panel.closed.connect(closed)
    win._open_overlay(panel, name)
    return closed


# ---- Merge artist names -------------------------------------------------------------------------------------------
def open_merge_artists(win):
    """Looking through every song's artist names runs on a worker thread behind a progress panel (Cancel);
    the panel with the groups opens when it is done. Returns the job."""
    from .bg_job import run_in_overlay
    from .tidy_panels import MergeArtistsPanel

    songs = list(win.cache.tracks)

    def work(step, cancelled):
        step(0, 1)
        groups = artist_variants.find_groups(songs)
        step(1, 1)
        return None if cancelled() else groups

    def done(groups, cancelled):
        if isinstance(groups, Exception):
            win.show_toast(tr("The artist names could not be checked: {detail}", detail=str(groups)))
            return
        if cancelled or groups is None:
            win.show_toast(tr("Stopped."), 3000, dot="ACC")
            return
        if not groups:
            win.show_toast(tr("No artist names written in different ways were found."), 5000, dot="ACC")
            return
        panel = MergeArtistsPanel(groups, own_songs=len(songs), read_only_reason=win._read_only_reason())
        closed = _open(win, panel, tr("Merge artist names"))
        if closed is None:
            return
        panel.write_tags.setChecked(bool(win.settings.get("write_tags")))
        panel.apply_requested.connect(lambda renames, write: merge_artists(win, renames, write, background=True))
        panel.merge_btn.setFocus()

    return run_in_overlay(win, tr("Merge artist names"), tr("Looking at the artist names…"), work, done)


def _save(win, tracks, rows) -> bool:
    try:
        win.pdb.save_overrides(rows)
    except PlayerDBError as exc:
        win.show_toast(tr("The changes could not be saved: {detail}", detail=str(exc)))
        return False
    for t, o in zip(tracks, rows):
        if o.is_empty():
            win._ov.pop(win._key(t), None)
        else:
            win._ov[win._key(t)] = o
    win._reapply(tracks)
    return True


def _write_names(changes: list[tuple], log=None, win=None) -> tuple[int, int]:
    """[(path, {"artist": .., "album_artist": ..})] -> files written / failed."""
    from ..library.tag_writer import can_write, write_files

    res = write_files([(p, v, None) for p, v in changes if can_write(p)], log)
    for path, why in res.failed:
        logger.info("tag write failed for %s: %s", path, why)
    if win is not None:
        win.request_deck_rescan(res.written)
    return len(res.written), len(res.failed)


def merge_artists(win, renames: dict[str, str], write_tags: bool = False, background: bool = False) -> int:
    """Store the kept spelling as moum player overrides for every song using one of `renames`' names
    (artist and album artist); with `write_tags`, also into the songs' files. Undo in
    the toast. Returns the songs changed.

    background=True (the panel's button): the file writing runs on a worker thread behind a progress
    panel with Cancel - the overrides are saved first, so a cancel keeps them and the files written so
    far - and the panel is left (back to Settings) by this function. Otherwise everything runs here."""
    back_to = getattr(win, "_settings_sec", None)
    changes = artist_variants.changes_for(win.cache.tracks, renames)
    if not changes:
        if background:
            from .bg_job import leave

            leave(win, back_to)
        return 0
    tracks = [t for t, _f in changes]
    before = {win._key(t): (win._ov[win._key(t)].copy() if win._key(t) in win._ov else None) for t in tracks}
    old_names = {t.path: {"artist": t.artist, "album_artist": t.album_artist or ""} for t in tracks}
    rows = [overrides.override_for(t, win._ov.get(win._key(t)), form) for t, form in changes]
    if not _save(win, tracks, rows):
        if background:
            from .bg_job import leave

            leave(win, back_to)
        return 0
    tag_changes = []
    if write_tags:
        tag_changes = [(t.path, {k: getattr(t, k) or "" for k in form}) for t, form in changes]
    log = tag_writer.log_path_for(win.pdb.path)
    n = len(tracks)

    def undo(only=None):
        """only: the paths whose file was written (a cancelled run); None = every file of the merge."""
        from .bg_job import busy, undo_done, write_tags_in_overlay

        if background and busy(win):               # the file part could not run: change nothing
            win.show_toast(tr("Another task is still running. Wait for it or cancel it first."), 4000, dot="WARN")
            return
        back = [(before[win._key(t)] or Override(path=t.path)) for t in tracks]
        if _save(win, tracks, back):
            files = [(p, {k: old_names[p][k] for k in vals}) for p, vals in tag_changes
                     if p in old_names and (only is None or p in only)]
            if background and files:
                write_tags_in_overlay(win, files, None, tr("Undo"), tr("Writing the old tags back…"),
                                      lambda r, c: (_refresh(win), undo_done(win, r, len(files))))
            elif files:
                _write_names(files, win=win)
            _refresh(win)

    def toast(written: int, failed: int, stopped: str = "", only=None) -> None:
        text = trn("Merged the artist name of {n} song in moum player.",
                   "Merged the artist names of {n} songs in moum player.", n)
        if written:
            text += " " + trn("The tags of {n} file were written.", "The tags of {n} files were written.", written)
        if failed:
            text += " " + tr("The tags of {n} file(s) could not be written.", n=failed)
        if stopped:
            text += " " + stopped
        win.show_toast(text, 9000, actions=[("Undo", lambda: undo(only), True)], dot="ACC", kind="merged")

    if write_tags and background:
        from .bg_job import write_tags_in_overlay

        _refresh(win)

        def written_in_background(res, cancelled):
            if isinstance(res, Exception):
                toast(0, len(tag_changes), tr("The files could not be written: {detail}", detail=str(res)))
                return
            for path, why in res.failed:
                logger.info("tag write failed for %s: %s", path, why)
            stopped = tr("Stopped: {i} of {n} files were written.", i=len(res.written), n=len(tag_changes)) \
                if res.cancelled else ""
            toast(len(res.written), len(res.failed), stopped, {p for p in res.written})
        write_tags_in_overlay(win, tag_changes, log, tr("Merge artist names"), tr("Writing the tags into the files…"),
                              written_in_background, back_to)
        return n
    written = failed = 0
    if write_tags:
        written, failed = _write_names(tag_changes, log, win)
    _refresh(win)
    toast(written, failed)
    if background:
        from .bg_job import leave

        leave(win, back_to)
    return n


# ---- Organise files -----------------------------------------------------------------------------------------------
def _songs(win) -> tuple[list, set[str]]:
    """The songs Organise / Tidy look at: every song moum player imported (player.db `library`) as the library shows
    it - the ones moum deck also has are shown with moum deck's row - and the path keys of those moum deck knows
    (their moves are re-pointed in moum deck afterwards, library/deck_relink.py)."""
    own_keys = {path_key(r.path) for r in win._own_rows}
    songs = [t for t in win.cache.tracks if t.own or path_key(t.path) in own_keys]
    return songs, {path_key(t.path) for t in songs if not t.own}


def _deck_blocked(db) -> bool:
    """moum deck's songs must not be moved now: moum deck is open, or cannot be shown to be closed. The lock file look
    is quick; without one (an older deck) the process look is slow - callers run this off the UI thread where they can."""
    st = R.quick_state(db)
    if st is not None:
        return bool(st)
    try:
        return deck_sync.deck_running_strict(deck_sync.deck_data_dir(db)) is not False   # None: not proven closed
    except Exception:  # noqa: BLE001 - not proven closed: hold back
        return True


def _movable(db, p: organise.Plan):
    """(moves, held): right before the files move, look again - moum deck may have been opened after the preview."""
    if p.deck_moves and _deck_blocked(db):
        return [m for m in p.moves if not m.deck], p.deck_moves
    return p.moves, 0


def _nothing_to_move(win, p: organise.Plan, text: str) -> None:
    if p.skipped.get(organise.SKIP_DECK):
        win.show_toast(tr("Close moum deck, then run this again."), 6000, dot="WARN")
    else:
        win.show_toast(text, 5000, dot="ACC")


def _plan(win, hold_deck: bool = False) -> organise.Plan:
    songs, deck_paths = _songs(win)
    cur = win.engine.queue.current
    playing = cur.path if cur is not None else ""
    layout = win.settings.get("import_layout")
    return organise.plan(songs, win.import_dest(), layout, deck_paths, playing, remix_dir=single_remix.remix_dir(win.settings),
                         hold_deck=hold_deck)


def open_tidy_remixes(win):
    """Settings › Library › Tidy single remixes…: the plan is made on a worker thread (Cancel); the preview
    (from -> to, counts, what is left alone and why) opens when it is done. Nothing moves until Move."""
    from .bg_job import refuse_if_busy, run_in_overlay
    from .tidy_panels import OrganisePanel

    if refuse_if_busy(win):
        return None
    root = win.import_dest()
    snapshot = _snapshot(win)
    db = win.deck_db_path()

    def work(step, cancelled):
        step(0, 1)
        hold = _deck_blocked(db) if snapshot["deck"] else False       # off the UI thread: may be the slow process look
        p = _plan_from(snapshot, root, cancelled, hold)
        step(1, 1)
        return None if cancelled() else p

    def done(p, cancelled):
        if isinstance(p, Exception):
            win.show_toast(tr("The songs could not be checked: {detail}", detail=str(p)))
            return
        if cancelled or p is None:
            win.show_toast(tr("Stopped."), 3000, dot="ACC")
            return
        if not p.moves:
            _nothing_to_move(win, p, tr("No single remixes need to be moved."))
            return
        name = single_remix.dir_name(win.settings)
        panel = OrganisePanel(p, root, "", read_only_reason=win._read_only_reason(), deck_auto=win.deck_relink.enabled(),
                              title=tr("Tidy single remixes"),
                              intro=tr("Moves unofficial single remixes (bootlegs, edits, flips …) that moum player "
                                       "imported into <original artist>/{name}/ in the library folder. Remixes that "
                                       "belong to an album are left alone. Empty folders left behind are removed.",
                                       name=name))
        closed = _open(win, panel, tr("Tidy single remixes"))
        if closed is None:
            return
        panel.apply_requested.connect(lambda: organise_files(win, p, background=True))
        panel.move_btn.setFocus()

    return run_in_overlay(win, tr("Tidy single remixes"), tr("Looking for single remixes…"), work, done)


def _snapshot(win) -> dict:
    """Everything the worker thread needs, copied on the UI thread."""
    cur = win.engine.queue.current
    songs, deck = _songs(win)
    return {"own": songs, "deck": deck,
            "playing": cur.path if cur is not None else "", "layout": win.settings.get("import_layout"),
            "rd": single_remix.dir_name(win.settings)}


def _plan_from(snap: dict, root: str, cancel, hold_deck: bool = False) -> organise.Plan:
    return organise.plan(snap["own"], root, snap["layout"], snap["deck"], snap["playing"], remix_dir=snap["rd"],
                         only_remix=True, cancel=cancel, hold_deck=hold_deck)


def open_organise(win):
    from .bg_job import refuse_if_busy

    if refuse_if_busy(win):
        return None
    p = _plan(win)
    if p.deck_moves:                                  # moum deck's songs only move while moum deck is closed
        db = win.deck_db_path()
        st = R.quick_state(db)
        if st is None:                                # cannot be told quickly: the (slow) look runs off the UI thread
            if getattr(win, "_organise_look", False):
                return None                           # a look is already running: no second one
            win._organise_look = True
            win.show_toast(tr("Checking whether moum deck is open…"), 4000, dot="ACC")

            def done(r):
                win._organise_look = False
                if getattr(win, "_closing", False) or win.overlay is not None:
                    return                            # the window moved on meanwhile: do not replace what is open
                _show_organise(win, _plan(win, hold_deck=True if isinstance(r, Exception) else bool(r)))
            win.run_job(lambda _progress, _cancelled: _deck_blocked(db), done)
            return None
        if st:
            p = _plan(win, hold_deck=True)
    return _show_organise(win, p)


def _show_organise(win, p: organise.Plan):
    from .import_panel import LAYOUT_LABELS
    from .tidy_panels import OrganisePanel

    if not p.moves:
        back_to = win._settings_sec
        win.close_overlay()
        _nothing_to_move(win, p, tr("Every song moum player imported is already where its tags put it."))
        if back_to:
            win.open_settings(back_to)
        return None
    layout = LAYOUT_LABELS.get(win.settings.get("import_layout"), win.settings.get("import_layout"))
    panel = OrganisePanel(p, win.import_dest(), layout, read_only_reason=win._read_only_reason(),
                          deck_auto=win.deck_relink.enabled())
    closed = _open(win, panel, tr("Organise files"))
    if closed is None:
        return None
    panel.apply_requested.connect(lambda: (organise_files(win, p), closed()))
    panel.move_btn.setFocus()
    return panel


def _retarget_queue(win, moves: list[tuple[str, str]]) -> None:
    """Queue items hold paths: point the moved songs' items at their new place."""
    m = {path_key(a): b for a, b in moves}
    items = list(win.engine.queue.items) + list(getattr(win, "_explicit", []))
    for it in items:
        new = m.get(path_key(it.path))
        if new:
            it.path = new


def _relocated(win, moves: list[tuple[str, str]]) -> None:
    win._ov = win.pdb.load_overrides()
    _retarget_queue(win, moves)
    win._own_changed()


def organise_files(win, p: organise.Plan, background: bool = False) -> int:
    """Move the files of plan `p`, then player.db (one transaction; the files go back when that fails).
    Empty folders left in the library folder are removed. Undo in the toast.

    background=True (Tidy single remixes): the files move on a worker thread behind a progress panel with Cancel
    (the files moved before a cancel stay moved, and are saved in player.db); returns 0 then."""
    root = win.import_dest()
    db = win.deck_db_path()
    if background:
        from .bg_job import run_in_overlay

        def work(step, cancelled):
            moves, held = _movable(db, p)                 # on the worker thread: the look may be slow
            return organise.apply(moves, cancelled, step), held, len(moves)

        def fin(res, cancelled):
            if isinstance(res, Exception):
                win.show_toast(tr("The files were not moved: {detail}", detail=str(res)))
                return
            (done, failed), held, total = res
            stopped = tr("Stopped: {i} of {n} files were moved.", i=f"{len(done)}", n=f"{total}") \
                if cancelled and len(done) + len(failed) < total else ""
            _finish_moves(win, done, failed, root, stopped, remix=True, held=held)

        run_in_overlay(win, tr("Tidy single remixes"), tr("Moving the files…"), work, fin)
        return 0
    if p.deck_moves and R.quick_state(db) is None:        # cannot be told quickly: look off the UI thread, then move
        def looked(r):
            if getattr(win, "_closing", False):
                return
            blocked = True if isinstance(r, Exception) else bool(r)
            _move_now(win, p, root, blocked)
        win.run_job(lambda _progress, _cancelled: _deck_blocked(db), looked)
        return 0
    return _move_now(win, p, root, bool(p.deck_moves) and _deck_blocked(db))


def _move_now(win, p: organise.Plan, root: str, blocked: bool) -> int:
    moves, held = ([m for m in p.moves if not m.deck], p.deck_moves) if blocked else (p.moves, 0)
    done, failed = organise.apply(moves)
    return _finish_moves(win, done, failed, root, held=held)


def _not_back(done: list[tuple[str, str]], back: list[tuple[str, str]]) -> list[tuple[str, str]]:
    """The moves of `done` that `organise.undo` could not take back: the file is still at its new place."""
    gone = {(path_key(a), path_key(b)) for a, b in back}
    return [(a, b) for a, b in done if (path_key(a), path_key(b)) not in gone]


def _stuck_text(win, moves: list[tuple[str, str]]) -> str:
    """Files that are not where player.db says: record their real place if player.db takes it, and say so."""
    try:
        win.pdb.relocate(moves)
        _relocated(win, moves)
        return trn("{n} file could not be moved back and stays at its new place.",
                   "{n} files could not be moved back and stay at their new places.", len(moves))
    except PlayerDBError:
        logger.warning("organise: files at a place player.db does not know: %s", moves)
        return trn("{n} file could not be moved back and is shown as missing; it is at {path}.",
                   "{n} files could not be moved back and are shown as missing; one is at {path}.",
                   len(moves), path=moves[0][1])


def _finish_moves(win, done, failed, root, stopped: str = "", remix: bool = False, held: int = 0) -> int:
    if done:
        try:
            win.pdb.relocate(done)
        except PlayerDBError as exc:
            back = organise.undo(done)
            text = tr("The files were not moved: {detail}", detail=str(exc))
            stuck = _not_back(done, back)
            if stuck:                                 # still at the new place: player.db has to follow (review A6)
                text += " " + _stuck_text(win, stuck)
            win.show_toast(text, 9000, dot="WARN")
            return 0
        organise.remove_empty_dirs([a for a, _b in done], root)
        _relocated(win, done)

    def undo():
        back = organise.undo(done)
        if back:
            try:
                win.pdb.relocate([(dst, src) for src, dst in back])
            except PlayerDBError as exc:
                # player.db still has the new place: the files go there again, so they match (review A6)
                again, _failed = organise.apply([organise.Move(src, dst) for src, dst in back])
                text = tr("The changes could not be saved, so the files were left where they were: {detail}",
                          detail=str(exc))
                if len(again) < len(back):
                    left = _not_back([(dst, src) for src, dst in back], [(dst, src) for src, dst in again])
                    text += " " + _stuck_text(win, left)
                win.show_toast(text, 9000, dot="WARN")
                return
            organise.remove_empty_dirs([dst for _src, dst in back], root)
            _relocated(win, [(dst, src) for src, dst in back])
            win.deck_relink.after_move([(dst, src) for src, dst in back])

    n = len(done)
    if held and not done and not failed:              # everything planned was moum deck's, and moum deck is open now
        win.show_toast(tr("Close moum deck, then run this again."), 6000, dot="WARN")
        return 0
    if remix:
        text = trn("Moved {n} single remix to its Artist/Remix folder.",
                   "Moved {n} single remixes to their Artist/Remix folders.", n)
    else:
        text = trn("Moved {n} file to match its tags.", "Moved {n} files to match their tags.", n)
    if failed:
        text += " " + tr("{n} file(s) could not be moved.", n=len(failed))
        logger.info("organise: not moved: %s", failed)
    if stopped:
        text += " " + stopped
    if held:
        text += " " + trn("{n} moum deck song was not moved because moum deck is open. Close moum deck, then run this "
                          "again.", "{n} moum deck songs were not moved because moum deck is open. Close moum deck, "
                          "then run this again.", held)
    win.deck_relink.announce_move(done, text, 9000, [("Undo", undo, True)] if done else (),
                                  "ACC" if not failed and not stopped else "WARN", "organised")
    return n
