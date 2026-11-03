"""Keep a window above the others (the mini player's pin).

Windows (the native "windows" Qt platform): SetWindowPos(HWND_TOPMOST / HWND_NOTOPMOST) on the existing
window - no re-creation, so no flicker. Elsewhere (and when that fails): Qt's WindowStaysOnTopHint,
which re-creates the native window (the widget is shown again if it was visible)."""
from __future__ import annotations

import logging
import sys

logger = logging.getLogger(__name__)

HWND_TOPMOST, HWND_NOTOPMOST = -1, -2
SWP_NOSIZE, SWP_NOMOVE, SWP_NOACTIVATE = 0x0001, 0x0002, 0x0010


def _native(widget, on: bool) -> bool:
    from PySide6.QtGui import QGuiApplication

    if sys.platform != "win32" or QGuiApplication.platformName() != "windows" or not widget.isVisible():
        return False
    try:
        import ctypes

        user32 = ctypes.windll.user32
        user32.SetWindowPos.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                        ctypes.c_int, ctypes.c_uint]
        hwnd = ctypes.c_void_p(int(widget.winId()))
        after = ctypes.c_void_p(HWND_TOPMOST if on else HWND_NOTOPMOST)
        return bool(user32.SetWindowPos(hwnd, after, 0, 0, 0, 0, SWP_NOSIZE | SWP_NOMOVE | SWP_NOACTIVATE))
    except Exception:  # noqa: BLE001
        logger.debug("SetWindowPos failed", exc_info=True)
        return False


def set_topmost(widget, on: bool) -> None:
    from PySide6.QtCore import Qt

    if _native(widget, on):
        return
    flag = Qt.WindowType.WindowStaysOnTopHint
    if bool(widget.windowFlags() & flag) == on:
        return
    visible = widget.isVisible()
    widget.setWindowFlag(flag, on)
    if visible:
        widget.show()
