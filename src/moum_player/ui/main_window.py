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

import datetime
import logging
import os
import random
import time
from pathlib import Path

from PySide6.QtCore import QEvent, QPoint, Qt, QTimer
from PySide6.QtGui import QAction, QGuiApplication, QImage, QKeySequence, QShortcut
from PySide6.QtWidgets import QApplication, QFileDialog, QHBoxLayout, QLineEdit, QMainWindow, QVBoxLayout, QWidget

from .. import ffmpeg_setup, paths
from ..audio.devices import list_output_devices
from ..audio.engine import PLAYING, STOPPED, PlayerEngine
from ..audio.queue import QueueItem
from ..library import models as lm
from ..library import overrides
from ..library.cache import SORT_KEYS, LibraryCache, album_key
from ..library.deck_reader import DeckChangeWatcher, read_library
from ..library.player_db import SOURCE_NAMES, LibRow, Override, PlayerDB, PlayerDBError, path_key
from ..settings import Settings
from . import i18n, icons, theme
from .artwork_cache import artwork_cache
from .edit_dialog import ConfirmPanel, EditPanel
from .grid import Card
from .i18n import tr, trn
from .library_page import LibraryPage
from .settings_panel import EXPORT_SOON, SettingsPanel
from .shell import MenuBar, QueuePanel, Sidebar, Transport
from .song_list import OPTIONAL, fmt_time
from .theme import px
from .widgets import Overlay, PopupMenu, Toast, _Button, add_action, painter

logger = logging.getLogger(__name__)

VIEWS = ("songs", "albums", "artists", "playlists")
NOT_YET = "Not available yet: this comes in a later stage of moum player."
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


def open_url(url: str) -> bool:
    """The browser (How to install ffmpeg). A module function so tests can replace it."""
    from PySide6.QtCore import QUrl
    from PySide6.QtGui import QDesktopServices

    return QDesktopServices.openUrl(QUrl(url))


def queue_item(t: lm.Track) -> QueueItem:
    return QueueItem(t.id, t.path, t.display_title, t.artist, t.album, t.duration)


def plural(n: int, word: str) -> str:
    return f"{n:,} {word}{'' if n == 1 else 's'}"


def total_text(sec: float) -> str:
    """Header totals: "4 h" from an hour on (as the mock-up), else "41 min"."""
    return f"{round(sec / 3600)} h" if sec >= 3600 else f"{round(sec / 60)} min"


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
        self._step("Opening library", 0.04)
        self.settings = settings
        self.engine = engine
        self.media_keys = media_keys
        self.device_lister = device_lister
        self.cache = LibraryCache()
        self._deck_db = Path(deck_db) if deck_db else None
        self._deck_watch: DeckChangeWatcher | None = None
        self._lib_stale = False
        self._db_state = lm.MISSING
        self._db_detail = ""
        self.view = settings.get("last_view") if settings.get("last_view") in VIEWS else "songs"
        self.filter: tuple | None = None          # ("album", key) | ("artist", name) | ("pl", id)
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
        self._own_rows: list[LibRow] = self.pdb.library_rows()   # the player's own songs (P2 import)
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
        self._settings_sec: str | None = None        # the Settings section while Settings is open
        ffmpeg_setup.set_custom_path(settings.get("ffmpeg_path") or None)
        self._prefetch_default = engine.prefetch_sec
        if not settings.get("gapless"):
            engine.prefetch_sec = 0.0                # the next song is opened only when this one ended: a gap
        self._step("Reading moum deck database", 0.15)
        theme.set_zoom(settings.get("display_scale"))
        theme.install(QApplication.instance())
        self.setWindowTitle("moum player")
        self.setWindowIcon(icons.app_icon())
        self.setAcceptDrops(True)                     # drop folders / files / an iTunes library XML to import
        self._build_actions()
        self._install_frame()
        self.engine.set_volume(settings.get("volume"))
        self.engine.set_shuffle(bool(settings.get("shuffle")))
        self.engine.set_repeat(settings.get("repeat"))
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
        A["add_folder"] = act("Add folder…", lambda: self.add_folder(), "Ctrl+O", "Ctrl O")
        A["add_files"] = act("Add files…", lambda: self.add_files())
        A["import_itunes"] = act("Import iTunes library…", lambda: self.import_itunes())
        A["import"] = act("Import from moum deck…", enabled=False, tip=tr(IMPORT_DECK_LATER))
        A["export"] = act("Export library…", self.open_export, "Ctrl+E", "Ctrl E")
        A["export_again"] = act("Export again to MOUM_USB", enabled=False, tip=tr(EXPORT_SOON))
        A["show_in_folder"] = act("Show in folder", self.show_in_folder)
        A["settings"] = act("Settings…", lambda: self.open_settings(), "Ctrl+,", "Ctrl ,")
        A["exit"] = act("Exit", self.close, key="Alt F4")
        A["edit"] = act("Edit properties…", self.edit_properties, "Ctrl+I", "Ctrl I")
        A["find"] = act("Find", self.focus_search, "Ctrl+F", "Ctrl F")
        A["select_all"] = act("Select all", self.select_all, "Ctrl+A", "Ctrl A")
        A["copy"] = act("Copy", self.copy_selection, "Ctrl+C", "Ctrl C")
        # Del itself is handled by the song lists (a window-wide Del would eat it in text fields)
        A["remove"] = act("Remove from library", lambda: self.remove_from_library(), key="Del")
        for i, v in enumerate(VIEWS, 1):
            A["view_" + v] = act(v.title(), lambda _c=False, v=v: self.set_view(v), f"Ctrl+{i}", f"Ctrl {i}",
                                 checkable=True)
        A["show_queue"] = act("Show queue", self.toggle_queue, "Ctrl+Q", "Ctrl Q", checkable=True)
        A["dark"] = act("Dark mode", self.toggle_dark, "Ctrl+D", "Ctrl D", checkable=True)
        A["zoom_in"] = act("Zoom in", lambda: self.step_zoom(1), "Ctrl++|Ctrl+=|Ctrl+;", "Ctrl +")
        A["zoom_out"] = act("Zoom out", lambda: self.step_zoom(-1), "Ctrl+-", "Ctrl −")
        A["zoom_reset"] = act("Actual size", lambda: self.step_zoom(0), "Ctrl+0", "Ctrl 0", checkable=True)
        A["mini"] = act("Mini player", self.toggle_mini, "Ctrl+M", "Ctrl M", checkable=True)
        A["play"] = act("Play", self.toggle_play, "Space", "Space")
        A["next"] = act("Next", self.next_track, "Ctrl+Right", "Ctrl →")
        A["prev"] = act("Previous", self.previous_track, "Ctrl+Left", "Ctrl ←")
        A["shuffle"] = act("Shuffle", self.toggle_shuffle, "Ctrl+S", "Ctrl S", checkable=True)
        for mode in ("off", "all", "one"):
            A["repeat_" + mode] = act(f"Repeat {mode}", lambda _c=False, m=mode: self.set_repeat(m), checkable=True)
        A["vol_up"] = act("Volume up", lambda: self.step_volume(0.1), "Ctrl+Up", "Ctrl ↑")
        A["vol_down"] = act("Volume down", lambda: self.step_volume(-0.1), "Ctrl+Down", "Ctrl ↓")
        A["keys"] = act("Keyboard shortcuts", lambda: self.open_settings("keys"), "F1", "F1")
        A["notices"] = act("Third-party notices", self.open_notices)
        A["about"] = act("About moum player", lambda: self.open_settings("about"))
        A["refresh"] = act("Refresh library", lambda: self.load_library(force=True), "Ctrl+R")
        # keyboard only (README "Keyboard"): ← → seek 5 s; text fields keep their arrows (eventFilter)
        A["seek_back"] = act("Seek back", lambda: self.seek_by(-SEEK_STEP), "Left")
        A["seek_fwd"] = act("Seek forward", lambda: self.seek_by(SEEK_STEP), "Right")
        # menu bar from the keyboard: Alt + the first letter, F10 (or a lone Alt) opens File
        self._menu_keys = []
        for name in ("File", "Edit", "View", "Controls", "Help"):
            sc = QShortcut(QKeySequence("Alt+" + name[0]), self)
            sc.activated.connect(lambda n=name: self.open_menu_from_keyboard(n))
            self._menu_keys.append(sc)
        sc = QShortcut(QKeySequence("F10"), self)
        sc.activated.connect(lambda: self.open_menu_from_keyboard("File"))
        self._menu_keys.append(sc)

    MENUS = (
        ("File", ("add_folder", "add_files", "import_itunes", "import", "-", "export", "export_again", "-", "show_in_folder", "-", "settings", "-",
                  "exit")),
        ("Edit", ("edit", "find", "-", "select_all", "copy", "-", "remove")),
        ("View", ("view_songs", "view_albums", "view_artists", "view_playlists", "-", "show_queue", "dark", "-",
                  "zoom_in", "zoom_out", "zoom_reset", "-", "mini")),
        ("Controls", ("play", "next", "prev", "-", "shuffle", "repeat_off", "repeat_all", "repeat_one", "-",
                      "vol_up", "vol_down")),
        ("Help", ("keys", "notices", "-", "about")),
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
        for v in VIEWS:
            A["view_" + v].setChecked(self.view == v and self.filter is None)
        A["show_queue"].setChecked(self.queue_open)
        A["dark"].setChecked(theme.is_dark())
        A["zoom_reset"].setChecked(theme.zoom_pct() == 100)
        A["play"].setText(("Pause" if self.engine.state == PLAYING else "Play") + "\tSpace")
        A["shuffle"].setChecked(self.engine.queue.shuffle)
        for mode in ("off", "all", "one"):
            A["repeat_" + mode].setChecked(self.engine.queue.repeat == mode)
        A["show_in_folder"].setEnabled(bool(self._focus_tracks()))
        A["edit"].setEnabled(self._edit_target() is not None)
        A["add_folder"].setEnabled(self.pdb.writable)
        A["add_files"].setEnabled(self.pdb.writable)
        A["import_itunes"].setEnabled(self.pdb.writable)
        A["remove"].setEnabled(bool(self._selected_tracks()))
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
        self.setWindowFlag(Qt.WindowType.FramelessWindowHint, True)

    def showEvent(self, e):
        super().showEvent(e)
        f = self.frame
        if f is not None and not f.installed and not getattr(self, "_frame_failed", False):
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
            qp.setVisible(self.queue_open and self.width() >= QUEUE_MIN_WINDOW)

    # ==== shell =================================================================================================
    def _build_shell(self) -> None:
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
        mid.setSpacing(px(16))
        self.sidebar = Sidebar()
        mid.addWidget(self.sidebar)
        self.page = LibraryPage(self.effective_cols(), self.grid_mode)
        mid.addWidget(self.page, 1)
        self.queue_panel = QueuePanel()
        mid.addWidget(self.queue_panel)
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
        mb.mini_btn.setAccessibleName("Mini player")
        tp.mini_btn.setAccessibleName("Mini player")
        tp.settings_btn.setAccessibleName("Settings")
        sb = self.sidebar
        sb.view_clicked.connect(self.set_view)
        sb.playlist_clicked.connect(self.open_playlist)
        sb.source_clicked.connect(self.open_source)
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
        reopen = self._settings_sec                # Settings stays open across a theme / size / language change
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
    def set_theme(self, name: str) -> None:
        name = theme.apply(name)
        self.settings.set("theme", name)
        self.settings.save()
        self._rebuild_shell()

    def toggle_dark(self) -> None:
        self.set_theme("light" if theme.is_dark() else "dark")

    def set_zoom(self, pct: int) -> None:
        pct = theme.set_zoom(pct)
        self.settings.set("display_scale", pct)
        self.settings.save()
        self._rebuild_shell()

    def step_zoom(self, direction: int) -> None:
        self.set_zoom(theme.step_zoom(theme.zoom_pct(), direction))

    def set_language(self, code: str) -> None:
        i18n.set_language(code)
        self.settings.set("language", i18n.language())
        self.settings.save()
        self._rebuild_shell()

    # ==== library ===============================================================================================
    def deck_db_path(self) -> Path:
        if self._deck_db is not None:
            return self._deck_db
        custom = self.settings.get("deck_db_path")
        return Path(custom) if custom else paths.default_deck_db_path()

    def load_library(self, force: bool = False) -> None:
        path = self.deck_db_path()
        w = self._deck_watch
        if w is None or w.path != path:
            if w is not None:
                w.close()
            w = self._deck_watch = DeckChangeWatcher(path)
        if not force and not self._lib_stale and self.cache.status == lm.OK and not w.poll():
            return
        w.arm()                                  # baseline before the read (see DeckChangeWatcher)
        data = read_library(path)
        self._last_read = datetime.datetime.now()
        # splash "Checking N files" (D11): the player's own values applied + the library cache built
        self._step(f"Checking {len(data.tracks):,} files", 0.55, data.status)
        self._lib_stale = data.status != lm.OK   # retry on the next poll
        if data.status != lm.OK:
            w.close()                            # do not hold a file we cannot read
        self._db_state, self._db_detail = data.status, data.message
        if data.status != lm.OK and self._deck_raw:
            self._show_db_state()                # keep what is shown; just say the refresh failed
            return
        self._deck_raw = list(data.tracks)
        self._deck_playlists = list(data.playlists)
        self._apply_library()
        self._step("Loading artwork", 0.8)
        self._show_db_state()
        self._refresh_sidebar()
        self.refresh()
        self._refresh_queue()
        self._update_now_playing()

    # ---- the player's own songs (P2) + deck's songs = the library shown ------------------------------------
    def own_tracks(self) -> list[lm.Track]:
        """Track objects for the player's own songs (player.db `library`), built once per change."""
        if self._own_tracks is None:
            self._own_tracks = [lm.Track(
                id=OWN_ID_BASE + int(r.id), path=r.path, title=r.title, artist=r.artist, album=r.album, genre=r.genre,
                year=r.year, duration=r.duration, added_at=r.added_at, file_format=r.file_format,
                track_number=r.track_number, disc_number=r.disc_number, own=True, tag_album_artist=r.album_artist,
                album_artist=r.album_artist, missing=r.missing) for r in self._own_rows if r.id is not None]
        return self._own_tracks

    def _merged_tracks(self) -> list[lm.Track]:
        """deck's songs + the player's own, one row per file (normalised path): a file moum deck also
        has shows deck's row (with BPM / key). Only deck songs whose file name matches one of the
        player's are normalised, so a big deck library costs next to nothing."""
        own = self.own_tracks()
        deck = self._deck_raw
        if not own:
            return list(deck)
        names = {os.path.basename(t.path).casefold() for t in own}
        deck_keys = {path_key(t.path) for t in deck
                     if t.path.replace("\\", "/").rsplit("/", 1)[-1].casefold() in names}
        return list(deck) + [t for t in own if path_key(t.path) not in deck_keys]

    def _apply_library(self) -> None:
        """Rebuild the shown library from deck's last read + the player's own songs + the overrides."""
        merged = self._merged_tracks()
        self._deck_tracks = merged
        self._keys = {}
        visible, removed = overrides.apply(merged, self._ov, self._art_files)
        self._removed_ids = {t.id for t in removed}
        self.cache.load(lm.LibraryData(status=self._db_state, message=self._db_detail, tracks=visible,
                                       playlists=self._deck_playlists, db_path=str(self.deck_db_path())))

    def _own_changed(self) -> None:
        """player.db `library` changed (import, rescan, folder removed): show it."""
        self._own_rows = self.pdb.library_rows()
        self._own_tracks = None
        self._apply_library()
        self._refresh_sidebar()
        self.refresh()
        self._refresh_queue()
        self._update_now_playing()

    def _show_db_state(self) -> None:
        st = self._db_state
        if st == lm.OK:
            self.sidebar.db.set_state("deck DB · connected", "ACC", tr("BPM and Key come from moum deck. Read-only."))
            self.banner.hide()
        elif st == lm.LOCKED:
            self.sidebar.db.set_state("deck DB · locked", "LOCKED", tr("In use by moum deck. Showing last values."))
            self.banner.set_content(tr("moum deck is using its database right now. "
                                       "BPM and Key will refresh when it is free."), "LOCKED", "Retry")
            self.banner.show()
        elif st == lm.MISSING:
            self.sidebar.db.set_state("deck DB · not found", "WARN", tr("Not found. BPM and Key hidden."))
            self.banner.set_content(tr("moum deck database not found. BPM and Key are hidden until moum deck "
                                       "has analysed your library."), "WARN", "Locate…")
            self.banner.show()
        else:
            self.sidebar.db.set_state("deck DB · error", "WARN",
                                      tr("The moum deck database could not be read: {detail}", detail=self._db_detail))
            self.banner.set_content(tr("The moum deck database could not be read: {detail}", detail=self._db_detail),
                                    "WARN", "Locate…")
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
        path, _ = QFileDialog.getOpenFileName(self, "moum deck library", str(paths.deck_app_data_dir()),
                                              "SQLite (*.db);;All files (*)")
        if path:
            self._deck_db = None
            self.settings.set("deck_db_path", path)
            self.settings.save()
            self.load_library(force=True)

    def playlists(self) -> list[lm.Playlist]:
        """deck's playlists in the order they were made (playlists.id), as the mock-up lists them;
        the deck reader itself keeps returning them by name."""
        return sorted(self.cache.playlists, key=lambda p: p.id)

    def albums(self) -> list[lm.AlbumInfo]:
        """Albums in the order they came into the library (lowest track id first), as the mock-up."""
        return sorted(self.cache.albums(), key=lambda a: min((t.id for t in a.tracks), default=0))

    def source_counts(self) -> dict[str, int]:
        counts = dict.fromkeys(SOURCE_NAMES, 0)
        for t in self.cache.tracks:
            if t.source:
                counts[t.source] = counts.get(t.source, 0) + 1
        return counts

    def _refresh_sidebar(self) -> None:
        c = self.cache
        self.sidebar.set_counts({"songs": len(c.tracks), "albums": len(c.albums()), "artists": len(c.artists()),
                                 "playlists": len(c.playlists)})
        self.sidebar.set_playlists([(p.id, p.name, len(c.playlist_tracks(p))) for p in self.playlists()])
        self.sidebar.set_sources_visible(bool(c.tracks))
        self.sidebar.set_playlists_visible(bool(self.settings.get("show_deck_playlists")))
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
            self.search.blockSignals(True)
            self.search.clear()
            self.search.blockSignals(False)
            self._q = ""
        self.refresh()

    def open_album(self, key: str) -> None:
        self.view, self.filter = "albums", ("album", key)
        self.refresh()
        self.songs_pane.clearSelection()

    def open_artist(self, name: str) -> None:
        self.view, self.filter = "songs", ("artist", name)
        self.sort_key, self.sort_desc = "album", False
        self.refresh()

    def open_playlist(self, pid: int) -> None:
        self.view, self.filter = "playlists", ("pl", pid)
        self._clear_search_silently()
        self.refresh()

    def open_source(self, key: str) -> None:
        """SOURCES in the sidebar: the songs bought from there (player library)."""
        if key not in SOURCE_NAMES:
            return
        self.view, self.filter = "songs", ("src", key)
        self._clear_search_silently()
        self.refresh()

    def back(self) -> None:
        if self.filter and self.filter[0] == "album":
            self.view, self.filter = "albums", None
            self.refresh()

    def clear_filter(self) -> None:
        self.filter = None
        self.refresh()

    def _clear_search_silently(self) -> None:
        self.search.blockSignals(True)
        self.search.clear()
        self.search.blockSignals(False)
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
        if f is None:
            base = None
        elif f[0] == "album":
            a = c.album_by_key(f[1])
            base, fixed = (list(a.tracks) if a else []), True
        elif f[0] == "artist":
            base = c.artist_tracks(f[1])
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

    def _cards(self) -> list[Card]:
        c, q = self.cache, self._q.strip()
        keep = {t.id for t in c.search(q)} if q else None
        cards: list[Card] = []
        if self.view == "albums":
            for a in self.albums():
                if keep is not None and not any(t.id in keep for t in a.tracks):
                    continue
                sub = " · ".join(x for x in (a.artist, str(a.year) if a.year else "") if x)
                cards.append(Card(a.name or "(No album)", sub, plural(len(a.tracks), "song"), fmt_time(a.duration),
                                  a.name, c.art_path(a.tracks[0]) if a.tracks else None,
                                  payload=("album", album_key(a.tracks[0]) if a.tracks else "")))
        elif self.view == "artists":
            for ar in c.artists():
                if keep is not None and not any(t.id in keep for t in ar.tracks):
                    continue
                cards.append(Card(ar.name or "(Unknown artist)",
                                  f"{plural(ar.album_count, 'album')} · {plural(len(ar.tracks), 'song')}",
                                  ar.tracks[0].album if ar.tracks else "",
                                  fmt_time(sum(t.duration for t in ar.tracks)), ar.name, None, circle=True,
                                  payload=("artist", ar.name)))
        else:
            for p in self.playlists():
                ts = c.playlist_tracks(p)
                if keep is not None and not any(t.id in keep for t in ts):
                    continue
                cards.append(Card(p.name, f"{plural(len(ts), 'song')} · moum deck", "Read-only",
                                  fmt_time(sum(t.duration for t in ts)), p.name, None, payload=("pl", p.id)))
        return cards

    def refresh(self) -> None:
        pg, c, f, q = self.page, self.cache, self.filter, self._q.strip()
        empty_lib = not c.tracks
        group = f is None and self.view in ("albums", "artists", "playlists")
        if f and f[0] == "album":
            a = c.album_by_key(f[1])
            if a is None:                                   # album gone after a reload
                self.view, self.filter = "albums", None
                return self.refresh()
            pg.set_header("Albums", plural(len(c.albums()), "album"), True, None, True, False)
        elif f and f[0] == "pl":
            p = c.playlist_by_id(f[1])
            if p is None:
                self.view, self.filter = "playlists", None
                return self.refresh()
            ts = c.playlist_tracks(p)
            pg.set_header(p.name, f"{plural(len(ts), 'song')} · {total_text(sum(t.duration for t in ts))}",
                          False, None, True, False)
        elif f and f[0] == "artist":
            ts = c.artist_tracks(f[1])
            pg.set_header(f[1] or "(Unknown artist)",
                          f"{plural(len(ts), 'song')} · {total_text(sum(t.duration for t in ts))}",
                          False, f"Artist: {f[1]}", True, False)
        elif f and f[0] == "src":
            ts = [t for t in c.tracks if t.source == f[1]]
            pg.set_header(SOURCE_NAMES[f[1]], f"{plural(len(ts), 'song')} · {total_text(sum(t.duration for t in ts))}",
                          False, None, True, False)
        elif self.view == "songs":
            n = len(c.tracks)
            sub = f"{len(self.current_tracks()):,} of {plural(n, 'song')}" if q else (
                f"{plural(n, 'song')} · {total_text(sum(t.duration for t in c.tracks))}" if n else "0 songs")
            pg.set_header("Songs", sub, False, None, not empty_lib, False)
        else:
            n = {"albums": len(c.albums()), "artists": len(c.artists()), "playlists": len(c.playlists)}[self.view]
            pg.set_header(self.view.title(), plural(n, self.view[:-1]), False, None, False, not empty_lib)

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
                view.tmodel.set_tracks(tracks)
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
        src = "" if srcs == {""} else (SOURCE_NAMES[srcs.pop()] if len(srcs) == 1 else "Mixed")   # M9
        kicker = "Album" + (" · " + src if src else "") + (
            " · " + (formats.pop() if len(formats) == 1 else "Mixed") if formats else "")
        genres = [t.genre for t in a.tracks if t.genre]
        genre = max(set(genres), key=genres.count) if genres else ""
        meta = " · ".join(x for x in (str(a.year) if a.year else "", genre) if x)
        n = len(a.tracks)
        meta = (meta + " · " if meta else "") + f"{plural(n, 'song')}, {round(a.duration / 60)} min"
        self.page.album.hero.set_album(a.name or "(No album)", a.artist, kicker, meta,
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
            a = add_action(m, {"album": "Album", "bpm": "BPM", "key": "Key", "src": "Source"}[k],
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
        a = self.cache.album_by_key(f[1]) if f and f[0] == "album" else None
        if a is None:
            return
        m = PopupMenu("context", self, width=210, bold_first=True)
        add_action(m, "Play", lambda: self._play_album(False))
        add_action(m, "Play next", lambda: self._enqueue(list(a.tracks), True))
        add_action(m, "Add to queue", lambda: self._enqueue(list(a.tracks), False))
        m.addSeparator()
        key = f[1]
        add_action(m, "Edit album info…", lambda: self.edit_album(key))
        add_action(m, "Change artwork…", lambda: self.edit_album(key, pick_artwork=True))
        m.addSeparator()
        add_action(m, "Show in folder", lambda: self._reveal(a.tracks[0].path))
        btn = self.page.album.hero.more_btn
        m.popup_at(btn.mapToGlobal(QPoint(0, btn.height() + px(8))))
        self._open_popup = m

    # ---- the song context menu (README "Context menu", width 210) ---------------------------------------------------
    def _song_menu(self, view, tracks: list[lm.Track], row: int, gpos: QPoint) -> None:
        t = tracks[0]
        m = PopupMenu("context", self, width=210, bold_first=True)
        add_action(m, "Play", lambda: self._play_from(view.tmodel.tracks, row), key_text="Enter")
        add_action(m, "Play next", lambda: self._enqueue(tracks, True))
        add_action(m, "Add to queue", lambda: self._enqueue(tracks, False))
        m.addSeparator()
        add_action(m, "Go to album", lambda: self.open_album(album_key(t)), enabled=bool(album_key(t)))
        add_action(m, "Go to artist", lambda: self.open_artist(t.artist))
        m.addSeparator()
        one = len(tracks) == 1
        add_action(m, "Edit properties…", lambda: self.edit_track(t) if one else self.edit_multi(tracks),
                   key_text="Ctrl I")
        if self.garbled_in(tracks):                   # only when there is something to repair
            add_action(m, "Fix garbled tags…", lambda: self.open_fix_garbled(tracks))
        add_action(m, "Show in folder", lambda: self._reveal(t.path))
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
        self._update_transport()

    def toggle_shuffle(self) -> None:
        self.set_shuffle(not self.engine.queue.shuffle)

    def set_repeat(self, mode: str) -> None:
        self.engine.set_repeat(mode)
        self.settings.set("repeat", self.engine.queue.repeat)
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
        self._devices = [("System default", None)]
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
        return next((lbl for lbl, k in self._devices if k == self.engine.device), "System default")

    def _sync_device_label(self) -> None:
        lbl = self.current_device_label()
        short = lbl if lbl == "System default" else lbl.split(" (")[0]
        self.transport.device_btn.setText(short)
        self.transport.device_btn.setToolTip(f"Output device: {lbl}")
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
        if self._db_state == lm.MISSING or not t.bpm:
            return "—"
        return f"{t.bpm:.0f} BPM" + (f" · {t.key}" if t.key else "")

    def _read_only_reason(self) -> str:
        if self.pdb.read_only:
            return tr("The moum player library was saved by a newer moum player. Changes cannot be saved.")
        return ""

    def edit_track(self, t: lm.Track) -> None:
        values = {"title": t.title, "artist": t.artist, "album_artist": t.album_artist or t.artist, "album": t.album,
                  "genre": t.genre, "track_no": t.track_number, "year": t.year, "source": t.source or None}
        from ..library import mojibake

        garbled = {k: s for k, (_v, s) in mojibake.check(values).items()}
        panel = EditPanel("track", mojibake.printable(t.display_title), values, str(Path(t.path)), self._deck_text(t),
                          t.album or t.display_title, self.cache.art_path(t), read_only_reason=self._read_only_reason(),
                          garbled=garbled)
        panel.fields["title"].setPlaceholderText(t.display_title)
        self._show_edit("track", [t], panel)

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
        values, mixed = {}, set()
        for k, vs in cur.items():
            if len(set(vs)) == 1:
                values[k] = vs[0]
            else:
                values[k] = None
                mixed.add(k)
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

    def open_fix_garbled(self, tracks=None):
        """The song menu's / Settings › Library's "Fix garbled tags…": the suggested repairs, each with a
        tick; Fix stores the ticked ones in the moum player library (the files are not changed)."""
        from .fix_panel import FixGarbledPanel

        found = self.garbled_in(tracks if tracks is not None else self.cache.tracks)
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
        self._open_overlay(panel, "Fix garbled tags")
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
        panel = EditPanel("album", a.name or "(No album)", values, file_text, art_name=a.name,
                          art_path=self.cache.art_path(ts[0]), can_remove_art=any(t.art_file for t in ts),
                          read_only_reason=self._read_only_reason(), garbled=garbled)
        panel.change_artwork.connect(self._pick_artwork)
        panel.remove_artwork.connect(self._drop_artwork)
        self._show_edit("album", ts, panel)
        if pick_artwork:
            QTimer.singleShot(0, self._pick_artwork)

    def _show_edit(self, kind: str, tracks: list[lm.Track], panel: EditPanel) -> None:
        self.close_overlay()
        self._edit = {"kind": kind, "tracks": tracks, "panel": panel, "art": None}
        panel.save_requested.connect(self._edit_save)
        panel.cancel_requested.connect(self.close_overlay)
        self._open_overlay(panel, "Edit album" if kind == "album" else "Edit properties")
        panel.first_field().setFocus(Qt.FocusReason.PopupFocusReason)
        panel.first_field().selectAll()

    def _open_overlay(self, panel, name: str, bg: str = "PAPER") -> None:
        self._focus_before = QApplication.focusWidget()
        self.overlay = Overlay(self.centralWidget(), panel, name, bg=bg)
        self.overlay.cancelled.connect(self.close_overlay)
        self.overlay.show()
        self.overlay.raise_()
        if self.toast.isVisible():
            self.toast.raise_()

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
            fb = getattr(self, "_focus_before", None)
            try:
                if fb is not None and fb.isVisible():
                    fb.setFocus()
            except RuntimeError:                      # deleted meanwhile (shell rebuilt)
                pass

    def _pick_artwork(self) -> None:
        ed = self._edit
        if ed is None or ed["kind"] not in ("album", "multi"):
            return
        path, _ = QFileDialog.getOpenFileName(self, "Change artwork", str(Path(ed["tracks"][0].path).parent),
                                              "Images (*.jpg *.jpeg *.png)")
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
        if not write_tags:
            self._commit_edit(vals, False)
            return
        from ..library.tag_writer import can_write

        ts = ed["tracks"]
        ok = [t for t in ts if can_write(t.path)]
        fmts = sorted({Path(t.path).suffix.lstrip(".").upper() for t in ok})
        confirm = ConfirmPanel(len(ok), " · ".join(fmts), len(ts) - len(ok))
        confirm.back.connect(lambda: (self.overlay.set_panel(ed["panel"]), ed["panel"].save_btn.setFocus())
                             if self.overlay is not None else None)
        confirm.confirmed.connect(lambda: self._commit_edit(vals, True))
        ed["confirm"] = confirm
        self.overlay.set_panel(confirm)
        confirm.back_btn.setFocus()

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
        failed = 0
        written = 0
        if write_tags:
            from ..library.tag_writer import TagWriteError, can_write, write_tags as write

            for t in tracks:
                if not can_write(t.path):
                    continue
                if kind == "track":
                    allv = {"title": t.title, "artist": t.artist, "album_artist": t.album_artist or t.artist,
                            "album": t.album, "genre": t.genre, "track_no": t.track_number, "year": t.year}
                elif kind == "multi":
                    now = {"artist": t.artist, "album_artist": t.album_artist or "", "album": t.album,
                           "genre": t.genre, "year": t.year}
                    allv = {k: v for k, v in now.items() if k in changed}
                    if not allv:
                        continue
                else:
                    allv = {"album": t.album, "album_artist": t.album_artist or "", "genre": t.genre, "year": t.year}
                # what the dialog shows; an emptied field deletes its tag only when it was emptied here
                tags = {k: v for k, v in allv.items() if v not in ("", None) or k in changed}
                try:
                    write(t.path, tags)
                    written += 1
                except TagWriteError as exc:
                    logger.info("tag write failed for %s: %s", t.path, exc)
                    failed += 1
        self.close_overlay()
        f = self.filter
        if kind == "album" and f and f[0] == "album":
            self.filter = ("album", album_key(tracks[0]))      # the album may have a new name
        self._refresh_sidebar()
        self.refresh()
        self._refresh_queue()
        self._update_now_playing()
        if failed:
            self.show_toast(tr("Saved to the moum player library, but the tags of {n} file(s) could not be "
                               "written.", n=failed))
        elif write_tags and written:
            self.show_toast(trn("Saved. The tags of {n} file were written.", "Saved. The tags of {n} files were written.",
                                written), 5000, dot="ACC")
        return True

    def _reapply(self, tracks: list[lm.Track]) -> None:
        """Put the player's values on `tracks` again and refresh the visible list."""
        for t in tracks:
            overrides.apply_one(t, self._ov.get(self._key(t)), self._art_files)
        removed = self._removed_ids
        self.cache.update([t for t in self._deck_tracks if t.id not in removed], tracks)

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
            folder = QFileDialog.getExistingDirectory(self, "Add folder", self._import_start_dir())
        if folder:
            self.settings.set("last_import_dir", str(Path(folder)))
            self.settings.save()
            self.start_import([str(Path(folder))])

    def add_files(self, files: list[str] | None = None) -> None:
        if files is None:
            files, _ = QFileDialog.getOpenFileNames(self, "Add files", self._import_start_dir(),
                                                    "Music (*.flac *.mp3 *.m4a *.wav *.aif *.aiff);;All files (*)")
        if files:
            self.settings.set("last_import_dir", str(Path(files[0]).parent))
            self.settings.save()
            self.start_import([str(Path(f)) for f in files])

    def import_itunes(self, xml: str | None = None) -> None:
        """File › Import iTunes library…: an iTunes / Music "Library.xml" export (only read)."""
        if xml is None:
            xml, _ = QFileDialog.getOpenFileName(self, "Import iTunes library", self._import_start_dir(),
                                                 "iTunes / Music library (*.xml);;All files (*)")
        if xml:
            self.start_import([], itunes_xml=xml)

    def start_import(self, inputs: list[str], itunes_xml: str = "", start: bool = True):
        """Open the import screen and start reading `inputs` (or the iTunes library). Returns the panel."""
        from .import_panel import ImportPanel

        self.close_overlay()
        if self.overlay is not None:                  # something that cannot be interrupted is running
            return None
        if not self.pdb.writable:
            self.show_toast(tr("The moum player library cannot be changed right now, so nothing can be imported."))
            return None
        panel = ImportPanel(self, inputs, itunes_xml, start=start)
        panel.closed.connect(self.close_overlay)
        self._open_overlay(panel, "Import")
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

    def store_import_rows(self, rows: list[LibRow], fixes: dict) -> None:
        """A batch of imported songs (import worker -> UI thread): into player.db, with the repaired
        garbled tags as player overrides (the files keep their tags)."""
        if getattr(self, "_closing", False):
            raise PlayerDBError("moum player is closing")
        self.pdb.add_library(rows)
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

        if getattr(self, "_closing", False):
            return
        if res.added and res.folders:
            kind = "copy" if panel.opts["mode"] == "copy" else "link"
            try:
                self.pdb.add_folders([(f, kind) for f in res.folders])
            except PlayerDBError:
                logger.info("music folders could not be stored", exc_info=True)
            if panel.opts["deck"] and self.settings.get("deck_register"):
                if link is None or link.status in (deck_link.LOCKED, deck_link.NO_DB):
                    reason = link.status if link is not None else "cancelled"
                    self.pdb.add_deck_pending(res.folders, reason)
                    self._deck_retry_at = time.monotonic() + DECK_RETRY_SEC
                elif link.ok:
                    self.pdb.clear_deck_pending(res.folders)
        self._own_changed()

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

        hint = getattr(self, "_drop_hint", None)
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
            if done is not None and not getattr(self, "_closing", False):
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
                        self.pdb.add_library(changed)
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
        d = QFileDialog.getExistingDirectory(self, "Copy to", self.import_dest())
        if d:
            self.set_setting("import_dest", "" if Path(d) == paths.default_music_dir() else d)
            sp = self.settings_panel()
            if sp is not None:
                sp.show_section(sp.section)

    def import_dest(self) -> str:
        return self.settings.get("import_dest") or str(paths.default_music_dir())

    # ==== periodic tick ==============================================================================================
    def tick(self) -> None:
        self.engine.service()
        if self.media_keys is not None:
            self.media_keys.poll()
        self._batch += 1
        for ev in self.engine.drain_events():
            self._on_event(ev)
        self._update_position()
        self._reload_ticks += 1
        if self._reload_ticks >= 30:
            self._reload_ticks = 0
            if self.settings.get("deck_auto_refresh") or self._lib_stale:
                self.load_library()
            self.retry_deck_pending()                 # time-gated (DECK_RETRY_SEC); a no-op without pending

    def _on_event(self, ev: tuple) -> None:
        kind = ev[0]
        if kind == "track":
            # a new song started: an "unplayable" notice from before is no longer about now
            if self.toast.kind == "unplayable" and self.toast.isVisible() and self._toast_batch < self._batch:
                self.toast.hide()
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
        self.toast.show_message(text, timeout_ms, actions, dot, kind)

    def show_unplayable(self, text: str, ffmpeg: bool = False) -> None:
        """README "Error toast": stays until Skip / Install ffmpeg, or until another song starts.
        Install ffmpeg opens the in-app installer (or, where moum player cannot install it, the
        download page)."""
        acts = [("Install ffmpeg", self.install_ffmpeg_from_toast, True)] if ffmpeg else []
        acts.append(("Skip", self.skip_unplayable, False))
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
        if t is not None and t.bpm and self._db_state != lm.MISSING and self.settings.get("show_bpm_key"):
            meta += f" · {t.bpm:.0f} BPM" + (f" · {t.key}" if t.key else "")
        title, artist = (t.display_title, t.artist) if t is not None else (it.title, it.artist)
        return {"title": title, "artist": artist, "meta": meta, "art_name": album or title,
                "art_path": self.cache.art_path(t) if t else None}

    def _update_now_playing(self) -> None:
        info = self.now_info()
        self.transport.set_now(info)
        self.queue_panel.set_now(info)
        if self.mini is not None:
            self.mini.set_now(info)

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
        elif key == "show_deck_playlists":
            self._refresh_sidebar()
        elif key == "gapless":
            self.engine.prefetch_sec = self._prefetch_default if value else 0.0
        elif key == "ffmpeg_path":
            ffmpeg_setup.set_custom_path(value or None)

    def open_settings(self, section: str | None = None) -> None:
        """File › Settings… (Ctrl ,), the play bar's gear, Help › Keyboard shortcuts / About."""
        sec = section or self.settings.get("settings_section") or "general"
        self.close_overlay()
        if self.overlay is not None:                  # an ffmpeg download is running
            return
        panel = SettingsPanel(self, sec)
        panel.done.connect(self.close_overlay)
        panel.section_changed.connect(self._settings_section_changed)
        self._open_overlay(panel, "Settings", bg="GROUND")
        self._settings_sec = panel.section
        panel.first_focus().setFocus(Qt.FocusReason.PopupFocusReason)

    def _settings_section_changed(self, sec: str) -> None:
        self._settings_sec = sec
        self.settings.set("settings_section", sec)

    def settings_panel(self) -> SettingsPanel | None:
        ov = self.overlay
        return ov.panel if ov is not None and isinstance(ov.panel, SettingsPanel) else None

    def deck_status(self) -> tuple[str, str, str]:
        st = self._db_state
        label, dot = {lm.OK: ("Connected", "ACC"), lm.MISSING: ("Not found", "WARN"),
                      lm.LOCKED: ("In use by moum deck", "LOCKED")}.get(st, ("Cannot be read", "WARN"))
        return label, dot, str(self.deck_db_path())

    def last_read_text(self) -> str:
        t = self._last_read
        return t.strftime("%H:%M") if t is not None else "—"

    def library_folders(self, limit: int = 6) -> list[str]:
        """The top folders the library's songs are in (Settings › Library › Music folders)."""
        seen: dict[str, int] = {}
        for t in self.cache.tracks:
            p = Path(t.path)
            # <music folder>/<artist>/<album>/<file>: the folder above the artist folders
            root = str(p.parents[2]) if len(p.parents) > 3 else str(p.parent)
            seen[root] = seen.get(root, 0) + 1
        return [k for k, _n in sorted(seen.items(), key=lambda kv: -kv[1])[:limit]]

    def ffmpeg_status(self) -> dict:
        r = ffmpeg_setup.locate()
        where, path = r if r else (None, None)
        if where is None:
            text = tr("Not found. Needed to play M4A and ALAC files.")
        elif where == "player":
            text = tr("Installed for moum player. M4A and ALAC files can be played.")
        elif where == "deck":
            text = tr("Using the copy moum deck installed. M4A and ALAC files can be played.")
        else:
            text = tr("Found at {path}. M4A and ALAC files can be played.", path=path)
        return {"where": where, "path": path, "text": text, "can_install": ffmpeg_setup.can_install()}

    def open_ffmpeg_install(self, retry: bool = False, installer=None) -> None:
        """Install ffmpeg (toast "Install ffmpeg", Settings › Library › ffmpeg › Install…)."""
        from .ffmpeg_panel import FfmpegPanel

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
        self._open_overlay(panel, "Install ffmpeg")
        (panel.buttons.get("Install") or panel.buttons.get("Cancel")).setFocus()

    def _ffmpeg_installed(self, _path: str) -> None:
        ffmpeg_setup.invalidate()
        if self.toast.kind == "unplayable":
            self.toast.hide()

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
            self.toast.hide()
        self.engine.play_index(idx)
        self._after_transport_change()
        return True

    def locate_ffmpeg(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Locate ffmpeg", "", "ffmpeg (ffmpeg.exe ffmpeg);;All files (*)")
        if path:
            self.set_setting("ffmpeg_path", path)
            p = self.settings_panel()
            if p is not None:
                p.show_section(p.section)

    def open_export(self) -> None:
        """File › Export library… (Ctrl E), Settings › Export › Export now…: the screens only (shell)."""
        from .export_panel import ExportPanel, mounted_drives

        try:
            drives = mounted_drives()
        except Exception:  # noqa: BLE001
            drives = [{"id": "folder", "name": "Choose folder…", "kind": "Folder", "fs": "", "cap": 0, "free": 0,
                       "last": ""}]
        self.close_overlay()
        if self.overlay is not None:
            return
        c = self.cache
        panel = ExportPanel(drives, len(c.tracks), sum(t.duration for t in c.tracks),
                            [(p.name, len(c.playlist_tracks(p))) for p in self.playlists()])
        panel.closed.connect(self.close_overlay)
        self._open_overlay(panel, "Export library", bg="GROUND")
        if panel.cancel_btn is not None:
            panel.cancel_btn.setFocus()

    def open_notices(self) -> None:
        """Help › Third-party notices, Settings › About › Third-party notices."""
        from .notices_panel import NoticesPanel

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
        self._open_overlay(panel, "Third-party notices", bg="GROUND")
        panel.done_btn.setFocus()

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
        by_key: dict[str, lm.Track] = {}
        for t in self.cache.tracks:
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
        if self.mini is not None:
            self._save_mini_pos()
            self.mini.close()
            self.mini.deleteLater()
            self.mini = None
        ov = self.overlay
        if ov is not None and getattr(ov.panel, "busy", lambda: False)():
            ov.panel.cancel()
            ov.panel.wait(5)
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
        self._save_session()
        self.pdb.close()
        self.settings.save()
        if self.media_keys is not None:
            self.media_keys.stop()
        self.engine.close()
        super().closeEvent(e)

