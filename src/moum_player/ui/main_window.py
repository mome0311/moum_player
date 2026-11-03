"""Main window, laid out like the mock-up (`mock/.../design_handoff_moum_player`): menu bar,
sidebar, list area (songs / albums / artists / playlists, album detail), Up next and the play bar.

All library data comes from the read-only deck reader; nothing here writes to it. Window chrome:
on Windows the native frame is kept but hidden (platform/win_frame.py, decision D1), unless
settings.json has "system_title_bar": true.

The shell (all widgets) is rebuilt when the theme, the display size or the language changes -
every size and colour is then simply taken at construction; the state (view, filter, search,
sort, selection, playback) lives here and survives the rebuild.
"""
from __future__ import annotations

import logging
import random
from pathlib import Path

from PySide6.QtCore import QEvent, QPoint, Qt, QTimer
from PySide6.QtGui import QAction, QGuiApplication, QKeySequence
from PySide6.QtWidgets import QApplication, QFileDialog, QHBoxLayout, QMainWindow, QVBoxLayout, QWidget

from .. import paths
from ..audio.devices import list_output_devices
from ..audio.engine import PLAYING, STOPPED, PlayerEngine
from ..audio.queue import QueueItem
from ..library import models as lm
from ..library.cache import SORT_KEYS, LibraryCache, album_key
from ..library.deck_reader import DeckChangeWatcher, read_library
from ..settings import Settings
from . import i18n, icons, theme
from .artwork_cache import artwork_cache
from .grid import Card
from .i18n import tr
from .library_page import LibraryPage
from .shell import MenuBar, QueuePanel, Sidebar, Transport
from .song_list import OPTIONAL, fmt_time
from .theme import px
from .widgets import PopupMenu, Toast, add_action, painter

logger = logging.getLogger(__name__)

VIEWS = ("songs", "albums", "artists", "playlists")
NOT_YET = "Not available yet: this comes in a later stage of moum player."
SEEK_STEP = 5.0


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
                 media_keys=None, deck_db: str | Path | None = None):
        super().__init__()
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
        theme.set_zoom(settings.get("display_scale"))
        theme.install(QApplication.instance())
        self.setWindowTitle("moum player")
        self.setWindowIcon(icons.app_icon())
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
        self._update_transport()
        self._update_now_playing()
        self._refresh_queue()
        self._reload_ticks = 0
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(100)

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
                a.triggered.connect(slot)
            self.addAction(a)                       # shortcuts work while the menus are closed
            return a

        later = dict(enabled=False)
        A = self.actions_by_name = {}
        A["add_folder"] = act("Add folder…", key="Ctrl O", **later)
        A["import"] = act("Import from moum deck…", **later)
        A["export"] = act("Export library…", key="Ctrl E", **later)
        A["export_again"] = act("Export again to MOUM_USB", **later)
        A["show_in_folder"] = act("Show in folder", self.show_in_folder)
        A["settings"] = act("Settings…", key="Ctrl ,", **later)
        A["exit"] = act("Exit", self.close, key="Alt F4")
        A["edit"] = act("Edit properties…", key="Ctrl I", **later)
        A["find"] = act("Find", self.focus_search, "Ctrl+F", "Ctrl F")
        A["select_all"] = act("Select all", self.select_all, "Ctrl+A", "Ctrl A")
        A["copy"] = act("Copy", key="Ctrl C", **later)
        A["remove"] = act("Remove from library", key="Del", **later)
        for i, v in enumerate(VIEWS, 1):
            A["view_" + v] = act(v.title(), lambda _c=False, v=v: self.set_view(v), f"Ctrl+{i}", f"Ctrl {i}",
                                 checkable=True)
        A["show_queue"] = act("Show queue", self.toggle_queue, "Ctrl+Q", "Ctrl Q", checkable=True)
        A["dark"] = act("Dark mode", self.toggle_dark, "Ctrl+D", "Ctrl D", checkable=True)
        A["zoom_in"] = act("Zoom in", lambda: self.step_zoom(1), "Ctrl++|Ctrl+=|Ctrl+;", "Ctrl +")
        A["zoom_out"] = act("Zoom out", lambda: self.step_zoom(-1), "Ctrl+-", "Ctrl −")
        A["zoom_reset"] = act("Actual size", lambda: self.step_zoom(0), "Ctrl+0", "Ctrl 0", checkable=True)
        A["mini"] = act("Mini player", key="Ctrl M", **later)
        A["play"] = act("Play", self.toggle_play, "Space", "Space")
        A["next"] = act("Next", self.next_track, "Ctrl+Right", "Ctrl →")
        A["prev"] = act("Previous", self.previous_track, "Ctrl+Left", "Ctrl ←")
        A["shuffle"] = act("Shuffle", self.toggle_shuffle, "Ctrl+S", "Ctrl S", checkable=True)
        for mode in ("off", "all", "one"):
            A["repeat_" + mode] = act(f"Repeat {mode}", lambda _c=False, m=mode: self.set_repeat(m), checkable=True)
        A["vol_up"] = act("Volume up", lambda: self.step_volume(0.1), "Ctrl+Up", "Ctrl ↑")
        A["vol_down"] = act("Volume down", lambda: self.step_volume(-0.1), "Ctrl+Down", "Ctrl ↓")
        A["keys"] = act("Keyboard shortcuts", key="F1", **later)
        A["notices"] = act("Third-party notices", **later)
        A["about"] = act("About moum player", **later)
        A["refresh"] = act("Refresh library", lambda: self.load_library(force=True), "Ctrl+R")

    MENUS = (
        ("File", ("add_folder", "import", "-", "export", "export_again", "-", "show_in_folder", "-", "settings", "-",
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
            out.append((name, m))
        return out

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
        if getattr(self, "toast", None) is not None and self.toast.isVisible():
            self.toast._place()

    def _fit_queue(self) -> None:
        qp = getattr(self, "queue_panel", None)
        if qp is not None:
            qp.setVisible(self.queue_open and self.width() >= px(1180))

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
        self.page = LibraryPage(self.cols, self.grid_mode)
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
        for b in (mb.mini_btn, tp.mini_btn, tp.settings_btn):
            b.setEnabled(False)
            b.setToolTip(tr(NOT_YET))
        sb = self.sidebar
        sb.view_clicked.connect(self.set_view)
        sb.playlist_clicked.connect(self.open_playlist)
        self.search.setText(self._q)
        self.search.textChanged.connect(self._search_changed)
        self.search.installEventFilter(self)
        pg.back_clicked.connect(self.back)
        pg.chip_closed.connect(self.clear_filter)
        pg.columns_clicked.connect(self._columns_menu)
        pg.grid_mode_changed.connect(self.set_grid_mode)
        pg.banner.button.clicked.connect(self._banner_action)
        pg.zero.clear_btn.clicked.connect(lambda: (self.search.clear(), self.search.setFocus()))
        for view in (self.songs_pane, self.album_pane):
            view.tmodel.art_path = self.cache.art_path
            view.activated_row.connect(lambda r, v=view: self._play_from(v.tmodel.tracks, r))
            view.enqueue_requested.connect(self._enqueue)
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
        tp.device_btn.clicked.connect(self._device_menu)
        tp.queue_btn.setChecked(self.queue_open)
        tp.queue_btn.clicked.connect(lambda: self.set_queue_open(tp.queue_btn.isChecked()))
        self.queue_panel.clear_clicked.connect(self.clear_up_next)
        self.queue_panel.list.play_row.connect(self._play_up_next)
        self.queue_panel.list.remove_row.connect(self._remove_up_next)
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
        self._lib_stale = data.status != lm.OK   # retry on the next poll
        if data.status != lm.OK:
            w.close()                            # do not hold a file we cannot read
        self._db_state, self._db_detail = data.status, data.message
        if data.status != lm.OK and self.cache.tracks:
            self._show_db_state()                # keep what is shown; just say the refresh failed
            return
        self.cache.load(data)
        self._show_db_state()
        self._refresh_sidebar()
        self.refresh()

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

    def _refresh_sidebar(self) -> None:
        c = self.cache
        self.sidebar.set_counts({"songs": len(c.tracks), "albums": len(c.albums()), "artists": len(c.artists()),
                                 "playlists": len(c.playlists)})
        self.sidebar.set_playlists([(p.id, p.name, len(c.playlist_tracks(p))) for p in c.playlists])
        self.sidebar.set_sources_visible(bool(c.tracks))
        self._show_db_state()
        self._select_sidebar()

    def _select_sidebar(self) -> None:
        pl = self.filter[1] if self.filter and self.filter[0] == "pl" else None
        self.sidebar.select(self.view, pl)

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
        if obj is getattr(self, "search", None) and e.type() == e.Type.KeyPress:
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
        return super().eventFilter(obj, e)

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
            for a in c.albums():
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
            for p in c.playlists:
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
        kicker = "Album" + (" · " + (formats.pop() if len(formats) == 1 else "Mixed") if formats else "")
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
        for k in OPTIONAL:
            a = add_action(m, {"album": "Album", "bpm": "BPM", "key": "Key", "src": "Source"}[k],
                           checkable=True, checked=self.cols.get(k, False))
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
        for v in (self.songs_pane, self.album_pane):
            v.set_cols(self.cols)

    # ==== playback glue ==========================================================================================
    def _play_from(self, tracks: list[lm.Track], row: int) -> None:
        if not tracks or not 0 <= row < len(tracks):
            return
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
        add_action(m, "Edit album info…", enabled=False, tip=tr(NOT_YET))
        add_action(m, "Change artwork…", enabled=False, tip=tr(NOT_YET))
        m.addSeparator()
        add_action(m, "Show in folder", lambda: self._reveal(a.tracks[0].path))
        btn = self.page.album.hero.more_btn
        m.popup_at(btn.mapToGlobal(QPoint(0, btn.height() + px(8))))
        self._open_popup = m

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
            rows.append({"title": e.title, "artist": e.artist, "time": fmt_time(e.duration),
                         "art_name": (t.album if t else e.album) or e.title,
                         "art_path": self.cache.art_path(t) if t else None, "item": e})
        self.queue_panel.set_rows(rows, sum(e.duration for e in self._explicit))

    # ---- transport ------------------------------------------------------------------------------------------------
    def toggle_play(self) -> None:
        self.engine.toggle()
        self._update_transport()

    def next_track(self) -> None:
        self.engine.next()
        self._after_transport_change()

    def previous_track(self) -> None:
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

    def _seek_released(self) -> None:
        dur = self.engine.duration()
        if dur:
            self.engine.seek(self.seek_slider.value() / 1000 * dur)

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

    def _device_menu(self) -> None:
        m = PopupMenu("bar", self, min_width=250)
        for lbl, key in self._devices:
            add_action(m, lbl, lambda _c=False, k=key: self.set_output_device(k), checkable=True,
                       checked=key == self.engine.device)
        btn = self.transport.device_btn
        m.adjustSize()
        g = btn.mapToGlobal(QPoint(0, 0))
        m.popup_at(QPoint(g.x(), g.y() - (m.sizeHint().height() - px(m.shadow_m) * 2) - px(8)))
        self._open_popup = m

    def set_output_device(self, key) -> None:
        key = tuple(key) if key else None
        self.settings.set("output_device", {"name": key[0], "hostapi": key[1]} if key else None)
        self.settings.save()
        self.engine.set_device(key)
        self._sync_device_label()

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

    # ==== periodic tick ==============================================================================================
    def tick(self) -> None:
        self.engine.service()
        if self.media_keys is not None:
            self.media_keys.poll()
        for ev in self.engine.drain_events():
            self._on_event(ev)
        self._update_position()
        self._reload_ticks += 1
        if self._reload_ticks >= 30:
            self._reload_ticks = 0
            self.load_library()

    def _on_event(self, ev: tuple) -> None:
        kind = ev[0]
        if kind == "track":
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
                ext = name.rsplit(".", 1)[-1].lower() if "." in name else "these"
                self.show_toast(tr("“{name}” can’t be played. ffmpeg is needed for {ext} files.", name=name, ext=ext))
            elif what == "unreadable":
                self.show_toast(tr("“{name}” can’t be played. The file is missing or unreadable.", name=name))
            else:
                self.show_toast(tr("Cannot open the audio output: {detail}", detail=detail))
        elif kind == "device_fallback":
            self.show_toast(tr("The selected output device is not available, so the system default is used."))

    def _file_name(self, title: str) -> str:
        cur = self.engine.queue.current
        if cur is not None and cur.title == title and cur.path:
            return cur.path.replace("\\", "/").rsplit("/", 1)[-1]
        return title

    def show_toast(self, text: str, timeout_ms: int = 7000) -> None:
        self._toast_src = text
        self.toast.show_message(text, timeout_ms)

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
        tp = self.transport
        tp.play_btn.set_glyph("pause" if self.engine.state == PLAYING else "play")
        tp.shuffle_btn.setChecked(self.engine.queue.shuffle)
        mode = self.engine.queue.repeat
        tp.repeat_btn.setChecked(mode != "off")
        tp.repeat_btn.badge = "1" if mode == "one" else ""
        tp.repeat_btn.update()

    def now_info(self) -> dict | None:
        it = self.engine.queue.current
        if it is None or self.engine.state == STOPPED:
            return None
        t = self.cache.by_id.get(it.track_id)
        album = (t.album if t else it.album) or ""
        meta = album
        if t is not None and t.bpm and self._db_state != lm.MISSING:
            meta += f" · {t.bpm:.0f} BPM" + (f" · {t.key}" if t.key else "")
        return {"title": it.title, "artist": it.artist, "meta": meta, "art_name": album or it.title,
                "art_path": self.cache.art_path(t) if t else None}

    def _update_now_playing(self) -> None:
        info = self.now_info()
        self.transport.set_now(info)
        self.queue_panel.set_now(info)

    def _update_position(self) -> None:
        pos, dur = self.engine.position(), self.engine.duration()
        if self.engine.state == STOPPED:
            pos = dur = 0.0
        self.pos_label.setText(fmt_time(pos))
        self.dur_label.setText("−" + fmt_time(max(0, int(dur) - int(pos))) if dur else "0:00")
        if not self.seek_slider.isSliderDown():
            self.seek_slider.blockSignals(True)
            self.seek_slider.setValue(int(pos / dur * 1000) if dur else 0)
            self.seek_slider.blockSignals(False)

    # ==== shutdown =====================================================================================================
    def closeEvent(self, e) -> None:
        self.timer.stop()
        if self._deck_watch is not None:
            self._deck_watch.close()
        self.settings.save()
        if self.media_keys is not None:
            self.media_keys.stop()
        self.engine.close()
        super().closeEvent(e)

