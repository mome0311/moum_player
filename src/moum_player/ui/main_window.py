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

import dataclasses
import datetime
import logging
import os
import random
import time
from pathlib import Path

from PySide6.QtCore import QEvent, QPoint, Qt, QTimer
from PySide6.QtGui import QAction, QGuiApplication, QImage, QKeySequence, QShortcut
from PySide6.QtWidgets import QApplication, QFileDialog, QHBoxLayout, QLineEdit, QMainWindow, QVBoxLayout, QWidget

from .. import ffmpeg_setup, paths, startup_log
from ..audio.devices import list_output_devices
from ..audio.devices import exclusive_available
from ..audio.engine import PLAYING, STOPPED, PlayerEngine
from ..audio.levelling import LevelResolver
from ..library.deck_gain import make_lookup as make_deck_gain_lookup
from ..audio.queue import QueueItem
from ..library import models as lm
from ..library import overrides
from ..library.cache import SORT_KEYS, LibraryCache, album_key
from ..library.deck_reader import DeckChangeWatcher, TrackMarks, read_library, read_marks
from ..library import purchase_sources as psrc
from ..library.player_db import LibRow, Override, PlayerDB, PlayerDBError, path_key
from ..settings import DEFAULTS, Settings
from . import health_check_ui, i18n, icons, theme
from .artwork_cache import artwork_cache
from .edit_dialog import PURCHASE_KEYS, EditPanel
from .grid import Card
from .i18n import tr, trn
from .library_page import LibraryPage
from .panel_handle import (CONTENT_MIN, GAP, QUEUE_RANGE, SIDEBAR_EXPAND_AT, SIDEBAR_RAIL, SIDEBAR_RANGE, SIDEBAR_SNAP,
                           PanelHandle)
from .settings_panel import SettingsPanel
from .settings_window import SettingsWindow
from .shell import MenuBar, QueuePanel, Sidebar, Transport
from .song_list import OPTIONAL, fmt_time
from .theme import px
from .widgets import Overlay, PopupMenu, Toast, _Button, add_action, painter

logger = logging.getLogger(__name__)

VIEWS = ("songs", "albums", "artists", "playlists")
VIEW_NAMES = {"songs": lambda: tr("Songs"), "albums": lambda: tr("Albums"), "artists": lambda: tr("Artists"),
              "playlists": lambda: tr("Playlists")}
NOT_YET = "Not available yet: this comes in a later stage of moum player."
EXPORT_AGAIN_TIP = ("Repeats the last export with the same format, destination and options. You see a summary "
                    "and press Start; Change… opens every choice.")
IMPORT_DECK_LATER = "Not available yet: importing from moum deck comes in a later stage of moum player."
OWN_ID_BASE = 1 << 40            # track ids of the player's own songs (deck's ids are small integers)
DECK_RETRY_SEC = 60.0            # pending moum deck registrations are tried again this often
SEEK_STEP = 5.0
QUEUE_MIN_WINDOW = 1180          # window width (logical px, NOT x display size) below which Up next hides
FFMPEG_HELP_URL = "https://ffmpeg.org/download.html"   # only where moum player cannot install ffmpeg itself
# keys a text field keeps for itself (never taken by the window's shortcuts while typing)
_TEXT_KEYS = {Qt.Key.Key_Space, Qt.Key.Key_Left, Qt.Key.Key_Right, Qt.Key.Key_Up, Qt.Key.Key_Down,
              Qt.Key.Key_Home, Qt.Key.Key_End, Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Delete,
              Qt.Key.Key_Backspace}


def open_url(url: str) -> None:
    """The browser (How to install ffmpeg). A module function so tests can replace it; the one way pages are
    opened is update_ui.open_url (review A25)."""
    from . import update_ui

    update_ui.open_url(url)


def queue_item(t: lm.Track) -> QueueItem:
    return QueueItem(t.id, t.path, t.display_title, t.artist, t.album, t.duration,
                     album_key=t.album.casefold().strip(), track_number=t.track_number, disc_number=t.disc_number)




def plural(n: int, word: str) -> str:
    """"1 song" / "48 songs" (Japanese: "48曲"); word: song, album, artist, file."""
    if word == "album":
        return trn("{n:,} album", "{n:,} albums", n)
    if word == "artist":
        return trn("{n:,} artist", "{n:,} artists", n)
    if word == "file":
        return trn("{n:,} file", "{n:,} files", n)
    if word == "playlist":
        return trn("{n:,} playlist", "{n:,} playlists", n)
    return trn("{n:,} song", "{n:,} songs", n)


def total_text(sec: float) -> str:
    """Header totals: "4 h" from an hour on (as the mock-up), else "41 min"."""
    return tr("{n} h", n=round(sec / 3600)) if sec >= 3600 else tr("{n} min", n=round(sec / 60))


class _Root(QWidget):
    def paintEvent(self, e):
        p = painter(self)
        p.fillRect(self.rect(), theme.qc("GROUND"))


class MainWindow(QMainWindow):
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
        self.queue_open = bool(settings.get("queue_open"))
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
        self.engine.exclusive = bool(settings.get("exclusive_mode")) and exclusive_available()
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
        self.tags_pending: set[str] = set()                  # path keys whose edits are not in the files yet (E4)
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
        elif db.read_only:
            self.show_toast(tr("The moum player library was saved by a newer moum player. "
                               "It is shown, but changes cannot be saved."), 12000)
        elif db.unavailable:
            self.show_toast(tr("The moum player library could not be opened ({why}). "
                               "Changes are kept until you quit only.", why=db.unavailable), 12000)

    # ==== actions & menus ================================================================================
    def _build_actions(self) -> None:
        def act(text, slot=None, shortcut="", key="", checkable=False, enabled=True, tip=""):
            a = QAction(text + (("\t" + key) if key else ""), self)
            if shortcut:
                a.setShortcuts([QKeySequence(s) for s in shortcut.split("|")])
            a.setCheckable(checkable)
            a.setEnabled(enabled)
            if not enabled and not tip:
                tip = tr(NOT_YET)
            if tip:
                a.setToolTip(tip)
            if slot is not None:
                # nothing behind the overlay (Edit properties) reacts while it is open
                a.triggered.connect(lambda _c=False, f=slot: None if self.overlay is not None else f())
            self.addAction(a)                       # shortcuts work while the menus are closed
            return a

        A = self.actions_by_name = {}
        A["add_folder"] = act(tr("Add folder…"), lambda: self.add_folder(), "Ctrl+O", "Ctrl O")
        A["add_files"] = act(tr("Add files…"), lambda: self.add_files())
        A["import_itunes"] = act(tr("Import iTunes library…"), lambda: self.import_itunes())
        A["import_cd"] = act(tr("Import CD…"), lambda: self.open_cd_import(), "Ctrl+Shift+I", "Ctrl Shift I")
        A["import"] = act(tr("Import from moum deck…"), enabled=False, tip=tr(IMPORT_DECK_LATER))
        A["export"] = act(tr("Export library…"), self.open_export, "Ctrl+E", "Ctrl E")
        A["export_again"] = act(tr("Export again…"), self.open_export_again, tip=tr(EXPORT_AGAIN_TIP))
        A["show_in_folder"] = act(tr("Show in folder"), self.show_in_folder)
        A["settings"] = act(tr("Settings…"), lambda: self.open_settings(), "Ctrl+,", "Ctrl ,")
        A["exit"] = act(tr("Exit"), self.quit_app, key="Alt F4")
        A["edit"] = act(tr("Edit properties…"), self.edit_properties, "Ctrl+I", "Ctrl I")
        A["find"] = act(tr("Find"), self.focus_search, "Ctrl+F", "Ctrl F")
        A["select_all"] = act(tr("Select all"), self.select_all, "Ctrl+A", "Ctrl A")
        A["copy"] = act(tr("Copy"), self.copy_selection, "Ctrl+C", "Ctrl C")
        # Del itself is handled by the song lists (a window-wide Del would eat it in text fields)
        A["remove"] = act(tr("Remove from library"), lambda: self.remove_from_library(), key="Del")
        A["merge_artists"] = act(tr("Merge artist names…"), lambda: self.open_merge_artists())
        A["organise"] = act(tr("Organise files…"), lambda: self.open_organise())
        A["tidy_remixes"] = act(tr("Tidy single remixes…"), lambda: self.open_tidy_remixes())
        A["convert"] = act(tr("Convert…"), lambda: self.open_convert())
        A["write_files"] = act(tr("Write tags to files…"), lambda: self.open_write_tags())
        A["undo_tag_writes"] = act(tr("Undo tag writes…"), lambda: self.open_undo_tags())
        for i, v in enumerate(VIEWS, 1):
            A["view_" + v] = act(VIEW_NAMES[v](), lambda _c=False, v=v: self.set_view(v), f"Ctrl+{i}", f"Ctrl {i}",
                                 checkable=True)
        A["show_queue"] = act(tr("Show queue"), self.toggle_queue, "Ctrl+Q", "Ctrl Q", checkable=True)
        A["toggle_sidebar"] = act(tr("Collapse sidebar"), self.toggle_sidebar, "Ctrl+B", "Ctrl B")
        A["dark"] = act(tr("Dark mode"), self.toggle_dark, "Ctrl+D", "Ctrl D", checkable=True)
        A["zoom_in"] = act(tr("Zoom in"), lambda: self.step_zoom(1), "Ctrl++|Ctrl+=|Ctrl+;", "Ctrl +")
        A["zoom_out"] = act(tr("Zoom out"), lambda: self.step_zoom(-1), "Ctrl+-", "Ctrl −")
        A["zoom_reset"] = act(tr("Actual size"), lambda: self.step_zoom(0), "Ctrl+0", "Ctrl 0", checkable=True)
        A["mini"] = act(tr("Mini player"), self.toggle_mini, "Ctrl+M", "Ctrl M", checkable=True)
        A["play"] = act(tr("Play"), self.toggle_play, "Space", "Space")
        A["next"] = act(tr("Next"), self.next_track, "Ctrl+Right", "Ctrl →")
        A["prev"] = act(tr("Previous"), self.previous_track, "Ctrl+Left", "Ctrl ←")
        A["shuffle"] = act(tr("Shuffle"), self.toggle_shuffle, "Ctrl+S", "Ctrl S", checkable=True)
        for mode in ("off", "all", "one"):
            A["repeat_" + mode] = act({"off": tr("Repeat off"), "all": tr("Repeat all"), "one": tr("Repeat one")}[mode],
                                      lambda _c=False, m=mode: self.set_repeat(m), checkable=True)
        A["vol_up"] = act(tr("Volume up"), lambda: self.step_volume(0.1), "Ctrl+Up", "Ctrl ↑")
        A["vol_down"] = act(tr("Volume down"), lambda: self.step_volume(-0.1), "Ctrl+Down", "Ctrl ↓")
        A["keys"] = act(tr("Keyboard shortcuts"), lambda: self.open_settings("keys"), "F1", "F1")
        A["notices"] = act(tr("Third-party notices"), self.open_notices)
        A["about"] = act(tr("About moum player"), lambda: self.open_settings("about"))
        A["startup_log_folder"] = act(tr("Open startup log folder"), self.open_startup_log_folder)
        A["startup_copy"] = act(tr("Copy last startup timings"), self.copy_startup_timings)
        A["refresh"] = act(tr("Refresh library"), lambda: self.load_library(force=True), "Ctrl+R", "Ctrl R")
        A["find_duplicates"] = act(tr("Find duplicates…"), self.open_duplicates)
        A["find_missing"] = act(tr("Find missing files…"), self.open_relink)
        A["find_covers"] = act(tr("Find missing covers…"), lambda: self.open_find_covers())
        A["complete_tags"] = act(tr("Complete missing tags…"), lambda: self.open_complete_tags())
        A["album_info_selected"] = act(tr("Look up info of the selected albums online…"),
                                       lambda: self.open_album_lookup(self.selected_album_keys()))
        A["album_info_all"] = act(tr("Look up info of all albums online…"), lambda: self.open_album_lookup())
        # keyboard only (README "Keyboard"): ← → seek 5 s; text fields keep their arrows (eventFilter)
        A["seek_back"] = act(tr("Seek back"), lambda: self.seek_by(-SEEK_STEP), "Left")
        A["seek_fwd"] = act(tr("Seek forward"), lambda: self.seek_by(SEEK_STEP), "Right")
        # menu bar from the keyboard: Alt + the first letter, F10 (or a lone Alt) opens File
        self._menu_keys = []
        for name in ("File", "Edit", "View", "Controls", "Help"):
            sc = QShortcut(QKeySequence("Alt+" + name[0]), self)
            sc.activated.connect(lambda n=name: self.open_menu_from_keyboard(n))
            self._menu_keys.append(sc)
        sc = QShortcut(QKeySequence("F10"), self)
        sc.activated.connect(lambda: self.open_menu_from_keyboard("File"))
        self._menu_keys.append(sc)

    def _rebuild_actions(self) -> None:
        """Build the actions (menu texts) again in the live language; the old ones and their shortcuts go."""
        for a in list(self.actions_by_name.values()):
            self.removeAction(a)
            a.deleteLater()
        for sc in self._menu_keys:
            sc.setEnabled(False)
            sc.deleteLater()
        self._build_actions()

    MENUS = (
        ("File", ("add_folder", "add_files", "import_itunes", "import_cd", "-", "export", "export_again", "-", "show_in_folder", "-", "settings", "-",
                  "exit")),
        ("Edit", ("edit", "find", "-", "select_all", "copy", "-", "remove", "-", "merge_artists", "organise", "tidy_remixes", "convert", "write_files", "undo_tag_writes",
                  "find_duplicates", "find_missing", "-", "find_covers", "complete_tags", "album_info_selected", "album_info_all")),
        ("View", ("view_songs", "view_albums", "view_artists", "view_playlists", "-", "refresh", "-", "show_queue", "toggle_sidebar", "dark", "-",
                  "zoom_in", "zoom_out", "zoom_reset", "-", "mini")),
        ("Controls", ("play", "next", "prev", "-", "shuffle", "repeat_off", "repeat_all", "repeat_one", "-",
                      "vol_up", "vol_down")),
        ("Help", ("keys", "notices", "-", "startup_copy", "startup_log_folder", "-", "about")),
    )

    def _make_menus(self) -> list[tuple[str, PopupMenu]]:
        out = []
        for name, items in self.MENUS:
            m = PopupMenu("bar", self, min_width=250)
            for it in items:
                if it == "-":
                    m.addSeparator()
                else:
                    m.addAction(self.actions_by_name[it])
            m.aboutToShow.connect(self._sync_actions)
            m.aboutToHide.connect(self._release_actions)
            out.append((name, m))
        return out

    def _release_actions(self) -> None:
        """Items greyed while a menu was open stay usable from the keyboard (their slots check
        for themselves whether there is something to act on)."""
        A = self.actions_by_name
        for k in ("show_in_folder", "edit", "remove", "copy"):
            A[k].setEnabled(True)

    def _sync_actions(self) -> None:
        A = self.actions_by_name
        self.refresh_export_again()
        for v in VIEWS:
            A["view_" + v].setChecked(self.view == v and self.filter is None)
        A["show_queue"].setChecked(self.queue_open)
        A["toggle_sidebar"].setText((tr("Expand sidebar") if self.sidebar_collapsed() else tr("Collapse sidebar"))
                                    + "\tCtrl B")
        A["dark"].setChecked(theme.is_dark())
        A["zoom_reset"].setChecked(theme.zoom_pct() == 100)
        A["play"].setText((tr("Pause") if self.engine.state == PLAYING else tr("Play")) + "\tSpace")
        A["shuffle"].setChecked(self.engine.queue.shuffle)
        for mode in ("off", "all", "one"):
            A["repeat_" + mode].setChecked(self.engine.queue.repeat == mode)
        A["show_in_folder"].setEnabled(bool(self._focus_tracks()))
        A["edit"].setEnabled(self._edit_target() is not None)
        A["add_folder"].setEnabled(self.pdb.writable)
        A["add_files"].setEnabled(self.pdb.writable)
        A["import_itunes"].setEnabled(self.pdb.writable)
        A["convert"].setEnabled(self.pdb.writable and bool(self._selected_tracks()))
        A["import_cd"].setEnabled(self.pdb.writable)
        A["remove"].setEnabled(bool(self._selected_tracks()))
        A["album_info_selected"].setEnabled(bool(self.selected_album_keys()))
        A["copy"].setEnabled(bool(self._selected_tracks()))
        A["mini"].setChecked(self.mini is not None and self.mini.isVisible())

    # ==== window frame ====================================================================================
    def _install_frame(self) -> None:
        """Decide on the custom frame now (window flag only); the native part is installed at the
        first show, when the native window exists on its real screen - creating it here (winId)
        made Windows send a DPI change that resized the window."""
        if self.settings.get("system_title_bar"):
            return
        from PySide6.QtGui import QGuiApplication as _G

        from ..platform.win_frame import WinFrame

        if not (WinFrame.supported() and _G.platformName() == "windows"):
            return
        self.frame = WinFrame(self, self._caption_at, self._set_max_hover)
        self.frame.set_dark(theme.is_dark())             # applied once the frame is installed
        self.setWindowFlag(Qt.WindowType.FramelessWindowHint, True)

    def showEvent(self, e):
        super().showEvent(e)
        startup_log.watch_first_paint(self.centralWidget())
        f = self.frame
        if f is not None and not f.installed and not self._frame_failed:
            if not f.install():                      # fall back to the standard frame
                self._frame_failed = True
                self.frame = None
                self.setWindowFlag(Qt.WindowType.FramelessWindowHint, False)
                self._rebuild_shell()
                QTimer.singleShot(0, self.show)

    def nativeEvent(self, event_type, message):
        if self.frame is not None:
            handled, result = self.frame.native_event(event_type, message)
            if handled:
                return True, result
        return super().nativeEvent(event_type, message)

    def _caption_at(self, pos: QPoint):
        mb = getattr(self, "menubar", None)
        if mb is None:
            return None
        local = mb.mapFrom(self, pos)
        if not mb.rect().contains(local):
            # the strip above / around the menu bar (window padding) drags too
            return "caption" if pos.y() < mb.mapTo(self, QPoint(0, mb.height())).y() else None
        if mb.max_btn.geometry().contains(local):
            return "max"
        return "caption" if mb.is_caption(local) else None

    def _set_max_hover(self, on: bool) -> None:
        mb = getattr(self, "menubar", None)
        if mb is not None and mb.max_btn.nc_hover != on:
            mb.max_btn.nc_hover = on
            mb.max_btn.update()

    def _apply_window_size(self, first: bool = False) -> None:
        scr = self.screen() or QGuiApplication.primaryScreen()
        avail = scr.availableGeometry() if scr is not None else None
        mw, mh = px(1100), px(700)
        if avail is not None:
            mw, mh = min(mw, avail.width()), min(mh, avail.height())
        self.setMinimumSize(mw, mh)
        if first:
            w, h = 1440, 900
            if avail is not None:
                w, h = min(w, avail.width()), min(h, avail.height())
            self.resize(max(w, mw), max(h, mh))

    def changeEvent(self, e):
        super().changeEvent(e)
        if e.type() == e.Type.WindowStateChange and getattr(self, "menubar", None) is not None:
            self.menubar.max_btn.update()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._fit_queue()

    def _fit_queue(self) -> None:
        # a fixed window width: at a larger display size Up next keeps showing, squeezed like the
        # mock-up's frame (user decision after U1), instead of hiding earlier
        qp = getattr(self, "queue_panel", None)
        if qp is not None:
            on = self.queue_open and self.width() >= QUEUE_MIN_WINDOW
            qp.setVisible(on)
            self.handle_queue.setVisible(on)
            self._fit_panels()

    # ---- panel widths (drag the borders sidebar | list | Up next) -----------------------------------------
    def _panel_limits(self, key: str) -> tuple[int, int]:
        lo, hi = SIDEBAR_RANGE if key == "sidebar_width" else QUEUE_RANGE
        return px(lo), px(hi)

    def sidebar_collapsed(self) -> bool:
        return bool(self.settings.get("sidebar_collapsed"))

    def set_sidebar_collapsed(self, on: bool, save: bool = True) -> None:
        """Collapse the sidebar to the narrow icon-only rail, or expand it to the width it had. The full width
        (settings sidebar_width) is kept while collapsed. Shown at once (no animation)."""
        on = bool(on)
        self.settings.set("sidebar_collapsed", on)
        sb = getattr(self, "sidebar", None)
        if sb is not None:
            sb.set_rail(on)
            self._fit_panels()
        if save:
            self.settings.save()

    def toggle_sidebar(self) -> None:
        self.set_sidebar_collapsed(not self.sidebar_collapsed())

    def _panel_px(self, key: str) -> int:
        """The wanted width of a panel in px at the current display size (stored: logical px at 100%)."""
        lo, hi = self._panel_limits(key)
        return min(hi, max(lo, px(self.settings.get(key))))

    def _panel_room(self) -> int:
        """Width the two side panels may take together: all but the margins, the handles and the list's minimum."""
        q_vis = self.queue_panel.isVisibleTo(self.centralWidget())
        avail = self.width() - 2 * px(16) - px(GAP) * (2 if q_vis else 1)
        return avail - max(px(CONTENT_MIN), self.page.minimumSizeHint().width())

    def _effective_widths(self) -> tuple[int, int]:
        rail = self.sidebar_collapsed()
        s = px(SIDEBAR_RAIL) if rail else self._panel_px("sidebar_width")
        q = self._panel_px("queue_width")
        s_lo = px(SIDEBAR_RAIL) if rail else self._panel_limits("sidebar_width")[0]
        q_lo = self._panel_limits("queue_width")[0]
        room = self._panel_room()
        if not self.queue_panel.isVisibleTo(self.centralWidget()):
            return min(s, max(s_lo, room)), q
        if s + q > room:
            q = max(q_lo, room - s)
            if s + q > room:
                s = max(s_lo, room - q)
        return s, q

    def _fit_panels(self) -> None:
        if getattr(self, "queue_panel", None) is None:
            return
        s, q = self._effective_widths()
        if self.sidebar.width() != s or self.sidebar.minimumWidth() != s:
            self.sidebar.setFixedWidth(s)
        self.queue_panel.set_width(q)

    def _begin_panel_drag(self, key: str) -> None:
        self._drag_start = self._effective_widths()[0 if key == "sidebar_width" else 1]
        self._drag_saved = (key, self.settings.get(key), self.sidebar_collapsed())
        self._sb_base = (self._drag_start, 0)          # sidebar: (its width, the mouse offset) the drag follows from

    def _drag_panel(self, key: str, sign: int, dx: int) -> None:
        """While a handle is dragged by `dx`: the panel next to it follows the mouse (sign -1: it is on the
        right of the handle). Stays within its limits and leaves the list its minimum width."""
        start = self._drag_start
        if start is None:
            return
        lo, hi = self._panel_limits(key)
        if key == "sidebar_width":
            base_w, dx0 = self._sb_base
            want = base_w + dx - dx0
            if self.sidebar_collapsed():                # the rail: drag it wide enough and it expands again
                if want < px(SIDEBAR_EXPAND_AT):
                    return
                self.set_sidebar_collapsed(False, save=False)
                start = self._panel_px("sidebar_width")                    # ... to the width it had
                self._sb_base = (start, dx)
                dx = 0
            elif want < px(SIDEBAR_SNAP):                 # dragged narrower than the sidebar can be: snap to the rail
                self.set_sidebar_collapsed(True, save=False)
                self.settings.set("sidebar_width", self._drag_saved[1])     # the full width stays as it was
                self._sb_base = (px(SIDEBAR_RAIL), dx)
                return
            else:
                start, dx = base_w, dx - dx0
        if key == "sidebar_width" and not self.queue_panel.isVisibleTo(self.centralWidget()):
            other = 0                                   # Up next is hidden: it takes no room
        else:
            other = self._effective_widths()[1 if key == "sidebar_width" else 0]
        room = self._panel_room() - other
        target = min(hi, max(lo, min(start + sign * dx, room)))
        self.settings.set(key, int(round(target / theme.zoom())))
        self._fit_panels()

    def _end_panel_drag(self) -> None:
        self._drag_start = None
        key, was, was_collapsed = self._drag_saved
        if key is None or self.settings.get(key) != was or (
                key == "sidebar_width" and self.sidebar_collapsed() != was_collapsed):   # a plain click writes nothing
            self.settings.save()

    def reset_panel_width(self, key: str) -> None:
        if key == "sidebar_width" and self.sidebar_collapsed():
            self.set_sidebar_collapsed(False, save=False)     # double-click on the rail: expand it (default width)
        self.settings.set(key, DEFAULTS[key])
        self._fit_panels()
        self.settings.save()

    # ==== shell =================================================================================================
    def _build_shell(self) -> None:
        self._level_tip = None                      # a new shell has no tooltip yet
        old = self.centralWidget()
        sel = self.songs_pane.selected_tracks() if old is not None else []
        root = _Root()
        lay = QVBoxLayout(root)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        # window controls: with the custom frame (and offscreen, for screenshots / tests)
        buttons = self.frame is not None or (QGuiApplication.platformName() == "offscreen"
                                             and not self.settings.get("system_title_bar"))
        self.menubar = MenuBar(self._make_menus(), window_buttons=buttons)
        mbw = QWidget()
        ml = QHBoxLayout(mbw)
        ml.setContentsMargins(px(12), px(10), px(12), 0)
        ml.addWidget(self.menubar)
        lay.addWidget(mbw)
        lay.addSpacing(px(12))

        mid = QHBoxLayout()
        mid.setContentsMargins(px(16), 0, px(16), 0)
        mid.setSpacing(0)                                    # the gaps are the draggable handles
        self.sidebar = Sidebar()
        health_check_ui.attach_pill(self)                    # "Library · 3 to check" under the deck DB pill
        mid.addWidget(self.sidebar)
        self.handle_sidebar = PanelHandle(tr("Resize sidebar"))
        mid.addWidget(self.handle_sidebar)
        self.page = LibraryPage(self.effective_cols(), self.grid_mode)
        mid.addWidget(self.page, 1)
        self.handle_queue = PanelHandle(tr("Resize Up next"))
        mid.addWidget(self.handle_queue)
        self.queue_panel = QueuePanel()
        mid.addWidget(self.queue_panel)
        self.handle_sidebar.setAccessibleDescription(tr("Drag to resize the sidebar. Double-click to reset."))
        self.handle_queue.setAccessibleDescription(tr("Drag to resize Up next. Double-click to reset."))
        for key, h, sign in (("sidebar_width", self.handle_sidebar, 1), ("queue_width", self.handle_queue, -1)):
            h.started.connect(lambda k=key: self._begin_panel_drag(k))
            h.dragged.connect(lambda dx, k=key, sg=sign: self._drag_panel(k, sg, dx))
            h.finished.connect(self._end_panel_drag)
            h.reset.connect(lambda k=key: self.reset_panel_width(k))
        lay.addLayout(mid, 1)
        lay.addSpacing(px(16))

        self.transport = Transport()
        tw = QWidget()
        tl = QHBoxLayout(tw)
        tl.setContentsMargins(px(16), 0, px(16), px(16))
        tl.addWidget(self.transport)
        lay.addWidget(tw)
        self.setCentralWidget(root)
        self.toast = Toast(root)
        # an open panel (Export, Edit ...) keeps its buttons: the toast moves out of its way
        self.toast.avoid_fn = lambda: (self.overlay.panel_rect() if getattr(self, "overlay", None) is not None
                                       else None)
        self.toast.dismissed.connect(self._hide_toasts)

        # aliases used across the window (and by tests)
        pg, tp = self.page, self.transport
        self.search = pg.search_box.edit
        self.songs_pane = pg.songs.view
        self.album_pane = pg.album.songs.view
        self.grid = pg.grid
        self.banner = pg.banner
        self.play_btn, self.prev_btn, self.next_btn = tp.play_btn, tp.prev_btn, tp.next_btn
        self.shuffle_btn, self.repeat_btn = tp.shuffle_btn, tp.repeat_btn
        self.seek_slider, self.volume_slider = tp.seek_slider, tp.volume_slider
        self.pos_label, self.dur_label = tp.pos_label, tp.dur_label

        # wiring
        mb = self.menubar
        mb.zoom.set_pct(theme.zoom_pct())
        mb.zoom.step.connect(self.step_zoom)
        mb.min_btn.clicked.connect(self.showMinimized)
        mb.max_btn.clicked.connect(lambda: self.showNormal() if self.isMaximized() else self.showMaximized())
        mb.close_btn.clicked.connect(self.close)
        mb.mini_btn.clicked.connect(self.toggle_mini)
        tp.mini_btn.clicked.connect(self.toggle_mini)
        tp.settings_btn.clicked.connect(lambda: self.open_settings())
        mb.mini_btn.setAccessibleName(tr("Mini player"))
        tp.mini_btn.setAccessibleName(tr("Mini player"))
        tp.settings_btn.setAccessibleName(tr("Settings"))
        sb = self.sidebar
        sb.view_clicked.connect(self.set_view)
        sb.playlist_clicked.connect(self.open_playlist)
        sb.source_clicked.connect(self.open_source)
        sb.manage_sources_requested.connect(self.manage_sources)
        sb.toggle_requested.connect(self.toggle_sidebar)
        sb.set_rail(self.sidebar_collapsed())
        self.search.setText(self._q)
        self.search.textChanged.connect(self._search_changed)
        self.search.installEventFilter(self)
        pg.back_clicked.connect(self.back)
        pg.chip_closed.connect(self.clear_filter)
        pg.columns_clicked.connect(self._columns_menu)
        pg.grid_mode_changed.connect(self.set_grid_mode)
        pg.banner.button.clicked.connect(self._banner_action)
        pg.zero.clear_btn.clicked.connect(lambda: (self.search.clear(), self.search.setFocus()))
        pg.empty.add_btn.clicked.connect(lambda: self.add_folder())
        for view in (self.songs_pane, self.album_pane):
            view.tmodel.art_path = self.cache.art_path
            view.activated_row.connect(lambda r, v=view: self._play_from(v.tmodel.tracks, r))
            view.enqueue_requested.connect(self._enqueue)
            view.menu_requested.connect(lambda ts, r, gp, v=view: self._song_menu(v, ts, r, gp))
            view.remove_requested.connect(self.remove_from_library)
        pg.songs.header.sort_changed.connect(self._header_sort)
        self.grid.activated_card.connect(self._card_activated)
        self.grid.menu_card.connect(self._card_menu)
        pg.scope_changed.connect(self.set_source_view)
        pg.album_sort_clicked.connect(self._album_sort_menu)
        hero = pg.album.hero
        hero.play_btn.clicked.connect(lambda: self._play_album(False))
        hero.shuffle_btn.clicked.connect(lambda: self._play_album(True))
        hero.more_btn.clicked.connect(self._album_menu)
        tp.play_btn.clicked.connect(self.toggle_play)
        tp.prev_btn.clicked.connect(self.previous_track)
        tp.next_btn.clicked.connect(self.next_track)
        tp.shuffle_btn.clicked.connect(lambda: self.set_shuffle(tp.shuffle_btn.isChecked()))
        tp.repeat_btn.clicked.connect(self._cycle_repeat)
        tp.seek_slider.sliderReleased.connect(self._seek_released)
        tp.volume_slider.setValue(int(round(self.engine.volume * 100)))
        tp.volume_slider.valueChanged.connect(self._volume_changed)
        tp.device_btn.clicked.connect(lambda: self._device_menu())
        tp.queue_btn.setChecked(self.queue_open)
        tp.queue_btn.clicked.connect(lambda: self.set_queue_open(tp.queue_btn.isChecked()))
        self.queue_panel.clear_clicked.connect(self.clear_up_next)
        self.queue_panel.list.play_row.connect(self._play_up_next)
        self.queue_panel.list.remove_row.connect(self._remove_up_next)
        self.queue_panel.list.move_row.connect(self.move_up_next)
        self._sync_device_label()
        self._fit_queue()
        if old is not None:
            self._refresh_sidebar()
            self.refresh()
            self._update_transport()
            self._update_now_playing()
            self._refresh_queue()
            for t in sel:
                r = self.songs_pane.tmodel.row_of(t.id)
                if r >= 0:
                    self.songs_pane.selectionModel().select(self.songs_pane.tmodel.index(r),
                                                            self.songs_pane.selectionModel().SelectionFlag.Select)

    def _rebuild_shell(self) -> None:
        if self._drag_start is not None:
            self._end_panel_drag()                 # a border drag in progress belongs to the old widgets: keep its width
        sw = self._settings_win                    # Settings stays open across a theme / size / language change
        reopen = sw.panel.section if sw is not None and sw.isVisible() else None
        self.close_settings_window()               # saves its place; the new one is built in the new theme
        self.close_cd_import_window()              # (not while it rips) it is painted in the old theme
        self.close_convert_window()                # (not while it converts)
        self.close_overlay()                       # it belongs to the old widgets
        focus_search = self.search.hasFocus()
        theme.install(QApplication.instance())
        artwork_cache().clear_memory()
        self._build_shell()
        self._apply_window_size()
        # show and lay the new widgets out now (not at the next event loop turn)
        if self.isVisible():
            self.centralWidget().show()
        self.layout().activate()
        self.centralWidget().layout().activate()
        for _ in range(3):
            QApplication.sendPostedEvents(None, QEvent.Type.LayoutRequest)
        if focus_search:
            self.search.setFocus()
        if self.mini is not None:
            self._rebuild_mini()
        if reopen:
            self.open_settings(reopen)

    # ==== theme / display size / language ======================================================================
    def _busy_blocks_rebuild(self) -> bool:
        """The shell cannot be rebuilt while a panel with a running job is open (the Settings window is a
        window of its own, so the look can be changed meanwhile): say so and put the controls back."""
        ov = self.overlay
        if ov is None or not getattr(ov.panel, "busy", lambda: False)():
            return False
        self.show_toast(tr("Another task is still running. Wait for it or cancel it first."), 4000, dot="WARN")
        sp = self.settings_panel()
        if sp is not None:
            sp.show_section(sp.section)
        return True

    def set_theme(self, name: str) -> None:
        if self._busy_blocks_rebuild():
            return
        name = theme.apply(name)
        self.settings.set("theme", name)
        self.settings.save()
        if self.frame is not None:
            self.frame.set_dark(theme.is_dark())         # the thin native frame follows the theme
        self._rebuild_shell()

    def toggle_dark(self) -> None:
        self.set_theme("light" if theme.is_dark() else "dark")

    def set_zoom(self, pct: int) -> None:
        if self._busy_blocks_rebuild():
            return
        pct = theme.set_zoom(pct)
        self.settings.set("display_scale", pct)
        self.settings.save()
        self._rebuild_shell()

    def step_zoom(self, direction: int) -> None:
        self.set_zoom(theme.step_zoom(theme.zoom_pct(), direction))

    def set_language(self, code: str) -> None:
        if self._busy_blocks_rebuild():
            return
        i18n.set_language(code)
        i18n.apply_qt_translator()
        self.settings.set("language", i18n.language())
        self.settings.save()
        if self._devices:                                  # "System default" is a translated label
            self._devices[0] = (tr("System default"), None)
        self._rebuild_actions()                            # the menu items' texts
        self._rebuild_shell()
        self.tray.retranslate()                            # the tray menu is built once: new language, new texts

    # ==== library ===============================================================================================
    def deck_db_path(self) -> Path:
        if self._deck_db is not None:
            return self._deck_db
        custom = self.settings.get("deck_db_path")
        return Path(custom) if custom else paths.default_deck_db_path()

    def load_library(self, force: bool = False, background: bool = False) -> None:
        """Read moum deck's library and show it. `background` (the periodic refresh after deck changed): the
        read runs on a worker thread and the result is applied here when it is done (review A9: a large
        library froze the window every time moum deck wrote)."""
        if self._shutdown_done or self._closing:
            return                                   # a late timer / job signal must not reopen moum deck's DB
        rl = getattr(self, "deck_relink", None)
        if rl is not None and rl.running:
            return                                   # the relink is writing moum deck's DB: do not hold a connection to it
        path = self.deck_db_path()
        w = self._deck_watch
        if w is None or w.path != path:
            if w is not None:
                w.close()
            w = self._deck_watch = DeckChangeWatcher(path)
        if not force and not self._lib_stale and self.cache.status == lm.OK and not w.poll():
            return
        if self._lib_reading is not None:
            if background:
                return                           # a read is under way: its result is about to be shown
            self._lib_reading = None             # a forced read now: the running one's result is dropped
        w.arm()                                  # baseline before the read (see DeckChangeWatcher)
        if background:
            from ..library import skip_folders

            skip = () if self._skip_off else skip_folders.current()
            token = object()
            self._lib_reading = token

            def done(data):
                if self._lib_reading is not token:
                    return                       # a forced read came meanwhile (or the window is closing)
                self._lib_reading = None
                rl_now = getattr(self, "deck_relink", None)
                if (isinstance(data, Exception) or path != self.deck_db_path()
                        or (rl_now is not None and rl_now.running)):
                    self._lib_stale = True       # tried again on the next tick (a relink reloads by itself)
                    return
                self._show_library(data, w)

            self.run_job(lambda _rep, _cancelled: read_library(path, skip_names=skip), done)
            return
        data = read_library(path, skip_names=()) if self._skip_off else read_library(path)
        self._show_library(data, w)

    def _show_library(self, data, w) -> None:
        startup_log.mark("deck_db_read")
        self._last_read = datetime.datetime.now()
        # splash "Checking N files" (D11): the player's own values applied + the library cache built
        self._step(tr("Checking {n} files", n=f"{len(data.tracks):,}"), 0.55, data.status)
        self._lib_stale = data.status != lm.OK   # retry on the next poll
        if data.status != lm.OK:
            w.close()                            # do not hold a file we cannot read
        self._db_state, self._db_detail = data.status, data.message
        if data.status != lm.OK and self._deck_raw:
            self._show_db_state()                # keep what is shown; just say the refresh failed
            return
        self._deck_raw = list(data.tracks)
        self._deck_playlists = list(data.playlists)
        self._marks = None                       # cue points may have changed in moum deck too
        self._apply_library()
        self._step(tr("Loading artwork"), 0.8)
        self._show_db_state()
        self._refresh_sidebar()
        self.refresh()
        self._refresh_queue()
        self._update_now_playing()
        # a file in both moum deck's database and player.db is one song: count unique normalised paths
        self._notify_skipped(len({path_key(p) for p in data.hidden_paths} | self._own_hidden_keys))

    # ---- songs inside a skipped folder ("_original"): hidden, never deleted --------------------------------
    def _load_own_rows(self) -> list[LibRow]:
        """player.db `library` without the songs inside a skipped folder (they stay in the database, so
        nothing is lost if the setting changes). Counted in `_own_hidden`."""
        from ..library import skip_folders

        rows = self.pdb.library_rows()
        if self._skip_off:
            self._own_hidden = 0
            return rows
        keep = skip_folders.keep(rows, lambda r: r.path)
        self._own_hidden = len(rows) - len(keep)
        kept = {id(r) for r in keep}
        self._own_hidden_keys = {path_key(r.path) for r in rows if id(r) not in kept}
        return keep

    def _notify_skipped(self, n: int) -> None:
        """One-time (per count) toast: N songs left out because they sit in a skipped folder. The files stay;
        Undo shows them again until the app is restarted."""
        if n <= 0 or self._skip_off or self.settings.get("skip_hidden_notified") == n:
            return
        self.settings.set("skip_hidden_notified", n)
        self.settings.save()
        from ..library import skip_folders

        names = skip_folders.label(self.settings.get("skip_folder_names"))
        self.show_toast(trn("Left out of the library: {n} song in folders not to read ({names})",
                            "Left out of the library: {n} songs in folders not to read ({names})", n, names=names),
                        12000, actions=[("Undo", self.undo_skipped, True)], dot="ACC", kind="skipped")

    def undo_skipped(self) -> None:
        self._skip_off = True
        self._own_changed_all()
        self.show_toast(tr("Showing them again until moum player is restarted."), 6000, dot="ACC")

    def _own_changed_all(self) -> None:
        """Own rows + deck's read again (the skip list or its Undo changed)."""
        self._own_rows = self._load_own_rows()
        self._own_tracks = None
        self.load_library(force=True)

    # ---- the player's own songs (P2) + deck's songs = the library shown ------------------------------------
    def own_tracks(self) -> list[lm.Track]:
        """Track objects for the player's own songs (player.db `library`), built once per change."""
        if self._own_tracks is None:
            self._own_tracks = [lm.Track(
                id=OWN_ID_BASE + int(r.id), path=r.path, title=r.title, artist=r.artist, album=r.album, genre=r.genre,
                year=r.year, duration=r.duration, added_at=r.added_at, file_format=r.file_format,
                track_number=r.track_number, disc_number=r.disc_number, own=True, tag_album_artist=r.album_artist,
                album_artist=r.album_artist, missing=r.missing, bpm=r.bpm, key=r.musical_key,
                bpm_prov=r.bpm is not None, key_prov=bool(r.musical_key), label=r.label, tag_label=r.label,
                catalog_no=r.catalog_no, tag_catalog_no=r.catalog_no)
                for r in self._own_rows if r.id is not None]
        return self._own_tracks

    def _deck_with_moves(self) -> list[lm.Track]:
        """deck's songs; those whose file the player moved / converted (player.db `moves`, not yet relinked in
        moum deck's library) are shown at their new path, so edits and play counts - which moved with them -
        keep applying."""
        deck = self._deck_raw
        try:
            moves = self.pdb.pending_moves() if deck else []
        except Exception:  # noqa: BLE001
            moves = []
        if not moves:
            return deck
        new_of = {path_key(a): b for a, b in moves}
        out = []
        for t in deck:
            b = new_of.get(path_key(t.path))
            if b is not None:
                t = dataclasses.replace(t, path=b, file_format=os.path.splitext(b)[1].lstrip(".").lower())
            out.append(t)
        return out

    def _merged_tracks(self) -> list[lm.Track]:
        """deck's songs + the player's own, one row per file (normalised path): a file moum deck also
        has shows deck's row (with BPM / key) - where deck has not analysed it yet, the player's
        provisional BPM / key fill in. Only deck songs whose file name matches one of the player's
        are normalised, so a big deck library costs next to nothing."""
        own = self.own_tracks()
        deck = self._deck_with_moves()
        if not own:
            return list(deck)
        names = {os.path.basename(t.path).casefold() for t in own}
        own_by_key = {path_key(t.path): t for t in own}
        out, deck_keys = [], set()
        for t in deck:
            if t.path.replace("\\", "/").rsplit("/", 1)[-1].casefold() in names:
                k = path_key(t.path)
                deck_keys.add(k)
                o = own_by_key.get(k)
                if o is not None and ((not t.bpm and o.bpm) or (not t.key and o.key)
                                      or o.tag_label or o.tag_catalog_no):
                    t = dataclasses.replace(t)
                    if not t.bpm and o.bpm:
                        t.bpm, t.bpm_prov = o.bpm, True
                    if not t.key and o.key:
                        t.key, t.key_prov = o.key, True
                    # the file's label / catalog number tags (an older deck has no such columns; a newer deck's
                    # own value stays where the file tag is empty)
                    t.tag_label = t.label = o.tag_label or t.tag_label
                    t.tag_catalog_no = t.catalog_no = o.tag_catalog_no or t.tag_catalog_no
            out.append(t)
        return out + [t for t in own if path_key(t.path) not in deck_keys]

    def _apply_library(self) -> None:
        """Rebuild the shown library from deck's last read + the player's own songs + the overrides."""
        merged = self._merged_tracks()
        self._deck_tracks = merged
        self._keys = {}
        startup_log.mark("tracks_merged")
        visible, removed = overrides.apply(merged, self._ov, self._art_files)
        startup_log.mark("overrides_applied")
        self._removed_ids = {t.id for t in removed}
        self.cache.load(lm.LibraryData(status=self._db_state, message=self._db_detail, tracks=visible,
                                       playlists=self._deck_playlists, db_path=str(self.deck_db_path())))
        startup_log.mark("cache_built")
        startup_log.info(tracks=len(visible), deck_songs=len(self._deck_raw), own_songs=len(self._own_rows),
                         overrides=len(self._ov), playlists=len(self._deck_playlists),
                         deck_db_found=self._db_state != lm.MISSING, deck_db_status=self._db_state)

    def _own_changed(self) -> None:
        """player.db `library` changed (import, rescan, folder removed): show it."""
        self._own_rows = self._load_own_rows()
        self._own_tracks = None
        self._apply_library()
        self._refresh_sidebar()
        self.refresh()
        self._refresh_queue()
        self._update_now_playing()

    def _show_db_state(self) -> None:
        st = self._db_state
        if st == lm.OK:
            self.sidebar.db.set_state(tr("deck DB · connected"), "ACC", tr("BPM and Key come from moum deck. Read-only."))
            self.banner.hide()
        elif st == lm.LOCKED:
            self.sidebar.db.set_state(tr("deck DB · locked"), "LOCKED", tr("In use by moum deck. Showing last values."))
            self.banner.set_content(tr("moum deck is using its database right now. "
                                       "BPM and Key will refresh when it is free."), "LOCKED", tr("Retry"))
            self.banner.show()
        elif st == lm.MISSING:
            self.sidebar.db.set_state(tr("deck DB · not found"), "WARN", tr("Not found. Provisional BPM and key shown."))
            self.banner.set_content(tr("moum deck database not found. BPM and key shown fainter are moum player's "
                                       "provisional values until moum deck has analysed your library."), "WARN", tr("Locate…"))
            self.banner.show()
        else:
            self.sidebar.db.set_state(tr("deck DB · error"), "WARN",
                                      tr("The moum deck database could not be read: {detail}", detail=self._db_detail))
            self.banner.set_content(tr("The moum deck database could not be read: {detail}", detail=self._db_detail),
                                    "WARN", tr("Locate…"))
            self.banner.show()
        dim = st == lm.MISSING
        for v in (self.songs_pane, self.album_pane):
            if v.tmodel.dim != dim:
                v.tmodel.dim = dim
                v.viewport().update()

    def _banner_action(self) -> None:
        if self._db_state == lm.LOCKED:
            self.load_library(force=True)
        else:
            self.choose_library_file()

    def choose_library_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, tr("moum deck library"), str(paths.deck_app_data_dir()),
                                              "SQLite (*.db);;" + tr("All files") + " (*)")
        if path:
            self._deck_db = None
            self.settings.set("deck_db_path", path)
            self.settings.save()
            self.load_library(force=True)

    def playlists(self) -> list[lm.Playlist]:
        """deck's playlists in the order they were made (playlists.id), as the mock-up lists them;
        the deck reader itself keeps returning them by name."""
        return sorted(self.cache.playlists, key=lambda p: p.id)

    def album_sort(self) -> str:
        o = self.settings.get("album_sort")
        return o if o in ("new", "old", "az") else "new"

    def albums(self) -> list[lm.AlbumInfo]:
        """Albums in the order picked on the Albums page: by the date the album was added (its first
        song's added date; songs without one count by their library order) - newest or oldest first -
        or by name (the cache's natural order)."""
        albums = self.cache.albums()
        order = self.album_sort()
        if order == "az":
            return list(albums)

        def added(a: lm.AlbumInfo):
            dates = [t.added_at for t in a.tracks if t.added_at]
            return (min(dates) if dates else "", min((t.id for t in a.tracks), default=0))
        return sorted(albums, key=added, reverse=order == "new")

    def _album_sort_menu(self) -> None:
        from .library_page import ALBUM_SORTS
        m = PopupMenu("checks", self, width=200)
        cur = self.album_sort()
        for k, label in ALBUM_SORTS.items():
            a = add_action(m, tr(label), checkable=True, checked=k == cur)
            a.triggered.connect(lambda _on=False, k=k: self.set_album_sort(k))
        btn = self.page.album_sort_btn
        g = btn.mapToGlobal(QPoint(btn.width(), btn.height() + px(8)))
        m.adjustSize()
        m.popup_at(QPoint(g.x() - px(200), g.y()))
        self._open_popup = m

    def set_album_sort(self, order: str) -> None:
        if order in ("new", "old", "az") and order != self.album_sort():
            self.settings.set("album_sort", order)
            self.refresh()

    def source_counts(self) -> dict[str, int]:
        counts = {s.key: 0 for s in psrc.all_sources()}
        for t in self.cache.tracks:
            if t.source:
                counts[t.source] = counts.get(t.source, 0) + 1
        return counts

    def _apply_artist_grouping(self) -> bool:
        """Settings > Library > Group artists by / Artist name exceptions -> the cache (display only)."""
        s = self.settings
        return self.cache.set_artist_grouping(s.get("artist_grouping"), s.get("artist_dont_split"),
                                              s.get("artist_also_split"))

    def _refresh_sidebar(self) -> None:
        c = self.cache
        self.sidebar.set_counts({"songs": len(c.tracks), "albums": c.album_count(), "artists": c.artist_count(),
                                 "playlists": len(c.playlists)})
        self.sidebar.set_playlists([(p.id, p.name, len(c.playlist_tracks(p))) for p in self.playlists()])
        self.sidebar.set_sources_visible(bool(c.tracks))
        self.sidebar.set_playlists_visible(bool(self.settings.get("show_deck_playlists")))
        if self.sidebar.src_sig != self.sidebar.source_signature(psrc.visible_sources()):
            self.sidebar.set_sources(psrc.visible_sources())
        self.sidebar.set_source_counts(self.source_counts())
        self._show_db_state()
        self._select_sidebar()

    def _select_sidebar(self) -> None:
        f = self.filter
        pl = f[1] if f and f[0] == "pl" else None
        src = f[1] if f and f[0] == "src" else None
        self.sidebar.select(self.view, pl, src)

    # ==== navigation ===========================================================================================
    def set_view(self, name: str) -> None:
        """Songs / Albums / Artists / Playlists (sidebar, Ctrl 1-4): clears the filter and the
        search, like the mock-up."""
        if name not in VIEWS:
            name = "songs"
        self.view, self.filter = name, None
        self.settings.set("last_view", name)
        if self.search.text():
            self._clear_search_silently()
        self.refresh()

    def open_album(self, key: str) -> None:
        f = self.filter
        self._return = (self.view, f) if f and f[0] == "src" else None
        self.view, self.filter = "albums", ("album", key)
        self.refresh()
        self.songs_pane.clearSelection()

    def open_artist(self, name: str) -> None:
        self._return = None
        self.view, self.filter = "songs", ("artist", name)
        self.sort_key, self.sort_desc = "album", False
        self.refresh()

    def open_playlist(self, pid: int) -> None:
        self.view, self.filter = "playlists", ("pl", pid)
        self._clear_search_silently()
        self.refresh()

    def open_source(self, key: str) -> None:
        """SOURCES in the sidebar: the songs bought from there (player library)."""
        if not psrc.is_known(key):
            return
        self.view, self.filter = self._src_view, ("src", key)
        self._clear_search_silently()
        self.refresh()

    def set_source_view(self, view: str) -> None:
        """The Songs / Albums / Artists switch of a SOURCES page (kept when another source is opened)."""
        if view not in ("songs", "albums", "artists"):
            return
        self._src_view = view
        if self.filter and self.filter[0] == "src":
            self.view = view
            self.refresh()

    def back(self) -> None:
        if self.filter and self.filter[0] == "album":
            ret, self._return = self._return, None
            self.view, self.filter = ret if ret else ("albums", None)
            self.refresh()

    def clear_filter(self) -> None:
        self.filter = None
        self.refresh()

    def _clear_search_silently(self) -> None:
        self.search.blockSignals(True)
        self.search.clear()
        self.search.blockSignals(False)
        self.page.search_box.sync()              # textChanged was blocked: show the "Ctrl F" hint again, hide the x
        self._q = ""

    def _card_activated(self, card: Card) -> None:
        kind, val = card.payload
        if kind == "album":
            self.open_album(val)
        elif kind == "artist":
            self.open_artist(val)
        else:
            self.open_playlist(val)

    def set_grid_mode(self, mode: str) -> None:
        self.grid_mode = mode if mode in ("grid", "list") else "grid"
        self.settings.set("grid_mode", self.grid_mode)
        self.grid.set_mode(self.grid_mode)
        self.page.seg.set_current(self.grid_mode)

    def set_queue_open(self, on: bool) -> None:
        self.queue_open = bool(on)
        self.settings.set("queue_open", self.queue_open)
        self.transport.queue_btn.setChecked(self.queue_open)
        self._fit_queue()

    def toggle_queue(self) -> None:
        self.set_queue_open(not self.queue_open)

    def focus_search(self) -> None:
        self.search.setFocus()
        self.search.selectAll()

    def select_all(self) -> None:
        if self.page.page() == "songs":
            self.songs_pane.selectAll()
        elif self.page.page() == "album":
            self.album_pane.selectAll()

    def eventFilter(self, obj, e):
        """(Installed on the application.) Keyboard rules of the README:
        * a text field keeps Space / arrows / Enter for itself - the window's shortcuts (Space =
          play, ← → = seek) never fire while typing;
        * while the overlay (Edit properties) is open, its fields and buttons get every key that
          is not a Ctrl shortcut, and the shortcuts' slots do nothing (see _build_actions);
        * a lone Alt press opens the File menu (as F10 does); search: Esc clears, ↓ / Enter go to
          the list."""
        t = e.type()
        if t == QEvent.Type.ShortcutOverride:
            fw = QApplication.focusWidget()
            mods = e.modifiers() & ~Qt.KeyboardModifier.KeypadModifier
            if isinstance(fw, QLineEdit) and mods in (Qt.KeyboardModifier.NoModifier,
                                                      Qt.KeyboardModifier.ShiftModifier) and e.key() in _TEXT_KEYS:
                e.accept()
                return True
            ov = self.overlay
            if (ov is not None and fw is not None and fw.window() is self and ov.isAncestorOf(fw)
                    and not mods & Qt.KeyboardModifier.ControlModifier):
                e.accept()
                return True
        elif t == QEvent.Type.KeyPress:
            if e.key() == Qt.Key.Key_Alt and not e.isAutoRepeat():
                self._alt_tap = e.modifiers() in (Qt.KeyboardModifier.AltModifier, Qt.KeyboardModifier.NoModifier)
            elif not e.isAutoRepeat():
                self._alt_tap = False
            if (e.key() in (Qt.Key.Key_Up, Qt.Key.Key_Down) and isinstance(obj, _Button) and obj.window() is self
                    and obj is QApplication.focusWidget() and self.overlay is None
                    and e.modifiers() == Qt.KeyboardModifier.NoModifier):
                self.step_selection(-1 if e.key() == Qt.Key.Key_Up else 1)     # ↑ ↓ select, from anywhere
                return True
            if obj is getattr(self, "search", None):
                if e.key() == Qt.Key.Key_Escape:
                    self.search.clear()
                    self._current_list_view().setFocus()
                    return True
                if e.key() in (Qt.Key.Key_Down, Qt.Key.Key_Return, Qt.Key.Key_Enter):
                    v = self._current_list_view()
                    v.setFocus()
                    if not v.currentIndex().isValid() and v.model().rowCount():
                        v.setCurrentIndex(v.model().index(0, 0))
                    return True
        elif t == QEvent.Type.KeyRelease:
            if e.key() == Qt.Key.Key_Alt and self._alt_tap and not e.isAutoRepeat():
                self._alt_tap = False
                if self.isActiveWindow() and self.overlay is None and QApplication.activePopupWidget() is None:
                    QTimer.singleShot(0, lambda: self.open_menu_from_keyboard("File"))
        elif t == QEvent.Type.MouseButtonPress:
            self._alt_tap = False
        return super().eventFilter(obj, e)

    def open_menu_from_keyboard(self, name: str) -> None:
        if self.overlay is not None or QApplication.activePopupWidget() is not None:
            return
        self.menubar.open_menu(name)
        m = self.menubar.menus[name]
        first = next((a for a in m.actions() if not a.isSeparator() and a.isEnabled()), None)
        if first is not None:
            m.setActiveAction(first)

    def keyPressEvent(self, e):
        """Keys nobody else took (focus on a button, the sidebar, nothing): ↑ ↓ select in the
        list, Enter plays the selection, Esc clears the search."""
        if self.overlay is None and e.modifiers() & ~Qt.KeyboardModifier.KeypadModifier == Qt.KeyboardModifier.NoModifier:
            k = e.key()
            if k in (Qt.Key.Key_Up, Qt.Key.Key_Down):
                self.step_selection(-1 if k == Qt.Key.Key_Up else 1)
                return
            if k in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                self.play_selected()
                return
            if k == Qt.Key.Key_Escape and self.search.text():
                self.search.clear()
                return
        super().keyPressEvent(e)

    def _song_view(self):
        p = self.page.page()
        return self.album_pane if p == "album" else (self.songs_pane if p == "songs" else None)

    def step_selection(self, d: int) -> None:
        """↑ / ↓: select the previous / next song of the list (the first one if none)."""
        v = self._song_view()
        if v is None:
            g = self.grid if self.page.page() == "grid" else None
            if g is not None and g.model().rowCount():
                g.setFocus()
                cur = g.currentIndex().row()
                g.setCurrentIndex(g.model().index(max(0, min(g.model().rowCount() - 1, cur + d if cur >= 0 else 0)), 0))
            return
        n = v.tmodel.rowCount()
        if not n:
            return
        cur = v.currentIndex().row()
        row = 0 if cur < 0 else max(0, min(n - 1, cur + d))
        v.setFocus()
        v.setCurrentIndex(v.tmodel.index(row))
        v.scrollTo(v.tmodel.index(row))

    def play_selected(self) -> None:
        v = self._song_view()
        if v is not None and v.currentIndex().isValid():
            self._play_from(v.tmodel.tracks, v.currentIndex().row())

    def _current_list_view(self):
        p = self.page.page()
        return self.album_pane if p == "album" else (self.grid if p == "grid" else self.songs_pane)

    def _search_changed(self, text: str) -> None:
        self._q = text
        self._search_timer.start()

    # ==== the list ===============================================================================================
    def current_tracks(self) -> list[lm.Track]:
        """The songs of the current songs-like page (Songs, artist, playlist, album), filtered by
        the search and sorted (not for albums / playlists: fixed order) - the mock-up's list()."""
        c, f, q = self.cache, self.filter, self._q.strip()
        fixed = False
        if f is not None and f[0] == "artist":
            ar = c.artist_entry(f[1])
            own = ar.tracks if ar else []
            if q:
                own = c.search(q, within=own)
            return c.sort(own, self.sort_key, self.sort_desc)
        if f is None:
            base = None
        elif f[0] == "album":
            a = c.album_by_key(f[1])
            base, fixed = (list(a.tracks) if a else []), True
        elif f[0] == "src":
            base = [t for t in c.tracks if t.source == f[1]]
        else:
            p = c.playlist_by_id(f[1])
            base, fixed = (c.playlist_tracks(p) if p else []), True
        if base is None:
            if not q:
                return c.sorted_all(self.sort_key, self.sort_desc)
            tracks = c.search(q)
        else:
            tracks = c.search(q, within=base) if q else base
        return tracks if fixed else c.sort(tracks, self.sort_key, self.sort_desc)

    def _source_tracks(self) -> list[lm.Track] | None:
        """The songs of the SOURCES page shown (None: not on a source page)."""
        f = self.filter
        return [t for t in self.cache.tracks if t.source == f[1]] if f and f[0] == "src" else None

    def _artist_art(self, tracks: list[lm.Track]) -> str | None:
        """An artist's picture: the cover of their album with the most songs (songs on an album
        first, so a lone single does not stand for the artist)."""
        if not tracks:
            return None
        by_album: dict[str, list[lm.Track]] = {}
        for t in tracks:
            by_album.setdefault(album_key(t) if t.album else "", []).append(t)
        best = max(by_album.items(), key=lambda kv: (bool(kv[0]), len(kv[1])))[1]
        return self.cache.art_path(best[0])

    def _cards(self) -> list[Card]:
        c, q = self.cache, self._q.strip()
        keep = {t.id for t in c.search(q)} if q else None
        scope = self._source_tracks()
        in_scope = {t.id for t in scope} if scope is not None else None
        if in_scope is not None:
            keep = in_scope if keep is None else keep & in_scope
        cards: list[Card] = []
        if self.view == "albums":
            for a in self.albums():
                if keep is not None and not any(t.id in keep for t in a.tracks):
                    continue
                sub = " · ".join(x for x in (a.artist, str(a.year) if a.year else "") if x)
                cards.append(Card(a.name or tr("(No album)"), sub, plural(len(a.tracks), "song"), fmt_time(a.duration),
                                  a.name, c.art_path(a.tracks[0]) if a.tracks else None,
                                  payload=("album", album_key(a.tracks[0]) if a.tracks else "")))
        elif self.view == "artists":
            for ar in c.artists():
                if keep is not None and not any(t.id in keep for t in ar.tracks):
                    continue
                ts = ar.tracks if in_scope is None else [t for t in ar.tracks if t.id in in_scope]
                n_albums = ar.album_count if in_scope is None else len({k for k in map(album_key, ts) if k})
                # songs with no album are not an album: never "0 albums · 1 song", just "1 song"
                bits = [(f"{plural(n_albums, 'album')} · " if n_albums else "") + plural(len(ts), 'song')] if ts else []
                cards.append(Card(ar.name or tr("(Unknown artist)"), " · ".join(bits),
                                  ts[0].album if ts else "",
                                  fmt_time(sum(t.duration for t in ts)), ar.name,
                                  self._artist_art(ar.tracks),
                                  circle=True, payload=("artist", ar.name)))
        else:
            for p in self.playlists():
                ts = c.playlist_tracks(p)
                if keep is not None and not any(t.id in keep for t in ts):
                    continue
                cards.append(Card(p.name, f"{plural(len(ts), 'song')} · moum deck", tr("Read-only"),
                                  fmt_time(sum(t.duration for t in ts)), p.name, None, payload=("pl", p.id)))
        return cards

    def refresh(self) -> None:
        pg, c, f, q = self.page, self.cache, self.filter, self._q.strip()
        empty_lib = not c.tracks
        src = f is not None and f[0] == "src"
        group = (f is None and self.view in ("albums", "artists", "playlists")) or (
            src and self.view in ("albums", "artists"))
        pg.set_scope(self.view if src else None)
        pg.set_album_sort(self.album_sort() if group and self.view == "albums" and c.tracks else None)
        if f and f[0] == "album":
            a = c.album_by_key(f[1])
            if a is None:                                   # album gone after a reload
                self.view, self.filter = "albums", None
                return self.refresh()
            pg.set_header(tr("Albums"), plural(len(c.albums()), "album"), True, None, True, False)
        elif f and f[0] == "pl":
            p = c.playlist_by_id(f[1])
            if p is None:
                self.view, self.filter = "playlists", None
                return self.refresh()
            ts = c.playlist_tracks(p)
            pg.set_header(p.name, f"{plural(len(ts), 'song')} · {total_text(sum(t.duration for t in ts))}",
                          False, None, True, False)
        elif f and f[0] == "artist":
            ar = c.artist_entry(f[1])
            if ar is None:                                  # gone after a reload / a change of the grouping
                self.view, self.filter = "artists", None
                return self.refresh()
            ts = ar.tracks
            sub = f"{plural(len(ts), 'song')} · {total_text(sum(t.duration for t in ts))}" if ts else ""
            pg.set_header(ar.name or tr("(Unknown artist)"), sub, False, tr("Artist: {name}", name=ar.name), True,
                          False)
        elif f and f[0] == "src":
            ts = [t for t in c.tracks if t.source == f[1]]
            if self.view == "albums":
                sub = plural(len({album_key(t) for t in ts}), "album")
            elif self.view == "artists":
                sub = plural(len(c.group_artists(ts)), "artist")
            else:
                sub = f"{plural(len(ts), 'song')} · {total_text(sum(t.duration for t in ts))}"
            spent: dict[str, float] = {}                  # what the source's songs cost (per currency)
            for t in ts:
                if t.price is not None:
                    spent[t.currency or "JPY"] = spent.get(t.currency or "JPY", 0.0) + t.price
            if spent:
                sub += " · " + " + ".join(overrides.format_price(v, k) for k, v in sorted(spent.items()))
            grid = self.view in ("albums", "artists")
            pg.set_header(psrc.source_label(f[1]), sub, False, None, not grid, grid and bool(ts))
        elif self.view == "songs":
            n = len(c.tracks)
            sub = tr("{shown} of {total}", shown=f"{len(self.current_tracks()):,}", total=plural(n, "song")) if q else (
                f"{plural(n, 'song')} · {total_text(sum(t.duration for t in c.tracks))}" if n else plural(0, "song"))
            pg.set_header(tr("Songs"), sub, False, None, not empty_lib, False)
        else:
            n = {"albums": c.album_count(), "artists": c.artist_count(), "playlists": len(c.playlists)}[self.view]
            pg.set_header(VIEW_NAMES[self.view](), plural(n, self.view[:-1]), False, None, False, not empty_lib)

        if empty_lib:
            pg.show_page("empty")
            self._list_tracks = []
            self.songs_pane.tmodel.set_tracks([])
        elif group:
            cards = self._cards()
            if q and not cards:
                pg.zero.set_query(q)
                pg.show_page("zero")
            else:
                self.grid.cmodel.set_cards(cards)
                self.grid.set_mode(self.grid_mode)
                pg.show_page("grid")
        else:
            tracks = self.current_tracks()
            self._list_tracks = tracks
            if q and not tracks:
                pg.zero.set_query(q)
                pg.show_page("zero")
            elif f and f[0] == "album":
                a = c.album_by_key(f[1])
                self._fill_hero(a)
                self.album_pane.tmodel.set_tracks(tracks)
                pg.show_page("album")
            else:
                view = self.songs_pane
                view.tmodel.numbered = True
                view.set_tracks(tracks)
                hdr = pg.songs.header
                hdr.sortable = not (f and f[0] == "pl")
                hdr.set_sort(self.sort_key, self.sort_desc)
                pg.show_page("songs")
        self._select_sidebar()
        self._update_current_marker()

    def _fill_hero(self, a: lm.AlbumInfo) -> None:
        formats = {(t.file_format or Path(t.path).suffix.lstrip(".")).upper() for t in a.tracks}
        formats.discard("")
        srcs = {t.source for t in a.tracks}
        src = "" if srcs == {""} else (psrc.source_label(srcs.pop()) if len(srcs) == 1 else tr("Mixed"))   # M9
        kicker = tr("Album") + (" · " + src if src else "") + (
            " · " + (formats.pop() if len(formats) == 1 else tr("Mixed")) if formats else "")
        genres = [t.genre for t in a.tracks if t.genre]
        genre = max(set(genres), key=genres.count) if genres else ""
        labels = {t.label for t in a.tracks if t.label}
        cats = {t.catalog_no for t in a.tracks if t.catalog_no}
        lab = labels.pop() if len(labels) == 1 else ""
        cat = cats.pop() if len(cats) == 1 else ""
        discs = len({t.disc_number or 1 for t in a.tracks})
        meta = " · ".join(x for x in (str(a.year) if a.year else "", genre, lab, cat,
                                      trn("{n} disc", "{n} discs", discs) if discs >= 2 else "") if x)
        n = len(a.tracks)
        meta = (meta + " · " if meta else "") + f"{plural(n, 'song')}{tr(', ')}{tr('{n} min', n=round(a.duration / 60))}"
        self.page.album.hero.set_album(a.name or tr("(No album)"), a.artist, kicker, meta,
                                       self.cache.art_path(a.tracks[0]) if a.tracks else None)

    def _header_sort(self, key: str, desc: bool) -> None:
        self.sort_key, self.sort_desc = key, desc
        self.settings.set("sort_key", key)
        self.settings.set("sort_desc", desc)
        self.refresh()

    def _columns_menu(self) -> None:
        m = PopupMenu("checks", self, width=200)
        hidden = not self.settings.get("show_bpm_key")
        for k in OPTIONAL:
            off = hidden and k in ("bpm", "key")
            a = add_action(m, {"album": tr("Album"), "bpm": tr("BPM"), "key": tr("Key"), "src": tr("Source"), "added": tr("Added"),
                               "label": tr("Label"), "cat": tr("Catalog #"), "bought": tr("Purchased"),
                               "price": tr("Price")}[k],
                           checkable=True, checked=self.cols.get(k, False) and not off, enabled=not off,
                           tip=tr("Turned off in Settings › moum deck › Show BPM and key.") if off else "")
            a.toggled.connect(lambda on, k=k: self.set_column(k, on))
        btn = self.page.columns_btn
        g = btn.mapToGlobal(QPoint(btn.width(), btn.height() + px(8)))
        m.adjustSize()
        inner_w = px(200)
        m.popup_at(QPoint(g.x() - inner_w, g.y()))
        self._open_popup = m

    def set_column(self, key: str, on: bool) -> None:
        self.cols[key] = bool(on)
        self.settings.set("columns", dict(self.cols))
        self._apply_cols()

    def effective_cols(self) -> dict:
        """The Columns choice, without BPM / Key when Settings › moum deck › Show BPM and key is off."""
        c = dict(self.cols)
        if not self.settings.get("show_bpm_key"):
            c["bpm"] = c["key"] = False
        return c

    def _apply_cols(self) -> None:
        for v in (self.songs_pane, self.album_pane):
            v.set_cols(self.effective_cols())

    # ==== playback glue ==========================================================================================
    def _play_from(self, tracks: list[lm.Track], row: int) -> None:
        if not tracks or not 0 <= row < len(tracks):
            return
        self._resume = None
        self.engine.set_queue([queue_item(t) for t in tracks], row, play=True)
        if self._explicit:                                 # Up next survives a new list (mock-up)
            self.engine.enqueue(self._explicit, next_up=True)
        self._after_transport_change()

    def _play_album(self, shuffle: bool) -> None:
        f = self.filter
        if not f or f[0] != "album":
            return
        a = self.cache.album_by_key(f[1])
        if a is None or not a.tracks:
            return
        self.set_shuffle(shuffle)
        self._play_from(list(a.tracks), 0 if not shuffle else random.randrange(len(a.tracks)))

    def _album_menu(self) -> None:
        f = self.filter
        if f and f[0] == "album":
            btn = self.page.album.hero.more_btn
            self._album_menu_for(f[1], btn.mapToGlobal(QPoint(0, btn.height() + px(8))))

    def _album_menu_for(self, key: str, gpos: QPoint) -> None:
        """The album menu: the album page's … button and a right-click on an album card."""
        a = self.cache.album_by_key(key)
        if a is None or not a.tracks:
            return
        m = PopupMenu("context", self, width=210, bold_first=True)
        add_action(m, tr("Play"), lambda: (self.set_shuffle(False), self._play_from(list(a.tracks), 0)))
        add_action(m, tr("Play next"), lambda: self._enqueue(list(a.tracks), True))
        add_action(m, tr("Add to queue"), lambda: self._enqueue(list(a.tracks), False))
        m.addSeparator()
        add_action(m, tr("Edit album info…"), lambda: self.edit_album(key))
        add_action(m, tr("Change artwork…"), lambda: self.edit_album(key, pick_artwork=True))
        # one neutral label: whether the album has a cover would take reading the files, and a menu must not block
        add_action(m, tr("Find cover online…"), lambda: self.open_find_covers([key]))
        add_action(m, tr("Look up album info online…"), lambda: self.open_album_lookup([key]))
        m.addSeparator()
        add_action(m, tr("Show in folder"), lambda: self._reveal(a.tracks[0].path))
        m.popup_at(gpos)
        self._open_popup = m

    def _card_menu(self, card: Card, gpos: QPoint) -> None:
        """Right-click on a card of the Albums / Artists grid."""
        if self.overlay is not None:
            return
        kind, val = card.payload
        if kind == "album":
            self._album_menu_for(val, gpos)
        elif kind == "artist":
            ar = self.cache.artist_entry(val)
            ts = self.cache.sort(ar.tracks, "album", False) if ar else []
            if not ts:
                return
            m = PopupMenu("context", self, width=210, bold_first=True)
            add_action(m, tr("Play"), lambda: self._play_from(ts, 0))
            add_action(m, tr("Play next"), lambda: self._enqueue(ts, True))
            add_action(m, tr("Add to queue"), lambda: self._enqueue(ts, False))
            m.addSeparator()
            add_action(m, tr("Go to artist"), lambda: self.open_artist(val))
            m.popup_at(gpos)
            self._open_popup = m

    # ---- the song context menu (README "Context menu", width 210) ---------------------------------------------------
    def _song_menu(self, view, tracks: list[lm.Track], row: int, gpos: QPoint) -> None:
        t = tracks[0]
        m = PopupMenu("context", self, width=210, bold_first=True)
        add_action(m, tr("Play"), lambda: self._play_from(view.tmodel.tracks, row), key_text="Enter")
        add_action(m, tr("Play next"), lambda: self._enqueue(tracks, True))
        add_action(m, tr("Add to queue"), lambda: self._enqueue(tracks, False))
        m.addSeparator()
        add_action(m, tr("Go to album"), lambda: self.open_album(album_key(t)), enabled=bool(album_key(t)))
        add_action(m, tr("Go to artist"), lambda: self.open_artist(self.cache.artist_name_of(t)))
        m.addSeparator()
        one = len(tracks) == 1
        add_action(m, tr("Edit properties…"), lambda: self.edit_track(t) if one else self.edit_multi(tracks),
                   key_text="Ctrl I")
        if self.garbled_in(tracks):                   # only when there is something to repair
            add_action(m, tr("Fix garbled tags…"), lambda: self.open_fix_garbled(tracks))
        from ..library.tag_suggest import weak_fields
        if any(weak_fields(x) for x in tracks[:200]):   # only when some tag is missing
            add_action(m, tr("Complete missing tags…"), lambda: self.open_complete_tags(tracks))
        add_action(m, tr("Look up album info online…"), lambda: self.open_album_lookup(self.selected_album_keys(tracks)),
                   enabled=bool(self.selected_album_keys(tracks)))
        add_action(m, tr("Convert…"), lambda: self.open_convert(tracks))
        add_action(m, tr("Show in folder"), lambda: self._reveal(t.path))
        m.popup_at(gpos)
        self._open_popup = view._open_menu = m

    # ---- Up next (UI side, decision D4 b): explicit songs, kept right after the current one ---------------------
    def _remove_explicit_from_engine(self) -> None:
        q = self.engine.queue
        cur = q.current
        idx = sorted((i for i, it in enumerate(q.items) if any(it is e for e in self._explicit) and it is not cur),
                     reverse=True)
        for i in idx:
            self.engine.remove_from_queue(i)

    def _set_up_next(self, items: list[QueueItem]) -> None:
        """Make `items` the Up next list: they play right after the current song, in order."""
        self._remove_explicit_from_engine()
        self._explicit = list(items)
        if items:
            self.engine.enqueue(self._explicit, next_up=True)
            if self.engine.state == STOPPED and self.engine.queue.current_index is None:
                self.engine.queue.jump(0)
        self._refresh_queue()

    def _enqueue(self, tracks: list[lm.Track], next_up: bool) -> None:
        ids = {t.id for t in tracks}
        rest = [e for e in self._explicit if e.track_id not in ids]
        new = [queue_item(t) for t in tracks]
        self._set_up_next(new + rest if next_up else rest + new)

    def clear_up_next(self) -> None:
        self._set_up_next([])

    def move_up_next(self, src: int, dst: int) -> None:
        """Drag-and-drop in Up next (the mock-up: take the row out, put it in at the drop row)."""
        items = list(self._explicit)
        if not (0 <= src < len(items) and 0 <= dst < len(items)) or src == dst:
            return
        it = items.pop(src)
        items.insert(dst, it)
        self._set_up_next(items)

    def _remove_up_next(self, row: int) -> None:
        if 0 <= row < len(self._explicit):
            self._set_up_next(self._explicit[:row] + self._explicit[row + 1:])

    def _play_up_next(self, row: int) -> None:
        if not 0 <= row < len(self._explicit):
            return
        item = self._explicit[row]
        rest = self._explicit[:row] + self._explicit[row + 1:]
        q = self.engine.queue
        idx = next((i for i, it in enumerate(q.items) if it is item), None)
        if idx is None:
            return
        self._explicit = [item] + rest
        self.engine.play_index(idx)
        self._prune_explicit()
        self._set_up_next(rest)
        self._after_transport_change()

    def _prune_explicit(self) -> None:
        """Drop the Up next songs that are now playing or were passed."""
        cur = self.engine.queue.current
        for i, e in enumerate(self._explicit):
            if e is cur:
                self._explicit = self._explicit[i + 1:]
                return

    def _refresh_queue(self) -> None:
        rows = []
        for e in self._explicit:
            t = self.cache.by_id.get(e.track_id)
            rows.append({"title": t.display_title if t else e.title, "artist": t.artist if t else e.artist,
                         "time": fmt_time(e.duration),
                         "art_name": (t.album if t else e.album) or e.title,
                         "art_path": self.cache.art_path(t) if t else None, "item": e})
        self.queue_panel.set_rows(rows, sum(e.duration for e in self._explicit))
        # what plays after the added songs on its own (the rest of the list), shown apart from them
        mine = {id(e) for e in self._explicit}
        q = self.engine.queue
        rest = [it for it in q.upcoming() if id(it) not in mine] if q.repeat != "one" else []
        lines = []
        for it in rest[:self.queue_panel.AFTER_ROWS]:
            t = self.cache.by_id.get(it.track_id)
            title, artist = (t.display_title, t.artist) if t else (it.title, it.artist)
            lines.append(f"{title} · {artist}" if artist else title)
        self.queue_panel.set_after(lines, len(rest), sum(it.duration for it in rest))
        if not rows:
            wraps = q.repeat == "all" and q.current is not None and len(q.items) > 1
            self.queue_panel.empty.setText(
                tr("Nothing added yet. Right-click a song and choose Play next or Add to queue.") if rest else
                tr("Nothing added yet. The list starts over when this song ends.") if wraps else
                tr("The queue is empty. Right-click a song and choose Play next or Add to queue."))

    # ---- transport ------------------------------------------------------------------------------------------------
    def toggle_play(self) -> None:
        if self._resume is not None and self.engine.state == STOPPED:
            self._start_resumed()
            return
        self._resume = None
        self.engine.toggle()
        self._update_transport()

    def next_track(self) -> None:
        self._resume = None
        self.engine.next()
        self._after_transport_change()

    def previous_track(self) -> None:
        self._resume = None
        self.engine.previous()
        self._after_transport_change()

    def set_shuffle(self, on: bool) -> None:
        self.engine.set_shuffle(bool(on))
        self.settings.set("shuffle", bool(on))
        if self._explicit:                                   # keep Up next right after the current song
            self._set_up_next(list(self._explicit))
        self._refresh_queue()                                # "Then playing" follows the new order
        self._update_transport()

    def toggle_shuffle(self) -> None:
        self.set_shuffle(not self.engine.queue.shuffle)

    def set_repeat(self, mode: str) -> None:
        self.engine.set_repeat(mode)
        self.settings.set("repeat", self.engine.queue.repeat)
        self._refresh_queue()
        self._update_transport()

    def _cycle_repeat(self) -> None:
        self.set_repeat({"off": "all", "all": "one", "one": "off"}[self.engine.queue.repeat])

    def step_volume(self, delta: float) -> None:
        self.volume_slider.setValue(int(round(min(1.0, max(0.0, self.engine.volume + delta)) * 100)))

    def seek_by(self, sec: float) -> None:
        if self.engine.state != STOPPED:
            self.engine.seek(max(0.0, self.engine.position() + sec))

    def _volume_changed(self, v: int) -> None:
        self.engine.set_volume(v / 100)
        self.settings.set("volume", v / 100)
        for sl in (self.volume_slider, self.mini.volume_slider if self.mini is not None else None):
            if sl is not None and sl.value() != v:
                sl.blockSignals(True)
                sl.setValue(v)
                sl.blockSignals(False)

    def _seek_released(self, slider=None) -> None:
        sl = slider or self.seek_slider
        if self._resume is not None and self.engine.state == STOPPED:
            item, _pos = self._resume
            self._resume = (item, sl.value() / 1000 * (item.duration or 0))
            return
        dur = self.engine.duration()
        if dur:
            self.engine.seek(sl.value() / 1000 * dur)

    # ---- output device ----------------------------------------------------------------------------------------
    def _populate_devices(self) -> None:
        self._devices = [(tr("System default"), None)]
        saved = self.settings.get("output_device")
        chosen = None
        try:
            devices = self.device_lister()
        except Exception:  # noqa: BLE001
            devices = []
        for d in devices:
            if d.hostapi == "Windows WDM-KS":
                continue          # rejects callback streams on many drivers (seen in moum deck)
            self._devices.append((d.label, d.key))
            if saved and d.key == (saved.get("name"), saved.get("hostapi", "")):
                chosen = d.key
        self.engine.device = chosen

    def device_labels(self) -> list[str]:
        return [lbl for lbl, _k in self._devices]

    def current_device_label(self) -> str:
        return next((lbl for lbl, k in self._devices if k == self.engine.device), self._devices[0][0])

    def _sync_device_label(self) -> None:
        lbl = self.current_device_label()
        short = lbl if lbl == self._devices[0][0] else lbl.split(" (")[0]
        self.transport.set_device_text(short)
        self.transport.device_btn.setToolTip(tr("Output device: {name}", name=lbl))
        self.transport.device_btn.updateGeometry()

    def _device_menu(self, anchor=None) -> None:
        m = PopupMenu("bar", self, min_width=250)
        for lbl, key in self._devices:
            add_action(m, lbl, lambda _c=False, k=key: self.set_output_device(k), checkable=True,
                       checked=key == self.engine.device)
        m.adjustSize()
        if anchor is not None:                         # Settings › Playback: below the pill
            m.popup_at(anchor.mapToGlobal(QPoint(0, anchor.height() + px(8))))
        else:
            btn = self.transport.device_btn
            g = btn.mapToGlobal(QPoint(0, 0))
            m.popup_at(QPoint(g.x(), g.y() - (m.sizeHint().height() - px(m.shadow_m) * 2) - px(8)))
        self._open_popup = m

    def set_output_device(self, key) -> None:
        key = tuple(key) if key else None
        self.settings.set("output_device", {"name": key[0], "hostapi": key[1]} if key else None)
        self.settings.save()
        self._exclusive_note = ""
        self.engine.set_device(key)
        self._sync_device_label()
        sp = self.settings_panel()
        if sp is not None and sp.section == "playback":
            sp.show_section("playback")

    # ---- show in folder ------------------------------------------------------------------------------------------
    def _focus_tracks(self) -> list[lm.Track]:
        p = self.page.page() if getattr(self, "page", None) else ""
        if p == "songs":
            return self.songs_pane.selected_tracks()
        if p == "album":
            return self.album_pane.selected_tracks() or list(self.album_pane.tmodel.tracks[:1])
        return []

    def show_in_folder(self) -> None:
        ts = self._focus_tracks()
        if ts:
            self._reveal(ts[0].path)

    def _reveal(self, path: str) -> None:
        from ..platform.reveal import reveal

        if not reveal(path):
            self.show_toast(tr("The folder could not be opened: {path}", path=path))

    # ==== moum player library: Edit properties, Remove from library (player.db) =======================================
    def _selected_tracks(self) -> list[lm.Track]:
        p = self.page.page() if getattr(self, "page", None) else ""
        if p == "songs":
            return self.songs_pane.selected_tracks()
        if p == "album":
            return self.album_pane.selected_tracks()
        return []

    def _edit_target(self) -> tuple | None:
        """("track", Track) for one selected song; ("multi", [Track]) for several (P2: edited together);
        ("album", key) on an album page with nothing selected; else None."""
        ts = self._selected_tracks()
        if len(ts) == 1:
            return "track", ts[0]
        if len(ts) > 1:
            return "multi", ts
        f = self.filter
        if not ts and f and f[0] == "album" and self.page.page() == "album":
            return "album", f[1]
        return None

    def edit_properties(self) -> None:
        tgt = self._edit_target()
        if tgt is None:
            return
        kind, val = tgt
        if kind == "track":
            self.edit_track(val)
        elif kind == "multi":
            self.edit_multi(val)
        else:
            self.edit_album(val)

    def _key(self, t: lm.Track) -> str:
        k = self._keys.get(t.id)
        if k is None:
            k = self._keys[t.id] = path_key(t.path)
        return k

    def _deck_text(self, t: lm.Track) -> str:
        """BPM · KEY in Edit properties: moum deck's analysis, or the player's provisional values (said so)."""
        deck_ok = self._db_state != lm.MISSING
        bpm = t.bpm if t.bpm and (t.bpm_prov or deck_ok) else None
        key = t.key if t.key and (t.key_prov or deck_ok) else ""
        if not bpm and not key:
            return "—"
        text = " · ".join(x for x in (f"{bpm:.0f} BPM" if bpm else "", key) if x)
        return text + (" " + tr("(provisional)") if (bpm and t.bpm_prov) or (key and t.key_prov) else "")

    def _read_only_reason(self) -> str:
        if self.pdb.read_only:
            return tr("The moum player library was saved by a newer moum player. Changes cannot be saved.")
        return ""

    def edit_track(self, t: lm.Track) -> None:
        values = {"title": t.title, "artist": t.artist, "album_artist": t.album_artist or t.artist, "album": t.album,
                  "genre": t.genre, "track_no": t.track_number, "year": t.year, "source": t.source or None}
        values["disc_no"], values["disc_total"] = self._disc_values([t])[0]
        from ..library import mojibake

        garbled = {k: s for k, (_v, s) in mojibake.check(values).items()}
        values.update(self._purchase_values([t])[0])
        panel = EditPanel("track", mojibake.printable(t.display_title), values, str(Path(t.path)), self._deck_text(t),
                          t.album or t.display_title, self.cache.art_path(t), read_only_reason=self._read_only_reason(),
                          garbled=garbled)
        panel.fields["title"].setPlaceholderText(t.display_title)
        self._show_edit("track", [t], panel)

    @staticmethod
    def _disc_values(ts: list[lm.Track]) -> list[tuple]:
        """[(disc number, number of discs)] of each song as the Edit dialog shows it: the player's own values, and
        for the total the file's tag when the player has none (read on demand; skipped for a very large selection)."""
        from ..library import tag_writer as tw

        out = []
        for t in ts:
            total = t.disc_total or None
            if total is None and len(ts) <= 50 and tw.can_write(t.path):
                try:
                    total = tw.read_values(t.path).get("disc_total") or None
                except Exception:                                   # noqa: BLE001 - unreadable file: no total
                    total = None
            out.append((t.disc_number or None, total))
        return out

    @staticmethod
    def _purchase_values(ts: list[lm.Track]) -> tuple[dict, set]:
        """Label / Catalog # / Purchased / Price (+ currency) of the songs for the edit dialog: the shared
        value, or None and listed in `mixed` where they differ."""
        cur = {"label": [t.label for t in ts], "catalog_no": [t.catalog_no for t in ts],
               "purchase_date": [t.purchase_date for t in ts],
               "price": [overrides.format_price(t.price, t.currency) for t in ts],
               "currency": [t.currency or "JPY" for t in ts]}
        values, mixed = {}, set()
        for k, vs in cur.items():
            if len(set(vs)) == 1:
                values[k] = vs[0]
            else:
                values[k] = None
                mixed.add(k)
        return values, mixed

    def edit_multi(self, tracks: list[lm.Track]) -> None:
        """Edit properties with several songs selected (P2): Artist / Album artist / Album / Genre / Year /
        Source for all of them; a field the songs differ in shows "Mixed" and is left alone unless typed in.
        Change artwork… sets one cover for all of them."""
        ts = list(tracks)
        if len(ts) < 2:
            if ts:
                self.edit_track(ts[0])
            return
        cur = {"artist": [t.artist for t in ts], "album_artist": [t.album_artist or t.artist for t in ts],
               "album": [t.album for t in ts], "genre": [t.genre for t in ts], "year": [t.year for t in ts],
               "source": [t.source or None for t in ts]}
        discs = MainWindow._disc_values(ts)
        cur["disc_no"], cur["disc_total"] = [d[0] for d in discs], [d[1] for d in discs]
        values, mixed = {}, set()
        for k, vs in cur.items():
            if len(set(vs)) == 1:
                values[k] = vs[0]
            else:
                values[k] = None
                mixed.add(k)
        pv, pm = self._purchase_values(ts)
        values.update(pv)
        mixed |= pm
        folders = {str(Path(t.path).parent) for t in ts}
        try:
            folder = folders.pop() if len(folders) == 1 else os.path.commonpath(list(folders))
        except ValueError:                              # different drives
            folder = ""
        file_text = plural(len(ts), "file") + (f" · {folder}" if folder else "")
        panel = EditPanel("multi", plural(len(ts), "song"), values, file_text, art_name=values.get("album") or ts[0].album or ts[0].display_title,
                          art_path=self.cache.art_path(ts[0]), can_remove_art=any(t.art_file for t in ts),
                          read_only_reason=self._read_only_reason(), mixed=mixed)
        panel.change_artwork.connect(self._pick_artwork)
        panel.remove_artwork.connect(self._drop_artwork)
        self._show_edit("multi", ts, panel)

    # ---- garbled tags (P2) -------------------------------------------------------------------------------------
    def garbled_in(self, tracks) -> list[tuple]:
        """[(track, {field: (shown, suggested)})] for the songs whose text looks garbled."""
        from ..library import mojibake

        out = []
        for t in tracks:
            vals = {"title": t.title, "artist": t.artist, "album": t.album, "album_artist": t.album_artist,
                    "genre": t.genre}
            fx = mojibake.check(vals)
            if fx:
                out.append((t, fx))
        return out

    # ---- 整理・掃除: Merge artist names / Organise files (ui/tidy.py) -------------------------------------------------
    def open_merge_artists(self):
        from . import tidy

        return tidy.open_merge_artists(self)

    def open_organise(self):
        from . import tidy

        return tidy.open_organise(self)

    def open_tidy_remixes(self):
        from . import tidy

        return tidy.open_tidy_remixes(self)

    def open_write_tags(self):
        """Edit › Write tags to files… (ui/write_tags_panel.py)."""
        from .write_tags_panel import open_write_tags

        return open_write_tags(self)

    def open_undo_tags(self):
        """Edit › Undo tag writes… (ui/write_tags_panel.py)."""
        from .write_tags_panel import open_undo_tags

        return open_undo_tags(self)

    def open_duplicates(self, tracks=None):
        """Edit › Find duplicates… (ui/dupes_relink.py)."""
        from .dupes_relink import open_duplicates

        return open_duplicates(self, tracks)

    def open_relink(self):
        """Edit › Find missing files… (ui/dupes_relink.py)."""
        from .dupes_relink import open_relink

        return open_relink(self)

    def open_find_covers(self, keys=None):
        """Edit › Find missing covers… / the album menu's Find cover online… (ui/online_tools.py)."""
        from .online_tools import open_find_covers

        return open_find_covers(self, keys)

    def open_complete_tags(self, tracks=None):
        """Edit › Complete missing tags… / the song menu (ui/online_tools.py)."""
        from .online_tools import open_complete_tags

        return open_complete_tags(self, tracks)

    def selected_album_keys(self, tracks=None) -> list[str]:
        """The albums of the selected songs (or of `tracks`): what "Look up album info" works on."""
        from .online_tools import album_keys_of

        return album_keys_of(self, tracks if tracks is not None else self._selected_tracks())

    def open_album_lookup(self, keys=None):
        """Edit › Look up info of ... albums online… / the album and song menus / Settings › Online: compare an album
        with MusicBrainz and take over what you tick (ui/online_tools.py, ui/album_lookup_panel.py)."""
        from .online_tools import open_album_lookup

        return open_album_lookup(self, keys)

    def open_fix_garbled(self, tracks=None):
        """The song menu's / Settings › Library's "Fix garbled tags…": the suggested repairs, each with a
        tick; Fix stores the ticked ones in the moum player library (the files are not changed)."""
        from .bg_job import refuse_if_busy
        from .fix_panel import FixGarbledPanel

        if refuse_if_busy(self):
            return None
        found =self.garbled_in(tracks if tracks is not None else self.cache.tracks)
        back_to = self._settings_sec
        self.close_overlay()
        if self.overlay is not None:
            return None
        if not found:
            self.show_toast(tr("No garbled tags were found."), 5000, dot="ACC")
            if back_to:
                self.open_settings(back_to)
            return None
        panel = FixGarbledPanel(found, read_only_reason=self._read_only_reason())

        def closed():
            self.close_overlay()
            if back_to:
                self.open_settings(back_to)

        panel.closed.connect(closed)
        panel.apply_requested.connect(lambda picks: (self.apply_garbled_fixes(picks), closed()))
        self._open_overlay(panel, tr("Fix garbled tags"))
        panel.fix_btn.setFocus()
        return panel

    def apply_garbled_fixes(self, picks: list[tuple]) -> bool:
        """picks: [(track, {field: repaired value})] -> player overrides."""
        rows = []
        for t, fx in picks:
            form = {("track_no" if f == "track_number" else f): v for f, v in fx.items()}
            rows.append(overrides.override_for(t, self._ov.get(self._key(t)), form))
        try:
            self.pdb.save_overrides(rows)
        except PlayerDBError as exc:
            self.show_toast(tr("The changes could not be saved: {detail}", detail=str(exc)))
            return False
        for (t, _fx), o in zip(picks, rows):
            if o.is_empty():
                self._ov.pop(self._key(t), None)
            else:
                self._ov[self._key(t)] = o
        self._reapply([t for t, _fx in picks])
        self._refresh_sidebar()
        self.refresh()
        self._refresh_queue()
        self._update_now_playing()
        self.show_toast(trn("Repaired the tags of {n} song in moum player. The file is not changed.",
                            "Repaired the tags of {n} songs in moum player. The files are not changed.", len(picks)),
                        6000, dot="ACC")
        return True

    def edit_album(self, key: str, pick_artwork: bool = False) -> None:
        a = self.cache.album_by_key(key)
        if a is None or not a.tracks:
            return
        ts = list(a.tracks)
        aas = {t.album_artist for t in ts if t.album_artist}
        artists = {t.artist for t in ts if t.artist}
        album_artist = aas.pop() if len(aas) == 1 else (artists.pop() if len(artists) == 1 and not aas else "")
        genres = [t.genre for t in ts if t.genre]
        srcs = {t.source for t in ts}
        values = {"album": a.name, "album_artist": album_artist, "year": a.year,
                  "genre": max(set(genres), key=genres.count) if genres else "",
                  "source": srcs.pop() if len(srcs) == 1 and "" not in srcs else None}
        folders = {str(Path(t.path).parent) for t in ts}
        folder = folders.pop() if len(folders) == 1 else (os.path.commonpath(list(folders)) if folders else "")
        file_text = f"{plural(len(ts), 'file')}" + (f" · {folder}" if folder else "")
        from ..library import mojibake

        garbled = {k: s for k, (_v, s) in mojibake.check(values).items()}
        pv, pm = self._purchase_values(ts)
        values.update(pv)
        panel = EditPanel("album", a.name or tr("(No album)"), values, file_text, art_name=a.name,
                          art_path=self.cache.art_path(ts[0]), can_remove_art=any(t.art_file for t in ts),
                          read_only_reason=self._read_only_reason(), garbled=garbled, mixed=pm)
        panel.change_artwork.connect(self._pick_artwork)
        panel.remove_artwork.connect(self._drop_artwork)
        self._show_edit("album", ts, panel)
        if pick_artwork:
            QTimer.singleShot(0, self._pick_artwork)

    def _show_edit(self, kind: str, tracks: list[lm.Track], panel: EditPanel) -> None:
        from .bg_job import refuse_if_busy

        if refuse_if_busy(self):
            return
        self.close_overlay()
        self._edit = {"kind": kind, "tracks": tracks, "panel": panel, "art": None}
        panel.tags.setChecked(bool(self.settings.get("write_tags")))          # remembered; default on
        panel.add_source_cb = self.add_source if self.pdb.writable else None
        if not self.pdb.writable:
            panel.add_chip.setEnabled(False)
            panel.add_chip.setToolTip(self._read_only_reason())
        panel.tags.toggled.connect(lambda on: self.set_setting("write_tags", bool(on)))
        panel.save_requested.connect(self._edit_save)
        panel.cancel_requested.connect(self.close_overlay)
        self._open_overlay(panel, tr("Edit album") if kind == "album" else tr("Edit properties"))
        panel.first_field().setFocus(Qt.FocusReason.PopupFocusReason)
        panel.first_field().selectAll()

    def _open_overlay(self, panel, name: str, bg: str = "PAPER") -> None:
        self._focus_before = QApplication.focusWidget()
        self.overlay = Overlay(self.centralWidget(), panel, name, bg=bg)
        self.overlay.cancelled.connect(self.close_overlay)
        self.overlay.show()
        self.overlay.raise_()
        if self.toast.isVisible():
            self.toast._place()                       # out of the new panel's way
            self.toast.raise_()
        if self._settings_sec is not None:            # a panel opened from the Settings window: show it
            self.raise_()
            self.activateWindow()

    def close_overlay(self) -> None:
        ov = self.overlay
        if ov is not None and getattr(ov.panel, "busy", lambda: False)():
            ov.panel.cancel()                         # installing ffmpeg: Esc / outside = Cancel, first
            return
        self.overlay = None
        self._edit = None
        self._settings_sec = None
        if ov is not None:
            ov.hide()
            ov.deleteLater()
            fb = self._focus_before
            try:
                if fb is not None and fb.isVisible():
                    fb.setFocus()
            except RuntimeError:                      # deleted meanwhile (shell rebuilt)
                pass

    def _pick_artwork(self) -> None:
        ed = self._edit
        if ed is None or ed["kind"] not in ("album", "multi"):
            return
        path, _ = QFileDialog.getOpenFileName(self, tr("Change artwork"), str(Path(ed["tracks"][0].path).parent),
                                              tr("Images") + " (*.jpg *.jpeg *.png)")
        if path:
            self.set_pending_artwork(Path(path).read_bytes() if Path(path).is_file() else b"")

    def set_pending_artwork(self, data: bytes) -> bool:
        """Edit album: show `data` (JPEG / PNG bytes) as the new cover; stored on Save."""
        ed = self._edit
        if ed is None or ed["kind"] not in ("album", "multi"):
            return False
        img = QImage.fromData(data)
        if img.isNull():
            self.show_toast(tr("This file is not an image moum player can read (JPEG or PNG)."))
            return False
        ed["art"] = (data, img.width(), img.height())
        ed["panel"].art.set_image(img)
        ed["panel"].art_remove.setEnabled(True)
        return True

    def _drop_artwork(self) -> None:
        ed = self._edit
        if ed is None or ed["kind"] not in ("album", "multi"):
            return
        ed["art"] = "remove"
        panel = ed["panel"]
        panel.art.set_image(None)
        panel.art.set_art(panel.art.name, ed["tracks"][0].path)      # the file's own cover again
        panel.art_remove.setEnabled(False)

    def _edit_save(self, vals: dict, write_tags: bool) -> None:
        ed = self._edit
        if ed is None:
            return
        self._commit_edit(vals, write_tags)

    def _commit_edit(self, vals: dict, write_tags: bool) -> bool:
        ed = self._edit
        if ed is None:
            return False
        kind, tracks, panel, art = ed["kind"], ed["tracks"], ed["panel"], ed["art"]
        changed = panel.changed_fields(vals)
        art_id = None
        try:
            if isinstance(art, tuple):
                art_id = self.pdb.add_artwork(*art)
            rows = []
            for t in tracks:
                # several songs: only what was changed here (a "Mixed" field left empty stays as it is)
                form = {k: v for k, v in vals.items() if k in changed} if kind == "multi" else dict(vals)
                if kind == "album":                         # purchase details: only what was changed here
                    form = {k: v for k, v in form.items() if k not in PURCHASE_KEYS or k in changed}
                if "disc_total" in form and "disc_total" not in changed:
                    del form["disc_total"]                  # the file's total is shown, not the player's own value
                if form.get("album_artist") and form["album_artist"] == form.get("artist", t.artist):
                    form["album_artist"] = ""                 # same as the artist: not an override
                o = overrides.override_for(t, self._ov.get(self._key(t)), form)
                if art == "remove":
                    o.artwork_id = None
                elif art_id is not None:
                    o.artwork_id = art_id
                rows.append(o)
            self.pdb.save_overrides(rows)
        except PlayerDBError as exc:
            self.show_toast(tr("The changes could not be saved: {detail}", detail=str(exc)))
            return False
        for t, o in zip(tracks, rows):
            k = self._key(t)
            if o.is_empty():
                self._ov.pop(k, None)
            else:
                self._ov[k] = o
        if art_id is not None:
            self._art_files = self.pdb.artwork_files()
        self._reapply(tracks)
        items = self._edit_tag_items(kind, tracks, changed, art) if write_tags else []
        self.close_overlay()
        f = self.filter
        if kind == "album" and f and f[0] == "album":
            self.filter = ("album", album_key(tracks[0]))      # the album may have a new name
        self._refresh_sidebar()
        self.refresh()
        self._refresh_queue()
        self._update_now_playing()
        if items:
            self._write_edit_tags(items)
        return True

    def _write_edit_tags(self, items: list) -> object:
        """Write the Edit dialog's tags on a worker thread behind a progress panel (review A8 / B16: a whole
        album of FLAC files is copied while it is written, which froze the window). The library is already
        saved; the toast says how the files went. Returns the job (None when another task is running)."""
        from ..library import tag_writer as tw
        from .bg_job import run_in_overlay

        log = tw.log_path_for(self.pdb.path)

        def work(step, cancelled):
            res = tw.write_files(items, log, cancelled, step)
            self.request_deck_rescan(res.written)          # worker thread: deck_rescan has its own connection
            return res

        keys = {path_key(it[0]) for it in items}

        def done(res, cancelled):
            if isinstance(res, Exception):
                self.show_toast(tr("Saved to the moum player library, but the tags could not be written: {detail}",
                                   detail=str(res)), 6000, dot="WARN")
                self.tags_pending |= keys
                return
            done_keys = {path_key(p) for p in list(res.written) + list(res.unchanged)}
            self.tags_pending = (self.tags_pending | keys) - done_keys   # failed / stopped ones stay listed first
            for path, why in res.failed:
                logger.info("tag write failed for %s: %s", path, why)
            written, failed = len(res.written), len(res.failed)
            if cancelled and written + len(res.unchanged) + failed < len(items):
                self.show_toast(tr("Saved to the moum player library. Stopped: {i} of {n} files have the new tags, "
                                   "the rest were not changed.", i=written, n=len(items)), 6000, dot="WARN")
            elif failed:
                self.show_toast(tr("Saved to the moum player library, but the tags of {n} file(s) could not be "
                                   "written.", n=failed))
            elif written:
                self.show_toast(trn("Saved. The tags of {n} file were written.",
                                    "Saved. The tags of {n} files were written.", written), 5000, dot="ACC")

        job = run_in_overlay(self, tr("Write tags to files"), tr("Writing the tags into the files…"), work, done)
        if job is None:                                    # another task is running: the library is saved anyway
            self.tags_pending |= keys                      # Edit › Write tags to files… lists these first (E4)
            logger.warning("tags not written (another task was running), %d file(s): %s", len(items),
                           "; ".join(str(it[0]) for it in items))
            self.show_toast(tr("Saved to the moum player library. The tags were not written because another task "
                               "is running: use Edit › Write tags to files… later (these songs are listed first there)."), 8000, dot="WARN")
        return job

    def _edit_tag_items(self, kind: str, tracks, changed: set, art) -> list:
        """Edit properties / album: what the dialog changed (a single song: everything it shows), as
        tag_writer.write_files items [(path, values, cover)]."""
        from ..library import tag_writer as tw

        cover = art[0] if isinstance(art, tuple) else None
        items = []
        for t in tracks:
            if not tw.can_write(t.path):
                continue
            if kind == "track":
                scope = ("title", "artist", "album_artist", "album", "genre", "track_no", "year", "label", "catalog_no",
                         "disc_no") + (("disc_total",) if "disc_total" in changed else ())
            elif kind == "multi":
                scope = tuple(k for k in ("artist", "album_artist", "album", "genre", "year", "label", "catalog_no",
                                          "disc_no", "disc_total") if k in changed)
            else:
                scope = ("album", "album_artist", "genre", "year") + tuple(
                    k for k in ("label", "catalog_no") if k in changed)
            now = {"track_no": t.track_number, "disc_no": t.disc_number}
            # what the dialog shows; an emptied field deletes its tag only when it was emptied here
            vals = {}
            for k in scope:
                v = now[k] if k in now else getattr(t, k)
                if v not in ("", None) or k in changed:
                    vals[k] = v
            if kind == "track":
                vals.update({k: v for k, v in tw.values_from_track(t).items() if k in ("disc_no", "bpm", "key")})
            if tw.is_various(t.album_artist) and "album_artist" in vals:
                vals["compilation"] = True
            if vals or cover:
                items.append((t.path, vals, cover))
        return items

    def _deck_rescan_target(self):
        """(UI thread) where a rescan request goes: (deck db path, its change watcher or None), or None when no
        request may be written (the player is read-only, deck's library is missing)."""
        if self.pdb.read_only or self._db_state == lm.MISSING:
            return None
        db = self.deck_db_path()
        w = self._deck_watch
        return db, (w if w is not None and w.path == db else None)

    def _note_rescan_target(self) -> None:
        """(UI thread) keep a copy of the target for worker threads, so they never read this window's changing
        state themselves (review A20). Refreshed when a job starts and at every tick."""
        try:
            self._rescan_target = (self._deck_rescan_target(),)
        except Exception:  # noqa: BLE001
            self._rescan_target = None

    def request_deck_rescan(self, paths) -> int:
        """After tags were written into `paths`: ask moum deck (this PC's library) to re-read them. Only the files
        that are deck songs; nothing when the deck DB is missing or the player is read-only. Safe on a worker
        thread: it uses the target noted on the UI thread (library/deck_rescan.py opens its own connection; the
        watcher locks itself and a closed one simply moves nothing). Never raises."""
        try:
            paths = list(paths)
            if not paths:
                return 0
            from ..library import deck_rescan

            import threading

            # on the UI thread wait only briefly: a dropped request is picked up by deck's next Rescan anyway
            ui = threading.current_thread() is threading.main_thread()
            noted = None if ui else self._rescan_target
            target = noted[0] if noted is not None else self._deck_rescan_target()
            if target is None:
                return 0
            db, w = target
            # our own rescan_requests commit must not make the player re-read deck's whole library
            return deck_rescan.request_rescan(db, paths, 250 if ui else None, watcher=w)
        except Exception:
            logger.info("deck rescan request failed", exc_info=True)
            return 0

    def _reapply(self, tracks: list[lm.Track]) -> None:
        """Put the player's values on `tracks` again and refresh the visible list."""
        for t in tracks:
            overrides.apply_one(t, self._ov.get(self._key(t)), self._art_files)
        removed = self._removed_ids
        self.cache.update([t for t in self._deck_tracks if t.id not in removed], tracks)

    def tag_undo_plans(self, entries, keep_cover=()) -> dict:
        """Edit › Undo tag writes…: for each log entry (a file that is restored / about to be) what to set back in
        the player's own values - {path: library.tag_undo.LibraryUndo}. Reads only."""
        from ..library import tag_undo

        want = {self._key_of(e["path"]): e for e in entries}
        tracks = {k: t for t in self._deck_tracks if (k := self._key(t)) in want}
        rows = {r.key: r for r in self._own_rows if r.key in want}
        return {e["path"]: tag_undo.plan_one(e, tracks.get(k), self._ov.get(k), rows.get(k), self._art_files,
                                             e["path"] in keep_cover) for k, e in want.items()}

    @staticmethod
    def _key_of(path: str) -> str:
        return path_key(path)

    def apply_tag_undo(self, plans: dict) -> bool:
        """Save what `tag_undo_plans` worked out (UI thread: the only writer of player.db) and refresh the views."""
        todo = [p for p in plans.values() if p.changed]
        rows = [p.override for p in todo if p.override is not None]
        lib = {self._key_of(p.path): p.lib_values for p in todo if p.lib_values}
        if not rows and not lib:
            return True
        try:
            if rows:
                self.pdb.save_overrides(rows)
            if lib:
                self.pdb.set_library_values(lib)
        except PlayerDBError as exc:
            self.show_toast(tr("The changes could not be saved: {detail}", detail=str(exc)))
            return False
        for o in rows:
            k = self._key_of(o.path)
            if o.is_empty():
                self._ov.pop(k, None)
            else:
                self._ov[k] = o
        self._own_changed()
        return True

    def remove_from_library(self, tracks=None) -> None:
        """Edit › Remove from library (Del): hidden in moum player only - the files and moum deck's
        database are not touched. Undo in the toast (decision D13)."""
        if self.overlay is not None:
            return
        tracks = list(tracks) if tracks else self._selected_tracks()
        if not tracks:
            return
        if not self._set_removed(tracks, True):
            return
        self._refresh_sidebar()
        self.refresh()
        n = len(tracks)
        self.show_toast(trn("Removed {n} song from the library. The file and moum deck are not changed.",
                            "Removed {n} songs from the library. The files and moum deck are not changed.", n),
                        9000, actions=[("Undo", lambda ts=tracks: self.undo_remove(ts), True)], dot="ACC",
                        kind="removed")

    def undo_remove(self, tracks: list[lm.Track]) -> None:
        if self._set_removed(tracks, False):
            self._refresh_sidebar()
            self.refresh()

    def _set_removed(self, tracks: list[lm.Track], on: bool) -> bool:
        rows = []
        for t in tracks:
            o = (self._ov.get(self._key(t)) or Override(path=t.path)).copy()
            o.path, o.removed = t.path, on
            rows.append(o)
        try:
            self.pdb.save_overrides(rows)
        except PlayerDBError as exc:
            self.show_toast(tr("The changes could not be saved: {detail}", detail=str(exc)))
            return False
        for t, o in zip(tracks, rows):
            if o.is_empty():
                self._ov.pop(self._key(t), None)
            else:
                self._ov[self._key(t)] = o
        ids = {t.id for t in tracks}
        self._removed_ids = (self._removed_ids | ids) if on else (self._removed_ids - ids)
        self._reapply(tracks)
        return True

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
            from .bg_job import refuse_if_busy
            if refuse_if_busy(self):                  # before the dialog, not after
                return
            folder = QFileDialog.getExistingDirectory(self, tr("Add folder"), self._import_start_dir())
        if folder:
            self.settings.set("last_import_dir", str(Path(folder)))
            self.settings.save()
            self.start_import([str(Path(folder))])

    def add_files(self, files: list[str] | None = None) -> None:
        if files is None:
            from .bg_job import refuse_if_busy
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
            from .bg_job import refuse_if_busy
            if refuse_if_busy(self):
                return
            xml, _ =QFileDialog.getOpenFileName(self, tr("Import iTunes library"), self._import_start_dir(),
                                                 tr("iTunes / Music library") + " (*.xml);;" + tr("All files") + " (*)")
        if xml:
            self.start_import([], itunes_xml=xml)

    def open_cd_import(self, backend=None):
        """File › Import CD… (Ctrl Shift I), Settings › Library: the Import CD window - opened, or (when it is
        already open) brought to the front. `backend`: a fake drive layer (tests)."""
        from .cd_import_window import CdImportWindow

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
        from .convert_window import ConvertWindow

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
        from .bg_job import refuse_if_busy
        from .import_panel import ImportPanel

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
        from .import_panel import ImportPanel

        ov = self.overlay
        return ov.panel if ov is not None and isinstance(ov.panel, ImportPanel) else None

    def import_index_entries(self) -> list[tuple]:
        """What the library has (deck's songs and the player's own, also the removed ones) for the
        duplicate check - plain tuples, read by the import worker."""
        return [(t.path, t.title, t.artist, t.album, t.duration) for t in self._deck_tracks]

    def ffmpeg_available(self) -> bool:
        from ..audio.sources import find_ffmpeg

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
            self.pdb.save_overrides(ovs)
            for o in ovs:
                self._ov[path_key(o.path)] = o

    def import_finished(self, panel, res, link) -> None:
        """The import ran (or was cancelled): remember the music folders, deal with moum deck's answer,
        show the new songs."""
        from ..library import deck_link

        if self._closing:
            return
        if res.added and res.folders:
            kind = "copy" if panel.opts["mode"] == "copy" else "link"
            try:
                self.pdb.add_folders([(f, kind) for f in res.folders])
            except PlayerDBError:
                logger.info("music folders could not be stored", exc_info=True)
            if panel.opts["deck"] and self.settings.get("deck_register"):
                self.note_deck_registration(res.folders, link)
        self._own_changed()
        self._auto_analyze()

    def note_deck_registration(self, folders: list[str], link) -> None:
        """What moum deck answered to "add these folders" (import, Watch folders): kept for later when deck was
        busy or not found, forgotten when it took them."""
        from ..library import deck_link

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
        from ..library.itunes_xml import is_itunes_xml

        xml = next((p for p in paths_ if p.lower().endswith(".xml") and is_itunes_xml(p)), "")
        if xml:
            self.start_import([], itunes_xml=xml)
        else:
            self.start_import(paths_)

    def _show_drop_hint(self, on: bool) -> None:
        from .widgets import DropHint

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
        from ..library import deck_link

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
        from ..library import bpm_estimate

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
        from ..library import importer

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
        from ..library.deck_link import is_under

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
        from ..library.importer import TYPES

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
                self.pdb.record_play(cur.path)
            self._after_transport_change()
        elif kind == "state":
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

        if not exclusive_available():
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
            self.engine.set_exclusive(bool(value) and exclusive_available())     # reopens at the same position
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
            from ..library import skip_folders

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
        from ..library.deck_link import deck_folders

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
        from .bg_job import refuse_if_busy
        from .ffmpeg_panel import FfmpegPanel

        if refuse_if_busy(self):
            return
        item = self._unplayable_item if retry else None
        back_to = self._settings_sec
        self.close_overlay()
        if self.overlay is not None:
            return
        panel = FfmpegPanel(item.title if item is not None else "", installer=installer)

        def closed():
            self.close_overlay()
            if back_to and self.overlay is None:
                self.open_settings(back_to)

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
        from .export_panel import mounted_drives

        try:
            return mounted_drives()
        except Exception:  # noqa: BLE001
            return [{"id": "folder", "name": tr("Choose folder…"), "kind": "Folder", "fs": "", "cap": 0, "free": 0,
                     "last": ""}]

    def export_again_problem(self) -> str:
        """Why File › Export again… cannot repeat the last export now ("" = it can)."""
        from .export_panel import again_problem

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
        from .export_ctx import build_context
        from .bg_job import refuse_if_busy
        from .export_panel import ExportPanel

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
        from ..settings import clean_name_list
        from .artist_exceptions_panel import ArtistExceptionsPanel
        from .bg_job import refuse_if_busy

        if refuse_if_busy(self):
            return
        back_to = self._settings_sec
        self.close_overlay()
        if self.overlay is not None:
            return
        panel = ArtistExceptionsPanel(self.settings.get("artist_dont_split"), self.settings.get("artist_also_split"))

        def closed():
            self.close_overlay()
            if back_to:
                self.open_settings(back_to)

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
        from .bg_job import refuse_if_busy
        from .skip_folders_panel import SkipFoldersPanel

        if refuse_if_busy(self):
            return
        back_to = self._settings_sec
        self.close_overlay()
        if self.overlay is not None:
            return
        panel = SkipFoldersPanel(self.settings.get("skip_folder_names"))

        def closed():
            self.close_overlay()
            if back_to:
                self.open_settings(back_to)

        def saved(names: list):
            self.set_setting("skip_folder_names", names)          # applies at once: library read again
            closed()

        panel.closed.connect(closed)
        panel.saved.connect(saved)
        self._open_overlay(panel, tr("Folder names not to read"), bg="GROUND")
        panel.box.setFocus()

    def open_notices(self) -> None:
        """Help › Third-party notices, Settings › About › Third-party notices."""
        from .bg_job import refuse_if_busy
        from .notices_panel import NoticesPanel

        if refuse_if_busy(self):
            return
        back_to = self._settings_sec
        self.close_overlay()
        if self.overlay is not None:
            return
        panel = NoticesPanel()

        def closed():
            self.close_overlay()
            if back_to:
                self.open_settings(back_to)

        panel.closed.connect(closed)
        self._open_overlay(panel, tr("Third-party notices"), bg="GROUND")
        panel.done_btn.setFocus()

    def open_startup_log_folder(self) -> None:
        """Help › Open startup log folder (startup_log.jsonl: timings only, no paths or names)."""
        from ..platform.reveal import reveal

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

        from .mini_player import MiniPlayer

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
        from .bg_job import refuse_if_busy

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
        self.pdb.set_session({"current": cur.path if cur is not None else "", "position": f"{pos:.2f}",
                              "up_next": json.dumps([e.path for e in self._explicit], ensure_ascii=False)})

    # ==== shutdown =====================================================================================================
    def closeEvent(self, e) -> None:
        if (not self._quitting and not self._shutdown_done and self.settings.get("close_action") == "tray"
                and self.tray.active and not self._saving_session()):
            e.ignore()                                # the close button: keep playing in the tray
            self.hide_to_tray()
            return
        if self._shutdown_done:                       # a second close (tray Exit after the window was closed ...)
            super().closeEvent(e)
            return
        self._shutdown_done = True
        try:
            self._shutdown_steps()
        finally:
            from . import artwork_cache as _ac
            _ac.reset()                               # stop + wait for the cover loader threads, whatever failed above
        super().closeEvent(e)

    SHUTDOWN_WAIT = 600.0                             # seconds; past it the app closes anyway (and says so in the log)
    SESSION_END_WAIT = 5.0                            # while Windows logs off / shuts down: do not hold it up

    def wait_threads(self, threads, limit: float | None = None) -> bool:
        """Closing: wait for worker threads that change files (they stop between files after a cancel), with a
        note on screen, so their results are stored (review A10). The window cannot be used meanwhile (no new task
        can start); the note has a button to close without waiting. Only past `limit` (a few seconds while the OS
        logs off) or on that button does the app close without them, with a warning in the log. True when they all
        finished."""
        if limit is None:
            limit = self.SESSION_END_WAIT if self._saving_session() else self.SHUTDOWN_WAIT
        if not any(t.is_alive() for t in threads):
            return True
        start = time.monotonic()
        noted = False
        self._skip_wait = False
        locked = self._lock_for_wait()
        try:
            while any(t.is_alive() for t in threads):
                waited = time.monotonic() - start
                if not noted and waited > 0.3:
                    noted = True
                    self.show_toast(tr("Finishing the running task before moum player closes…"), 0,
                                    [(tr("Close now"), self._close_without_waiting, False)], dot="ACC")
                if self._skip_wait or waited > limit:
                    why = "the user chose to close now" if self._skip_wait else f"it did not finish within {limit:g} s"
                    logger.warning("closing: a task is still running (%s); its result is not stored", why)
                    return False
                for t in threads:
                    t.join(0.05)
                QApplication.processEvents()
            return True
        finally:
            for wdg in locked:
                wdg.setEnabled(True)
            if noted:
                self._hide_toasts()

    def _close_without_waiting(self) -> None:
        self._skip_wait = True

    def _lock_for_wait(self) -> list:
        """Everything but the toast is disabled while closing waits for a task: nothing new can be started."""
        locked = []
        root = self.centralWidget()
        widgets = [w for w in (root.findChildren(QWidget, options=Qt.FindChildOption.FindDirectChildrenOnly)
                               if root is not None else []) if w is not self.toast]
        if self.menuWidget() is not None and self.menuWidget() is not root:
            widgets.append(self.menuWidget())
        for wdg in widgets:
            if wdg.isEnabled():
                wdg.setEnabled(False)
                locked.append(wdg)
        return locked

    @staticmethod
    def _saving_session() -> bool:
        """The OS is logging off / shutting down: the window must close then, whatever the close setting says."""
        app = QGuiApplication.instance()
        return bool(app is not None and app.isSavingSession())

    # ---- tray (Settings > General > Close button) ---------------------------------------------------------------------
    def _about_to_quit(self) -> None:
        """The application ends (logoff, last window closed while hidden): the shutdown steps still run, once."""
        if not self._shutdown_done:
            self._shutdown_done = True
            try:
                self._shutdown_steps()
            except Exception:  # noqa: BLE001
                logger.warning("shutdown at quit failed", exc_info=True)

    def quit_app(self) -> None:
        """A real quit: File > Exit, the tray's Exit. Runs the shutdown steps (once) whatever the close setting is."""
        hidden = not self.isVisible() or self.tray.icon is not None
        self._quitting = True
        self.close()
        if hidden:                                    # nothing visible was closed, so Qt will not stop by itself
            from .tray import quit_application

            QTimer.singleShot(0, quit_application)

    def announce(self, text: str, timeout_ms: int = 7000, actions=(), dot: str = "WARN", kind: str = "") -> bool:
        """A toast - or, while moum player sits in the tray, a tray balloon (nobody sees a toast on a hidden
        window). True when it was a toast."""
        if self.tray.active and not self.is_window_shown():
            self.tray.icon.showMessage(tr("moum player"), text, icons.app_icon(), timeout_ms)
            return False
        self.show_toast(text, timeout_ms, actions, dot, kind)
        return True

    def is_window_shown(self) -> bool:
        mini = self.mini is not None and self.mini.isVisible()
        return mini or (self.isVisible() and not self.isMinimized())

    def hide_to_tray(self) -> None:
        """The window (or the mini player) goes to the tray; playback continues."""
        if self.isVisible():
            self._tray_max = bool(self.windowState() & (Qt.WindowState.WindowMaximized | Qt.WindowState.WindowFullScreen))
        if self.mini is not None and self.mini.isVisible():
            self._save_mini_pos()
            self.mini.hide()
        self.close_settings_window()
        self.hide()
        if not self.settings.get("tray_hint_shown"):
            self.settings.set("tray_hint_shown", True)
            self.settings.save()
            self.tray.balloon()

    def restore_from_tray(self) -> None:
        """Tray double click / "Show window": the window comes back as it was (maximized stays maximized)."""
        if self.mini is not None and self.mini.isVisible():
            self.show_full()
            return
        self._tray_max = None
        self.setWindowState(self.windowState() & ~Qt.WindowState.WindowMinimized)
        self.show()
        self.raise_()
        self.activateWindow()

    def start_in_tray(self) -> bool:
        """Started with --minimized (sign-in): stay in the tray when there is one. False: nothing was done."""
        if not self.tray.active:
            return False
        self._tray_max = bool(self.settings.get("start_maximized"))
        if self._tray_max:
            self.setWindowState(Qt.WindowState.WindowMaximized)      # comes back maximized
        return True

    def _shutdown_steps(self) -> None:
        from ..library import tag_writer as _tw
        if _tw._file_guard is not None and _tw._file_guard[0] == self.engine.hold_file:
            _tw.set_file_guard()
        if self.isVisible() and not self.isMinimized():
            self.settings.set("start_maximized", bool(self.isMaximized() or self.isFullScreen()))
        elif not self.isVisible() and self._tray_max is not None:
            self.settings.set("start_maximized", self._tray_max)    # it was hidden in the tray
        if self.tray is not None:
            self.tray.close()
        self.watch._timer.stop()
        if self.mini is not None:
            self._save_mini_pos()
            self.mini.close()
            self.mini.deleteLater()
            self.mini = None
        ov = self.overlay
        if ov is not None and getattr(ov.panel, "busy", lambda: False)():
            ov.panel.cancel()
            job = getattr(ov.panel, "job", None)
            if job is not None:                           # until it stops: files moved so far must reach player.db
                self.wait_threads([job.thread])
            QApplication.processEvents()                  # a stopped job's result (files moved so far) is stored
        self.close_settings_window()
        self.close_convert_window(wait=True)          # a running conversion is stopped and its result stored first
        self.close_cd_import_window(force=True)       # a running rip is stopped; the finished tracks are registered
        self._closing = True                          # results arriving from now on are not stored
        for job in list(self._jobs):
            job.cancel.set()
            job.thread.join(2)
        self.timer.stop()
        app = QApplication.instance()
        if app is not None:
            app.removeEventFilter(self)
        self.close_overlay()
        if self._deck_watch is not None:
            self._deck_watch.close()
        self.deck_relink.timer.stop()
        self.deck_relink.on_shutdown()                # moves still waiting for moum deck: quickly, never for long
        self._save_session()
        self.pdb.close()
        self.settings.save()
        if self.media_keys is not None:
            self.media_keys.stop()
        self.engine.close()

