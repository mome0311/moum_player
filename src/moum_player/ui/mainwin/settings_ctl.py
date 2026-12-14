"""MainWindow: U3: Settings, Export (shell), ffmpeg, notices, mini player, session."""
from __future__ import annotations

import logging
from functools import partial

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication, QKeySequence
from PySide6.QtWidgets import QApplication, QFileDialog

from ... import ffmpeg_setup, startup_log
from ...audio import devices as audio_devices
from ...audio.engine import STOPPED
from ...library import models as lm
from ...library.player_db import path_key
from ..artwork_cache import artwork_cache
from ..i18n import tr
from ..settings_panel import SettingsPanel
from ..settings_window import SettingsWindow

from .common import EXPORT_AGAIN_TIP, SEEK_STEP, queue_item

logger = logging.getLogger(__name__)


class SettingsMixin:
    # ==== U3: Settings, Export (shell), ffmpeg, notices, mini player, session ==========================================
    def set_setting(self, key: str, value) -> None:
        """Settings: applied at once, saved at once."""
        self.settings.set(key, value)
        self.settings.save()
        if key == "show_bpm_key":
            self._apply_cols()
            self._update_now_playing()
        elif key == "show_cues":
            self._marks = None
            self._update_marks()
        elif key == "show_deck_playlists":
            self._refresh_sidebar()
        elif key == "gapless":
            self.engine.prefetch_sec = self._prefetch_default if value else 0.0
        elif key == "exclusive_mode":
            self._exclusive_note = ""
            self.engine.set_exclusive(bool(value) and audio_devices.exclusive_available())     # reopens at the same position
            self._refresh_playback_panel()
        elif key == "crossfade_sec":
            self.engine.set_crossfade(value)
        elif key == "volume_levelling":
            self.engine.set_levelling(value)                                      # applies to the song playing now
        elif key == "ffmpeg_path":
            ffmpeg_setup.set_custom_path(value or None)
        elif key == "close_action":
            self.tray.sync()
        elif key == "watch_folders":
            self.watch.sync()
        elif key == "skip_folder_names":
            from ...library import skip_folders

            skip_folders.configure(value)
            self._skip_off = False
            self._own_changed_all()
        elif key in ("artist_grouping", "artist_dont_split", "artist_also_split"):
            if self._apply_artist_grouping():
                self._refresh_sidebar()
                self.refresh()
        elif key.startswith("cd_import_") and self._cd_win is not None:
            self._cd_win.sync_from_settings()         # the same options are in the Import CD window

    # ---- Open at sign-in (platform/autostart.py) ----------------------------------------------------------------------
    def set_autostart(self, on: bool) -> None:
        """Settings > General > Open at sign-in: writes / removes the OS entry (the checkbox shows the OS state)."""
        minimized = bool(self.settings.get("start_minimized_at_signin"))
        ok = self.autostart.enable(minimized=minimized) if on else self.autostart.disable()
        if not ok:
            self.show_toast(tr("Could not change the sign-in setting. Your system did not allow it."))
        sp = self.settings_panel()
        if sp is not None and sp.section == "general":
            sp.show_section("general")                 # shows what the system really says now

    def set_autostart_minimized(self, on: bool) -> None:
        self.settings.set("start_minimized_at_signin", bool(on))
        self.settings.save()
        if self.autostart.is_enabled() and not self.autostart.enable(minimized=bool(on)):
            self.show_toast(tr("Could not change the sign-in setting. Your system did not allow it."))
        sp = self.settings_panel()
        if sp is not None and sp.section == "general":
            sp.show_section("general")

    @property
    def _settings_sec(self) -> str | None:
        """The tab of the Settings window while it is open (panels opened from Settings return to it)."""
        w = self._settings_win
        if w is None or not w.isVisible():
            return None
        if self.isActiveWindow() and not w.isActiveWindow():     # started from the player's own window
            return None
        return w.panel.section

    @_settings_sec.setter
    def _settings_sec(self, _value) -> None:          # the window is the one source of truth
        pass

    def open_settings(self, section: str | None = None) -> None:
        """File › Settings… (Ctrl ,), the play bar's gear, Help › Keyboard shortcuts / About: the separate
        Settings window - opened, or (when it is already open) brought to the front."""
        sec = section or self.settings.get("settings_section") or "general"
        w = self._settings_win
        if w is None:
            w = SettingsWindow(self, sec)
            w.panel.section_changed.connect(self._settings_section_changed)
            w.closed.connect(self._settings_closed)
            self._settings_win = w
        else:
            w.panel.show_section(sec if section else w.panel.section)   # state may have changed behind its back
        w.bring_to_front()
        w.panel.first_focus().setFocus(Qt.FocusReason.PopupFocusReason)
        if self.toast.isVisible():                    # "nothing found" etc. shown just before
            t = self.toast.timer                      # overdue (remainingTime 0) must not mean "stay"
            self._mirror_toast(max(t.remainingTime(), 1) if t.isActive() else 0)

    def _settings_section_changed(self, sec: str) -> None:
        self.settings.set("settings_section", sec)
        self.settings.save()

    def _settings_closed(self) -> None:
        self._settings_win = None

    def close_settings_window(self) -> None:
        w = self._settings_win
        self._settings_win = None
        if w is not None:
            w.closed.disconnect(self._settings_closed)
            w.close()

    def settings_panel(self) -> SettingsPanel | None:
        w = self._settings_win
        return w.panel if w is not None else None

    def deck_status(self) -> tuple[str, str, str]:
        st = self._db_state
        label, dot = {lm.OK: (tr("Connected"), "ACC"), lm.MISSING: (tr("Not found"), "WARN"),
                      lm.LOCKED: (tr("In use by moum deck"), "LOCKED")}.get(st, (tr("Cannot be read"), "WARN"))
        return label, dot, str(self.deck_db_path())

    def last_read_text(self) -> str:
        t = self._last_read
        return t.strftime("%H:%M") if t is not None else "—"

    def library_folders(self) -> list[str]:
        """The folders moum deck scans (Settings › Library › moum deck folders): read from deck's own
        list of library sources - not guessed from the songs' paths (that turned artist folders one
        level deeper, e.g. Artist / Album / Disc 1, into "folders" that could not be removed)."""
        from ...library.deck_link import deck_folders

        return deck_folders(self.deck_db_path())

    def ffmpeg_status(self) -> dict:
        r = ffmpeg_setup.locate()
        where, path = r if r else (None, None)
        if where is None:
            text = tr("Not found. Needed to play M4A and ALAC files.")
        elif where == "player":
            ver = str(ffmpeg_setup.installed_info().get("version") or "")
            text = (tr("Installed for moum player (version {version}). M4A and ALAC files can be played.", version=ver)
                    if ver else tr("Installed for moum player. M4A and ALAC files can be played."))
        elif where == "deck":
            text = tr("Using the copy moum deck installed. M4A and ALAC files can be played.")
        else:
            text = tr("Found at {path}. M4A and ALAC files can be played.", path=path)
        return {"where": where, "path": path, "text": text, "can_install": ffmpeg_setup.can_install()}

    def open_ffmpeg_install(self, retry: bool = False, installer=None) -> None:
        """Install ffmpeg (toast "Install ffmpeg", Settings › Library › ffmpeg › Install…)."""
        from ..bg_job import leave, make_room
        from ..ffmpeg_panel import FfmpegPanel

        ok, back_to = make_room(self)
        if not ok:
            return
        item = self._unplayable_item if retry else None
        panel = FfmpegPanel(item.title if item is not None else "", installer=installer)

        closed = partial(leave, self, back_to)

        panel.closed.connect(closed)
        panel.installed.connect(self._ffmpeg_installed)
        if item is not None:
            panel.retry.connect(lambda it=item: self.retry_unplayable(it))
        self._open_overlay(panel, tr("Install ffmpeg"))
        (panel.buttons.get("Install") or panel.buttons.get("Cancel")).setFocus()

    def _ffmpeg_installed(self, _path: str) -> None:
        ffmpeg_setup.invalidate()
        if self.toast.kind == "unplayable":
            self._hide_toasts()

    def retry_unplayable(self, item=None) -> bool:
        """Play the song that could not be played again (after ffmpeg was installed)."""
        item = item or self._unplayable_item
        if item is None:
            return False
        idx = next((i for i, it in enumerate(self.engine.queue.items) if it is item), None)
        if idx is None:
            return False
        self._unplayable_item = None
        self._resume = None
        if self.toast.kind == "unplayable":
            self._hide_toasts()
        self.engine.play_index(idx)
        self._after_transport_change()
        return True

    def locate_ffmpeg(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, tr("Locate ffmpeg"), "", "ffmpeg (ffmpeg.exe ffmpeg);;" + tr("All files") + " (*)")
        if path:
            self.set_setting("ffmpeg_path", path)
            p = self.settings_panel()
            if p is not None:
                p.show_section(p.section)

    def _export_drives(self) -> list[dict]:
        from ..export_panel import mounted_drives

        try:
            return mounted_drives()
        except Exception:  # noqa: BLE001
            return [{"id": "folder", "name": tr("Choose folder…"), "kind": "Folder", "fs": "", "cap": 0, "free": 0,
                     "last": ""}]

    def export_again_problem(self) -> str:
        """Why File › Export again… cannot repeat the last export now ("" = it can)."""
        from ..export_panel import again_problem

        run = dict(self.settings.get("export_last_run") or {})
        need_drives = run.get("format") == "deck" and run.get("dest") != "folder"
        return again_problem(run, self._export_drives() if need_drives else [])

    def refresh_export_again(self) -> None:
        """Enable File › Export again… only when there is a last export whose destination is still there; the
        tooltip says why not."""
        a = getattr(self, "actions_by_name", {}).get("export_again")
        if a is None:
            return
        why = self.export_again_problem()
        a.setEnabled(not why)
        a.setToolTip(why or tr(EXPORT_AGAIN_TIP))

    def open_export_again(self) -> None:
        """File › Export again…: the last export's format, destination and options, shown as one summary with a
        Start button (Change… opens the full panel with them filled in)."""
        why = self.export_again_problem()
        if why:                                       # e.g. the drive was unplugged since the menu was opened
            self.show_toast(why, 7000)
            return
        panel = self.open_export(again=True)
        if panel is not None and panel.export_btn is not None and panel.export_btn.isEnabled():
            panel.export_btn.setFocus()

    def open_export(self, again: bool = False):
        """File › Export library… (Ctrl E), Settings › Export › Export now…: moum deck USB, moum deck on this
        PC, rekordbox XML, Traktor NML (ui/export_panel.py). again=True: the last export's summary (Export again)."""
        from ..export_ctx import build_context
        from ..bg_job import refuse_if_busy
        from ..export_panel import ExportPanel

        if refuse_if_busy(self):
            return None
        drives = self._export_drives()
        self.close_overlay()
        if self.overlay is not None:
            return None
        c = self.cache
        ctx = build_context(self)
        panel = ExportPanel(drives, len(c.tracks), sum(t.duration for t in c.tracks),
                            [(p.name, len(c.playlist_tracks(p))) for p in self.playlists()], ctx=ctx)
        panel.closed.connect(self.close_overlay)
        self._open_overlay(panel, tr("Export again") if again else tr("Export library"), bg="GROUND")
        if again:
            why = panel.apply_run(ctx.last_run)
            if why:                                   # the normal panel stays, with the reason
                self.show_toast(why, 7000)
        if panel.cancel_btn is not None:
            panel.cancel_btn.setFocus()
        return panel

    def open_artist_exceptions(self) -> None:
        """Settings > Library > Artist name exceptions: the two lists (settings.json only; display only)."""
        from ...settings import clean_name_list
        from ..artist_exceptions_panel import ArtistExceptionsPanel
        from ..bg_job import leave, make_room

        ok, back_to = make_room(self)
        if not ok:
            return
        panel = ArtistExceptionsPanel(self.settings.get("artist_dont_split"), self.settings.get("artist_also_split"))

        closed = partial(leave, self, back_to)

        def saved(dont: list, also: list):
            self.settings.set("artist_dont_split", clean_name_list(dont))
            self.set_setting("artist_also_split", clean_name_list(also))      # applies both lists
            closed()

        panel.closed.connect(closed)
        panel.saved.connect(saved)
        self._open_overlay(panel, tr("Artist name exceptions"), bg="GROUND")
        panel.dont_box.setFocus()

    def open_skip_folders(self) -> None:
        """Settings > Library > Folder names not to read: one name per line (settings.json "skip_folder_names")."""
        from ..bg_job import leave, make_room
        from ..skip_folders_panel import SkipFoldersPanel

        ok, back_to = make_room(self)
        if not ok:
            return
        panel = SkipFoldersPanel(self.settings.get("skip_folder_names"))

        closed = partial(leave, self, back_to)

        def saved(names: list):
            self.set_setting("skip_folder_names", names)          # applies at once: library read again
            closed()

        panel.closed.connect(closed)
        panel.saved.connect(saved)
        self._open_overlay(panel, tr("Folder names not to read"), bg="GROUND")
        panel.box.setFocus()

    def open_notices(self) -> None:
        """Help › Third-party notices, Settings › About › Third-party notices."""
        from ..bg_job import leave, make_room
        from ..notices_panel import NoticesPanel

        ok, back_to = make_room(self)
        if not ok:
            return
        panel = NoticesPanel()

        closed = partial(leave, self, back_to)

        panel.closed.connect(closed)
        self._open_overlay(panel, tr("Third-party notices"), bg="GROUND")
        panel.done_btn.setFocus()

    def open_startup_log_folder(self) -> None:
        """Help › Open startup log folder (startup_log.jsonl: timings only, no paths or names)."""
        from ...platform.reveal import reveal

        try:
            ok = reveal(str(startup_log.log_path()))
        except Exception:  # noqa: BLE001
            ok = False
        if not ok:
            self.show_toast(tr("The startup log folder could not be opened."))

    def copy_startup_timings(self) -> None:
        """Help › Copy last startup timings: a readable text on the clipboard."""
        startup_log.flush_once()
        QApplication.clipboard().setText(startup_log.summary(startup_log.last_launch()))
        self.show_toast(tr("Copied the last startup timings."), 4000, dot="ACC")

    def copy_selection(self) -> None:
        """Edit › Copy: the selected songs as "Artist – Title" lines."""
        ts = self._selected_tracks()
        if ts:
            QApplication.clipboard().setText("\n".join(f"{t.artist} – {t.display_title}" if t.artist else t.display_title
                                                       for t in ts))

    # ---- mini player ---------------------------------------------------------------------------------------------
    def toggle_mini(self) -> None:
        if self.mini is not None and self.mini.isVisible():
            self.show_full()
        else:
            self.show_mini()

    def _make_mini(self):
        from PySide6.QtGui import QShortcut

        from ..mini_player import MiniPlayer

        mp = MiniPlayer(bool(self.settings.get("mini_pin")))
        mp.expand_clicked.connect(self.show_full)
        mp.close_clicked.connect(self.show_full)              # D15: x = back to the full player
        mp.pin_toggled.connect(lambda on: self.set_setting("mini_pin", bool(on)))
        mp.moved.connect(lambda p: setattr(self, "_mini_pos", [p.x(), p.y()]) if mp.isVisible() else None)
        mp.play_btn.clicked.connect(self.toggle_play)
        mp.prev_btn.clicked.connect(self.previous_track)
        mp.next_btn.clicked.connect(self.next_track)
        mp.shuffle_btn.clicked.connect(lambda: self.set_shuffle(mp.shuffle_btn.isChecked()))
        mp.repeat_btn.clicked.connect(self._cycle_repeat)
        mp.seek_slider.sliderReleased.connect(lambda: self._seek_released(mp.seek_slider))
        mp.seek_slider.set_marks(self.seek_slider.cues, self.seek_slider.loops)     # deck's cues, as on the play bar
        mp.seek_slider.set_mark_length(self.seek_slider.mark_len)
        mp.volume_slider.setValue(int(round(self.engine.volume * 100)))
        mp.volume_slider.valueChanged.connect(self._volume_changed)
        mp.shortcuts = []
        for keys, slot in (("Ctrl+M", self.show_full), ("Space", self.toggle_play), ("Ctrl+Right", self.next_track),
                           ("Ctrl+Left", self.previous_track), ("Left", lambda: self.seek_by(-SEEK_STEP)),
                           ("Right", lambda: self.seek_by(SEEK_STEP)), ("Ctrl+S", self.toggle_shuffle),
                           ("Ctrl+Up", lambda: self.step_volume(0.1)), ("Ctrl+Down", lambda: self.step_volume(-0.1)),
                           ("Ctrl++", lambda: self.step_zoom(1)), ("Ctrl+=", lambda: self.step_zoom(1)),
                           ("Ctrl+-", lambda: self.step_zoom(-1)), ("Ctrl+0", lambda: self.step_zoom(0)),
                           ("Ctrl+D", self.toggle_dark)):
            sc = QShortcut(QKeySequence(keys), mp)
            sc.activated.connect(slot)
            mp.shortcuts.append(sc)
        return mp

    def _place_mini(self) -> None:
        mp = self.mini
        pos = self._mini_pos
        scr = self.screen() or QGuiApplication.primaryScreen()
        avail = scr.availableGeometry() if scr is not None else None
        if pos is not None and avail is not None:
            from PySide6.QtCore import QRect

            panel = QRect(pos[0], pos[1], mp.width(), mp.height()).adjusted(60, 60, -60, -60)
            if not avail.intersects(panel):
                pos = None                                   # off screen (a monitor was removed): back in view
        if pos is None and avail is not None:
            pos = [avail.right() - mp.width() + 24, avail.bottom() - mp.height() + 24]
        if pos is not None:
            mp.move(pos[0], pos[1])

    def show_mini(self) -> None:
        """Ctrl M, View › Mini player, the menu bar / play bar buttons: the main window hides."""
        from ..bg_job import refuse_if_busy

        if refuse_if_busy(self):
            return
        self.close_overlay()
        if self.mini is None:
            self.mini = self._make_mini()
        self._place_mini()
        self._update_now_playing()
        self._update_transport()
        self._update_position()
        self.mini.show()
        self.mini.raise_()
        self.mini.activateWindow()
        self.hide()

    def show_full(self) -> None:
        if self.mini is not None:
            self._save_mini_pos()
            self.mini.hide()
        self.show()
        self.raise_()
        self.activateWindow()

    def _save_mini_pos(self) -> None:
        if self.mini is not None and self.mini.isVisible():
            self._mini_pos = [self.mini.x(), self.mini.y()]
        if self._mini_pos is not None:
            self.settings.set("mini_pos", [int(v) for v in self._mini_pos])

    def _rebuild_mini(self) -> None:
        """Display size / theme / language changed: the mini player is built again (same place)."""
        old = self.mini
        visible = old.isVisible()
        if visible:
            self._mini_pos = [old.x(), old.y()]
        old.hide()
        old.deleteLater()
        self.mini = self._make_mini()
        self._update_now_playing()
        self._update_transport()
        self._update_position()
        if visible:
            self._place_mini()
            self.mini.show()

    def prime_artwork(self, timeout: float = 1.0) -> None:
        """Start-up (splash "Loading artwork"): lay the first screen out and wait - at most `timeout`
        seconds - for the covers it shows."""
        root = self.centralWidget()
        root.resize(self.size())
        root.layout().activate()
        root.grab()                                   # paints once: the visible rows ask for their covers
        artwork_cache().wait_idle(timeout)

    # ---- session (Resume where I left off) ---------------------------------------------------------------------
    def restore_session(self) -> bool:
        """Put back the song, position and Up next saved at the last quit (player.db, U2), without
        starting playback: Play continues from there."""
        import json

        db = self.pdb
        cur = db.session("current") or ""
        try:
            pos = float(db.session("position") or 0)
        except ValueError:
            pos = 0.0
        try:
            up = json.loads(db.session("up_next") or "[]")
        except ValueError:
            up = []
        up = [p for p in up if isinstance(p, str) and p] if isinstance(up, list) else []
        need = {path_key(p) for p in [cur, *up] if p}
        if not need:
            return False
        # only songs with one of the file names are keyed (a cheap string test first, not 50,000 path_keys)
        names = {p.replace("\\", "/").rsplit("/", 1)[-1].casefold() for p in [cur, *up] if p}
        by_key: dict[str, lm.Track] = {}
        for t in self.cache.tracks:
            if t.path.replace("\\", "/").rsplit("/", 1)[-1].casefold() not in names:
                continue
            k = self._key(t)
            if k in need:
                by_key[k] = t
        t = by_key.get(path_key(cur)) if cur else None
        if t is not None:
            tracks = self.current_tracks() if self.page.page() == "songs" else self.cache.sorted_all(
                self.sort_key, self.sort_desc)
            row = next((i for i, x in enumerate(tracks) if x.id == t.id), None)
            if row is None:
                tracks, row = [t], 0
            self.engine.set_queue([queue_item(x) for x in tracks], row, play=False)
            item = self.engine.queue.current
            dur = item.duration if item is not None else 0
            self._resume = (item, max(0.0, min(pos, dur - 1 if dur > 1 else pos))) if item is not None else None
        ups = [by_key[path_key(p)] for p in up if path_key(p) in by_key]
        if ups:
            self._explicit = []
            self._set_up_next([queue_item(x) for x in ups])
        self._update_now_playing()
        self._update_position()
        return t is not None or bool(ups)

    def _start_resumed(self) -> None:
        item, pos = self._resume
        self._resume = None
        idx = next((i for i, it in enumerate(self.engine.queue.items) if it is item), None)
        if idx is None:
            return
        self.engine.play_index(idx)
        if pos > 0 and self.engine.state != STOPPED:
            self.engine.seek(pos)
        self._after_transport_change()

    def _save_session(self) -> None:
        """player.db: where playback was (song, position, Up next) - read back by "Resume where
        I left off" (Settings, U3)."""
        import json

        cur = self.engine.queue.current
        pos = self.engine.position() if self.engine.state != STOPPED else 0.0
        if self._resume is not None and self.engine.state == STOPPED:   # restored but never started
            cur, pos = self._resume
            self.pdb.save_resume(cur.path, round(pos, 2))
        if cur is not None and self.engine.state != STOPPED:
            self.pdb.save_resume(cur.path, round(pos, 2))
        pending = getattr(self, "_tags_pending", None)
        if pending is not None and pending != getattr(self, "_tags_pending_saved", None):
            self.tags_pending = pending                  # an earlier save of the list failed: try again (review LL-b)
        self.pdb.set_session({"current": cur.path if cur is not None else "", "position": f"{pos:.2f}",
                              "up_next": json.dumps([e.path for e in self._explicit], ensure_ascii=False)})
