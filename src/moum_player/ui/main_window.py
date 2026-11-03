"""Main window: library views (songs / albums / artists / playlists / queue), search, sort,
transport bar. All library data comes from the read-only deck reader; nothing here writes to it."""
from __future__ import annotations

import logging
from pathlib import Path

from PySide6.QtCore import QModelIndex, Qt, QTimer
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QComboBox, QFileDialog, QFrame, QHBoxLayout, QHeaderView,
                               QLabel, QLineEdit, QListWidget, QListWidgetItem, QMainWindow, QSplitter,
                               QStackedWidget, QTableView, QToolButton, QVBoxLayout, QWidget)

from .. import paths
from ..audio.devices import list_output_devices
from ..audio.engine import PAUSED, PLAYING, STOPPED, PlayerEngine
from ..audio.queue import QueueItem
from ..library import models as lm
from ..library.cache import SORT_KEYS, LibraryCache
from ..library.deck_reader import DeckChangeWatcher, read_library
from ..settings import Settings
from . import i18n, icons, theme
from .i18n import tr
from .models import TRACK_COLUMNS, GroupModel, fmt_time
from .widgets import ClickSlider, TrackPane

logger = logging.getLogger(__name__)

VIEWS = ("songs", "albums", "artists", "playlists", "queue")
SORT_LABELS = {"title": "Title", "artist": "Artist", "album": "Album", "duration": "Time", "added": "Added",
               "year": "Year", "bpm": "BPM", "album_order": "Album order"}


def queue_item(t: lm.Track) -> QueueItem:
    return QueueItem(t.id, t.path, t.display_title, t.artist, t.album, t.duration)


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
        self._banner_src: i18n.TrStr | None = None
        self._status_src: i18n.TrStr | None = None
        self.view = settings.get("last_view") if settings.get("last_view") in VIEWS else "songs"
        self.sort_key = settings.get("sort_key") if settings.get("sort_key") in SORT_KEYS else "title"
        self.sort_desc = bool(settings.get("sort_desc"))
        self.setMinimumSize(900, 560)
        self.resize(1180, 720)
        self.setWindowIcon(icons.app_icon())
        self._build_ui()
        self._build_menus()
        self.engine.set_volume(settings.get("volume"))
        self.volume_slider.setValue(int(round(settings.get("volume") * 100)))
        self.engine.set_shuffle(bool(settings.get("shuffle")))
        self.engine.set_repeat(settings.get("repeat"))
        self.shuffle_btn.setChecked(self.engine.queue.shuffle)
        self._populate_devices()
        self._apply_texts()
        self._apply_icons()
        self.load_library()
        self.set_view(self.view)
        self._update_transport()
        self._reload_ticks = 0
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(100)

    # ---- construction ---------------------------------------------------------------------------
    def _build_ui(self) -> None:
        root = QWidget()
        self.setCentralWidget(root)
        outer = QVBoxLayout(root)
        outer.setContentsMargins(12, 10, 12, 10)
        outer.setSpacing(8)

        top = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setClearButtonEnabled(True)
        self.search.setMinimumWidth(260)
        self.sort_combo = QComboBox()
        for k in SORT_KEYS:
            self.sort_combo.addItem(SORT_LABELS[k], k)
        self.sort_combo.setCurrentIndex(SORT_KEYS.index(self.sort_key))
        self.desc_btn = QToolButton()
        self.desc_btn.setCheckable(True)
        self.desc_btn.setChecked(self.sort_desc)
        top.addWidget(self.search, 1)
        top.addWidget(self.sort_combo)
        top.addWidget(self.desc_btn)
        outer.addLayout(top)

        self.banner = QLabel()
        self.banner.setObjectName("banner")
        self.banner.setWordWrap(True)
        self.banner.hide()
        outer.addWidget(self.banner)

        split = QSplitter()
        self.nav = QListWidget()
        self.nav.setObjectName("nav")
        self.nav.setFixedWidth(170)
        for v in VIEWS:
            self.nav.addItem(QListWidgetItem())
        self.nav.currentRowChanged.connect(lambda r: self.set_view(VIEWS[r]) if r >= 0 else None)
        split.addWidget(self.nav)

        self.stack = QStackedWidget()
        self.songs_pane = TrackPane()
        self.songs_pane.sort_changed.connect(self._songs_header_sort)
        self.songs_pane.activated_row.connect(lambda r: self._play_from(self.songs_pane.tmodel.tracks, r))
        self.songs_pane.enqueue_requested.connect(self._enqueue)
        self.stack.addWidget(self.songs_pane)

        self.groups: dict[str, tuple[GroupModel, QTableView, TrackPane, QSplitter]] = {}
        for kind in ("albums", "artists", "playlists"):
            gm = GroupModel(kind)
            gv = QTableView()
            gv.setModel(gm)
            gv.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
            gv.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
            gv.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
            gv.setShowGrid(False)
            gv.verticalHeader().setVisible(False)
            gv.verticalHeader().setDefaultSectionSize(28)
            gv.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
            gv.horizontalHeader().setStretchLastSection(False)
            gv.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            gv.setMinimumWidth(320)
            for c in range(1, gm.columnCount()):
                gv.setColumnWidth(c, 110 if c == 1 and kind == "albums" else 64)
            tp = TrackPane()
            tp.tmodel.numbered = kind == "playlists"
            tp.set_sort_indicator(None, False)
            tp.sort_changed.connect(lambda key, desc, k=kind: self._group_header_sort(k, key, desc))
            tp.activated_row.connect(lambda r, p=tp: self._play_from(p.tmodel.tracks, r))
            tp.enqueue_requested.connect(self._enqueue)
            gv.selectionModel().currentRowChanged.connect(lambda cur, prev, k=kind: self._group_selected(k))
            sp = QSplitter()
            sp.addWidget(gv)
            sp.addWidget(tp)
            sp.setStretchFactor(0, 2)
            sp.setStretchFactor(1, 3)
            self.stack.addWidget(sp)
            self.groups[kind] = (gm, gv, tp, sp)

        self.queue_list = QListWidget()
        self.queue_list.itemDoubleClicked.connect(lambda it: self.engine.play_index(self.queue_list.row(it)))
        self.stack.addWidget(self.queue_list)
        split.addWidget(self.stack)
        split.setStretchFactor(1, 1)
        split.setChildrenCollapsible(False)
        split.setSizes([170, 1000])
        outer.addWidget(split, 1)

        outer.addWidget(self._build_transport())

        self.search.textChanged.connect(lambda _t: self._search_timer.start())
        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(120)
        self._search_timer.timeout.connect(self.refresh)
        self.sort_combo.currentIndexChanged.connect(self._sort_combo_changed)
        self.desc_btn.toggled.connect(self._desc_toggled)

    def _build_transport(self) -> QWidget:
        bar = QFrame()
        bar.setObjectName("panel")
        lay = QHBoxLayout(bar)
        lay.setContentsMargins(14, 8, 14, 8)
        lay.setSpacing(10)

        info = QVBoxLayout()
        self.now_title = QLabel()
        self.now_title.setObjectName("title")
        self.now_artist = QLabel()
        self.now_artist.setObjectName("muted")
        info.addWidget(self.now_title)
        info.addWidget(self.now_artist)
        left = QWidget()
        left.setLayout(info)
        left.setFixedWidth(240)
        left.setStyleSheet("background: transparent;")
        lay.addWidget(left)

        def btn(name="", checkable=False, size=32):
            b = QToolButton()
            b.setCheckable(checkable)
            b.setFixedSize(size, size)
            b.setAutoRaise(False)
            if name:
                b.setObjectName(name)
            return b

        self.shuffle_btn = btn(checkable=True)
        self.prev_btn = btn()
        self.play_btn = btn("play", size=40)
        self.next_btn = btn()
        self.repeat_btn = btn(checkable=True)
        for b in (self.shuffle_btn, self.prev_btn, self.play_btn, self.next_btn, self.repeat_btn):
            lay.addWidget(b)
        self.shuffle_btn.toggled.connect(self._shuffle_toggled)
        self.prev_btn.clicked.connect(self.engine.previous)
        self.play_btn.clicked.connect(self.engine.toggle)
        self.next_btn.clicked.connect(self.engine.next)
        self.repeat_btn.clicked.connect(self._cycle_repeat)

        self.pos_label = QLabel("0:00")
        self.pos_label.setObjectName("muted")
        self.seek_slider = ClickSlider(Qt.Orientation.Horizontal)
        self.seek_slider.setRange(0, 1000)
        self.dur_label = QLabel("0:00")
        self.dur_label.setObjectName("muted")
        lay.addWidget(self.pos_label)
        lay.addWidget(self.seek_slider, 1)
        lay.addWidget(self.dur_label)
        self.seek_slider.sliderReleased.connect(self._seek_released)

        self.vol_icon = QLabel()
        self.vol_icon.setFixedSize(20, 20)
        self.volume_slider = ClickSlider(Qt.Orientation.Horizontal)
        self.volume_slider.setRange(0, 100)
        self.volume_slider.setFixedWidth(100)
        self.volume_slider.valueChanged.connect(self._volume_changed)
        self.device_combo = QComboBox()
        self.device_combo.setMinimumWidth(190)
        self.device_combo.setMaximumWidth(260)
        self.device_combo.currentIndexChanged.connect(self._device_changed)
        lay.addWidget(self.vol_icon)
        lay.addWidget(self.volume_slider)
        lay.addWidget(self.device_combo)
        return bar

    def _build_menus(self) -> None:
        mb = self.menuBar()
        self.m_file, self.m_play, self.m_view = mb.addMenu(""), mb.addMenu(""), mb.addMenu("")

        def act(menu, shortcut=None, slot=None, checkable=False):
            a = QAction(self)
            a.setCheckable(checkable)
            if shortcut:
                a.setShortcut(QKeySequence(shortcut))
            if slot:
                a.triggered.connect(slot)
            menu.addAction(a)
            return a

        self.a_reload = act(self.m_file, "Ctrl+R", lambda: self.load_library(force=True))
        self.a_choose = act(self.m_file, None, self.choose_library_file)
        self.m_file.addSeparator()
        self.a_quit = act(self.m_file, "Ctrl+Q", self.close)
        self.a_toggle = act(self.m_play, "Space", self.engine.toggle)
        self.a_next = act(self.m_play, "Ctrl+Right", self.engine.next)
        self.a_prev = act(self.m_play, "Ctrl+Left", self.engine.previous)
        self.a_find = act(self.m_view, "Ctrl+F", lambda: (self.search.setFocus(), self.search.selectAll()))
        self.m_view.addSeparator()
        self.a_theme = act(self.m_view, "Ctrl+T", lambda: self.set_theme("dark" if theme.current_name() == "light" else "light"))
        self.m_lang = self.m_view.addMenu("")
        self.lang_actions = {}
        for code, name in i18n.LANGUAGES:
            a = QAction(name, self)
            a.setCheckable(True)
            a.triggered.connect(lambda _c=False, c=code: self.set_language(c))
            self.m_lang.addAction(a)
            self.lang_actions[code] = a

    # ---- texts, icons, theme, language ---------------------------------------------------------------
    def _apply_texts(self) -> None:
        self.setWindowTitle("moum player")
        self.search.setPlaceholderText(tr("Search title, artist or album"))
        names = {"songs": "Songs", "albums": "Albums", "artists": "Artists", "playlists": "Playlists", "queue": "Queue"}
        self.nav.blockSignals(True)
        for i, v in enumerate(VIEWS):
            self.nav.item(i).setText(names[v])
        self.nav.setCurrentRow(VIEWS.index(self.view))
        self.nav.blockSignals(False)
        self.m_file.setTitle("File")
        self.m_play.setTitle("Playback")
        self.m_view.setTitle("View")
        self.m_lang.setTitle("Language")
        self.a_reload.setText("Reload library")
        self.a_choose.setText("Choose library file...")
        self.a_quit.setText("Quit")
        self.a_toggle.setText("Play / Pause")
        self.a_next.setText("Next")
        self.a_prev.setText("Previous")
        self.a_find.setText("Find")
        self.a_theme.setText("Toggle dark mode")
        for code, a in self.lang_actions.items():
            a.setChecked(code == i18n.language())
        self.desc_btn.setText("Z-A" if self.desc_btn.isChecked() else "A-Z")
        self.desc_btn.setToolTip(tr("Reverse the sort order."))
        self.sort_combo.setToolTip(tr("Sort the Songs list by this column."))
        self.shuffle_btn.setToolTip(tr("Shuffle: play the queue in random order."))
        self.repeat_btn.setToolTip(tr("Repeat: off, all tracks, or the current track."))
        self.device_combo.setToolTip(tr("Choose where the sound goes."))
        self.device_combo.setItemText(0, "System default")
        if self._banner_src is not None:
            self.banner.setText(i18n.retr((self._banner_src.src, self._banner_src.kw)))
        if self._status_src is not None:
            self.statusBar().showMessage(i18n.retr((self._status_src.src, self._status_src.kw)))
        self._update_now_playing()

    def _apply_icons(self) -> None:
        ink = theme.INK
        self.shuffle_btn.setIcon(icons.glyph("shuffle", theme.ON_ACCENT if self.shuffle_btn.isChecked() else ink))
        self.prev_btn.setIcon(icons.glyph("prev", ink))
        self.next_btn.setIcon(icons.glyph("next", ink))
        self.play_btn.setIcon(icons.glyph("pause" if self.engine.state == PLAYING else "play", theme.ON_ACCENT))
        mode = self.engine.queue.repeat
        self.repeat_btn.setChecked(mode != "off")
        self.repeat_btn.setIcon(icons.glyph("repeat_one" if mode == "one" else "repeat",
                                            theme.ON_ACCENT if mode != "off" else ink))
        self.vol_icon.setPixmap(icons.glyph("volume", ink).pixmap(20, 20))

    def set_theme(self, name: str) -> None:
        name = theme.apply(name)
        QApplication.instance().setStyleSheet(theme.STYLESHEET)
        self.settings.set("theme", name)
        self.settings.save()
        self._apply_icons()
        for w in self.findChildren(QTableView):
            w.viewport().update()

    def set_language(self, code: str) -> None:
        i18n.set_language(code)
        self.settings.set("language", i18n.language())
        self.settings.save()
        self._apply_texts()

    # ---- library --------------------------------------------------------------------------------------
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
        if data.status != lm.OK and self.cache.tracks:
            # keep what is shown; just say the refresh failed
            self._set_banner(self._status_banner(data))
            return
        self.cache.load(data)
        self._set_banner(self._status_banner(data) if data.status != lm.OK or not data.tracks else None)
        self.refresh()
        if data.status == lm.OK:
            self._set_status(tr("Loaded {n} tracks", n=len(data.tracks)))

    def _status_banner(self, data: lm.LibraryData):
        if data.status == lm.MISSING:
            return tr("No library found. Run moum deck once to create it, or pick its library file in the File menu.")
        if data.status == lm.LOCKED:
            return tr("The moum deck library is busy right now. It will refresh when it is free.")
        if data.status == lm.ERROR:
            return tr("The library could not be read: {detail}", detail=data.message)
        return tr("The library is empty. Add music folders in moum deck.")

    def _set_banner(self, src) -> None:
        self._banner_src = src
        if src is None:
            self.banner.hide()
        else:
            self.banner.setText(src)
            self.banner.show()

    def _set_status(self, src) -> None:
        self._status_src = src
        self.statusBar().showMessage(src)

    def choose_library_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "moum deck library", str(paths.deck_app_data_dir()),
                                              "SQLite (*.db);;All files (*)")
        if path:
            self._deck_db = None
            self.settings.set("deck_db_path", path)
            self.settings.save()
            self.load_library(force=True)

    # ---- views -------------------------------------------------------------------------------------------
    def set_view(self, name: str) -> None:
        if name not in VIEWS:
            name = "songs"
        self.view = name
        self.settings.set("last_view", name)
        self.stack.setCurrentIndex(VIEWS.index(name))
        if self.nav.currentRow() != VIEWS.index(name):
            self.nav.blockSignals(True)
            self.nav.setCurrentRow(VIEWS.index(name))
            self.nav.blockSignals(False)
        self.sort_combo.setEnabled(name == "songs")
        self.desc_btn.setEnabled(name == "songs")
        self.search.setEnabled(name != "queue")
        self.refresh()

    def refresh(self) -> None:
        q = self.search.text()
        if self.view == "songs":
            tracks = self.cache.search(q)
            tracks = self.cache.sort(tracks, self.sort_key, self.sort_desc)
            self.songs_pane.tmodel.set_tracks(tracks)
            self.songs_pane.set_sort_indicator(
                self.sort_key if self.sort_key in {c[1] for c in TRACK_COLUMNS} else None, self.sort_desc)
        elif self.view in self.groups:
            self._refresh_groups(self.view, q)
        else:
            self._refresh_queue()
        self._update_current_marker()

    def _refresh_groups(self, kind: str, q: str) -> None:
        gm, gv, tp, _sp = self.groups[kind]
        matched = None
        if q.strip():
            matched = {t.id for t in self.cache.search(q)}
        if kind == "albums":
            rows = self.cache.albums()
        elif kind == "artists":
            rows = self.cache.artists()
        else:
            rows = self.cache.playlists
        if matched is None:
            counts = None
        else:
            keep, counts = [], []
            for r in rows:
                ids = [t.id for t in r.tracks] if hasattr(r, "tracks") else r.track_ids
                n = sum(1 for i in ids if i in matched)
                if n:
                    keep.append(r)
                    counts.append(n)
            rows = keep
        sel_key = self._group_key(self._selected_group(kind))
        gm.set_rows(rows, counts)
        row = next((i for i, r in enumerate(rows) if self._group_key(r) == sel_key), 0 if rows else -1)
        if row >= 0:
            gv.selectRow(row)
            gv.setCurrentIndex(gm.index(row, 0))
        self._group_selected(kind)

    @staticmethod
    def _group_key(r):
        if r is None:
            return None
        return (type(r).__name__, getattr(r, "id", None), getattr(r, "name", None), getattr(r, "artist", None))

    def _selected_group(self, kind: str):
        gm, gv, _tp, _sp = self.groups[kind]
        idx = gv.currentIndex()
        return gm.rows[idx.row()] if idx.isValid() and idx.row() < len(gm.rows) else None

    def _group_selected(self, kind: str) -> None:
        gm, gv, tp, _sp = self.groups[kind]
        g = self._selected_group(kind)
        if g is None:
            tp.tmodel.set_tracks([])
            return
        tracks = list(g.tracks) if hasattr(g, "tracks") else self.cache.playlist_tracks(g)
        q = self.search.text()
        if q.strip():
            keep = {t.id for t in self.cache.search(q)}
            tracks = [t for t in tracks if t.id in keep]
        tp.tmodel.set_tracks(tracks)
        tp.set_sort_indicator(None, False)
        tp.tmodel.set_current(self._current_track_id())

    def _refresh_queue(self) -> None:
        q = self.engine.queue
        self.queue_list.clear()
        cur = q.current_index
        for i, it in enumerate(q.items):
            text = f"{it.title}  -  {it.artist}" if it.artist else it.title
            item = QListWidgetItem(("> " if i == cur else "   ") + text)
            self.queue_list.addItem(item)
        if cur is not None:
            self.queue_list.setCurrentRow(cur)

    # ---- sorting ----------------------------------------------------------------------------------------------
    def _sort_combo_changed(self, _i: int) -> None:
        self.sort_key = self.sort_combo.currentData()
        self.settings.set("sort_key", self.sort_key)
        self.refresh()

    def _desc_toggled(self, on: bool) -> None:
        self.sort_desc = on
        self.desc_btn.setText("Z-A" if on else "A-Z")
        self.settings.set("sort_desc", on)
        self.refresh()

    def _songs_header_sort(self, key: str, desc: bool) -> None:
        self.sort_key, self.sort_desc = key, desc
        self.sort_combo.blockSignals(True)
        self.sort_combo.setCurrentIndex(SORT_KEYS.index(key))
        self.sort_combo.blockSignals(False)
        self.desc_btn.blockSignals(True)
        self.desc_btn.setChecked(desc)
        self.desc_btn.blockSignals(False)
        self.desc_btn.setText("Z-A" if desc else "A-Z")
        self.settings.set("sort_key", key)
        self.settings.set("sort_desc", desc)
        self.refresh()

    def _group_header_sort(self, kind: str, key: str, desc: bool) -> None:
        tp = self.groups[kind][2]
        tp.tmodel.set_tracks(self.cache.sort(tp.tmodel.tracks, key, desc))

    # ---- playback glue -------------------------------------------------------------------------------------------
    def _play_from(self, tracks: list[lm.Track], row: int) -> None:
        if not tracks:
            return
        self.engine.set_queue([queue_item(t) for t in tracks], row, play=True)
        self._after_transport_change()

    def _enqueue(self, tracks: list[lm.Track], next_up: bool) -> None:
        self.engine.enqueue([queue_item(t) for t in tracks], next_up=next_up)
        if self.engine.state == STOPPED and self.engine.queue.current_index is None:
            self.engine.queue.jump(0)
        if self.view == "queue":
            self._refresh_queue()
        self._set_status(tr("Queued {n} tracks", n=len(tracks)))

    def _shuffle_toggled(self, on: bool) -> None:
        self.engine.set_shuffle(on)
        self.settings.set("shuffle", on)
        self._apply_icons()

    def _cycle_repeat(self) -> None:
        nxt = {"off": "all", "all": "one", "one": "off"}[self.engine.queue.repeat]
        self.engine.set_repeat(nxt)
        self.settings.set("repeat", nxt)
        self._apply_icons()

    def _volume_changed(self, v: int) -> None:
        self.engine.set_volume(v / 100)
        self.settings.set("volume", v / 100)

    def _seek_released(self) -> None:
        dur = self.engine.duration()
        if dur:
            self.engine.seek(self.seek_slider.value() / 1000 * dur)

    def _populate_devices(self) -> None:
        self.device_combo.blockSignals(True)
        self.device_combo.clear()
        self.device_combo.addItem("System default", None)
        saved = self.settings.get("output_device")
        chosen = 0
        try:
            devices = self.device_lister()
        except Exception:  # noqa: BLE001
            devices = []
        for d in devices:
            if d.hostapi == "Windows WDM-KS":
                continue          # rejects callback streams on many drivers (seen in moum deck)
            self.device_combo.addItem(d.label, d.key)
            if saved and d.key == (saved.get("name"), saved.get("hostapi", "")):
                chosen = self.device_combo.count() - 1
        self.device_combo.setCurrentIndex(chosen)
        self.device_combo.blockSignals(False)
        self.engine.device = self.device_combo.currentData()

    def _device_changed(self, _i: int) -> None:
        key = self.device_combo.currentData()
        self.settings.set("output_device", {"name": key[0], "hostapi": key[1]} if key else None)
        self.settings.save()
        self.engine.set_device(key)

    # ---- periodic tick --------------------------------------------------------------------------------------------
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
            self._update_now_playing()
            self._update_current_marker()
            if self.view == "queue":
                self._refresh_queue()
        elif kind == "state":
            self._update_transport()
        elif kind == "ended":
            self._update_now_playing()
        elif kind == "error":
            _, what, title, detail = ev
            if what == "no_decoder":
                self._set_status(tr('Cannot play "{title}": this format needs ffmpeg, which was not found.', title=title))
            elif what == "unreadable":
                self._set_status(tr('Cannot play "{title}": the file is missing or unreadable.', title=title))
            else:
                self._set_status(tr("Cannot open the audio output: {detail}", detail=detail))
        elif kind == "device_fallback":
            self._set_status(tr("The selected output device is not available, so the system default is used."))

    def _after_transport_change(self) -> None:
        self._update_transport()
        self._update_now_playing()
        self._update_current_marker()
        if self.view == "queue":
            self._refresh_queue()

    def _current_track_id(self) -> int | None:
        it = self.engine.queue.current
        return it.track_id if it and self.engine.state != STOPPED else None

    def _update_current_marker(self) -> None:
        tid = self._current_track_id()
        self.songs_pane.tmodel.set_current(tid)
        for _gm, _gv, tp, _sp in self.groups.values():
            tp.tmodel.set_current(tid)

    def _update_transport(self) -> None:
        self._apply_icons()

    def _update_now_playing(self) -> None:
        it = self.engine.queue.current
        if it is None or self.engine.state == STOPPED:
            self.now_title.setText(tr("Nothing is playing"))
            self.now_artist.setText("")
            return
        self.now_title.setText(it.title)
        self.now_artist.setText(" - ".join(x for x in (it.artist, it.album) if x))

    def _update_position(self) -> None:
        pos, dur = self.engine.position(), self.engine.duration()
        self.pos_label.setText(fmt_time(pos))
        self.dur_label.setText(fmt_time(dur))
        if not self.seek_slider.isSliderDown():
            self.seek_slider.blockSignals(True)
            self.seek_slider.setValue(int(pos / dur * 1000) if dur else 0)
            self.seek_slider.blockSignals(False)

    # ---- shutdown ---------------------------------------------------------------------------------------------------
    def closeEvent(self, e) -> None:
        self.timer.stop()
        if self._deck_watch is not None:
            self._deck_watch.close()
        self.settings.save()
        if self.media_keys is not None:
            self.media_keys.stop()
        self.engine.close()
        super().closeEvent(e)
