"""MainWindow: shutdown."""
from __future__ import annotations

import logging
import time

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication, QWidget

from .. import icons
from ..i18n import tr


logger = logging.getLogger(__name__)


class ShutdownMixin:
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
            from .. import artwork_cache as _ac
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
        noted = False                     # _skip_wait stays set: "Close now" skips the later waits too (review N1)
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
            from ..tray import quit_application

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
        from ...library import tag_writer as _tw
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
        online = getattr(self, "_online_job", None)
        if online is not None and online.is_alive():  # a lookup / tag write: stops after the current file (review W2)
            online.cancel.set()
            self.wait_threads([online.thread])
            QApplication.processEvents()                  # what it wrote reaches player.db
        self.close_settings_window()
        self.close_convert_window(wait=True)          # a running conversion is stopped and its result stored first
        self.close_cd_import_window(force=True)       # a running rip is stopped; the finished tracks are registered
        self._closing = True                          # results arriving from now on are not stored
        for job in list(self._jobs):
            job.cancel.set()
            job.thread.join(2)
        QApplication.processEvents()                  # their last batches (BPM values) are still stored (review W3)
        self.timer.stop()
        app = QApplication.instance()
        if app is not None:
            app.removeEventFilter(self)
        self.close_overlay()
        if self._deck_watch is not None:
            self._deck_watch.close()
        self.deck_relink.timer.stop()
        self.deck_relink.on_shutdown()                # moves still waiting for moum deck: quickly, never for long
        self.deck_outbox.on_shutdown()                # plays waiting for moum deck: the same
        self._save_session()
        self.pdb.close()
        self.settings.save()
        if self.media_keys is not None:
            self.media_keys.stop()
        self.engine.close()
