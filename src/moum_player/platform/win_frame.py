"""Windows: a frameless-looking main window that keeps the native frame behaviour (decision D1 "B").

The window keeps WS_THICKFRAME | WS_CAPTION | WS_MINIMIZEBOX | WS_MAXIMIZEBOX, so Windows still
resizes it at the edges, snaps it (Win + arrows, dragging to a screen edge), animates minimise /
maximise and draws the DWM drop shadow; but WM_NCCALCSIZE makes the whole window client area (no
title bar, no border) and WM_NCHITTEST tells Windows which parts of our own menu bar act as the
caption (drag / double-click to maximise) and where the resize edges are.

Windows 11 also gets HTMAXBUTTON over our maximise button, which shows the snap-layouts flyout;
Windows 10 does not (returning HTMAXBUTTON there makes Windows draw the classic caption button).

Everything is guarded: off Windows, under a non-"windows" Qt platform (offscreen tests) or when a
call fails, `install()` returns False and the caller falls back to the standard frame.
"""
from __future__ import annotations

import logging
import sys

logger = logging.getLogger(__name__)

WM_NCCALCSIZE = 0x0083
WM_NCHITTEST = 0x0084
WM_NCMOUSEMOVE = 0x00A0
WM_NCLBUTTONDOWN = 0x00A1
WM_NCLBUTTONUP = 0x00A2
WM_NCLBUTTONDBLCLK = 0x00A3
WM_NCMOUSELEAVE = 0x02A2
HTCLIENT, HTCAPTION, HTMAXBUTTON = 1, 2, 9
HTLEFT, HTRIGHT, HTTOP, HTTOPLEFT, HTTOPRIGHT, HTBOTTOM, HTBOTTOMLEFT, HTBOTTOMRIGHT = 10, 11, 12, 13, 14, 15, 16, 17
GWL_STYLE = -16
WS_THICKFRAME, WS_CAPTION, WS_MINIMIZEBOX, WS_MAXIMIZEBOX, WS_SYSMENU = 0x00040000, 0x00C00000, 0x00020000, 0x00010000, 0x00080000
SWP_FLAGS = 0x0001 | 0x0002 | 0x0004 | 0x0020          # NOSIZE | NOMOVE | NOZORDER | FRAMECHANGED
SM_CXSIZEFRAME, SM_CYSIZEFRAME, SM_CXPADDEDBORDER = 32, 33, 92


def is_windows_11() -> bool:
    try:
        return sys.platform == "win32" and sys.getwindowsversion().build >= 22000
    except Exception:  # noqa: BLE001
        return False


def hit_edge(x: float, y: float, w: float, h: float, border: float) -> int:
    """Resize zone for a point in window coordinates (pure, testable); HTCLIENT inside."""
    left, right, top, bottom = x < border, x >= w - border, y < border, y >= h - border
    if top and left:
        return HTTOPLEFT
    if top and right:
        return HTTOPRIGHT
    if bottom and left:
        return HTBOTTOMLEFT
    if bottom and right:
        return HTBOTTOMRIGHT
    if left:
        return HTLEFT
    if right:
        return HTRIGHT
    if top:
        return HTTOP
    if bottom:
        return HTBOTTOM
    return HTCLIENT


class WinFrame:
    """Attach to a QWidget top-level window. `caption_at(QPoint)` -> "caption" | "max" | None
    (window-local logical coordinates); `set_max_hover(bool)` lets the max button show its hover
    while Windows owns the mouse (Windows 11)."""

    def __init__(self, window, caption_at, set_max_hover=None, border: int = 6):
        self.window = window
        self.caption_at = caption_at
        self.set_max_hover = set_max_hover or (lambda on: None)
        self.border = border
        self.installed = False
        self.snap_layouts = is_windows_11()
        self._ctypes = None
        self._hwnd = None
        self._dark = False

    def set_dark(self, dark: bool) -> None:
        """Tell DWM the window is dark (DWMWA_USE_IMMERSIVE_DARK_MODE = 20; 19 on early Windows 10 builds), so the
        thin frame / border Windows still draws matches the theme instead of showing a light edge. Never raises."""
        self._dark = bool(dark)
        if self._hwnd is None or sys.platform != "win32":
            return
        try:
            import ctypes
            from ctypes import wintypes

            val = ctypes.c_int(1 if self._dark else 0)
            dwm = ctypes.windll.dwmapi
            for attr in (20, 19):
                if dwm.DwmSetWindowAttribute(wintypes.HWND(self._hwnd), attr, ctypes.byref(val),
                                             ctypes.sizeof(val)) == 0:
                    break
        except Exception:  # noqa: BLE001
            logger.debug("could not set the dark window frame", exc_info=True)

    @staticmethod
    def supported() -> bool:
        return sys.platform == "win32"

    def install(self) -> bool:
        if sys.platform != "win32":
            return False
        try:
            from PySide6.QtGui import QGuiApplication

            if QGuiApplication.platformName() != "windows":
                return False
            import ctypes
            from ctypes import wintypes

            self._ctypes = (ctypes, wintypes)
            hwnd = int(self.window.winId())
            user32 = ctypes.windll.user32
            get = user32.GetWindowLongPtrW if hasattr(user32, "GetWindowLongPtrW") else user32.GetWindowLongW
            set_ = user32.SetWindowLongPtrW if hasattr(user32, "SetWindowLongPtrW") else user32.SetWindowLongW
            get.restype = ctypes.c_ssize_t
            get.argtypes = [wintypes.HWND, ctypes.c_int]
            set_.restype = ctypes.c_ssize_t
            set_.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
            style = get(hwnd, GWL_STYLE)
            set_(hwnd, GWL_STYLE, style | WS_THICKFRAME | WS_CAPTION | WS_MINIMIZEBOX | WS_MAXIMIZEBOX | WS_SYSMENU)

            class MARGINS(ctypes.Structure):
                _fields_ = [("l", ctypes.c_int), ("r", ctypes.c_int), ("t", ctypes.c_int), ("b", ctypes.c_int)]

            # Only the BOTTOM edge is extended into the client area: that keeps the DWM drop shadow, but no glass
            # strip is drawn along the TOP (with a top margin, a restored window showed a white band above the
            # menu bar - the caption colour of the light Windows theme).
            ctypes.windll.dwmapi.DwmExtendFrameIntoClientArea(wintypes.HWND(hwnd), ctypes.byref(MARGINS(0, 0, 0, 1)))
            self._hwnd = hwnd
            self.set_dark(self._dark)
            user32.SetWindowPos(wintypes.HWND(hwnd), None, 0, 0, 0, 0, SWP_FLAGS)
            self.installed = True
            return True
        except Exception:  # noqa: BLE001 - any failure: keep the standard frame
            logger.info("custom window frame unavailable", exc_info=True)
            return False

    # ---- native events (called from the window's nativeEvent) ----------------------------------------
    def native_event(self, event_type, message):
        """Returns (handled, result) like QWidget.nativeEvent."""
        if not self.installed or event_type != b"windows_generic_MSG":
            return False, 0
        ctypes, wintypes = self._ctypes
        msg = wintypes.MSG.from_address(int(message))
        m = msg.message
        if m == WM_NCCALCSIZE:
            if msg.wParam:
                if self.window.isMaximized():
                    # a maximised window hangs over the screen by its frame: pull the client back
                    rect = ctypes.cast(msg.lParam, ctypes.POINTER(wintypes.RECT)).contents
                    u = ctypes.windll.user32
                    fx = u.GetSystemMetrics(SM_CXSIZEFRAME) + u.GetSystemMetrics(SM_CXPADDEDBORDER)
                    fy = u.GetSystemMetrics(SM_CYSIZEFRAME) + u.GetSystemMetrics(SM_CXPADDEDBORDER)
                    rect.left += fx
                    rect.top += fy
                    rect.right -= fx
                    rect.bottom -= fy
                return True, 0
            return False, 0
        if m == WM_NCHITTEST:
            return True, self._hit_test(msg)
        if self.snap_layouts:
            hit = msg.wParam
            if m in (WM_NCMOUSEMOVE,):
                self.set_max_hover(hit == HTMAXBUTTON)
                if hit == HTMAXBUTTON:
                    return True, 0
            elif m == WM_NCMOUSELEAVE:
                self.set_max_hover(False)
            elif m in (WM_NCLBUTTONDOWN, WM_NCLBUTTONDBLCLK) and hit == HTMAXBUTTON:
                return True, 0
            elif m == WM_NCLBUTTONUP and hit == HTMAXBUTTON:
                w = self.window
                w.showNormal() if w.isMaximized() else w.showMaximized()
                return True, 0
        return False, 0

    def _hit_test(self, msg) -> int:
        ctypes, wintypes = self._ctypes
        x = ctypes.c_short(msg.lParam & 0xFFFF).value
        y = ctypes.c_short((msg.lParam >> 16) & 0xFFFF).value
        rect = wintypes.RECT()
        ctypes.windll.user32.GetWindowRect(msg.hWnd, ctypes.byref(rect))
        dpr = self.window.devicePixelRatioF() or 1.0
        lx, ly = (x - rect.left) / dpr, (y - rect.top) / dpr
        w, h = (rect.right - rect.left) / dpr, (rect.bottom - rect.top) / dpr
        if not self.window.isMaximized():
            edge = hit_edge(lx, ly, w, h, self.border)
            if edge != HTCLIENT:
                return edge
        from PySide6.QtCore import QPoint

        what = self.caption_at(QPoint(int(lx), int(ly)))
        if what == "caption":
            return HTCAPTION
        if what == "max" and self.snap_layouts:
            return HTMAXBUTTON
        return HTCLIENT
