"""The draggable border between two panels of the main window (sidebar | list | Up next).

It sits in the gap between the tiles and is as wide as that gap, so the look does not change: nothing is
drawn until the mouse is over it (a thin --groove line) or it is being dragged (--acc). Dragging reports
the distance moved; MainWindow turns that into a panel width. Double-click asks for the default width."""
from __future__ import annotations

from PySide6.QtCore import QEvent, QRectF, Qt, Signal
from PySide6.QtWidgets import QSizePolicy, QWidget

from .theme import px, pxf, qc
from .widgets import painter

GAP = 16          # logical px: the gap between two tiles = the handle's width (= its hit area)
LINE = 3          # logical px: the hover line

# logical px at 100% display size
SIDEBAR_DEFAULT, SIDEBAR_RANGE = 232, (180, 360)
QUEUE_DEFAULT, QUEUE_RANGE = 320, (240, 480)
CONTENT_MIN = 480
# the collapsed sidebar: a narrow icon-only rail. Dragging the full sidebar narrower than SNAP snaps it to the
# rail; dragging the rail EXPAND_AT wide expands it again (to the width it had).
SIDEBAR_RAIL = 64
SIDEBAR_SNAP = 150
SIDEBAR_EXPAND_AT = 120


class PanelHandle(QWidget):
    dragged = Signal(int)        # horizontal distance from the press (device-independent px, + = right)
    started = Signal()
    finished = Signal()
    reset = Signal()

    def __init__(self, name: str, parent=None):
        super().__init__(parent)
        self.setFixedWidth(px(GAP))
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Expanding)
        self.setCursor(Qt.CursorShape.SplitHCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)
        self.setAccessibleName(name)
        self.setToolTip("")
        self._hover = False
        self._press_x: float | None = None

    def is_dragging(self) -> bool:
        return self._press_x is not None

    def enterEvent(self, e):
        self._hover = True
        self.update()
        super().enterEvent(e)

    def leaveEvent(self, e):
        self._hover = False
        self.update()
        super().leaveEvent(e)

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self._press_x = e.globalPosition().x()
            self.started.emit()
            self.update()
            e.accept()
        else:
            super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        if self._press_x is not None:
            self.dragged.emit(int(round(e.globalPosition().x() - self._press_x)))
            e.accept()
        else:
            super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        if self._press_x is not None and e.button() == Qt.MouseButton.LeftButton:
            self._press_x = None
            self.update()
            self.finished.emit()
            e.accept()
        else:
            super().mouseReleaseEvent(e)

    def mouseDoubleClickEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self.reset.emit()
            e.accept()

    def hideEvent(self, e):
        self._hover = False
        if self._press_x is not None:                  # hidden mid-drag (window got narrow): end it cleanly
            self._press_x = None
            self.finished.emit()
        super().hideEvent(e)

    def changeEvent(self, e):
        if e.type() == QEvent.Type.EnabledChange:
            self.update()
        super().changeEvent(e)

    def paintEvent(self, e):
        if not (self._hover or self._press_x is not None):
            return
        p = painter(self)
        w = max(2.0, pxf(LINE))
        r = QRectF((self.width() - w) / 2, pxf(10), w, max(0.0, self.height() - pxf(20)))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(qc("ACC" if self._press_x is not None else "GROOVE"))
        p.drawRoundedRect(r, w / 2, w / 2)
