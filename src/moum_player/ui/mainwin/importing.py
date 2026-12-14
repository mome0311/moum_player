"""MainWindow: P2: import (Add folder… / Add files… / iTunes library / drag and drop)."""
from __future__ import annotations

import datetime
import logging
import os
import time
from pathlib import Path

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QFileDialog

from ... import paths, startup_log
from ...library import purchase_sources as psrc
from ...library.player_db import LibRow, Override, PlayerDBError, path_key
from ..i18n import tr, trn

from .common import DECK_RETRY_SEC

logger = logging.getLogger(__name__)


class ImportMixin:
    # ==== P2: import (Add folder… / Add files… / iTunes library / drag and drop) =========================================
    def _import_start_dir(self) -> str:
        last = self.settings.get("last_import_dir")
        if last and os.path.isdir(last):
            return last
        music = Path.home() / "Music"
        return str(music if music.is_dir() else Path.home())

    def add_folder(self, folder: str | None = None) -> None:
        """File › Add folder… (Ctrl O), the empty library's Add folder…, Settings › Library."""
        if folder is None:
            from ..bg_job import refuse_if_busy
            if refuse_if_busy(self):                  # before the dialog, not after
                return
            folder = QFileDialog.getExistingDirectory(self, tr("Add folder"), self._import_start_dir())
        if folder:
            self.settings.set("last_import_dir", str(Path(folder)))
            self.settings.save()
            self.start_import([str(Path(folder))])

    def add_files(self, files: list[str] | None = None) -> None:
        if files is None:
            from ..bg_job import refuse_if_busy
            if refuse_if_busy(self):
                return
            files, _ =QFileDialog.getOpenFileNames(self, tr("Add files"), self._import_start_dir(),
                                                    tr("Music") + " (*.flac *.mp3 *.m4a *.wav *.aif *.aiff *.ogg *.oga *.opus);;" + tr("All files") + " (*)")
        if files:
            self.settings.set("last_import_dir", str(Path(files[0]).parent))
            self.settings.save()
            self.start_import([str(Path(f)) for f in files])

    def import_itunes(self, xml: str | None = None) -> None:
        """File › Import iTunes library…: an iTunes / Music "Library.xml" export (only read)."""
        if xml is None:
            from ..bg_job import refuse_if_busy
            if refuse_if_busy(self):
                return
            xml, _ =QFileDialog.getOpenFileName(self, tr("Import iTunes library"), self._import_start_dir(),
                                                 tr("iTunes / Music library") + " (*.xml);;" + tr("All files") + " (*)")
        if xml:
            self.start_import([], itunes_xml=xml)

    def open_cd_import(self, backend=None):
        """File › Import CD… (Ctrl Shift I), Settings › Library: the Import CD window - opened, or (when it is
        already open) brought to the front. `backend`: a fake drive layer (tests)."""
        from ..cd_import_window import CdImportWindow

        w = self._cd_win
        if w is None:
            w = CdImportWindow(self, backend or self.cd_backend)
            w.closed.connect(self._cd_closed)
            self._cd_win = w
            w.bring_to_front()
        else:
            w.bring_to_front()                        # (Refresh in the window reads the disc again)
            if w.state == "idle":
                w.refresh_drives()
        return w

    def open_convert(self, tracks=None):
        """Edit › Convert… / the song menu's Convert…: the Convert window for the selected songs - opened, or
        (when it is already open) brought to the front with the new selection."""
        from ..convert_window import ConvertWindow

        tracks = list(tracks) if tracks is not None else self._selected_tracks()
        if not tracks:
            self.show_toast(tr("Select the songs to convert first."), 4000, dot="WARN")
            return None
        w = self._convert_win
        if w is None:
            w = ConvertWindow(self, tracks)
            w.closed.connect(self._convert_closed)
            self._convert_win = w
        else:
            w.set_tracks(tracks)
        w.bring_to_front()
        return w

    def _convert_closed(self) -> None:
        self._convert_win = None

    def close_convert_window(self, wait: bool = False) -> None:
        w = self._convert_win
        if w is None:
            return
        if w.busy():
            if not wait:
                return
            w.cancel()
            w.finish_for_quit()                        # its result is applied (player.db) before the window goes
        self._convert_win = None
        try:
            w.closed.disconnect(self._convert_closed)
        except (TypeError, RuntimeError):
            pass
        w.force_close()

    def default_backup_dir(self) -> str:
        return str(paths.default_backup_dir())

    def _cd_closed(self) -> None:
        self._cd_win = None

    def close_cd_import_window(self, force: bool = False) -> None:
        w = self._cd_win
        if w is None or (w.busy() and not force):
            return
        self._cd_win = None
        try:
            w.closed.disconnect(self._cd_closed)
        except (TypeError, RuntimeError):
            pass
        if force:
            w.force_close()
        else:
            w.close()

    def start_import(self, inputs: list[str], itunes_xml: str = "", start: bool = True):
        """Open the import screen and start reading `inputs` (or the iTunes library). Returns the panel."""
        from ..bg_job import refuse_if_busy
        from ..import_panel import ImportPanel

        if refuse_if_busy(self):
            return None
        self.close_overlay()
        if self.overlay is not None:                  # something that cannot be interrupted is running
            return None
        if not self.pdb.writable:
            self.show_toast(tr("The moum player library cannot be changed right now, so nothing can be imported."))
            return None
        panel = ImportPanel(self, inputs, itunes_xml, start=start)
        panel.closed.connect(self.close_overlay)
        self._open_overlay(panel, tr("Import"))
        b = panel.buttons.get("Cancel")
        if b is not None:
            b.setFocus()
        return panel

    def import_panel(self):
        from ..import_panel import ImportPanel

        ov = self.overlay
        return ov.panel if ov is not None and isinstance(ov.panel, ImportPanel) else None

    def import_index_entries(self) -> list[tuple]:
        """What the library has (deck's songs and the player's own, also the removed ones) for the
        duplicate check - plain tuples, read by the import worker."""
        return [(t.path, t.title, t.artist, t.album, t.duration) for t in self._deck_tracks]

    def ffmpeg_available(self) -> bool:
        from ...audio.sources import find_ffmpeg

        return find_ffmpeg() is not None

    def store_import_rows(self, rows: list[LibRow], fixes: dict, discs: dict | None = None) -> None:
        """A batch of imported songs (import worker -> UI thread): into player.db, with the repaired
        garbled tags as player overrides (the files keep their tags). `discs`: {path: (disc number, number of
        discs)} of a CD import - kept as overrides too (only for a disc that is not a single first one), so a song
        that moum deck owns shows the right disc before deck has read the file again."""
        if self._closing:
            raise PlayerDBError("moum player is closing")
        self.pdb.add_library(rows)
        fixes = dict(fixes or {})
        for path, (n, total) in (discs or {}).items():
            if (n or 0) > 1 or (total or 0) > 1:
                fixes[path] = {**fixes.get(path, {}), "disc_number": n or None, "disc_total": total or None}
        if fixes:
            ovs = []
            for path, fx in fixes.items():
                k = path_key(path)
                o = (self._ov.get(k) or Override(path=path)).copy()
                o.path = path
                for f, v in fx.items():
                    setattr(o, f, v)
                ovs.append(o)
            self._store_overrides(ovs)              # raises: the import keeps this batch and stops

    def import_finished(self, panel, res, link) -> None:
        """The import ran (or was cancelled): remember the music folders, deal with moum deck's answer,
        show the new songs."""
        if self._closing:
            return
        if res.added and res.folders:
            kind = "copy" if panel.opts["mode"] == "copy" else "link"
            try:
                self.pdb.add_folders([(f, kind) for f in res.folders])
            except PlayerDBError:
                logger.info("music folders could not be stored", exc_info=True)
            if panel.opts["deck"] and self.settings.get("deck_register") and res.deck_folders:
                self.note_deck_registration(res.deck_folders, link)
        self._own_changed()
        self._auto_analyze()

    def note_deck_registration(self, folders: list[str], link) -> None:
        """What moum deck answered to "add these folders" (import, Watch folders): kept for later when deck was
        busy or not found, forgotten when it took them."""
        from ...library import deck_link

        if link is None or link.status in (deck_link.LOCKED, deck_link.NO_DB):
            reason = link.status if link is not None else "cancelled"
            self.pdb.add_deck_pending(folders, reason)
            self._deck_retry_at = time.monotonic() + DECK_RETRY_SEC
        elif link.ok:
            self.pdb.clear_deck_pending(folders)

    # ---- drag and drop ---------------------------------------------------------------------------------------------
    @staticmethod
    def _drop_paths(mime) -> list[str]:
        if mime is None or not mime.hasUrls():
            return []
        return [os.path.normpath(u.toLocalFile()) for u in mime.urls() if u.isLocalFile() and u.toLocalFile()]

    def dragEnterEvent(self, e):
        if self.overlay is None and self._drop_paths(e.mimeData()):
            e.acceptProposedAction()
            self._show_drop_hint(True)
        else:
            e.ignore()

    def dragMoveEvent(self, e):
        if self.overlay is None and self._drop_paths(e.mimeData()):
            e.acceptProposedAction()

    def dragLeaveEvent(self, e):
        self._show_drop_hint(False)

    def dropEvent(self, e):
        self._show_drop_hint(False)
        paths_ = self._drop_paths(e.mimeData())
        if not paths_ or self.overlay is not None:
            return
        e.acceptProposedAction()
        self.import_dropped(paths_)

    def import_dropped(self, paths_: list[str]) -> None:
        """Dropped folders / files; a dropped iTunes / Music library XML is imported as such."""
        from ...library.itunes_xml import is_itunes_xml

        xml = next((p for p in paths_ if p.lower().endswith(".xml") and is_itunes_xml(p)), "")
        if xml:
            self.start_import([], itunes_xml=xml)
        else:
            self.start_import(paths_)

    def _show_drop_hint(self, on: bool) -> None:
        from ..widgets import DropHint

        hint = self._drop_hint
        if on:
            if hint is None or hint.parent() is not self.centralWidget():
                hint = self._drop_hint = DropHint(self.centralWidget())
            hint.setGeometry(self.centralWidget().rect())
            hint.show()
            hint.raise_()
        elif hint is not None:
            try:
                hint.hide()
            except RuntimeError:
                self._drop_hint = None

    # ---- background jobs (Rescan, moum deck registration) ------------------------------------------------------------
    def run_job(self, fn, done=None, progress=None):
        """Run `fn(report)` on a worker thread; `done(result)` and `progress(text)` come back on the UI
        thread. Returns the job (its .thread, .cancel event)."""
        import threading

        self._note_rescan_target()

        from PySide6.QtCore import QObject, Signal

        class _B(QObject):
            fin = Signal(object)
            prog = Signal(str)

        b = _B()
        job = type("Job", (), {})()
        job.bridge, job.cancel, job.result = b, threading.Event(), None

        def finished(r):
            job.result = r
            if job in self._jobs:
                self._jobs.remove(job)
            if done is not None and not self._closing:
                done(r)

        b.fin.connect(finished)
        if progress is not None:
            b.prog.connect(progress)

        def work():
            try:
                r = fn(b.prog.emit, job.cancel.is_set)
            except Exception as exc:  # noqa: BLE001 - a background job never takes the window down
                logger.warning("background job failed", exc_info=True)
                r = exc
            b.fin.emit(r)

        job.thread = threading.Thread(target=work, name="moum-job", daemon=True)
        self._jobs.append(job)
        job.thread.start()
        return job

    def wait_jobs(self, timeout: float = 30.0) -> None:
        """Tests: wait for the background jobs, then deliver their results."""
        for job in list(self._jobs):
            job.thread.join(timeout)
        QApplication.processEvents()

    def deck_pending(self) -> list[str]:
        return self.pdb.deck_pending()

    def retry_deck_pending(self, force: bool = False):
        """Folders whose moum deck registration is still to do (deck was busy / not found / the import
        was cancelled): try again, on a worker thread (the write may wait for deck's lock)."""
        if self._deck_retrying or not self.settings.get("deck_register"):
            return None
        pending = self.pdb.deck_pending()
        if not pending:
            return None
        if not force and time.monotonic() < self._deck_retry_at:
            return None
        from ...library import deck_link

        db = Path(self.deck_db_path())
        if not db.is_file():
            self._deck_retry_at = time.monotonic() + DECK_RETRY_SEC
            return None
        self._deck_retrying = True

        def done(r):
            self._deck_retrying = False
            self._deck_retry_at = time.monotonic() + DECK_RETRY_SEC
            if isinstance(r, Exception):
                return
            if r.ok:
                self.pdb.clear_deck_pending(pending)
            elif r.status == deck_link.OLD_SCHEMA:
                self.pdb.clear_deck_pending(pending)
                self.show_toast(tr("This moum deck cannot take folders from moum player (it is too old). Add the "
                                   "folder in moum deck."))
            sp = self.settings_panel()
            if sp is not None and sp.section == "deck":
                sp.show_section("deck")

        return self.run_job(lambda _p, _c: deck_link.register_folders(db, pending), done)

    # ---- provisional BPM ------------------------------------------------------------------------------------------
    def _auto_analyze(self) -> None:
        if self.settings.get("analyze_bpm") and not self._closing:
            self.analyze_bpm()

    def analyze_bpm(self):
        """A provisional BPM for the player's own songs that have none yet (no BPM tag), on a worker
        thread; saved as it goes (in batches). A song is
        analysed once - a failed one is not tried again (bpm_origin = analysis)."""
        from ...library import bpm_estimate

        if self._bpm_job is not None or not self.pdb.writable:
            return self._bpm_job
        todo = [(r.key, r.path, r.duration) for r in self._own_rows
                if r.bpm is None and not r.bpm_origin and not r.missing]
        if not todo:
            return None
        from PySide6.QtCore import QObject, Signal

        class _Saver(QObject):
            batch = Signal(object)

        saver = self._bpm_saver = _Saver()
        saver.batch.connect(self._save_bpm_batch)

        def work(_report, cancelled):
            got: dict[str, dict] = {}
            for i, (key, path, dur) in enumerate(todo, 1):
                if cancelled():
                    break
                bpm = bpm_estimate.analyze_file(path, dur)
                got[key] = {"bpm": bpm, "bpm_origin": "analysis"}
                if len(got) >= 100 or i == len(todo):
                    saver.batch.emit(got)
                    got = {}
            if got:
                saver.batch.emit(got)
            return len(todo)

        def done(_r):
            self._bpm_job = None
            self._bpm_show_now()                     # the last values on screen at once

        startup_log.mark("bpm_analysis_started")
        self._bpm_job = self.run_job(work, done)
        return self._bpm_job

    BPM_SHOW_EVERY_MS = 10_000

    def _save_bpm_batch(self, values: dict) -> None:
        """Each batch is saved at once; the shown library (a full rebuild: ~0.7 s with 50,000 songs) is
        refreshed at most every BPM_SHOW_EVERY_MS while the analysis runs, and once at its end."""
        try:
            self.pdb.set_library_values(values)
        except PlayerDBError:
            logger.debug("saving analysed BPM failed", exc_info=True)
            return
        self._own_rows = self._load_own_rows()
        t = self._bpm_show_timer
        if t is None:
            t = self._bpm_show_timer = QTimer(self)
            t.setSingleShot(True)
            t.timeout.connect(self._bpm_show_now)
        if not t.isActive():
            t.start(0 if self._bpm_shown_once is False else self.BPM_SHOW_EVERY_MS)
            self._bpm_shown_once = True
        self._bpm_pending = True

    def _bpm_show_now(self) -> None:
        t = self._bpm_show_timer
        if t is not None:
            t.stop()
        if self._bpm_pending and not self._closing:
            self._bpm_pending = False
            self._own_changed()

    # ---- Rescan library / music folders (Settings › Library) ----------------------------------------------------------
    def rescan_library(self):
        """Settings › Library › Rescan now: the player's own songs - missing files flagged, changed files
        read again; moum deck's database is read again too, and pending deck registrations retried."""
        from ...library import importer

        if self._rescan_job is not None:
            return self._rescan_job
        rows = list(self._own_rows)

        def work(report, cancelled):
            return importer.rescan(rows, progress=lambda _ph, d, t, _n: report(f"{d:,} / {t:,}") if d % 50 == 0
                                   or d == t else None, cancel=cancelled)

        def progress(text):
            self._rescan_prog = text
            sp = self.settings_panel()
            if sp is not None and sp.section == "library":
                sp.set_rescan_progress(text)

        def done(r):
            self._rescan_job = None
            self._rescan_prog = ""
            self.settings.set("last_rescan", datetime.datetime.now().isoformat(timespec="minutes"))
            self.settings.save()
            if isinstance(r, Exception):
                self.show_toast(tr("The rescan could not finish: {detail}", detail=str(r)))
            else:
                changed = r.updated + r.missing
                if changed:
                    try:
                        self.pdb.update_library(changed)   # not add: the library may have changed meanwhile
                    except PlayerDBError as exc:
                        self.show_toast(tr("The changes could not be saved: {detail}", detail=str(exc)))
                self._own_changed()
                self.show_toast(tr("Rescanned {n} files: {u} changed, {m} missing.", n=f"{r.checked:,}",
                                   u=f"{len(r.updated):,}", m=f"{len(r.missing):,}"), 6000, dot="ACC")
            self.load_library(force=True)
            self.retry_deck_pending(force=True)
            sp = self.settings_panel()
            if sp is not None and sp.section == "library":
                sp.show_section("library")

        self._rescan_job = self.run_job(work, done, progress)
        sp = self.settings_panel()
        if sp is not None and sp.section == "library":
            sp.show_section("library")
        return self._rescan_job

    def rescan_text(self) -> str:
        if self._rescan_job is not None:
            return tr("Rescanning… {progress}", progress=self._rescan_prog)
        last = self.settings.get("last_rescan")
        when = last.replace("T", " ") if last else "—"
        return tr("Checks the songs added to moum player for missing and changed files. Last rescan {when} · "
                  "{n} files.", when=when, n=f"{len(self._own_rows):,}")

    def music_folders(self) -> list[tuple[str, str]]:
        return self.pdb.folders()

    # ---- purchase sources (player.db `sources`; Settings > Library, Edit properties "+ Add…", sidebar menu) ----------
    def manage_sources(self) -> None:
        """Sidebar SOURCES right-click > Manage sources…: Settings > Library, at the Purchase sources row."""
        self.open_settings("sources")

    def _sources_changed(self, rebuild: bool = False, reload_overrides: bool = False) -> None:
        """Show a changed source list: the sidebar, the open page, the Settings page. `rebuild`: the songs' labels /
        search text / sort order come from the table, so build the library again (rename, reorder, delete)."""
        if reload_overrides:
            self._ov = self.pdb.load_overrides()
        f = self.filter
        if f and f[0] == "src" and not psrc.is_known(f[1]):
            self.view, self.filter = "songs", None
        if rebuild:
            self._apply_library()
        self._refresh_sidebar()
        self.refresh()
        self._refresh_queue()
        sp = self.settings_panel()
        if sp is not None and sp.section == "library":
            sp.show_section("library")

    def _source_op(self, fn, *args, rebuild: bool = False, reload_overrides: bool = False):
        try:
            res = fn(*args)
        except PlayerDBError as exc:
            self.show_toast(psrc.error_text(exc))
            return None
        self._sources_changed(rebuild, reload_overrides)
        return True if res is None else res

    def add_source(self, name: str) -> str:
        """A new purchase source (Edit properties "+ Add…"): returns its key; PlayerDBError says why not."""
        key = self.pdb.add_source(name)
        self._sources_changed()
        return key

    def add_source_ui(self, name: str) -> bool:
        return bool(self._source_op(self.pdb.add_source, name))

    def rename_source(self, key: str, name: str) -> bool:
        return bool(self._source_op(self.pdb.rename_source, key, name, rebuild=True))

    def move_source(self, key: str, delta: int) -> bool:
        return bool(self._source_op(self.pdb.move_source, key, delta, rebuild=True))

    def set_source_hidden(self, key: str, hidden: bool) -> bool:
        return bool(self._source_op(self.pdb.set_source_hidden, key, hidden))

    def set_source_icon(self, key: str, icon: str | None) -> bool:
        """Settings > Library > Purchase sources: a built-in icon, or None for the source's default."""
        return bool(self._source_op(self.pdb.set_source_icon, key, icon))

    def set_source_icon_image(self, key: str, path: str) -> bool:
        """... or an image file of the user's (PNG / JPEG / SVG / ICO), copied into the player's own folder."""
        return bool(self._source_op(self.pdb.set_source_icon_image, key, path))

    def delete_source(self, key: str, move_to: str | None = None) -> bool:
        """Delete a custom source; its songs go to `move_to` (a source key) or to no source, in one transaction."""
        n = self.pdb.source_usage(key)
        name = psrc.source_label(key)
        if self._source_op(self.pdb.delete_source, key, move_to, rebuild=True, reload_overrides=True) is None:
            return False
        if n:
            self.show_toast(trn("Deleted “{name}”. {n} song moved to {to}.", "Deleted “{name}”. {n} songs moved to {to}.",
                                n, name=name, to=psrc.source_label(move_to) if move_to else tr("no source")), 6000,
                            dot="ACC")
        return True

    def remove_music_folder(self, folder: str) -> None:
        """Settings › Library › Music folders ×: the songs under it leave the moum player library (files,
        and moum deck, are not touched). Undo in the toast."""
        from ...library.deck_link import is_under

        keys = {r.key for r in self._own_rows if is_under(r.path, folder)}
        kind = next((k for p, k in self.pdb.folders() if path_key(p) == path_key(folder)), "link")
        try:
            gone = self.pdb.remove_library(keys)
            self.pdb.remove_folder(folder)
        except PlayerDBError as exc:
            self.show_toast(tr("The changes could not be saved: {detail}", detail=str(exc)))
            return
        self._own_changed()
        sp = self.settings_panel()
        if sp is not None and sp.section == "library":
            sp.show_section("library")

        def undo():
            try:
                for r in gone:
                    r.id = None
                self.pdb.add_library(gone)
                self.pdb.add_folders([(folder, kind)])
            except PlayerDBError as exc:
                self.show_toast(tr("The changes could not be saved: {detail}", detail=str(exc)))
                return
            self._own_changed()
            sp2 = self.settings_panel()
            if sp2 is not None and sp2.section == "library":
                sp2.show_section("library")

        self.show_toast(trn("Removed {n} song of this folder from the library. The files and moum deck are not changed.",
                            "Removed {n} songs of this folder from the library. The files and moum deck are not "
                            "changed.", len(gone)), 9000, actions=[("Undo", undo, True)], dot="ACC", kind="removed")

    def set_import_types(self, types: list[str]) -> None:
        from ...library.importer import TYPES

        self.set_setting("import_types", [t for t in TYPES if t in types])

    def choose_import_dest(self) -> None:
        d = QFileDialog.getExistingDirectory(self, tr("Library folder"), self.import_dest())
        if d:
            self.set_setting("import_dest", "" if Path(d) == paths.default_music_dir() else d)
            sp = self.settings_panel()
            if sp is not None:
                sp.show_section(sp.section)

    def import_dest(self) -> str:
        return self.settings.get("import_dest") or str(paths.default_music_dir())
