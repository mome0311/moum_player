"""MainWindow: navigation."""
from __future__ import annotations

import logging

from PySide6.QtCore import QEvent, Qt, QTimer
from PySide6.QtWidgets import QAbstractSpinBox, QApplication, QLineEdit, QPlainTextEdit, QTextEdit

from ...library import purchase_sources as psrc
from ..grid import Card
from ..widgets import _Button

from .common import VIEWS, _TEXT_KEYS

logger = logging.getLogger(__name__)


class NavigationMixin:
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

    def _playing_track(self):
        cur = self.engine.queue.current
        return self.cache.by_id.get(cur.track_id) if cur is not None else None

    def show_playing(self) -> None:
        """View › Show the song playing (Ctrl L, a click on the play bar's title): the Songs list,
        search and filter cleared, the song selected and scrolled to (review U-3, iTunes' Ctrl L)."""
        t = self._playing_track()
        if t is None or self.overlay is not None:
            return
        if self.view != "songs" or self.filter is not None or self.search.text():
            self.set_view("songs")
        v = self.songs_pane
        row = v.tmodel.row_of(t.id)
        if row < 0:
            return
        idx = v.tmodel.index(row)
        v.clearSelection()
        v.setCurrentIndex(idx)
        v.selectionModel().select(idx, v.selectionModel().SelectionFlag.ClearAndSelect)
        v.scrollTo(idx, v.ScrollHint.PositionAtCenter)
        v.setFocus()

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
        elif kind == "pp":
            self.open_player_playlist(val)
        else:
            self.open_playlist(val)

    def set_grid_mode(self, mode: str) -> None:
        self.grid_mode = mode if mode in ("grid", "list") else "grid"
        self.settings.set("grid_mode", self.grid_mode)
        self.grid.set_mode(self.grid_mode)
        self.page.seg.set_current(self.grid_mode)

    def set_queue_open(self, on: bool, remember: bool = True) -> None:
        """Show or hide the queue panel. remember=False: only this time (songs were added while the saved
        choice is to show it)."""
        self.queue_open = bool(on)
        if remember:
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
          play, ← → = seek) never fire while typing, and neither do Alt + digits (stars), so a
          Windows Alt code types its letter;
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
            if (isinstance(fw, (QLineEdit, QTextEdit, QPlainTextEdit, QAbstractSpinBox))
                    and mods == Qt.KeyboardModifier.AltModifier and Qt.Key.Key_0 <= e.key() <= Qt.Key.Key_9):
                e.accept()                    # Alt + digits while typing: the field's (a Windows Alt code), not stars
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
