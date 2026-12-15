"""The Settings window: a separate, non-modal top-level window (like iTunes' Preferences) with a row of icon
tabs (ui/settings_panel.py: General / Playback / Library / Import / Convert / moum deck / Tags / Online /
Export / Advanced) and a search field under them (review U-28).

One instance, reused (opening Settings again raises it). Changes apply at once, so there is no OK / Cancel:
Close or Esc. It remembers the last tab (`settings_section`) and its place and size (`settings_window_geom`)."""
from __future__ import annotations

from PySide6.QtCore import QPoint, QRect, QSize, Qt, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QVBoxLayout, QWidget

from . import icons
from .i18n import tr
from .settings_panel import SettingsPanel
from .theme import px


class SettingsWindow(QWidget):
    closed = Signal()

    def __init__(self, win, section: str = "general"):
        super().__init__(None, Qt.WindowType.Window)
        self.win = win
        self.setWindowTitle(tr("Settings"))
        self.setWindowIcon(icons.app_icon())
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.panel = SettingsPanel(win, section, self)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.panel)
        self.panel.done.connect(self.close)
        from .widgets import Toast

        self.toast = Toast(self)           # the main window's toast would sit behind this window
        self.toast.dismissed.connect(win._hide_toasts)   # a body click hides both copies
        # at the bottom like the main window's, but above the "Changes apply at once." band, never over its button
        self.toast.bottom_fn = lambda: self.panel.foot.height() + px(14)
        self._place()

    def keyPressEvent(self, e) -> None:
        if e.key() == Qt.Key.Key_Escape:                         # Esc = Close (changes are already applied)
            if self.panel.clear_search():                        # ... after it empties the settings search
                return
            self.close()
            return
        super().keyPressEvent(e)

    # ---- place and size --------------------------------------------------------------------------------
    def _place(self) -> None:
        minimum = self.minimumSizeHint()
        size = QSize(px(900), px(680))          # review U-7: 720 x 540 showed about four rows
        geom = self.win.settings.get("settings_window_geom")
        pos = None
        if isinstance(geom, list) and len(geom) == 4 and all(isinstance(v, int) for v in geom):
            size = QSize(max(geom[2], 1), max(geom[3], 1))
            # a size remembered before the 900 x 680 default (720 x 540) widens once; later sizes are kept as the user left them
            if not self.win.settings.get("settings_window_size_v2") and (size.width() < px(900) or size.height() < px(680)):
                size = size.expandedTo(QSize(px(900), px(680)))
            r = QRect(geom[0], geom[1], geom[2], geom[3])
            if any(s.availableGeometry().intersected(r).width() >= 120 and s.availableGeometry().intersected(r).height() >= 80
                   for s in QGuiApplication.screens()):
                pos = QPoint(geom[0], geom[1])
        size = size.expandedTo(minimum)
        screen = self.win.screen() or QGuiApplication.primaryScreen()
        if screen is not None:                                   # never bigger than the screen
            av = screen.availableGeometry()
            size = size.boundedTo(QSize(av.width(), av.height())).expandedTo(minimum)
        self.resize(size)
        if pos is None:                                          # first time: centred over the player
            c = self.win.geometry().center()
            pos = QPoint(c.x() - size.width() // 2, c.y() - size.height() // 2)
        self.move(pos)

    def remember_geometry(self) -> None:
        g = self.geometry()
        self.win.settings.set("settings_window_geom", [g.x(), g.y(), g.width(), g.height()])
        self.win.settings.set("settings_window_size_v2", True)
        self.win.settings.save()

    def bring_to_front(self) -> None:
        if self.isMinimized():
            self.showNormal()
        self.show()
        self.raise_()
        self.activateWindow()

    def closeEvent(self, e) -> None:
        self.remember_geometry()
        super().closeEvent(e)
        self.closed.emit()
