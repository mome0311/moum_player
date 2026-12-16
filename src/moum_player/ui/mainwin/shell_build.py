"""MainWindow: shell."""
from __future__ import annotations

import logging

from PySide6.QtCore import QEvent
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication, QHBoxLayout, QVBoxLayout, QWidget

from .. import health_check_ui, i18n, theme
from ..artwork_cache import artwork_cache
from ..i18n import tr
from ..library_page import LibraryPage
from ..panel_handle import PanelHandle
from ..shell import MenuBar, QueuePanel, Sidebar, Transport
from ..theme import px
from ..widgets import Toast, painter


logger = logging.getLogger(__name__)


class _Root(QWidget):
    def paintEvent(self, e):
        p = painter(self)
        p.fillRect(self.rect(), theme.qc("GROUND"))


class ShellMixin:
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
        self.handle_queue = PanelHandle(tr("Resize the queue"))
        mid.addWidget(self.handle_queue)
        self.queue_panel = QueuePanel()
        mid.addWidget(self.queue_panel)
        self.handle_sidebar.setAccessibleDescription(tr("Drag to resize the sidebar. Double-click to reset."))
        self.handle_queue.setAccessibleDescription(tr("Drag to resize the queue. Double-click to reset."))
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
        mb.min_btn.clicked.connect(self.showMinimized)
        mb.max_btn.clicked.connect(lambda: self.showNormal() if self.isMaximized() else self.showMaximized())
        mb.close_btn.clicked.connect(self.close)
        tp.mini_btn.clicked.connect(self.toggle_mini)
        tp.now_clicked.connect(self.show_playing)
        tp.mini_btn.setAccessibleName(tr("Mini player"))
        sb = self.sidebar
        sb.view_clicked.connect(self.set_view)
        sb.playlist_clicked.connect(self.open_playlist)
        sb.player_playlist_clicked.connect(self.open_player_playlist)
        sb.new_playlist_requested.connect(self.new_playlist)
        sb.player_playlist_menu.connect(self._player_playlist_menu)
        pg.new_playlist_clicked.connect(self.new_playlist)
        sb.source_clicked.connect(self.open_source)
        sb.manage_sources_requested.connect(self.manage_sources)
        sb.toggle_requested.connect(self.toggle_sidebar)
        sb.settings_btn.clicked.connect(lambda: self.open_settings())
        sb.db.clicked.connect(lambda: self.open_settings("deck"))
        sb.set_rail(self.sidebar_collapsed())
        self.search.setText(self._q)
        self.search.textChanged.connect(self._search_changed)
        self.search.installEventFilter(self)
        pg.back_clicked.connect(self.back)
        pg.chip_closed.connect(self.clear_filter)
        pg.columns_clicked.connect(self._columns_menu)
        pg.genre_clicked.connect(self._genre_menu)
        pg.grid_mode_changed.connect(self.set_grid_mode)
        pg.banner.button.clicked.connect(self._banner_action)
        pg.zero.clear_btn.clicked.connect(lambda: (self.search.clear(), self.search.setFocus()))
        pg.empty.add_btn.clicked.connect(lambda: self.add_folder())
        pg.empty.files_btn.clicked.connect(lambda: self.add_files())
        pg.empty.cd_btn.clicked.connect(lambda: self.open_cd_import())
        for b in (pg.empty.add_btn, pg.empty.files_btn, pg.empty.cd_btn):
            b.setEnabled(self.pdb.writable)
        for view in (self.songs_pane, self.album_pane):
            view.tmodel.art_path = self.cache.art_path
            view.activated_row.connect(lambda r, v=view: self._play_from(v.tmodel.tracks, r))
            view.enqueue_requested.connect(self._enqueue)
            view.menu_requested.connect(lambda ts, r, gp, v=view: self._song_menu(v, ts, r, gp))
            view.remove_requested.connect(self.remove_from_library)
            view.stars_clicked.connect(lambda t, n: self.set_stars([t], n))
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
