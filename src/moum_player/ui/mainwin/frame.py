"""MainWindow: window frame."""
from __future__ import annotations

import logging

from PySide6.QtCore import QPoint, Qt, QTimer
from PySide6.QtGui import QGuiApplication

from ... import startup_log
from ...settings import DEFAULTS
from .. import theme
from ..panel_handle import (CONTENT_MIN, GAP, QUEUE_RANGE, SIDEBAR_EXPAND_AT, SIDEBAR_RAIL, SIDEBAR_RANGE, SIDEBAR_SNAP)
from ..theme import px

from .common import QUEUE_MIN_WINDOW

logger = logging.getLogger(__name__)


class FrameMixin:
    # ==== window frame ====================================================================================
    def _install_frame(self) -> None:
        """Decide on the custom frame now (window flag only); the native part is installed at the
        first show, when the native window exists on its real screen - creating it here (winId)
        made Windows send a DPI change that resized the window."""
        if self.settings.get("system_title_bar"):
            return
        from PySide6.QtGui import QGuiApplication as _G

        from ...platform.win_frame import WinFrame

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
