"""MainWindow: actions & menus."""
from __future__ import annotations

import logging

from PySide6.QtGui import QAction, QKeySequence, QShortcut

from ...audio.engine import PLAYING
from .. import theme
from ..i18n import tr
from ..widgets import PopupMenu

from .common import EXPORT_AGAIN_TIP, IMPORT_DECK_LATER, NOT_YET, SEEK_STEP, VIEWS, VIEW_NAMES

logger = logging.getLogger(__name__)


class ActionsMixin:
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
        A["new_playlist"] = act(tr("New playlist…"), lambda: self.new_playlist(), "Ctrl+N", "Ctrl N")
        A["add_folder"] = act(tr("Add folder…"), lambda: self.add_folder(), "Ctrl+O", "Ctrl O")
        A["add_files"] = act(tr("Add files…"), lambda: self.add_files())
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
        for n in range(6):                                 # the stars of the selected songs (0 = none)
            A[f"rate_{n}"] = act(tr("No stars") if n == 0 else "★" * n,
                                 lambda _c=False, n=n: self.rate_selected(n), f"Alt+{n}", f"Alt {n}", checkable=True)
        for i, v in enumerate(VIEWS, 1):
            A["view_" + v] = act(VIEW_NAMES[v](), lambda _c=False, v=v: self.set_view(v), f"Ctrl+{i}", f"Ctrl {i}",
                                 checkable=True)
        # the iTunes keys (review U-10): Ctrl Alt U the queue, Ctrl Alt S the sidebar (Ctrl B kept), Ctrl L the
        # song playing; Dark mode has no key (Settings › General, View menu)
        A["show_queue"] = act(tr("Show queue"), self.toggle_queue, "Ctrl+Alt+U", "Ctrl Alt U", checkable=True)
        A["toggle_sidebar"] = act(tr("Collapse sidebar"), self.toggle_sidebar, "Ctrl+Alt+S|Ctrl+B", "Ctrl Alt S")
        A["dark"] = act(tr("Dark mode"), self.toggle_dark, checkable=True)
        A["show_playing"] = act(tr("Show the song playing"), self.show_playing, "Ctrl+L", "Ctrl L")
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
        # review U-11: what each does - read the list again / look at the files again
        A["refresh"] = act(tr("Reload the list"), lambda: self.load_library(force=True), "Ctrl+R", "Ctrl R")
        A["rescan"] = act(tr("Check the files again"), lambda: self.rescan_library())
        A["fix_garbled"] = act(tr("Fix garbled tags…"), lambda: self.open_fix_garbled())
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
        for name in ("File", "Edit", "Song", "View", "Library", "Controls", "Help"):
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

    # review U-1 / U-3: Edit keeps the plain editing, Song acts on the selected songs, Library holds the tools
    # that look after the whole library (tidy / find / tags); "rating" is the Rating submenu
    MENUS = (
        ("File", ("new_playlist", "-", "add_folder", "add_files", "import_cd", "-", "export", "export_again", "-",
                  "settings", "-", "exit")),
        ("Edit", ("find", "-", "select_all", "copy")),
        ("Song", ("edit", "rating", "-", "show_in_folder", "-", "remove")),
        ("View", ("view_songs", "view_albums", "view_artists", "view_playlists", "-", "show_playing", "-",
                  "show_queue", "toggle_sidebar", "dark", "-", "zoom_in", "zoom_out", "zoom_reset", "-", "mini")),
        ("Library", ("merge_artists", "organise", "tidy_remixes", "convert", "-",
                     "find_duplicates", "find_missing", "find_covers", "complete_tags", "fix_garbled", "-",
                     "write_files", "undo_tag_writes", "album_info_selected", "album_info_all", "-",
                     "refresh", "rescan")),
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
                elif it == "rating":
                    sub = PopupMenu("bar", self, min_width=180)
                    sub.setTitle(tr("Rating"))
                    for n in (5, 4, 3, 2, 1, 0):
                        sub.addAction(self.actions_by_name[f"rate_{n}"])
                    m.addMenu(sub)
                    self._rating_menu = sub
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
        for k in ("show_in_folder", "edit", "remove", "copy", "show_playing", *(f"rate_{n}" for n in range(6))):
            A[k].setEnabled(True)

    def _sync_actions(self) -> None:
        A = self.actions_by_name
        self.refresh_export_again()
        for v in VIEWS:
            A["view_" + v].setChecked(self.view == v and self.filter is None)
        A["show_queue"].setChecked(self.queue_open)
        A["toggle_sidebar"].setText((tr("Expand sidebar") if self.sidebar_collapsed() else tr("Collapse sidebar"))
                                    + "\tCtrl Alt S")
        A["dark"].setChecked(theme.is_dark())
        A["zoom_reset"].setChecked(theme.zoom_pct() == 100)
        A["play"].setText((tr("Pause") if self.engine.state == PLAYING else tr("Play")) + "\tSpace")
        A["shuffle"].setChecked(self.engine.queue.shuffle)
        for mode in ("off", "all", "one"):
            A["repeat_" + mode].setChecked(self.engine.queue.repeat == mode)
        A["show_in_folder"].setEnabled(bool(self._focus_tracks()))
        A["edit"].setEnabled(self._edit_target() is not None)
        A["new_playlist"].setEnabled(self.pdb.writable)
        A["add_folder"].setEnabled(self.pdb.writable)
        A["add_files"].setEnabled(self.pdb.writable)
        A["convert"].setEnabled(self.pdb.writable and bool(self._selected_tracks()))
        A["import_cd"].setEnabled(self.pdb.writable)
        A["remove"].setEnabled(bool(self._selected_tracks()))
        on_pl = bool(self.filter and self.filter[0] == "pp")      # Del on my playlist's page leaves the playlist only
        A["remove"].setText(tr("Remove from this playlist") if on_pl else tr("Remove from library"))
        A["album_info_selected"].setEnabled(bool(self.selected_album_keys()))
        A["copy"].setEnabled(bool(self._selected_tracks()))
        sel = self._selected_tracks()
        same = {int(t.rating or 0) for t in sel}
        for n in range(6):
            A[f"rate_{n}"].setChecked(bool(sel) and len(same) == 1 and n in same)
            A[f"rate_{n}"].setEnabled(bool(sel) or self._playing_track() is not None)
        A["show_playing"].setEnabled(self._playing_track() is not None)
        A["rescan"].setEnabled(self.pdb.writable and self._rescan_job is None)
        A["mini"].setChecked(self.mini is not None and self.mini.isVisible())
