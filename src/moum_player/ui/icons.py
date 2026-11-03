"""Icons: the mock-up's own SVG shapes (24x24 viewBox, 2.1-2.4 stroke, round caps), rendered at
run time in any colour and size and cached per (name, colour, size, device pixel ratio), so they
stay sharp at every display size and OS scale. No icon files, no third-party icon set.

Window controls (minimise / maximise / close), the queue drag handle and the "1" of repeat-one
are drawn by the widgets themselves, as in the mock-up (CSS shapes / text, not SVG).
"""
from __future__ import annotations

from PySide6.QtCore import QByteArray, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

_FILLED = 'fill="currentColor"'
_STROKE = 'fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round"'

# name -> (attributes of the <svg> element, inner shapes)   (copied from moum player UI.dc.html)
SHAPES: dict[str, tuple[str, str]] = {
    "search": (_STROKE + ' stroke-width="2.2"', '<circle cx="11" cy="11" r="7"/><path d="M20 20l-4-4"/>'),
    "back": (_STROKE + ' stroke-width="2.4"', '<path d="M15 5l-7 7 7 7"/>'),
    "play": (_FILLED, '<path d="M8 5.6v12.8a1 1 0 0 0 1.5.9l10-6.4a1 1 0 0 0 0-1.7l-10-6.4A1 1 0 0 0 8 5.6z"/>'),
    "pause": (_FILLED, '<rect x="6" y="5" width="4" height="14" rx="1.2"/><rect x="14" y="5" width="4" height="14" rx="1.2"/>'),
    "prev": (_FILLED, '<rect x="5" y="5" width="2.6" height="14" rx="1"/>'
                      '<path d="M19 5.5v13a.8.8 0 0 1-1.2.7L8.5 12.7a.8.8 0 0 1 0-1.4l9.3-6.5a.8.8 0 0 1 1.2.7z"/>'),
    "next": (_FILLED, '<rect x="16.4" y="5" width="2.6" height="14" rx="1"/>'
                      '<path d="M5 5.5v13a.8.8 0 0 0 1.2.7l9.3-6.5a.8.8 0 0 0 0-1.4L6.2 4.8A.8.8 0 0 0 5 5.5z"/>'),
    "shuffle": (_STROKE + ' stroke-width="2.2"',
                '<path d="M3 7h3.5l9 10H21M3 17h3.5l2.6-2.9M13 9.9L15.5 7H21M18 4l3 3-3 3M18 14l3 3-3 3"/>'),
    "repeat": (_STROKE + ' stroke-width="2.2"',
               '<path d="M4 11V9.5A3.5 3.5 0 0 1 7.5 6H20M17 3l3 3-3 3M20 13v1.5a3.5 3.5 0 0 1-3.5 3.5H4M7 21l-3-3 3-3"/>'),
    "volume": (_STROKE + ' stroke-width="2.2"',
               '<path d="M4 9.5v5h3.5L12 18.5v-13L7.5 9.5z" fill="currentColor"/>'
               '<path d="M15.5 9a4 4 0 0 1 0 6M18 6.5a7.5 7.5 0 0 1 0 11"/>'),
    "gear": (_STROKE + ' stroke-width="2.1"',
             '<circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.7 1.7 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1'
             'a1.7 1.7 0 0 0-1.8-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-1.1-1.5 1.7 1.7 0 0 0-1.8.3'
             'l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.8 1.7 1.7 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.7 1.7 0 0 0'
             ' 1.5-1.1 1.7 1.7 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.8.3H9a1.7 1.7 0 0 0 1-1.5V3'
             'a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0'
             '-.3 1.8V9a1.7 1.7 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1z"/>'),
    "device": ('fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"',
               '<rect x="6" y="3" width="12" height="18" rx="2.5"/><circle cx="12" cy="14" r="3"/>'),
    "mini": (_STROKE + ' stroke-width="2.2"',
             '<rect x="3" y="5" width="18" height="14" rx="2.5"/><rect x="12" y="12" width="6" height="4" rx="1" fill="currentColor"/>'),
    "queue": ('fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"',
              '<path d="M4 6h12M4 12h12M4 18h8"/><path d="M17 15v6l4-3z" fill="currentColor"/>'),
    "pin": (_STROKE + ' stroke-width="2.4"', '<path d="M9 4h6l-1 6 4 4H6l4-4zM12 14v7"/>'),
    "expand": (_STROKE + ' stroke-width="2.4"', '<path d="M14 4h6v6M10 20H4v-6M20 4l-7 7M4 20l7-7"/>'),
    "folder": ('fill="none" stroke="currentColor" stroke-width="2.2" stroke-linejoin="round"',
               '<path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>'),
    "close": (_STROKE + ' stroke-width="2.4"', '<path d="M6 6l12 12M18 6L6 18"/>'),
}

_cache: dict[tuple, QPixmap] = {}


def svg(name: str, color: str) -> bytes:
    attrs, body = SHAPES[name]
    doc = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" {attrs}>{body}</svg>'
    return doc.replace("currentColor", color).encode("utf-8")


def pixmap(name: str, color: str, size: int, dpr: float = 1.0) -> QPixmap:
    """`name` drawn `size` logical px square in `color` (a "#rrggbb" string)."""
    key = (name, color, size, round(dpr, 3))
    pm = _cache.get(key)
    if pm is not None:
        return pm
    px = max(1, int(round(size * dpr)))
    pm = QPixmap(px, px)
    pm.fill(Qt.GlobalColor.transparent)
    r = QSvgRenderer(QByteArray(svg(name, color)))
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    r.render(p, QRectF(0, 0, px, px))
    p.end()
    pm.setDevicePixelRatio(dpr)
    if len(_cache) > 600:
        _cache.clear()
    _cache[key] = pm
    return pm


def draw(p: QPainter, name: str, color: str, rect: QRectF, dpr: float = 1.0) -> None:
    """Draw icon `name` centred in `rect` (its size = min(width, height))."""
    s = int(round(min(rect.width(), rect.height())))
    pm = pixmap(name, color, s, dpr)
    p.drawPixmap(QRectF(rect.center().x() - s / 2, rect.center().y() - s / 2, s, s), pm, QRectF(pm.rect()))


def qicon(name: str, color: str, size: int = 24) -> QIcon:
    return QIcon(pixmap(name, color, size, 2.0))


def app_icon() -> QIcon:
    """The mock-up's logo: a teal circle with a small ground-coloured dot."""
    icon = QIcon()
    for s in (16, 24, 32, 48, 64, 128, 256):
        pm = QPixmap(s, s)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(QColor("#0b7f78")))
        p.drawEllipse(QRectF(0.5, 0.5, s - 1, s - 1))
        p.setBrush(QBrush(QColor("#d4ccc3")))
        d = s * 10 / 30
        p.drawEllipse(QRectF((s - d) / 2, (s - d) / 2, d, d))
        p.end()
        icon.addPixmap(pm)
    return icon

