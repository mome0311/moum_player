"""Settings › General › Close button › "Keep playing in tray": the tray icon (QSystemTrayIcon) and its menu.

With the tray on, the window's close button hides moum player to the tray and playback goes on; media keys keep
working (they are global). The menu: show / hide the window, play / pause, next, previous, the song that is playing
(greyed), Quit. A double click shows the window. The first time the window goes to the tray a balloon says so.

A real quit - the tray's Quit, File › Exit, Alt+F4 / the close button while the setting is "quit", logging off -
goes through MainWindow.quit_app, which runs the shutdown steps once.

`system_tray_available` and `ICON_CLASS` are module attributes so that tests can fake the tray.
"""
from __future__ import annotations

import logging

from PySide6.QtCore import QTimer
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

from . import icons
from .i18n import tr

logger = logging.getLogger(__name__)

ICON_CLASS = QSystemTrayIcon


def system_tray_available() -> bool:
    try:
        return bool(QSystemTrayIcon.isSystemTrayAvailable())
    except Exception:  # noqa: BLE001
        return False


class TrayController:
    def __init__(self, win):
        self.win = win
        self.icon = None
        self.menu: QMenu | None = None
        self.items: dict[str, QAction] = {}
        self._retries = 0

    # ---- state ----------------------------------------------------------------------------------------------------
    @staticmethod
    def available() -> bool:
        return system_tray_available()

    def wanted(self) -> bool:
        return self.win.settings.get("close_action") == "tray"

    @property
    def active(self) -> bool:
        """The tray icon is there and shown: closing the window hides it instead of quitting."""
        return self.icon is not None and bool(self.icon.isVisible())

    def sync(self) -> None:
        """Show the icon when the setting is "tray" (and a tray exists); remove it otherwise."""
        app = QApplication.instance()
        if self.wanted() and self.available():
            self._create()
            self.icon.show()
            if app is not None:
                app.setQuitOnLastWindowClosed(False)     # hidden in the tray, or a side window closed: keep running
        else:
            if self.icon is not None:
                self.icon.hide()
            if app is not None:
                app.setQuitOnLastWindowClosed(True)
            if self.wanted() and self._retries < 5:      # right after sign-in the tray may not be ready yet
                self._retries += 1
                QTimer.singleShot(3000, self.win, self.sync)

    def close(self) -> None:
        if self.icon is not None:
            self.icon.hide()
            self.icon.setContextMenu(None)
            self.icon.deleteLater()
            self.icon = None
        if self.menu is not None:
            self.menu.hide()
            self.menu.deleteLater()
            self.menu = None

    def retranslate(self) -> None:
        """The language changed: build the menu again (it is made of already translated texts)."""
        if self.icon is None:
            return
        old = self.menu
        self.menu = self.build_menu()
        self.icon.setContextMenu(self.menu)
        if old is not None:
            old.hide()
            old.deleteLater()

    # ---- the icon and its menu ---------------------------------------------------------------------------------------
    def _create(self) -> None:
        if self.icon is not None:
            return
        win = self.win
        self.icon = ICON_CLASS(icons.app_icon(), win)
        self.icon.setToolTip(tr("moum player"))
        self.menu = self.build_menu()
        self.icon.setContextMenu(self.menu)
        self.icon.activated.connect(self._activated)

    def build_menu(self) -> QMenu:
        win = self.win
        m = QMenu()
        m.setAccessibleName(tr("moum player"))
        it = self.items = {}

        def add(key: str, text: str, slot, enabled: bool = True) -> QAction:
            a = m.addAction(text)
            a.setEnabled(enabled)
            if slot is not None:
                a.triggered.connect(lambda _c=False: slot())
            it[key] = a
            return a

        add("now", tr("Nothing is playing"), None, False)
        m.addSeparator()
        add("window", tr("Show window"), self.toggle_window)
        m.addSeparator()
        add("play", tr("Play"), win.toggle_play)
        add("next", tr("Next"), win.next_track)
        add("previous", tr("Previous"), win.previous_track)
        m.addSeparator()
        add("quit", tr("Exit"), win.quit_app)
        m.aboutToShow.connect(self.refresh_menu)
        self.refresh_menu()
        return m

    def refresh_menu(self) -> None:
        """The items that depend on the moment: the song, play or pause, show or hide."""
        from ..audio.engine import PLAYING

        win = self.win
        info = win.now_info()
        if info:
            title = f"{info['artist']} – {info['title']}" if info.get("artist") else str(info["title"])
            self.items["now"].setText(tr("Now playing: {title}", title=title))
        else:
            self.items["now"].setText(tr("Nothing is playing"))
        self.items["play"].setText(tr("Pause") if win.engine.state == PLAYING else tr("Play"))
        self.items["window"].setText(tr("Hide window") if win.is_window_shown() else tr("Show window"))
        if self.icon is not None:
            self.icon.setToolTip(self.items["now"].text() if info else tr("moum player"))

    # ---- actions -----------------------------------------------------------------------------------------------------
    def toggle_window(self) -> None:
        if self.win.is_window_shown():
            self.win.hide_to_tray()
        else:
            self.win.restore_from_tray()

    def _activated(self, reason) -> None:
        if reason == QSystemTrayIcon.ActivationReason.DoubleClick:
            self.win.restore_from_tray()

    def balloon(self) -> None:
        """The one-time explanation (shown the first time the window goes to the tray)."""
        if self.icon is not None:
            self.icon.showMessage(tr("moum player"),
                                  tr("moum player keeps playing in the tray. Double-click the icon to open the "
                                     "window; choose Exit in its menu to quit."),
                                  icons.app_icon(), 8000)


def quit_application() -> None:
    app = QApplication.instance()
    if app is not None:
        app.quit()
