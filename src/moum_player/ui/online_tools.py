"""Edit › Find missing covers… / Complete missing tags… (and the album / song menus, Settings › Library).

Kept out of main_window.py: each function takes the MainWindow. Network runs only after the user
presses Look up, on a worker thread (results come back on the UI thread through Qt signals), through
`FETCHER()` - tests replace it with a fake. What is saved goes to player.db only (a cover like Edit
album's replacement cover, tags as overrides); the player's own songs' files are written only when
the user ticks it. moum deck's database is never written.
"""
from __future__ import annotations

import logging
import threading

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QImage

from ..library import artwork, cover_fetch, overrides, tag_suggest
from ..library.online_lookup import OfflineError, default_fetcher
from ..library.player_db import Override, PlayerDBError
from .bg_job import busy, leave
from .i18n import tr, trn
from .net_errors import friendly

logger = logging.getLogger(__name__)

FETCHER = default_fetcher            # tests: online_tools.FETCHER = lambda: FakeFetcher()


class _Bridge(QObject):
    row = Signal(int, object)        # (index, result) for one album / song
    prog = Signal(str)
    fin = Signal(object)


class _Job:
    def __init__(self):
        self.cancel = threading.Event()
        self.thread: threading.Thread | None = None
        self.bridge = _Bridge()


def _start(win, work, on_row=None, on_prog=None, on_fin=None) -> _Job:
    """Run work(job) on a thread; job.bridge.row/prog/fin come back on the UI thread."""
    job = _Job()
    q = Qt.ConnectionType.QueuedConnection
    if on_row is not None:
        job.bridge.row.connect(on_row, q)
    if on_prog is not None:
        job.bridge.prog.connect(on_prog, q)

    def fin(r):
        if getattr(win, "_online_job", None) is job:
            win._online_job = None
        if on_fin is not None and not getattr(win, "_closing", False):
            on_fin(r)

    job.bridge.fin.connect(fin, q)

    def run():
        try:
            r = work(job)
        except Exception as exc:  # noqa: BLE001 - a lookup never takes the window down
            logger.warning("online lookup failed", exc_info=True)
            r = exc
        job.bridge.fin.emit(r)

    job.thread = threading.Thread(target=run, name="moum-online", daemon=True)
    win._online_job = job
    job.thread.start()
    return job


def wait(win, timeout: float = 30.0) -> None:
    """Tests: wait for the running lookup and deliver its results."""
    from PySide6.QtWidgets import QApplication

    import time

    win.wait_jobs(timeout)                  # bg_job panels (scan, writing, embedding)
    job = getattr(win, "_online_job", None)
    if job is not None and job.thread is not None:
        job.thread.join(timeout)
    # the queued row / fin signals are delivered on this thread: pump until the job has been closed
    end = time.monotonic() + timeout
    while getattr(win, "_online_job", None) is job and job is not None and time.monotonic() < end:
        QApplication.processEvents()
        time.sleep(0.005)
    win.wait_jobs(timeout)
    for _ in range(5):
        QApplication.processEvents()


def _alive(panel) -> bool:
    try:
        panel.isVisible()
        return True
    except RuntimeError:                  # the panel was closed meanwhile
        return False


def _open(win, panel, name: str):
    if busy(win):                                  # a job is running: do not cancel it by opening another panel
        win.show_toast(tr("Another task is still running. Wait for it or cancel it first."), 4000, dot="WARN")
        return None
    back_to = win._settings_sec
    win.close_overlay()
    if win.overlay is not None:
        return None

    def closed():
        job = getattr(win, "_online_job", None)
        if job is not None:
            job.cancel.set()
        win.close_overlay()
        if back_to:
            win.open_settings(back_to)

    panel.closed.connect(closed)
    win._open_overlay(panel, name)
    return closed


def _refresh(win) -> None:
    win._refresh_sidebar()
    win.refresh()
    win._refresh_queue()
    win._update_now_playing()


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


def _back_to_settings(win, text: str) -> None:
    back_to = win._settings_sec
    win.close_overlay()
    win.show_toast(text, 5000, dot="ACC")
    if back_to:
        win.open_settings(back_to)


# ==== covers =======================================================================================================
def _needs_for_keys(win, keys) -> list:
    from ..library.cache import album_key

    out = []
    for k in keys:
        a = win.cache.album_by_key(k)
        if a is None or not a.tracks:
            continue
        ts = a.tracks
        art = cover_fetch.cover_source([t.path for t in ts], next((t.art_file for t in ts if t.art_file), ""))
        out.append(cover_fetch.AlbumNeed(album_key(ts[0]), a.name or ts[0].album, a.artist or ts[0].artist,
                                         [t.path for t in ts], [t.path for t in ts], art_path=art))
    return out


def open_find_covers(win, keys=None):
    """keys: album keys (the album menu: that album, cover or not, with the current cover shown); None = every
    album without a cover, and the panel's tick "Include albums that already have a cover" adds the others (found on
    a worker thread - reading the files' pictures takes a moment in a big library)."""
    if keys:
        from .bg_job import refuse_if_busy

        if refuse_if_busy(win):
            return None
        return _show_cover_panel(win, _needs_for_keys(win, keys), allow_toggle=False)
    from .bg_job import run_in_overlay

    albums = list(win.cache.albums())

    def work(step, cancelled):
        return cover_fetch.albums_for_covers(albums, True, cancelled, step)

    def done(r, cancelled):
        if isinstance(r, Exception):
            win.show_toast(tr("The albums could not be checked: {detail}", detail=str(r)))
            return
        if not r:
            win.show_toast(tr("Stopped.") if cancelled else tr("There are no albums to look up."), 5000, dot="ACC")
            return
        _show_cover_panel(win, r)                              # replaces the (finished) progress panel
        if cancelled:
            win.show_toast(tr("Stopped. These are the albums found so far."), 5000, dot="ACC")

    return run_in_overlay(win, tr("Find missing covers"), tr("Looking for albums…"), work, done)


def _show_cover_panel(win, needs, allow_toggle: bool = True):
    from .online_panels import CoverPanel

    if not needs:
        _back_to_settings(win, tr("There are no albums to look up."))
        return None
    own = sum(len(n.own_paths) for n in needs)      # every song of the albums (deck's files too; never deck's database)
    panel = CoverPanel(needs, online=bool(win.settings.get("online_lookup")), own_songs=own,
                       read_only_reason=win._read_only_reason(), allow_toggle=allow_toggle)
    closed = _open(win, panel, tr("Find missing covers"))
    if closed is None:
        return None
    panel.embed.setChecked(bool(win.settings.get("write_tags")))      # the remembered setting (default on)
    panel.lookup_requested.connect(lambda: look_up_covers(win, panel))
    panel.stop_requested.connect(lambda: _stop(win))
    panel.apply_requested.connect(lambda picks, embed: _save_covers(win, panel, picks, embed, closed))
    if len(needs) == 1 and win.settings.get("online_lookup"):
        look_up_covers(win, panel)                     # one album (album menu): look up straight away
    else:
        panel.bar.btn.setFocus()
    return panel


def _stop(win) -> None:
    job = getattr(win, "_online_job", None)
    if job is not None:
        job.cancel.set()


def look_up_covers(win, panel) -> None:
    if getattr(win, "_online_job", None) is not None:
        return
    needs = list(panel.needs)
    total = len(needs)
    panel.set_busy(True, tr("Looking up {i} of {n}…", i=1, n=total))

    def work(job):
        fetcher = FETCHER()
        offline = 0
        for i, need in enumerate(needs):
            if job.cancel.is_set():
                break
            if need.candidates:                            # looked up before (the list was rebuilt): keep it
                continue
            job.bridge.prog.emit(tr("Looking up {i} of {n}…", i=i + 1, n=total))
            job.bridge.row.emit(i, ("looking", None))
            try:
                if not need.barcode and need.paths:
                    need.barcode = cover_fetch.read_barcode(need.paths[0])      # a BARCODE / UPC tag, if the files have one
                cands = cover_fetch.fetch_thumbs(
                    cover_fetch.find_candidates(need.artist, need.name, fetcher, barcode=need.barcode), fetcher)
                cover_fetch.probe_sizes(cands, fetcher, job.cancel.is_set)
                if need.has_cover:                         # keep the current cover unless a candidate is clearly better
                    need.current_size = cover_fetch.current_cover_size(need.art_path)
                    best = cover_fetch.pick_better(cands, need.current_size, need.name, need.artist)
                    need.better = best.full_url if best is not None else ""
                job.bridge.row.emit(i, (cands, ""))
            except (OfflineError, ValueError, AttributeError, TypeError, KeyError) as exc:
                offline += 1
                job.bridge.row.emit(i, ([], friendly(exc)))
                if offline >= 3 and offline == i + 1:      # nothing reachable at all: stop asking
                    return "offline"
        return "stopped" if job.cancel.is_set() else "done"

    def row(i, r):
        if not _alive(panel):
            return
        if r[0] == "looking":
            panel.set_looking(i)
        else:
            panel.set_result(i, r[0], r[1])

    def fin(r):
        if not _alive(panel):
            return
        got = sum(1 for x in panel.rows if x.thumbs)
        text = {"offline": tr("Could not reach the online services. Check the connection and try again."),
                "stopped": tr("Stopped."),
                "done": tr("Covers found for {n} of {total} albums.", n=got, total=total)}.get(
            r, "" if not isinstance(r, Exception) else friendly(r))
        panel.set_busy(False, text)

    _start(win, work, row, lambda t: _alive(panel) and panel.set_progress(t), fin)


def _save_covers(win, panel, picks, embed: bool, closed) -> None:
    """Download the chosen pictures (worker), then store them like Edit album's replacement cover."""
    if not picks:
        return
    total = len(picks)
    panel.set_busy(True, tr("Downloading {i} of {n}…", i=1, n=total))

    def work(job):
        fetcher = FETCHER()
        out = []
        for i, (need, cand) in enumerate(picks):
            if job.cancel.is_set():
                return ("stopped", out)
            job.bridge.prog.emit(tr("Downloading {i} of {n}…", i=i + 1, n=total))
            try:
                out.append((need, cover_fetch.fetch_full(cand, fetcher)))
            except (OfflineError, LookupError, ValueError, AttributeError, TypeError) as exc:
                logger.info("cover download failed: %s", exc)
        return ("done", out)

    def fin(r):
        stopped = not isinstance(r, Exception) and r[0] == "stopped"
        got = [] if isinstance(r, Exception) else r[1]
        if not got:
            if _alive(panel):
                panel.set_busy(False, tr("Stopped.") if stopped else tr("The covers could not be downloaded."))
            return
        if _alive(panel):
            panel.set_busy(False)                      # else close_overlay would only "stop" it
        # Stop keeps the covers downloaded so far (saved like the rest); the toast says it was stopped
        apply_covers(win, got, embed, background=True,
                     note=tr("Stopped: {i} of {n} covers were downloaded.", i=len(got), n=total) if stopped else "")

    _start(win, work, on_prog=lambda t: _alive(panel) and panel.set_progress(t), on_fin=fin)


def _embed_all(items: list, cancelled=lambda: False, step=None, log=None) -> tuple[list, bool]:
    """items: [(path, image bytes)] -> ([(path, the file's picture before)] of the files that took the
    cover, stopped). Polls `cancelled()` between files; `step(i, n)`. No Qt, no player.db: runs on a
    worker thread as well as inline.

    A file whose own picture cannot be read is left alone: its Undo could not put that picture back (review
    A7). The write goes through tag_writer.write_files with `log`, so Edit > Undo tag writes… can undo it too."""
    from ..library import tag_writer as tw

    old, todo = {}, []
    for p, data in items:
        try:
            old[str(p)] = tw.read_cover(p)
        except tw.TagWriteError as exc:
            logger.info("cover not embedded into %s: its own picture could not be read (%s)", p, exc)
            continue
        todo.append((p, {}, data))
    res = tw.write_files(todo, log, cancel=cancelled, progress=step)
    took = set(res.written) | set(res.unchanged)             # unchanged: the file already had this cover
    return [(str(p), old[str(p)]) for p, _v, _d in todo if str(p) in took], res.cancelled


def _restore_covers(embedded: list, cancelled=lambda: False, step=None) -> int:
    """Puts each file's own picture back (or none); returns how many files were done."""
    for i, (p, old_pic) in enumerate(embedded):
        if cancelled():
            return i
        if old_pic:
            cover_fetch.embed_cover(p, old_pic)
        else:
            cover_fetch.remove_cover(p)
        if step is not None:
            step(i + 1, len(embedded))
    return len(embedded)


def tw_log(win):
    """The undo log of tag writes (Edit > Undo tag writes…), or None without player.db."""
    from ..library.tag_writer import log_path_for

    path = getattr(getattr(win, "pdb", None), "path", None)
    return log_path_for(path) if path else None


def apply_covers(win, got: list, embed: bool = False, background: bool = False, note: str = "") -> int:
    """got: [(AlbumNeed, image bytes)]. Stores each picture in player.db and points the album's songs at
    it (overrides.artwork_id); with `embed`, also into the songs' files. Undo in the toast.
    Returns the albums changed.

    background=True (the panel's Save): embedding runs on a worker thread behind a progress panel with
    Cancel - the pictures are in player.db first, so a cancel keeps them and the files done so far - and
    the cover panel is left (back to Settings) by this function. `note`: appended to the toast.
    Otherwise everything runs here."""
    back_to = getattr(win, "_settings_sec", None)
    tracks, rows, before, to_embed = [], [], {}, []
    for need, data in got:
        img = QImage.fromData(data)
        if img.isNull():
            continue
        a = win.cache.album_by_key(need.key)
        if a is None:
            continue
        try:
            art_id = win.pdb.add_artwork(data, img.width(), img.height())
        except PlayerDBError as exc:
            win.show_toast(tr("The changes could not be saved: {detail}", detail=str(exc)))
            if background:
                leave(win, back_to)
            return 0
        for t in a.tracks:
            k = win._key(t)
            before[k] = win._ov[k].copy() if k in win._ov else None
            o = (win._ov.get(k) or Override(path=t.path)).copy()
            o.artwork_id = art_id
            tracks.append(t)
            rows.append(o)
        if embed:
            to_embed += [(p, data) for p in need.own_paths]
    if not rows:
        if background:
            leave(win, back_to)
        return 0
    if not _save_rows(win, tracks, rows, background, back_to):
        return 0
    n_albums = len({id(win.cache.album_of(t)) for t in tracks}) if hasattr(win.cache, "album_of") else len(got)

    def undo(embedded):
        from .bg_job import run_in_overlay, undo_done

        if background and busy(win):               # the file part could not run: change nothing
            win.show_toast(tr("Another task is still running. Wait for it or cancel it first."), 4000, dot="WARN")
            return
        back = [(before[win._key(t)] or Override(path=t.path)) for t in tracks]
        if _save(win, tracks, back):
            if background and embedded:
                def restore(step, cancelled):
                    n_done = _restore_covers(embedded, cancelled, step)
                    win.request_deck_rescan([p for p, _o in embedded[:n_done]])
                    return n_done

                run_in_overlay(win, tr("Undo"), tr("Putting the old covers back…"), restore,
                               lambda r, c: undo_done(win, r, len(embedded)))
            else:
                _restore_covers(embedded)
                win.request_deck_rescan([p for p, _o in embedded])
            _refresh(win)

    def toast(embedded: list, stopped: bool = False) -> None:
        text = trn("Saved a cover for {n} album in moum player.", "Saved covers for {n} albums in moum player.",
                   len(got))
        if embedded:
            text += " " + trn("The cover was put into {n} file.", "The cover was put into {n} files.", len(embedded))
        if stopped:
            text += " " + tr("Stopped: {i} of {n} files got the cover.", i=len(embedded), n=len(to_embed))
        if note:
            text += " " + note
        win.show_toast(text, 9000, actions=[("Undo", lambda: undo(embedded), True)], dot="ACC", kind="covers")

    if background and to_embed:
        from .bg_job import run_in_overlay

        log = tw_log(win)

        def work(step, cancelled):
            r = _embed_all(to_embed, cancelled, step, log)
            win.request_deck_rescan([p for p, _o in r[0]])
            return r

        def done(r, cancelled):
            if isinstance(r, Exception):
                logger.warning("embedding covers failed: %s", r)
                toast([])
            else:
                toast(r[0], r[1])

        run_in_overlay(win, tr("Find missing covers"), tr("Putting the cover into the files…"), work, done, back_to)
        return n_albums
    embedded = _embed_all(to_embed, log=tw_log(win))[0]
    win.request_deck_rescan([p for p, _o in embedded])
    toast(embedded)
    if background:
        leave(win, back_to)
    return n_albums


def _save_rows(win, tracks, rows, background: bool, back_to) -> bool:
    win._art_files = win.pdb.artwork_files()
    if not _save(win, tracks, rows):
        if background:
            leave(win, back_to)
        return False
    _refresh(win)
    return True


# ==== tags =========================================================================================================
def open_complete_tags(win, tracks=None):
    """Finding the songs with missing tags (and the suggestions from their file names) runs on a worker
    thread behind a progress panel with Cancel; the panel with the suggestions opens when it is done.
    Returns the job."""
    from .bg_job import run_in_overlay
    from .online_panels import TagSuggestPanel

    base = list(tracks) if tracks is not None else list(win.cache.tracks)

    def work(step, cancelled):
        songs = tag_suggest.candidates(base)
        out = []
        for i, t in enumerate(songs):
            if cancelled():
                return None
            if i % 50 == 0:
                step(i, len(songs))
            out.append(tag_suggest.suggest_from_path(t))
        out.sort(key=lambda s: (not s.changes,))     # the songs with a suggestion from the file names first
        return out

    def done(suggs, cancelled):
        if isinstance(suggs, Exception):
            win.show_toast(tr("The songs could not be checked: {detail}", detail=str(suggs)))
            return
        if suggs is None:
            win.show_toast(tr("Stopped."), 3000, dot="ACC")
            return
        if not suggs:
            win.show_toast(tr("No song is missing a title, artist, album, year or track number."), 5000, dot="ACC")
            return
        panel = TagSuggestPanel(suggs, online=bool(win.settings.get("online_lookup")), own_songs=len(suggs),
                                read_only_reason=win._read_only_reason())
        closed = _open(win, panel, tr("Complete missing tags"))
        if closed is None:
            return
        panel.write_tags.setChecked(bool(win.settings.get("write_tags")))   # the remembered setting (default on)
        panel.lookup_requested.connect(lambda: look_up_tags(win, panel))
        panel.stop_requested.connect(lambda: _stop(win))
        panel.apply_requested.connect(lambda picks, write: apply_tags(win, picks, write, background=True))
        panel.save_btn.setFocus() if panel.save_btn.isEnabled() else panel.bar.btn.setFocus()

    return run_in_overlay(win, tr("Complete missing tags"), tr("Looking for songs with missing tags…"), work, done)


def look_up_tags(win, panel) -> None:
    if getattr(win, "_online_job", None) is not None:
        return
    suggs = list(panel.suggestions)
    total = len(suggs)
    panel.set_busy(True, tr("Looking up {i} of {n}…", i=1, n=total))

    found = [0]

    def work(job):
        fetcher = FETCHER()
        offline = 0
        for i, s in enumerate(suggs):
            if job.cancel.is_set():
                break
            job.bridge.prog.emit(tr("Looking up {i} of {n}…", i=i + 1, n=total))
            try:
                new = tag_suggest.suggest_online(s.track, fetcher, s)
                if any(src == "musicbrainz" for _o, _n, src in new.changes.values()):
                    found[0] += 1
                job.bridge.row.emit(i, new)
            except (OfflineError, ValueError, AttributeError, TypeError, KeyError):
                offline += 1
                if offline >= 3 and offline == i + 1:
                    return "offline"
        return "stopped" if job.cancel.is_set() else "done"

    def fin(r):
        if not _alive(panel):
            return
        text = {"offline": tr("Could not reach the online services. Check the connection and try again."),
                "stopped": tr("Stopped."),
                "done": tr("MusicBrainz knew {n} of {total} songs.", n=found[0], total=total)}.get(
            r, "" if not isinstance(r, Exception) else friendly(r))
        panel.set_busy(False, text)

    _start(win, work, lambda i, s: _alive(panel) and panel.set_result(i, s),
           lambda t: _alive(panel) and panel.set_progress(t), fin)


def _write(changes: list[tuple], log=None, win=None) -> tuple[int, int]:
    from ..library.tag_writer import can_write, write_files

    res = write_files([(p, v, None) for p, v in changes if can_write(p)], log)
    for path, why in res.failed:
        logger.info("tag write failed for %s: %s", path, why)
    if win is not None:
        win.request_deck_rescan(res.written)
    return len(res.written), len(res.failed)


def apply_tags(win, picks: list, write_tags: bool = False, background: bool = False) -> int:
    """picks: [(track, {field: value})] -> player overrides (Edit properties' rule); with `write_tags`,
    also the songs' files (library/tag_writer.py). Undo in the toast. Returns the songs changed.

    background=True (the panel's Save): the file writing runs on a worker thread behind a progress panel
    with Cancel - the overrides are saved first, so a cancel keeps them and the files written so far - and
    the panel is left (back to Settings) by this function. Otherwise everything runs here."""
    back_to = getattr(win, "_settings_sec", None)
    picks = [(t, f) for t, f in picks if f]
    if not picks:
        if background:
            leave(win, back_to)
        return 0
    tracks = [t for t, _f in picks]
    before = {win._key(t): (win._ov[win._key(t)].copy() if win._key(t) in win._ov else None) for t in tracks}
    old = {t.path: {"title": t.title, "artist": t.artist, "album": t.album, "year": t.year,
                    "track_no": t.track_number} for t in tracks}
    rows = [overrides.override_for(t, win._ov.get(win._key(t)), tag_suggest.form_for({k: (None, v, "")
                                                                                         for k, v in f.items()}))
            for t, f in picks]
    if not _save(win, tracks, rows):
        if background:
            leave(win, back_to)
        return 0
    tag_changes = []
    if write_tags:
        tag_changes = [(t.path, tag_suggest.form_for({k: (None, v, "") for k, v in f.items()}))
                       for t, f in picks]
    from ..library.tag_writer import log_path_for

    log = log_path_for(win.pdb.path)
    n = len(tracks)

    def undo(only=None):
        """only: the paths whose file was written (a cancelled run); None = every file."""
        from .bg_job import undo_done, write_tags_in_overlay

        if background and busy(win):               # the file part could not run: change nothing
            win.show_toast(tr("Another task is still running. Wait for it or cancel it first."), 4000, dot="WARN")
            return
        back = [(before[win._key(t)] or Override(path=t.path)) for t in tracks]
        if _save(win, tracks, back):
            files = [(p, {k: old[p][k] for k in vals}) for p, vals in tag_changes
                     if p in old and (only is None or p in only)]
            if background and files:
                write_tags_in_overlay(win, files, None, tr("Undo"), tr("Writing the old tags back…"),
                                      lambda r, c: (_refresh(win), undo_done(win, r, len(files))))
            elif files:
                _write(files, win=win)
            _refresh(win)

    def toast(written: int, failed: int, stopped: str = "", only=None) -> None:
        text = trn("Completed the tags of {n} song in moum player.",
                   "Completed the tags of {n} songs in moum player.", n)
        if written:
            text += " " + trn("The tags of {n} file were written.", "The tags of {n} files were written.", written)
        if failed:
            text += " " + tr("The tags of {n} file(s) could not be written.", n=failed)
        if stopped:
            text += " " + stopped
        win.show_toast(text, 9000, actions=[("Undo", lambda: undo(only), True)], dot="ACC", kind="tags_completed")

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
            toast(len(res.written), len(res.failed), stopped, set(res.written))
        write_tags_in_overlay(win, tag_changes, log, tr("Complete missing tags"),
                              tr("Writing the tags into the files…"), written_in_background, back_to)
        return n
    written = failed = 0
    if write_tags:
        written, failed = _write(tag_changes, log, win)
    _refresh(win)
    toast(written, failed)
    if background:
        leave(win, back_to)
    return n


# ==== album info (MusicBrainz) =====================================================================================
class _Applied:
    """One album's saved change: enough to put everything back."""

    def __init__(self, tracks, before, batch: str):
        self.tracks = tracks             # the library's Track objects whose override was saved
        self.before = before             # {key: the Override before (None = none)}
        self.batch = batch               # the tag_writer log batch of the file writes ("" = no file was written)


class _AlbumSession:
    """The albums being looked up, one at a time, and what has been applied so far (one Undo for the lot)."""

    def __init__(self, win, albums):
        self.win = win
        self.albums = albums
        self.index = 0
        self.panel = None
        self.closed_cb = None
        self.applied: list[_Applied] = []
        self.finished = False
        self.searching = None            # the lookup job running for the panel (Stop / closing cancels it)


def album_keys_of(win, tracks) -> list[str]:
    """The album keys of `tracks` (songs without an album are left out), in order, each once."""
    from ..library.cache import album_key

    out: list[str] = []
    for t in tracks:
        k = album_key(t)
        if k and k not in out and win.cache.album_by_key(k) is not None:
            out.append(k)
    return out


def open_album_lookup(win, keys=None):
    """Look up the info of albums you have on MusicBrainz and compare it with what the library shows
    (library/album_lookup.py, ui/album_lookup_panel.py). keys: album keys (the album menu: one; the selected songs'
    albums: several); None = every album. One album at a time; "Skip" / "Apply and next". Returns the panel."""
    from .album_lookup_panel import AlbumLookupPanel
    from .bg_job import refuse_if_busy

    if refuse_if_busy(win):
        return None
    albums = [win.cache.album_by_key(k) for k in keys] if keys is not None else \
        [a for a in win.cache.albums() if a.tracks and a.name]
    albums = [a for a in albums if a is not None and a.tracks]
    if not albums:
        _back_to_settings(win, tr("There are no albums to look up."))
        return None
    own = sum(len(a.tracks) for a in albums)
    sess = _AlbumSession(win, albums)
    panel = AlbumLookupPanel([(a.name, a.artist) for a in albums], online=bool(win.settings.get("online_lookup")),
                             own_songs=own, read_only_reason=win._read_only_reason(),
                             tick_titles=bool(win.settings.get("lookup_tick_titles")),
                             tick_album=bool(win.settings.get("lookup_tick_album")))
    panel.tick_album_changed.connect(lambda on: win.set_setting("lookup_tick_album", bool(on)))
    panel.tick_titles_changed.connect(lambda on: win.set_setting("lookup_tick_titles", bool(on)))
    closed = _open(win, panel, tr("Look up album info"))
    if closed is None:
        return None
    sess.panel, sess.closed_cb = panel, closed
    win._album_session = sess
    panel.write_tags.setChecked(bool(win.settings.get("write_tags")))        # the remembered setting (default on)
    panel.search_requested.connect(lambda i: _album_search(win, sess))
    panel.stop_requested.connect(lambda: _stop(win))
    panel.skip_requested.connect(lambda: _album_next(win, sess))
    panel.apply_requested.connect(lambda diff, write: _album_apply(win, sess, diff, write))
    panel.closed.connect(lambda: _album_finish(win, sess))
    panel.destroyed.connect(lambda *_: _album_finish(win, sess))        # Esc / a click outside closes it without `closed`
    if win.settings.get("online_lookup"):
        _album_search(win, sess)                      # the menu item was the request: look up straight away
    else:
        panel.bar.btn.setFocus()
    return panel


def _album_search(win, sess: _AlbumSession) -> None:
    from ..library import album_lookup as al

    if getattr(win, "_online_job", None) is not None or sess.finished:
        return
    panel, a = sess.panel, sess.albums[sess.index]
    index = sess.index
    local = list(a.tracks)
    keys = {t.id: win._key(t) for t in local}
    ov = dict(win._ov)
    panel.set_busy(True, tr("Looking up…"))

    def work(job):
        ctx = al.make_context("", a.name, a.artist, local, ov, lambda t: keys[t.id])
        notes = al.LookupNotes()
        if job.cancel.is_set():
            return "stopped", ctx, [], notes
        cands = al.find_candidates(ctx, FETCHER(), cancel=job.cancel.is_set, notes=notes)
        al.attach_stores(cands, FETCHER(), cancel=job.cancel.is_set)       # the stores' song titles by barcode
        return ("stopped" if job.cancel.is_set() else "done"), ctx, cands, notes

    def fin(r):
        sess.searching = None
        if not _alive(panel) or sess.finished or sess.index != index:
            return
        if isinstance(r, Exception):
            # a network / rate-limit error is an error with "Try again", never "no release found"
            msg = (tr("Could not reach the online services: {detail}", detail=friendly(r))
                   if isinstance(r, OfflineError) else friendly(r))
            panel.set_busy(False, msg, retry=True)
            return
        state, ctx, cands, notes = r
        from ..library import album_lookup as al

        shown = len(al.collapse_identical(list(cands)))          # identical editions are one card
        if state == "stopped":
            panel.set_busy(False, tr("Stopped."))
            return
        note = trn("{n} release found. Check it and choose what to take over.",
                   "{n} releases found. Check the best one and choose what to take over.",
                   shown) if cands else (tr("No release found for this album.") + (
                       " " + tr("Searched: MusicBrainz, iTunes and Deezer.") if notes.stores_searched else ""))
        if cands and cands[0].confidence == "low":
            note = tr("No close match. Check the possible matches below before choosing one.")
        if notes.partial:
            note = tr("Some requests failed ({detail}), so this list may be incomplete. Press Try again.",
                      detail=friendly(notes.errors[0]))
        panel.set_busy(False, retry=notes.partial)
        panel.set_candidates(cands, ctx, note)

    sess.searching = _start(win, work, on_fin=fin)


def _album_next(win, sess: _AlbumSession) -> None:
    if sess.finished or not _alive(sess.panel):
        return
    if sess.index + 1 >= len(sess.albums):
        _album_finish(win, sess, close=True)
        return
    sess.index += 1
    sess.panel.show_album(sess.index)
    if win.settings.get("online_lookup"):
        _album_search(win, sess)


def _album_finish(win, sess: _AlbumSession, close: bool = False) -> None:
    """The panel was closed (or the last album is done): one toast with an Undo for everything applied."""
    if sess.finished:
        return
    sess.finished = True
    if sess.searching is not None and getattr(win, "_online_job", None) is sess.searching:
        sess.searching.cancel.set()                   # closing the panel stops the lookup (and its retry waits) now
    if getattr(win, "_album_session", None) is sess:
        win._album_session = None
    if close and sess.closed_cb is not None:
        sess.closed_cb()
    if not sess.applied or getattr(win, "_closing", False):
        return
    _album_toast(win, list(sess.applied))


def _album_toast(win, applied: list) -> None:
    n = sum(len(a.tracks) for a in applied)
    win.show_toast(trn("Updated the info of {n} song in moum player.",
                       "Updated the info of {n} songs in moum player.", n), 12000,
                   actions=[("Undo", lambda: _album_undo(win, applied), True)], dot="ACC", kind="album_info")


def _album_apply(win, sess: _AlbumSession, diff, write: bool) -> None:
    """Save the ticked values like Edit properties does (overrides in player.db), then - when asked - write them into
    the files with the tag writer (the old values go to the undo log), on a worker thread."""
    from ..library import album_lookup as al, tag_writer as tw

    panel = sess.panel
    changes = al.plan_changes(diff, write_ids=write)
    if not changes:
        return
    tracks, rows, before = [], [], {}
    for c in changes:
        t = c.track
        k = win._key(t)
        before[k] = win._ov[k].copy() if k in win._ov else None
        form = dict(c.override_form)                  # override_for stores a value equal to the file's / deck's as "not set"
        if not form:
            continue
        tracks.append(t)
        rows.append(overrides.override_for(t, win._ov.get(k), form))
    if tracks and not _save(win, tracks, rows):
        return
    files = [(c.track.path, c.file_values, None) for c in changes if c.file_values and tw.can_write(c.track.path)] \
        if write else []
    written_paths = {p for p, _v, _c in files}
    touched = [c.track for c in changes if c.override_form or c.track.path in written_paths]
    rec = _Applied(touched, before, "")
    log = tw.log_path_for(win.pdb.path)
    n = len(files)

    def done(failed: int = 0, stopped: bool = False) -> None:
        sess.applied.append(rec)
        _refresh(win)
        if failed:
            win.show_toast(tr("Saved to the moum player library, but the tags of {n} file(s) could not be written.",
                              n=failed), 6000)
        if sess.finished or not _alive(panel):            # the panel was closed meanwhile: the Undo is offered now
            if rec.tracks:
                _album_toast(win, list(sess.applied))
            return
        panel.set_busy(False, tr("Stopped.") if stopped else "")
        if not stopped:
            _album_next(win, sess)

    if not files:
        done()
        return
    panel.set_busy(True, tr("Writing {i} of {n}…", i=1, n=n))

    def work(job):
        res = tw.write_files(files, log, job.cancel.is_set,
                             lambda i, m: job.bridge.prog.emit(tr("Writing {i} of {n}…", i=min(i + 1, m), n=m)))
        win.request_deck_rescan(res.written)
        return res

    def fin(res):
        if isinstance(res, Exception):
            logger.warning("album info write failed: %s", res)
            done(failed=n)
            return
        for path, why in res.failed:
            logger.info("tag write failed for %s: %s", path, why)
        rec.batch = res.batch if (res.written or res.unchanged) else ""
        done(len(res.failed), bool(res.cancelled))

    _start(win, work, on_prog=lambda t: _alive(panel) and panel.set_progress(t), on_fin=fin)


def _album_undo(win, applied: list) -> None:
    """Put the overrides back, then the files' old tags (library/tag_writer.restore_batch). A file whose tags were
    changed after we wrote them is left alone (and counted)."""
    from ..library import tag_writer as tw
    from .bg_job import run_in_overlay

    if busy(win):
        win.show_toast(tr("Another task is still running. Wait for it or cancel it first."), 4000, dot="WARN")
        return
    for rec in reversed(applied):
        back = [(rec.before.get(win._key(t)) or Override(path=t.path)) for t in rec.tracks]
        if not _save(win, rec.tracks, back):
            return
    _refresh(win)
    log = tw.log_path_for(win.pdb.path)
    batches = {b.batch: b for b in tw.list_batches(log, 200)}
    todo = [batches[r.batch] for r in reversed(applied) if r.batch in batches]
    if not todo:
        return

    def work(step, cancelled):
        out = []
        for b in todo:
            res = tw.restore_batch(log, b, cancel=cancelled, progress=step)
            win.request_deck_rescan(res.restored)
            out.append(res)
        return out

    def done(r, _cancelled):
        if isinstance(r, Exception):
            win.show_toast(tr("The files could not be put back: {detail}", detail=str(r)), 6000, dot="WARN")
            return
        skipped = sum(len(x.skipped) + len(x.failed) for x in r)
        if skipped:
            win.show_toast(tr("{n} file(s) were not put back: their tags changed after the lookup.", n=skipped), 7000,
                           dot="WARN")
        _refresh(win)

    run_in_overlay(win, tr("Undo"), tr("Putting the old tags back…"), work, done)
