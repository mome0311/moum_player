"""Icons: the mock-up's own SVG shapes (24x24 viewBox, 2.1-2.4 stroke, round caps), rendered at
run time in any colour and size and cached per (name, colour, size, device pixel ratio), so they
stay sharp at every display size and OS scale. No icon files, no third-party icon set.

Window controls (minimise / maximise / close), the queue drag handle and the "1" of repeat-one
are drawn by the widgets themselves, as in the mock-up (CSS shapes / text, not SVG).
"""
from __future__ import annotations

from pathlib import Path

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
    # Settings window tabs (drawn here, original shapes)
    "tab_general": (_STROKE + ' stroke-width="1.9"',
                    '<path d="M4 7h8.8M17.2 7H20M4 17h2.8M11.2 17H20"/><circle cx="15" cy="7" r="2.2"/>'
                    '<circle cx="9" cy="17" r="2.2"/>'),
    "tab_playback": (_STROKE + ' stroke-width="1.9"',
                     '<circle cx="12" cy="12" r="9"/><path d="M10 8.6v6.8l5.6-3.4z" fill="currentColor"/>'),
    "tab_library": (_STROKE + ' stroke-width="1.9"',
                    '<rect x="3.5" y="4" width="4.2" height="16" rx="1"/><rect x="9.3" y="4" width="4.2" height="16" rx="1"/>'
                    '<path d="M15.2 6.1l3.6-.9 3.4 13.3-3.6.9z"/>'),
    "tab_deck": (_STROKE + ' stroke-width="1.9"',
                 '<circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="3.2"/><path d="M12 3.2a8.8 8.8 0 0 1 8.8 8.8"/>'),
    "tab_tags": (_STROKE + ' stroke-width="1.9"',
                 '<path d="M3.5 12.5V5A1.5 1.5 0 0 1 5 3.5h7.2l8.6 8.6a1.5 1.5 0 0 1 0 2.1l-6.9 6.9a1.5 1.5 0 0 1-2.1 0z"/>'
                 '<circle cx="8.3" cy="8.3" r="1.5" fill="currentColor"/>'),
    "tab_online": (_STROKE + ' stroke-width="1.9"',
                   '<circle cx="12" cy="12" r="9"/><path d="M3 12h18"/><ellipse cx="12" cy="12" rx="4" ry="9"/>'),
    "tab_export": (_STROKE + ' stroke-width="1.9"',
                   '<path d="M12 15V3.5M7.5 8L12 3.5 16.5 8"/><path d="M4 14v4a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-4"/>'),
}
SHAPES["tab_import"] = (_STROKE + ' stroke-width="1.9"',
                         '<path d="M12 3.5V15M7.5 10.5L12 15l4.5-4.5"/><path d="M4 14v4a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-4"/>')
SHAPES["tab_convert"] = (_STROKE + ' stroke-width="1.9"',
                          '<path d="M4 9h13.5M14 5.5L17.5 9 14 12.5"/><path d="M20 15H6.5M10 11.5L6.5 15l3.5 3.5"/>')
SHAPES["tab_advanced"] = SHAPES["gear"]

# Sidebar (drawn here, original shapes; same 24 grid and round caps as the Settings tabs)
_NAV = _STROKE + ' stroke-width="1.9"'
SHAPES.update({
    "nav_songs": (_NAV, '<path d="M9 17.5V5.2l11-2.2v12.5"/><circle cx="6.4" cy="17.7" r="2.6"/>'
                        '<circle cx="17.4" cy="15.7" r="2.6"/>'),
    "nav_albums": (_NAV, '<rect x="3.5" y="3.5" width="17" height="17" rx="3.5"/><circle cx="12" cy="12" r="4.2"/>'
                         '<circle cx="12" cy="12" r="1" fill="currentColor"/>'),
    "nav_artists": (_NAV, '<circle cx="12" cy="8" r="3.9"/><path d="M4.6 20c.7-4.1 3.5-6.2 7.4-6.2s6.7 2.1 7.4 6.2"/>'),
    "nav_playlists": (_NAV, '<path d="M4 6.5h11.5M4 11.5h11.5M4 16.5h6.5"/><path d="M19.2 8.5v8.4"/>'
                            '<circle cx="17.1" cy="17" r="2.1"/>'),
    "nav_new_playlist": (_NAV, '<path d="M4 6.5h9M4 11.5h6M4 16.5h6"/><path d="M17 9.5v8M13 13.5h8"/>'),
    "nav_deck_playlist": (_NAV, '<path d="M4 6.5h9.5M4 11.5h5.5M4 16.5h5.5"/><circle cx="17" cy="15" r="4.2"/>'
                                '<circle cx="17" cy="15" r="1" fill="currentColor"/>'),
    "sidebar_toggle": (_NAV, '<rect x="3" y="4.5" width="18" height="15" rx="3.2"/><path d="M9.5 4.5v15"/>'),
})
# Purchase source icons: generic shapes only (no brand marks)
SHAPES.update({
    "src_store": (_NAV, '<path d="M5.2 8.2h13.6l-1 11.6a1 1 0 0 1-1 .9H7.2a1 1 0 0 1-1-.9z"/>'
                        '<path d="M9 8.2V7a3 3 0 0 1 6 0v1.2"/>'),
    "src_download": (_NAV, '<path d="M12 4v11M7.6 10.8L12 15.2l4.4-4.4"/><path d="M4.5 19.5h15"/>'),
    "src_disc": (_NAV, '<circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="2.4"/>'
                       '<path d="M5.9 9.6a6.6 6.6 0 0 1 3.7-3.7"/>'),
    "src_vinyl": (_NAV, '<circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="5.4"/>'
                        '<circle cx="12" cy="12" r="1.2" fill="currentColor"/>'),
    "src_cassette": (_NAV, '<rect x="3" y="5.5" width="18" height="13" rx="2.6"/><circle cx="8.6" cy="11" r="1.8"/>'
                           '<circle cx="15.4" cy="11" r="1.8"/><path d="M7.5 18.5l1.4-3h6.2l1.4 3"/>'),
    "src_gift": (_NAV, '<rect x="4" y="10.5" width="16" height="9.5" rx="1.6"/><rect x="3" y="7.2" width="18" height="3.3" rx="1"/>'
                       '<path d="M12 7.2V20"/><path d="M12 7.2c-.4-2.4-1.8-3.6-3.3-3.3-1.7.4-1.6 3.3 3.3 3.3z'
                       'M12 7.2c.4-2.4 1.8-3.6 3.3-3.3 1.7.4 1.6 3.3-3.3 3.3z"/>'),
    "src_cloud": (_NAV, '<path d="M7.2 19a4.6 4.6 0 0 1-.9-9.1 6 6 0 0 1 11.5-.6A4.9 4.9 0 0 1 17 19z"/>'),
    "src_other": (_NAV, '<rect x="3.5" y="3.5" width="17" height="17" rx="4.5"/>'
                        '<circle cx="8" cy="12" r="1.1" fill="currentColor"/><circle cx="12" cy="12" r="1.1" fill="currentColor"/>'
                        '<circle cx="16" cy="12" r="1.1" fill="currentColor"/>'),
})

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


# ---- a purchase source's icon: a built-in shape or the user's own image ---------------------------------------
_src_cache: dict[tuple, QPixmap] = {}
SOURCE_RADIUS = 0.24                # corner radius of a user image, as a share of its size


def _image_pixmap(path: Path, px: int) -> "QPixmap | None":
    """The user's image at px x px device pixels: scaled to fill the square, centred, corners rounded."""
    from PySide6.QtCore import QSize
    from PySide6.QtGui import QImage, QImageReader, QPainterPath

    ext = path.suffix.lower()
    if ext == ".svg":
        r = QSvgRenderer(str(path))
        if not r.isValid():
            return None
        img = QImage(px, px, QImage.Format.Format_ARGB32_Premultiplied)
        img.fill(Qt.GlobalColor.transparent)
        ip = QPainter(img)
        ip.setRenderHint(QPainter.RenderHint.Antialiasing)
        d = r.defaultSize()
        if d.isEmpty():
            r.render(ip, QRectF(0, 0, px, px))
        else:
            k = min(px / d.width(), px / d.height())          # the whole drawing, centred
            w, h = d.width() * k, d.height() * k
            r.render(ip, QRectF((px - w) / 2, (px - h) / 2, w, h))
        ip.end()
    else:
        rd = QImageReader(str(path))
        if ext == ".ico" and rd.imageCount() > 1:             # the largest image of the icon
            best, best_w = 0, -1
            for i in range(rd.imageCount()):
                if rd.jumpToImage(i):
                    w = rd.size().width()
                    if w > best_w:
                        best, best_w = i, w
            rd.jumpToImage(best)
        src = rd.read()
        if src.isNull():
            return None
        img = src.scaled(QSize(px, px), Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                         Qt.TransformationMode.SmoothTransformation)
        img = img.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
        x, y = (img.width() - px) // 2, (img.height() - px) // 2
        img = img.copy(x, y, px, px)
    out = QPixmap(px, px)
    out.fill(Qt.GlobalColor.transparent)
    p = QPainter(out)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    clip = QPainterPath()
    clip.addRoundedRect(QRectF(0, 0, px, px), px * SOURCE_RADIUS, px * SOURCE_RADIUS)
    p.setClipPath(clip)
    p.drawImage(0, 0, img)
    p.end()
    return out


def source_pixmap(key: str | None, color: str, size: int, dpr: float = 1.0) -> QPixmap:
    """A purchase source's icon `size` logical px square: its built-in shape in `color`, or the user's image
    (rounded square, full colour, crisp at any pixel ratio)."""
    from ..library import purchase_sources as psrc

    kind, what = psrc.source_icon(key)
    return icon_value_pixmap(kind, what, color, size, dpr)


def icon_value_pixmap(kind: str, what, color: str, size: int, dpr: float = 1.0) -> QPixmap:
    if kind == "builtin":
        return pixmap("src_" + str(what), color, size, dpr)
    path = Path(what)
    try:
        st = path.stat()
        stamp = (st.st_mtime_ns, st.st_size)
    except OSError:
        stamp = (0, 0)
    ck = (str(path), stamp, size, round(dpr, 3))
    pm = _src_cache.get(ck)
    if pm is None:
        px = max(1, int(round(size * dpr)))
        pm = _image_pixmap(path, px)
        if pm is None:                                       # unreadable now: the generic shape
            return pixmap("src_other", color, size, dpr)
        pm.setDevicePixelRatio(dpr)
        if len(_src_cache) > 200:
            _src_cache.clear()
        _src_cache[ck] = pm
    return pm


def draw_pixmap_centered(p: QPainter, pm: QPixmap, rect: QRectF) -> None:
    s = pm.width() / pm.devicePixelRatio()
    p.drawPixmap(QRectF(rect.center().x() - s / 2, rect.center().y() - s / 2, s, s), pm, QRectF(pm.rect()))


# ---- the brand mark (ui/assets/logo_mark.svg, built by _tools/build_brand_assets.py) -----------------------
ASSETS = Path(__file__).resolve().parent / "assets"
_logo_renderer: dict = {}
_logo_cache: dict = {}


def logo_renderer() -> "QSvgRenderer | None":
    """The mark's SVG renderer, or None when the asset is missing / broken."""
    path = ASSETS / "logo_mark.svg"
    if path not in _logo_renderer:
        r = QSvgRenderer(str(path)) if path.is_file() else None
        _logo_renderer[path] = r if r is not None and r.isValid() else None
    return _logo_renderer[path]


def logo_pixmap(size: int, dpr: float = 1.0) -> "QPixmap | None":
    """The mark rendered square at `size` logical px (transparent background), cached; None if no asset."""
    r = logo_renderer()
    if r is None:
        return None
    key = (ASSETS, size, round(dpr, 3))
    pm = _logo_cache.get(key)
    if pm is None:
        n = max(1, int(round(size * dpr)))
        pm = QPixmap(n, n)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r.render(p, QRectF(0, 0, n, n))
        p.end()
        pm.setDevicePixelRatio(dpr)
        if len(_logo_cache) > 60:
            _logo_cache.clear()
        _logo_cache[key] = pm
    return pm


def app_icon() -> QIcon:
    """The brand mark at 16 ... 256 px; the old drawn disc if the asset is missing."""
    icon = QIcon()
    for s in (16, 24, 32, 48, 64, 128, 256):
        pm = logo_pixmap(s, 1.0)
        if pm is not None:
            icon.addPixmap(pm)
    if not icon.isNull():
        return icon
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

