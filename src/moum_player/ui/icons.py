"""Provisional icons, drawn at run time (no image files). Deliberately unlike moum deck's icon:
the app icon is a rounded teal square with a play triangle and a small queue bar."""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap, QPolygonF

SIZE = 64


def _canvas() -> tuple[QPixmap, QPainter]:
    pm = QPixmap(SIZE, SIZE)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    return pm, p


def _tri(p: QPainter, x0, y0, x1, y1, x2, y2):
    p.drawPolygon(QPolygonF([QPointF(x0, y0), QPointF(x1, y1), QPointF(x2, y2)]))


def glyph(kind: str, color: str) -> QIcon:
    pm, p = _canvas()
    c = QColor(color)
    p.setBrush(QBrush(c))
    p.setPen(Qt.PenStyle.NoPen)
    if kind == "play":
        _tri(p, 20, 12, 20, 52, 54, 32)
    elif kind == "pause":
        p.drawRoundedRect(QRectF(16, 12, 12, 40), 3, 3)
        p.drawRoundedRect(QRectF(36, 12, 12, 40), 3, 3)
    elif kind == "next":
        _tri(p, 12, 14, 12, 50, 40, 32)
        p.drawRoundedRect(QRectF(44, 14, 8, 36), 2, 2)
    elif kind == "prev":
        _tri(p, 52, 14, 52, 50, 24, 32)
        p.drawRoundedRect(QRectF(12, 14, 8, 36), 2, 2)
    elif kind in ("shuffle", "repeat", "repeat_one"):
        pen = QPen(c, 5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        path = QPainterPath()
        if kind == "shuffle":
            path.moveTo(10, 20); path.lineTo(24, 20); path.cubicTo(38, 20, 28, 44, 44, 44); path.lineTo(52, 44)
            path.moveTo(10, 44); path.lineTo(24, 44); path.cubicTo(38, 44, 28, 20, 44, 20); path.lineTo(52, 20)
            p.drawPath(path)
            p.setPen(Qt.PenStyle.NoPen); p.setBrush(QBrush(c))
            _tri(p, 50, 12, 50, 28, 60, 20); _tri(p, 50, 36, 50, 52, 60, 44)
        else:
            path.addRoundedRect(QRectF(10, 16, 40, 32), 10, 10)
            p.drawPath(path)
            p.setPen(Qt.PenStyle.NoPen); p.setBrush(QBrush(c))
            _tri(p, 40, 6, 40, 26, 54, 16)
            if kind == "repeat_one":
                p.setPen(QPen(c, 4)); p.drawLine(31, 26, 31, 40)
    elif kind == "volume":
        p.drawRect(QRectF(10, 24, 10, 16))
        _tri(p, 20, 24, 20, 40, 34, 52); _tri(p, 20, 24, 34, 12, 34, 52)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(c, 4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawArc(QRectF(26, 20, 24, 24), -50 * 16, 100 * 16)
    p.end()
    return QIcon(pm)


def app_icon() -> QIcon:
    pm, p = _canvas()
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QBrush(QColor("#0f8f7e")))
    p.drawRoundedRect(QRectF(2, 2, 60, 60), 16, 16)
    p.setBrush(QBrush(QColor("#ffffff")))
    _tri(p, 24, 16, 24, 44, 46, 30)
    p.drawRoundedRect(QRectF(16, 50, 32, 5), 2.5, 2.5)
    p.end()
    return QIcon(pm)
