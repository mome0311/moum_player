"""Main window, laid out like the mock-up (`mock/.../design_handoff_moum_player`): menu bar,
sidebar, list area (songs / albums / artists / playlists, album detail), Up next and the play bar.

The library shown = moum deck's songs (read-only deck reader) + the player's own songs (P2 import,
player.db), one row per file. The only write to deck's database is the folder sources of imported
songs (library/deck_link.py, decision D6), on a worker thread, with its own short connection. Window chrome:
on Windows the native frame is kept but hidden (platform/win_frame.py, decision D1), unless
settings.json has "system_title_bar": true.

The shell (all widgets) is rebuilt when the theme, the display size or the language changes -
every size and colour is then simply taken at construction; the state (view, filter, search,
sort, selection, playback) lives here and survives the rebuild.
"""
from __future__ import annotations

import logging
from pathlib import Path

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QMainWindow

from .. import ffmpeg_setup, startup_log
from ..audio import devices as audio_devices
from ..audio.devices import list_output_devices
from ..audio.engine import PLAYING, STOPPED, PlayerEngine
from ..audio.levelling import LevelResolver
from ..library.deck_gain import make_lookup as make_deck_gain_lookup
from ..audio.queue import QueueItem
from ..library import models as lm
from ..library.cache import SORT_KEYS, LibraryCache
from ..library.deck_reader import DeckChangeWatcher, TrackMarks, read_marks
from ..library.player_db import LibRow, Override, PlayerDB
from ..settings import Settings
from . import health_check_ui, i18n, icons, theme
from .i18n import tr
from .settings_window import SettingsWindow
from .song_list import fmt_time
from .widgets import Overlay
from .mainwin.actions import ActionsMixin
from .mainwin.frame import FrameMixin
from .mainwin.shell_build import ShellMixin
from .mainwin.library_load import LibraryMixin
from .mainwin.navigation import NavigationMixin
from .mainwin.list_view import ListViewMixin
from .mainwin.playback import PlaybackMixin
from .mainwin.editing import EditingMixin
from .mainwin.importing import ImportMixin
from .mainwin.settings_ctl import SettingsMixin
from .mainwin.shutdown import ShutdownMixin
from .mainwin.play_stats import PlayStatsMixin
from .mainwin.playlists import PlaylistMixin
from ..library.play_count import PlayCounter
from .mainwin.common import FFMPEG_HELP_URL, OWN_ID_BASE, QUEUE_MIN_WINDOW, VIEWS, open_url, queue_item  # noqa: F401

logger = logging.getLogger(__name__)


class MainWindow(ActionsMixin, FrameMixin, ShellMixin, LibraryMixin, NavigationMixin, ListViewMixin, PlaybackMixin,
                 EditingMixin, ImportMixin, SettingsMixin, ShutdownMixin, PlayStatsMixin, PlaylistMixin, QMainWindow):
    """The window and its state. Its methods are grouped by subject in ui/mainwin/ (one mixin each); the start-up,
    the periodic tick and what the engine reports stay here."""

    def __init__(self, settings: Settings, engine: PlayerEngine, device_lister=list_output_devices,
                 media_keys=None, deck_db: str | Path | None = None, startup=None):
        """startup(text, fraction, db_state=None): the splash screen's step callback (main.py)."""
        super().__init__()
        self._startup = startup
        self._step(tr("Opening library"), 0.04)
        self.settings = settings
        self.engine = engine
        from ..library import tag_writer as _tw
        _tw.set_file_guard(engine.hold_file, engine.release_file)    # a tag write lets the playing song's file go
        self.media_keys = media_keys
        self.device_lister = device_lister
        self.cache = LibraryCache()
        self._apply_artist_grouping()
        self._deck_db = Path(deck_db) if deck_db else None
        self._deck_watch: DeckChangeWatcher | None = None
        self._lib_stale = False
        self._lib_reading = None                 # the periodic refresh reading moum deck in the background
        # state that other methods look at before it is first set (review A25: set here, not getattr defaults)
        self._closing = False                    # shutting down: results arriving now are not stored
        self._shutdown_done = False              # the shutdown steps run once
        self._frame_failed = False
        self._drag_start = None                  # a panel border drag in progress: the width it started from
        self._drag_saved = (None, None, False)
        self._drop_hint = None
        self._plays = PlayCounter()              # when the playing song counts as played / skipped
        self._focus_before = None                # the widget that had the focus before an edit panel opened
        self._bpm_show_timer = None
        self._bpm_shown_once = False
        self._bpm_pending = False
        self._marks = None                       # cue points / loops of the playing song (read from moum deck)
        self._marks_tid = None
        self._toast_args = None
        self._db_state = lm.MISSING
        self._db_detail = ""
        self.view = settings.get("last_view") if settings.get("last_view") in VIEWS else "songs"
        self.filter: tuple | None = None          # ("album", key) | ("artist", name) | ("pl", id) | ("src", key)
        self._src_view = "songs"                  # SOURCES pages: songs / albums / artists
        self._return: tuple | None = None         # (view, filter) Back goes to from an album opened on a source
        self.sort_key = settings.get("sort_key") if settings.get("sort_key") in SORT_KEYS else "artist"
        self.sort_desc = bool(settings.get("sort_desc"))
        self.cols = dict(settings.get("columns"))
        self.grid_mode = settings.get("grid_mode")
        # the queue starts closed, because an empty panel took ~320 px from the list (review U-4). The saved
        # choice (settings queue_open) opens it when songs are added, or at once when Resume brings back the
        # last queue; when it was closed, only the count on the queue button shows.
        self.queue_open = False
        self._q = ""
        self._explicit: list[QueueItem] = []       # Up next: songs added with Play next / Add to queue
        self._devices: list[tuple[str, tuple | None]] = []
        self._toast_src = None
        self._list_tracks: list[lm.Track] = []
        self.frame = None
        # moum player's own library (player.db): overrides by path key, replacement covers
        self.pdb = PlayerDB()
        self._ov: dict[str, Override] = self.pdb.load_overrides()
        self._art_files: dict[int, str] = self.pdb.artwork_files()
        self._deck_tracks: list[lm.Track] = []        # every song (deck's + the player's own, incl. removed ones)
        self._deck_raw: list[lm.Track] = []           # deck's songs from the last good read
        self._deck_playlists: list[lm.Playlist] = []
        self._ppl: dict = {}                  # the player's own playlists (mainwin/playlists.py)
        from ..library import skip_folders
        skip_folders.configure(settings.get("skip_folder_names"))
        self._skip_off = False                        # Undo of the "left out" toast: show them again until restart
        self._own_hidden_keys: set[str] = set()       # their normalised paths
        self._own_hidden = 0                          # own songs inside a skipped folder ("_original"), not shown
        self._own_rows: list[LibRow] = self._load_own_rows()   # the player's own songs (P2 import)
        startup_log.mark("player_db_opened")
        self._own_tracks: list[lm.Track] | None = None
        self._jobs: list = []                         # background jobs (rescan, moum deck registration)
        self._rescan_job = None
        self._rescan_prog = ""
        self._deck_retry_at = 0.0
        self._deck_retrying = False
        self._removed_ids: set[int] = set()
        self._keys: dict[int, str] = {}              # track id -> path key (filled on demand)
        self.overlay: Overlay | None = None
        self._edit = None                            # (kind, tracks, panel, pending artwork)
        self._alt_tap = False
        self._toast_batch = 0
        self._batch = 0
        self._resume: tuple | None = None            # (queue item, position) restored, not started yet
        self._unplayable_item = None                 # the song that could not be played (ffmpeg missing)
        self._last_read = None                       # when the deck DB was last read (Settings › Library)
        self.mini = None                             # the mini player window (ui/mini_player.py)
        self._mini_pos = settings.get("mini_pos")
        self._settings_win: SettingsWindow | None = None   # the separate Settings window (one, reused)
        self._convert_win = None                     # the Convert window (ui/convert_window.py; one, reused)
        self._cd_win = None                          # the Import CD window (ui/cd_import_window.py; one, reused)
        self.cd_backend = None                       # tests: a fake drive layer (default: cdrom.SystemBackend)
        ffmpeg_setup.set_custom_path(settings.get("ffmpeg_path") or None)
        self._prefetch_default = engine.prefetch_sec
        if not settings.get("gapless"):
            engine.prefetch_sec = 0.0                # the next song is opened only when this one ended: a gap
        self._step(tr("Reading moum deck database"), 0.15)
        theme.set_zoom(settings.get("display_scale"))
        theme.install(QApplication.instance())
        self.setWindowTitle(tr("moum player"))
        self.setWindowIcon(icons.app_icon())
        self.setAcceptDrops(True)                     # drop folders / files / an iTunes library XML to import
        self._build_actions()
        self._install_frame()
        self.engine.set_volume(settings.get("volume"))
        self.engine.set_shuffle(bool(settings.get("shuffle")))
        self.engine.set_repeat(settings.get("repeat"))
        # Playback: exclusive mode (Windows), crossfade, volume levelling (audio/levelling.py: tags read off the UI thread)
        self.engine.level_resolver = LevelResolver(deck_db=make_deck_gain_lookup(self.deck_db_path))
        self.engine.set_levelling(settings.get("volume_levelling"))
        self.engine.set_crossfade(settings.get("crossfade_sec"))
        self.engine.exclusive = bool(settings.get("exclusive_mode")) and audio_devices.exclusive_available()
        self._level_tip = None
        self._exclusive_note = ""                   # why exclusive mode was not used the last time it was tried
        self._populate_devices()
        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(120)
        self._search_timer.timeout.connect(self.refresh)
        self._build_shell()
        self._apply_window_size(first=True)
        self.load_library()
        self.refresh()
        if settings.get("resume"):
            self.restore_session()
        self._update_transport()
        self._update_now_playing()
        self._refresh_queue()
        self._reload_ticks = 0
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(100)
        QApplication.instance().installEventFilter(self)
        self._report_player_db()
        self._bpm_job = None
        QTimer.singleShot(5000, self, self._auto_analyze)   # after start-up, not during it
        health_check_ui.schedule(self)                       # the library health check (later, then daily)
        from ..platform.autostart import Autostart

        self.autostart = Autostart()                         # Settings > General > Open at sign-in (tests: a fake backend)
        self._quitting = False                               # a real quit (tray Exit, File > Exit): not hidden to the tray
        self._skip_wait = False                              # closing: "Close now" on the waiting note
        self._rescan_target = None                           # (target,) noted on the UI thread for workers (A20)
        self._tags_pending = self._load_tags_pending()       # path keys whose edits are not in the files yet (E4)
        self._tags_marked_since: set[str] | None = None      # marks made while a Write-tags check runs (LL-a)
        self._tray_max: bool | None = None                   # was the window maximized when it went to the tray?
        from .folder_watch_ui import WatchController
        from .tray import TrayController
        from .update_ui import UpdateController

        QApplication.instance().aboutToQuit.connect(self._about_to_quit)
        self.tray = TrayController(self)                     # Settings > General > Close button: keep playing in tray
        self.tray.sync()
        self.watch = WatchController(self)                   # Settings > Library > Watch folders
        self.updater = UpdateController(self)                # Settings > Online > Check for updates
        from .deck_relink_ui import DeckRelinkController

        self.deck_relink = DeckRelinkController(self)        # moum deck follows the files moum player moved
        QTimer.singleShot(4000, self, self.deck_relink.poll)  # leftovers of the last session: after start-up, not during it
        from .deck_outbox_ui import DeckOutboxController

        self.deck_outbox = DeckOutboxController(self)        # moum deck learns what moum player played (D-2)
        QTimer.singleShot(6000, self, self.deck_outbox.poll)
        startup_log.mark("window_constructed")

    def _step(self, text: str, frac: float, db_state=None) -> None:
        if self._startup is not None:
            try:
                self._startup(text, frac, db_state)
            except Exception:  # noqa: BLE001 - the splash is never a reason not to start
                logger.debug("splash step failed", exc_info=True)

    def _report_player_db(self) -> None:
        db = self.pdb
        if db.recovered_from is not None:
            self.show_toast(tr("The moum player library file was damaged, so a new one was started. "
                               "The old file was kept as {name}.", name=db.recovered_from.name), 12000)
        elif db.update_held:
            self.show_toast(tr("There was not enough free space (or the folder could not be written) to update the moum "
                               "player library to the new format. This time it is shown only, and changes are not "
                               "saved. Free some space and start moum player again."), 15000, dot="WARN")
        elif db.read_only:
            self.show_toast(tr("The moum player library was saved by a newer moum player. "
                               "It is shown, but changes cannot be saved."), 12000)
        elif db.unavailable:
            self.show_toast(tr("The moum player library could not be opened ({why}). "
                               "Changes are kept until you quit only.", why=db.unavailable), 12000)

    # ==== periodic tick ==============================================================================================
    def tick(self) -> None:
        self._note_rescan_target()
        self.engine.service()
        if self.media_keys is not None:
            self.media_keys.poll()
        self._batch += 1
        for ev in self.engine.drain_events():
            self._on_event(ev)
        self._update_position()
        self._count_tick()
        self._update_level_tip()
        self._reload_ticks += 1
        if self._reload_ticks >= 30:
            self._reload_ticks = 0
            if self.settings.get("deck_auto_refresh") or self._lib_stale:
                self.load_library(background=True)
            self.retry_deck_pending()                 # time-gated (DECK_RETRY_SEC); a no-op without pending

    def _on_event(self, ev: tuple) -> None:
        kind = ev[0]
        if kind == "track":
            # a new song started: an "unplayable" notice from before is no longer about now
            if self.toast.kind == "unplayable" and self._toast_batch < self._batch and self._any_toast_visible():
                self._hide_toasts()
            cur = self.engine.queue.current
            if cur is not None:
                self._count_start(cur)                 # counted as played once listened to (play_count.py)
            self._after_transport_change()
        elif kind == "state":
            if self.engine.state == STOPPED:
                self._count_stop()
            self._update_transport()
            self._update_now_playing()
            self._update_current_marker()
        elif kind == "ended":
            self._update_now_playing()
        elif kind == "error":
            _, what, title, detail = ev
            name = self._file_name(title)
            if what == "no_decoder":
                self._unplayable_item = self._item_titled(title)
                ext = name.rsplit(".", 1)[-1].lower() if "." in name else "these"
                self.show_unplayable(tr("“{name}” can’t be played. ffmpeg is needed for {ext} files.",
                                        name=name, ext=ext), ffmpeg=True)
            elif what == "unreadable":
                self.show_unplayable(tr("“{name}” can’t be played. The file is missing or unreadable.", name=name))
            else:
                self.show_toast(tr("Cannot open the audio output: {detail}", detail=detail))
        elif kind == "exclusive_fallback":
            why = ev[1] if len(ev) > 1 else ""
            self.show_toast(tr("Exclusive mode could not be opened, so playback continues in shared mode."))
            self._exclusive_note = why
            self._refresh_playback_panel()
        elif kind == "device_fallback":
            self.show_toast(tr("The selected output device is not available, so the system default is used."))

    def _file_name(self, title: str) -> str:
        cur = self.engine.queue.current
        if cur is not None and cur.title == title and cur.path:
            return cur.path.replace("\\", "/").rsplit("/", 1)[-1]
        return title

    def show_toast(self, text: str, timeout_ms: int = 7000, actions=(), dot: str = "WARN", kind: str = "") -> None:
        self._toast_src = text
        self._toast_batch = self._batch
        actions = self._wrap_toast_actions(actions)
        self._toast_args = (text, actions, dot, kind)
        self.toast.show_message(text, timeout_ms, actions, dot, kind)
        sw = self._settings_win
        if sw is not None and sw.isVisible() and sw.isActiveWindow():
            # the Settings window is in front of this one: show the toast on it too (a button hides both)
            self._mirror_toast(timeout_ms)
        else:
            self._hide_settings_toast()               # no stale copy of an older toast

    def _wrap_toast_actions(self, actions) -> list:
        """A button on either copy of the toast hides both, then runs the action (once)."""
        return [(a, lambda cb=cb: (self._hide_toasts(), cb()), p) for a, cb, p in actions]

    def _hide_settings_toast(self) -> None:
        """Hide the Settings window's copy of the toast (looked up now: that window may be gone)."""
        sw = self._settings_win
        if sw is None:
            return
        try:
            sw.toast.hide()
        except RuntimeError:                          # the window was deleted
            pass

    def _any_toast_visible(self) -> bool:
        if self.toast.isVisible():
            return True
        sw = self._settings_win
        try:
            return sw is not None and sw.toast.isVisible()
        except RuntimeError:
            return False

    def _hide_toasts(self) -> None:
        self.toast.hide()
        self._hide_settings_toast()

    def _mirror_toast(self, timeout_ms: int) -> None:
        """Show the player's toast on the Settings window too (it would sit behind that window)."""
        sw, args = self._settings_win, self._toast_args
        if sw is None or args is None or not self.toast.isVisible():
            return
        text, actions, dot, kind = args                # actions are already wrapped
        try:
            sw.toast.show_message(text, timeout_ms, actions, dot, kind)
        except RuntimeError:
            pass

    def show_unplayable(self, text: str, ffmpeg: bool = False) -> None:
        """README "Error toast": stays until Skip / Install ffmpeg, or until another song starts.
        Install ffmpeg opens the in-app installer (or, where moum player cannot install it, the
        download page)."""
        acts = [(tr("Install ffmpeg"), self.install_ffmpeg_from_toast, True)] if ffmpeg else []
        acts.append((tr("Skip"), self.skip_unplayable, False))
        self.show_toast(text, 0, acts, "WARN", "unplayable")

    def install_ffmpeg_from_toast(self) -> None:
        if ffmpeg_setup.can_install():
            self.open_ffmpeg_install(retry=True)
        else:
            self.how_to_install()

    def how_to_install(self) -> None:
        """Where ffmpeg cannot be installed by moum player (not Windows): its download page."""
        open_url(FFMPEG_HELP_URL)

    def _item_titled(self, title: str):
        q = self.engine.queue
        items = q.items
        start = q.current_index if q.current_index is not None else 0
        start = min(start, len(items) - 1)
        order = list(range(start, -1, -1)) + list(range(start + 1, len(items)))
        for i in order:
            it = items[i]
            if (it.title or it.path) == title:
                return it
        return None

    def skip_unplayable(self) -> None:
        """Skip: on to the next song if playback stopped at the one that cannot be played (the
        engine itself already skips when there is a playable one after it)."""
        if self.engine.state == STOPPED and self.engine.queue.current_index is not None:
            self.engine.next()
            self._after_transport_change()

    def toast_text(self) -> str:
        return self.toast.message if not self.toast.isHidden() else ""

    def _after_transport_change(self) -> None:
        self._prune_explicit()
        self._update_transport()
        self._update_now_playing()
        self._update_current_marker()
        self._refresh_queue()

    def _current_track_id(self) -> int | None:
        it = self.engine.queue.current
        return it.track_id if it and self.engine.state != STOPPED else None

    def _update_current_marker(self) -> None:
        tid = self._current_track_id()
        self.songs_pane.tmodel.set_current(tid)
        self.album_pane.tmodel.set_current(tid)

    def _update_transport(self) -> None:
        mode = self.engine.queue.repeat
        for tp in (self.transport, self.mini):
            if tp is None:
                continue
            tp.play_btn.set_glyph("pause" if self.engine.state == PLAYING else "play")
            tp.shuffle_btn.setChecked(self.engine.queue.shuffle)
            tp.repeat_btn.setChecked(mode != "off")
            tp.repeat_btn.badge = "1" if mode == "one" else ""
            tp.repeat_btn.update()

    def now_info(self) -> dict | None:
        it = self.engine.queue.current
        if self._resume is not None and self.engine.state == STOPPED:
            it = self._resume[0]                       # restored, not started yet (Resume where I left off)
        elif it is None or self.engine.state == STOPPED:
            return None
        t = self.cache.by_id.get(it.track_id)
        album = (t.album if t else it.album) or ""
        meta = album
        deck_ok = self._db_state != lm.MISSING
        if t is not None and t.bpm and (t.bpm_prov or deck_ok) and self.settings.get("show_bpm_key"):
            meta += f" · {t.bpm:.0f} BPM" + (f" · {t.key}" if t.key and (t.key_prov or deck_ok) else "")
        title, artist = (t.display_title, t.artist) if t is not None else (it.title, it.artist)
        return {"title": title, "artist": artist, "meta": meta, "art_name": album or title,
                "art_path": self.cache.art_path(t) if t else None}

    def _seek_sliders(self) -> list:
        return [self.seek_slider] + ([self.mini.seek_slider] if self.mini is not None else [])

    def _update_marks(self) -> None:
        """moum deck's hot cues / loops of the current song on the seek bars (read once per song,
        read-only; the player's own songs that deck does not have get none)."""
        it = self.engine.queue.current
        if self._resume is not None and self.engine.state == STOPPED:
            it = self._resume[0]
        elif self.engine.state == STOPPED:
            it = None
        t = self.cache.by_id.get(it.track_id) if it is not None else None
        tid = t.id if (t is not None and t.id < OWN_ID_BASE and self._db_state == lm.OK
                       and self.settings.get("show_cues")) else None
        if tid != self._marks_tid or self._marks is None:
            self._marks_tid = tid
            self._marks = read_marks(self.deck_db_path(), tid) if tid is not None else TrackMarks()
        m = self._marks
        cues = [(sec, color, tr("Cue {i}", i=i) + (f" · {name}" if name else "") + f" · {fmt_time(sec)}")
                for i, sec, color, name in m.cues]
        loops = [(a, b) for a, b, _n in m.loops]
        length = (t.duration if t is not None else 0.0) or 0.0
        for sl in self._seek_sliders():
            sl.set_marks(cues, loops)
            if length and sl.mark_len <= 0:
                sl.set_mark_length(length)

    def _update_now_playing(self) -> None:
        self._update_marks()
        info = self.now_info()
        self.transport.set_now(info)
        self.queue_panel.set_now(info)
        if self.mini is not None:
            self.mini.set_now(info)

    def exclusive_state(self) -> tuple[str, str]:
        """(state, device label) for the Exclusive mode row: "unsupported" (not Windows) | "off" | "no_wasapi"
        (the chosen output has no WASAPI device) | "fallback" (it was tried and shared mode is used) | "ok"."""
        from ..audio.devices import exclusive_target

        if not audio_devices.exclusive_available():
            return "unsupported", ""
        if not self.settings.get("exclusive_mode"):
            return "off", ""
        try:
            devices = self.device_lister()
        except Exception:  # noqa: BLE001
            devices = []
        from ..audio.devices import default_output_name

        target = exclusive_target(self.engine.device, devices, default_output_name())
        if target is None:
            return "no_wasapi", ""
        if self._exclusive_note:
            return "fallback", target.label
        return "ok", target.label

    def _refresh_playback_panel(self) -> None:
        sp = self.settings_panel()
        if sp is not None and sp.section == "playback":
            sp.show_section("playback")

    def _update_level_tip(self) -> None:
        """Unobtrusive: the applied levelling gain of the playing song, as the tooltip of the now-playing area."""
        a = self.engine.current_level() if self.settings.get("volume_levelling") != "off" else None
        if self.engine.state == STOPPED or a is None:
            key = None
        else:
            key = (round(a.db, 1), a.source, a.limited, a.soft_limit)
        if key == self._level_tip:
            return
        self._level_tip = key
        self.transport.left.setToolTip("" if key is None else self.level_text(a))

    @staticmethod
    def level_text(a) -> str:
        if not a.source:
            return tr("Volume levelling: no gain data for this song, so it plays as it is.")
        src = {"track": tr("track gain"), "album": tr("album gain"), "soundcheck": tr("iTunes Sound Check"),
               "deck": tr("moum deck auto gain")}[a.source]
        text = tr("Volume levelling: {db} dB ({source})", db=f"{a.db:+.1f}", source=src)
        sep = "" if i18n.language() == "ja" else " "
        if a.limited:
            text += sep + tr("Lowered so the loudest peak does not clip.")
        elif a.soft_limit:
            text += sep + tr("A soft limiter guards against clipping.")
        return text

    def _update_position(self) -> None:
        pos, dur = self.engine.position(), self.engine.duration()
        if self.engine.state == STOPPED:
            pos = dur = 0.0
            if self._resume is not None:
                pos, dur = self._resume[1], self._resume[0].duration
        sets = [(self.pos_label, self.dur_label, self.seek_slider)]
        if self.mini is not None:
            sets.append((self.mini.pos_label, self.mini.dur_label, self.mini.seek_slider))
        for pl, dl, sl in sets:
            if dur:
                sl.set_mark_length(dur)
            pl.setText(fmt_time(pos))
            dl.setText("−" + fmt_time(max(0, int(dur) - int(pos))) if dur else "0:00")
            if not sl.isSliderDown():
                sl.blockSignals(True)
                sl.setValue(int(pos / dur * 1000) if dur else 0)
                sl.blockSignals(False)
