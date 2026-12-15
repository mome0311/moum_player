"""The window's fixed parts, laid out like the mock-up: menu bar (with the display-size pill and
the window controls), sidebar, play bar and the Up next panel. They only show state and emit
signals; MainWindow owns the behaviour."""
from __future__ import annotations

import time

from PySide6.QtCore import QAbstractListModel, QEvent, QModelIndex, QPoint, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QFontMetricsF, QPainter, QPainterPath
from PySide6.QtWidgets import (QAbstractItemView, QGridLayout, QHBoxLayout, QLabel, QListView, QScrollArea, QSizePolicy,
                               QStyle, QStyledItemDelegate, QVBoxLayout, QWidget)

from ..library import purchase_sources as psrc
from . import icons, theme
from .artwork_cache import artwork_cache
from .i18n import tr, trn
from .panel_handle import QUEUE_DEFAULT, SIDEBAR_DEFAULT
from .song_list import fmt_time
from .theme import px, pxf, qc
from .widgets import (DbPill, add_action, Heading, IconButton, LogoMark, PillButton, PopupMenu, Slider, Text, Tile, WindowButton,
                      _Button, _Glyph, elide, painter, plain_tip, text_width)


# ---- artwork square ------------------------------------------------------------------------------------------
class ArtView(QWidget):
    """A cover (or the placeholder) at a fixed size; repaints when its cover arrives."""

    def __init__(self, size: float, radius: float, font_px: float, corner: bool = False, pad: float = 0,
                 parent=None, circle: bool = False):
        super().__init__(parent)
        self.s, self.radius, self.font_px, self.corner, self.pad, self.circle = size, radius, font_px, corner, pad, circle
        self.name: str | None = None
        self.path: str | None = None
        self.image = None                     # a QImage shown instead (a cover picked in Edit album)
        self.setFixedSize(px(size), px(size))
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        artwork_cache().ready.connect(self._ready)

    def set_art(self, name: str | None, path: str | None) -> None:
        if (name, path) != (self.name, self.path):
            self.name, self.path = name, path
            self.update()

    def set_image(self, img) -> None:
        self.image = img
        self.update()

    def _ready(self, path: str) -> None:
        if path == self.path:
            self.update()

    def paintEvent(self, e):
        p = painter(self)
        r = QRectF(self.rect())
        rad = pxf(self.radius)
        if self.image is not None and not self.image.isNull():
            from PySide6.QtGui import QPainterPath

            path = QPainterPath()
            path.addRoundedRect(r, rad, rad)
            p.setClipPath(path)
            img = self.image.scaled(int(r.width() * self.devicePixelRatioF()), int(r.height() * self.devicePixelRatioF()),
                                    Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                                    Qt.TransformationMode.SmoothTransformation)
            sw, sh = r.width() * self.devicePixelRatioF(), r.height() * self.devicePixelRatioF()
            p.drawImage(r, img, QRectF((img.width() - sw) / 2, (img.height() - sh) / 2, sw, sh))
            return
        if self.name is None:                                   # nothing playing: grey square
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(qc("WELL"))
            p.drawRoundedRect(r, rad, rad)
            return
        cache = artwork_cache()
        dpr = self.devicePixelRatioF()
        pm = cache.pixmap(self.path, self.width(), rad, self.circle, dpr) if self.path else None
        if pm is None:
            pm = cache.placeholder(self.name, self.width(), rad, self.circle, dpr, font_px=pxf(self.font_px),
                                   corner=self.corner, pad=pxf(self.pad))
        p.drawPixmap(r, pm, QRectF(pm.rect()))


# ---- menu bar ------------------------------------------------------------------------------------------------
class MenuTitle(_Button):
    def __init__(self, text: str, parent=None):
        super().__init__(parent)
        self.setText(text)
        self.key = str(text)               # the English name, set by the menu bar (the text is Japanese in ja)
        self.open = False
        self.setFixedHeight(px(28))
        self.setCursor(Qt.CursorShape.ArrowCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)

    def sizeHint(self):
        return QSize(int(pxf(24) + text_width(self.text(), theme.font(13, 600))) + 1, px(28))

    def paintEvent(self, e):
        p = painter(self)
        if self.open or self.hovered():
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(qc("RAISED"))
            p.drawRoundedRect(QRectF(self.rect()), pxf(8), pxf(8))
        p.setFont(theme.font(13, 600))
        p.setPen(qc("INK"))
        p.drawText(QRectF(self.rect()), int(Qt.AlignmentFlag.AlignCenter), self.text())


class MenuBar(QWidget):
    """Logo mark, the menu titles, "moum player" and the window controls. Clicking a title opens its menu; while one is open, hovering
    another title switches to it; Esc / a click outside closes (QMenu)."""

    def __init__(self, menus: list[tuple[str, PopupMenu]], window_buttons: bool = True, parent=None):
        super().__init__(parent)
        self.setFixedHeight(px(32))
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(px(2))
        lay.addSpacing(px(6) - px(2))
        self.logo = LogoMark(16)
        lay.addWidget(self.logo)
        lay.addSpacing(px(10) - px(2))
        self.titles: list[MenuTitle] = []
        self.menus: dict[str, PopupMenu] = {}
        for name, menu in menus:
            t = MenuTitle(tr(name))
            t.key = name                       # the English name is the key (the text is Japanese in ja)
            t.pressed.connect(lambda n=name: self._title_pressed(n))
            lay.addWidget(t)
            self.titles.append(t)
            self.menus[name] = menu
            menu.aboutToHide.connect(lambda n=name: self._hidden(n))
            menu.installEventFilter(self)
        lay.addStretch(1)
        # the display size is in View and Settings, the mini player on the play bar (review U-13: one place each)
        self.app_label = Text(tr("moum player"), 12, 600, "MUTE")
        lay.addWidget(self.app_label)
        lay.addSpacing(px(12))
        self.min_btn, self.max_btn, self.close_btn = WindowButton("min"), WindowButton("max"), WindowButton("close")
        for b in (self.min_btn, self.max_btn, self.close_btn):
            lay.addWidget(b)
            b.setVisible(window_buttons)
        self._open: str | None = None
        self._closed_at: tuple[str, float] = ("", 0.0)

    # ---- menus -------------------------------------------------------------------------------------
    def title(self, name: str) -> MenuTitle:
        return next(t for t in self.titles if t.key == name)

    def _title_pressed(self, name: str) -> None:
        last, when = self._closed_at
        if last == name and time.monotonic() - when < 0.25:       # the press that closed it
            return
        self.open_menu(name)

    def open_menu(self, name: str) -> None:
        if self._open and self._open != name:
            self.menus[self._open].hide()
        t = self.title(name)
        self._open = name
        t.open = True
        t.update()
        menu = self.menus[name]
        menu.popup_at(t.mapToGlobal(QPoint(0, t.height() + px(4))))

    def _open_by_key(self, name: str) -> None:
        """← / → while a menu is open: the neighbour opens with its first item active."""
        self.open_menu(name)
        m = self.menus[name]
        first = next((a for a in m.actions() if not a.isSeparator() and a.isEnabled()), None)
        if first is not None:
            m.setActiveAction(first)

    def _hidden(self, name: str) -> None:
        self._closed_at = (name, time.monotonic())
        t = self.title(name)
        t.open = False
        t.update()
        if self._open == name:
            self._open = None

    def eventFilter(self, obj, e):
        if (e.type() == QEvent.Type.KeyPress and self._open and obj is self.menus.get(self._open)
                and e.key() in (Qt.Key.Key_Left, Qt.Key.Key_Right)):
            names = [t.key for t in self.titles]
            i = names.index(self._open) + (1 if e.key() == Qt.Key.Key_Right else -1)
            nxt = names[i % len(names)]
            QTimer.singleShot(0, lambda n=nxt: self._open_by_key(n))
            return True
        if e.type() == QEvent.Type.MouseMove and self._open and obj is self.menus.get(self._open):
            gp = e.globalPosition().toPoint()
            for t in self.titles:
                if t.key != self._open and t.rect().contains(t.mapFromGlobal(gp)):
                    QTimer.singleShot(0, lambda n=t.key: self.open_menu(n))
                    break
        return False

    # ---- window dragging --------------------------------------------------------------------------------
    def is_caption(self, pos: QPoint) -> bool:
        """True where a press should move the window (empty bar, logo, "moum player")."""
        child = self.childAt(pos)
        return child is None or child in (self.logo, self.app_label)

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and self.is_caption(e.position().toPoint()):
            h = self.window().windowHandle()
            if h is not None:
                h.startSystemMove()

    def mouseDoubleClickEvent(self, e):
        if self.is_caption(e.position().toPoint()):
            w = self.window()
            w.showNormal() if w.isMaximized() else w.showMaximized()


# ---- sidebar ------------------------------------------------------------------------------------------------
NAV_ICONS = {"songs": "nav_songs", "albums": "nav_albums", "artists": "nav_artists", "playlists": "nav_playlists"}
ICON_PX = 18                # the icon of a full row
RAIL_ICON_PX = 20           # ... and of a rail row
RAIL_ROW = 40               # a rail row is a 40 px square


class NavRow(_Button):
    """Sidebar row: icon + label + count (12/500 --mute, tabular). Selected = --paper + 700. In the rail (the
    narrow icon-only sidebar) it is the icon alone on a 40 px square, with the label as its tooltip.

    `icon`: ("glyph", icons.SHAPES name) or ("source", purchase source key) - a source shows its built-in shape
    or the user's image (icons.source_pixmap); None = no icon."""

    def __init__(self, text: str, count: str = "", vpad: float = 8, parent=None, enabled: bool = True,
                 icon: tuple[str, str] | None = None):
        super().__init__(parent)
        self.setText(text)
        self.count = count
        self.selected = False
        self.vpad = vpad
        self.icon = icon
        self.rail = False
        self.full_tip = ""
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        f = theme.font(14, 500)
        self._full_h = int(round(QFontMetricsF(f).height() + 2 * pxf(vpad)))
        self.setFixedHeight(self._full_h)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setEnabled(enabled)
        self.setAccessibleName(text)

    def set_selected(self, on: bool) -> None:
        if on != self.selected:
            self.selected = on
            self.update()

    def set_count(self, c: str) -> None:
        if c != self.count:
            self.count = c
            self.update()

    def set_icon(self, icon: tuple[str, str] | None) -> None:
        if icon != self.icon:
            self.icon = icon
            self.update()

    def set_full_tip(self, tip: str) -> None:
        """The tooltip of the full sidebar (the rail always shows the label)."""
        self.full_tip = tip
        self._sync_tip()

    def set_rail(self, on: bool) -> None:
        if on != self.rail:
            self.rail = on
            self.setFixedHeight(px(RAIL_ROW) if on else self._full_h)
            self._sync_tip()
            self.update()

    def _sync_tip(self) -> None:
        self.setToolTip(plain_tip(self.text() if self.rail else self.full_tip))

    def _draw_icon(self, p: QPainter, r: QRectF, size: int) -> None:
        if self.icon is None:
            return
        dpr = self.devicePixelRatioF()
        kind, what = self.icon
        if kind == "source":
            pm = icons.source_pixmap(what, theme.INK, size, dpr)
        else:
            pm = icons.pixmap(what, theme.INK, size, dpr)
        icons.draw_pixmap_centered(p, pm, r)

    def paintEvent(self, e):
        p = painter(self)
        r = QRectF(self.rect())
        if self.selected or self.hovered():
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(qc("PAPER" if self.selected else "RAISED"))
            p.drawRoundedRect(r, pxf(12), pxf(12))
        if not self.isEnabled():
            p.setOpacity(0.5)
        if self.rail:
            self._draw_icon(p, r, px(RAIL_ICON_PX))
            p.setOpacity(1.0)
            ring = QPainterPath()
            ring.addRoundedRect(r.adjusted(pxf(1), pxf(1), -pxf(1), -pxf(1)), pxf(11), pxf(11))
            self._focus_ring(p, ring)
            return
        cf = theme.font(12, 500, tnum=True)
        cw = text_width(self.count, cf) if self.count else 0
        f = theme.font(14, 700 if self.selected else 500)
        p.setFont(f)
        p.setPen(qc("INK"))
        x = pxf(10)
        tx = x
        if self.icon is not None:
            isz = px(ICON_PX)
            self._draw_icon(p, QRectF(x, 0, isz, r.height()), isz)
            tx = x + isz + pxf(9)
        avail = r.width() - x - tx - (cw + pxf(10) if cw else 0)
        p.drawText(QRectF(tx, 0, avail, r.height()), int(Qt.AlignmentFlag.AlignVCenter), elide(self.text(), f, avail))
        if self.count:
            p.setFont(cf)
            p.setPen(qc("MUTE"))
            p.drawText(QRectF(r.width() - x - cw - 1, 0, cw + 1, r.height()),
                       int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight), self.count)
        p.setOpacity(1.0)
        ring = QPainterPath()
        ring.addRoundedRect(r.adjusted(pxf(1), pxf(1), -pxf(1), -pxf(1)), pxf(11), pxf(11))
        self._focus_ring(p, ring)


def _section(text: str, top: float) -> QWidget:
    w = Text(text, 11, 700, "MUTE", spacing_em=0.06)
    f = theme.font(11, 700, 0.06)
    w.setFixedHeight(int(round(pxf(top) + QFontMetricsF(f).height() + pxf(4))))
    w.setContentsMargins(px(10), px(top), px(10), px(4))
    w.paintEvent = lambda e, w=w, top=top: _paint_section(w, top)
    return w


def _paint_section(w: Text, top: float) -> None:
    p = painter(w)
    f = w.font()
    p.setFont(f)
    p.setPen(qc("MUTE"))
    p.drawText(QRectF(pxf(10), pxf(top), w.width() - pxf(20), w.height() - pxf(top) - pxf(4)),
               int(Qt.AlignmentFlag.AlignVCenter), elide(w.text(), f, w.width() - pxf(20)))


class _RailRule(QWidget):
    """The rail's stand-in for a section header: a thin line between the groups."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(px(13))
        self.hide()

    def paintEvent(self, e):
        p = painter(self)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(qc("GROOVE"))
        h = max(1.0, pxf(1.5))
        p.drawRoundedRect(QRectF(pxf(10), (self.height() - h) / 2, self.width() - pxf(20), h), h / 2, h / 2)


class Sidebar(Tile):
    """Logo + collapse button, LIBRARY (Songs / Albums / Artists / Playlists + counts), PLAYLISTS · FROM DECK,
    SOURCES (purchase sources from the player's own library, player.db) and the status pills at the foot.
    Every row has an icon. Overflow scrolls (a thin bar shows when there is more); the pills stay outside the scrolled part.

    Collapsed (`set_rail(True)`), it is a narrow icon-only rail: the logo mark and the toggle, one icon per row
    (the label is its tooltip, no counts), a thin line instead of each section header, and the pills as dots."""

    view_clicked = Signal(str)
    playlist_clicked = Signal(int)
    player_playlist_clicked = Signal(int)            # one of moum player's own playlists
    new_playlist_requested = Signal()
    player_playlist_menu = Signal(int, object)       # id, global position (right-click)
    source_clicked = Signal(str)
    manage_sources_requested = Signal()
    toggle_requested = Signal()

    def __init__(self, parent=None):
        super().__init__("TILE", 24, parent)
        self.rail = False
        self.setFixedWidth(px(SIDEBAR_DEFAULT))      # MainWindow sets the user's width (drag the border)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(px(12), px(20), px(12), px(12))
        outer.setSpacing(0)
        self.head = QWidget()
        self.head_lay = QGridLayout(self.head)
        self.head_lay.setSpacing(0)
        self.logo_mark = LogoMark(40)               # the mark only, no wordmark
        self.logo_mark.setAccessibleName(tr("moum player"))
        self.toggle_btn = IconButton("sidebar_toggle", 34, 18, "plain", tr("Collapse sidebar (Ctrl Alt S)"))
        self.toggle_btn.setAccessibleName(tr("Collapse sidebar"))
        self.toggle_btn.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.toggle_btn.clicked.connect(self.toggle_requested)
        # Settings: here at the top of the sidebar rather than on the busy play bar (review U-13)
        self.settings_btn = IconButton("gear", 34, 18, "plain", tr("Settings (Ctrl ,)"))
        self.settings_btn.setAccessibleName(tr("Settings"))
        self.settings_btn.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self._arrange_head()
        outer.addWidget(self.head)

        self.scroll = QScrollArea()
        self.scroll.setObjectName("bare")
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        # a short window (or a big display size) cuts the list: a thin bar shows there is more; the pills stay below
        self.scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        body = QWidget()
        body.setObjectName("sidebarBody")
        body.setAutoFillBackground(False)
        self.body = QVBoxLayout(body)
        self.body.setContentsMargins(0, 0, 0, 0)
        self.body.setSpacing(px(2))
        self.scroll.setWidget(body)
        self.scroll.viewport().setAutoFillBackground(False)
        body.setStyleSheet("#sidebarBody { background: transparent; }")
        outer.addWidget(self.scroll, 1)

        self.lib_header = _section(tr("LIBRARY"), 8)
        self.body.addWidget(self.lib_header)
        self.nav: dict[str, NavRow] = {}
        for key, label in (("songs", tr("Songs")), ("albums", tr("Albums")), ("artists", tr("Artists")),
                           ("playlists", tr("Playlists"))):
            row = NavRow(label, icon=("glyph", NAV_ICONS[key]))
            row.clicked.connect(lambda _c=False, k=key: self.view_clicked.emit(k))
            self.body.addWidget(row)
            self.nav[key] = row
        self.pl_header = _section(tr("PLAYLISTS"), 16)
        self.body.addWidget(self.pl_header)
        self.pl_rule = _RailRule()
        self.body.addWidget(self.pl_rule)
        self.new_pl_row = NavRow(tr("New playlist"), "", 7, icon=("glyph", "nav_new_playlist"))
        self.new_pl_row.setAccessibleName(tr("New playlist"))
        self.new_pl_row.set_full_tip(tr("Make a playlist of your own. Ctrl N"))
        self.new_pl_row.clicked.connect(lambda _c=False: self.new_playlist_requested.emit())
        self.body.addWidget(self.new_pl_row)
        self.pl_box = QVBoxLayout()
        self.pl_box.setSpacing(px(2))
        self.body.addLayout(self.pl_box)
        self.playlist_rows: dict[int, NavRow] = {}
        self.own_playlist_rows: dict[int, NavRow] = {}
        self.src_header = _section(tr("SOURCES"), 16)
        self.body.addWidget(self.src_header)
        self._ctx_menu(self.src_header)
        self.src_rule = _RailRule()
        self.body.addWidget(self.src_rule)
        self.src_box = QVBoxLayout()
        self.src_box.setSpacing(px(2))
        self.body.addLayout(self.src_box)
        self.src_rows: dict[str, NavRow] = {}
        self._sources_on = True
        self._show_empty_sources = False     # Settings › Import › Show sources with no songs
        self._src_counts: dict[str, int] = {}
        self._src_selected: str | None = None  # the source being looked at stays even at 0 songs
        self._pl_on = True
        self.set_sources(psrc.visible_sources())
        self.body.addStretch(1)
        self.db = DbPill()
        self.pills: list[DbPill] = [self.db]
        outer.addSpacing(px(8))
        outer.addWidget(self.db, 0, Qt.AlignmentFlag.AlignLeft)

    # ---- the rail ----------------------------------------------------------------------------------
    def _arrange_head(self) -> None:
        """Full: the logo on the left, the toggle on the right. Rail: the logo, the toggle under it."""
        g = self.head_lay
        for w in (self.logo_mark, self.toggle_btn, self.settings_btn):
            g.removeWidget(w)
        A = Qt.AlignmentFlag
        if self.rail:
            g.setContentsMargins(0, 0, 0, px(12))
            g.setVerticalSpacing(px(10))
            g.setHorizontalSpacing(0)
            for c in range(3):
                g.setColumnStretch(c, 0)
            g.addWidget(self.logo_mark, 0, 0, A.AlignHCenter | A.AlignVCenter)
            g.addWidget(self.toggle_btn, 1, 0, A.AlignHCenter | A.AlignVCenter)
            g.addWidget(self.settings_btn, 2, 0, A.AlignHCenter | A.AlignVCenter)
        else:
            g.setContentsMargins(px(8), 0, px(2), px(16))
            g.setVerticalSpacing(0)
            g.setHorizontalSpacing(px(2))
            g.setColumnStretch(0, 1)
            g.setColumnStretch(1, 0)
            g.setColumnStretch(2, 0)
            g.addWidget(self.logo_mark, 0, 0, A.AlignLeft | A.AlignVCenter)
            g.addWidget(self.settings_btn, 0, 1, A.AlignRight | A.AlignVCenter)
            g.addWidget(self.toggle_btn, 0, 2, A.AlignRight | A.AlignVCenter)

    def set_rail(self, on: bool) -> None:
        """Show the narrow icon-only rail (True) or the full sidebar (False). The width is MainWindow's."""
        on = bool(on)
        if on == self.rail:
            return
        self.rail = on
        self._arrange_head()
        tip = tr("Expand sidebar (Ctrl Alt S)") if on else tr("Collapse sidebar (Ctrl Alt S)")
        self.toggle_btn.setToolTip(tip)
        self.toggle_btn.setAccessibleName(tr("Expand sidebar") if on else tr("Collapse sidebar"))
        for r in self._all_rows():
            r.set_rail(on)
        outer = self.layout()
        for pill in self.pills:
            pill.set_compact(on)
            outer.setAlignment(pill, Qt.AlignmentFlag.AlignHCenter if on else Qt.AlignmentFlag.AlignLeft)
        self._sync_sections()
        self.update()

    def _all_rows(self):
        yield from self.nav.values()
        yield self.new_pl_row
        yield from self.own_playlist_rows.values()
        yield from self.playlist_rows.values()
        yield from self.src_rows.values()

    def _sync_sections(self) -> None:
        """Headers (full) or thin lines (rail) and which rows show."""
        full = not self.rail
        self.lib_header.setVisible(full)
        self.pl_header.setVisible(full)                  # always: "New playlist" sits under it
        self.pl_rule.setVisible(self.rail)
        shown = [k for k in self.src_rows if self._source_shown(k)]
        self.src_header.setVisible(full and bool(shown))
        self.src_rule.setVisible(self.rail and bool(shown))
        for r in self.playlist_rows.values():
            r.setVisible(self._pl_on)
        for k, r in self.src_rows.items():
            r.setVisible(k in shown)

    def _source_shown(self, key: str) -> bool:
        """A purchase source shows when it has songs (review U-5: five rows of 0 took half the sidebar), or
        always with Settings › Import › Show sources with no songs. The one being looked at stays while it is
        selected, so taking its last song out doesn't leave nothing selected (review of UX 2, point 5)."""
        return self._sources_on and (self._show_empty_sources or self._src_counts.get(key, 0) > 0
                                     or key == self._src_selected)

    def add_pill(self, pill: DbPill) -> None:
        """Another status pill under the last one (the library check)."""
        outer = self.layout()
        idx = outer.indexOf(self.pills[-1])
        outer.insertSpacing(idx + 1, px(6))
        outer.insertWidget(idx + 2, pill, 0, Qt.AlignmentFlag.AlignHCenter if self.rail else Qt.AlignmentFlag.AlignLeft)
        self.pills.append(pill)
        pill.set_compact(self.rail)

    def _ctx_menu(self, w: QWidget) -> None:
        """Right-click on the SOURCES header / a source: Manage sources... (Settings > Library)."""
        w.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        w.customContextMenuRequested.connect(lambda pos, w=w: self._sources_menu(w.mapToGlobal(pos)))

    def _sources_menu(self, global_pos) -> None:
        m = PopupMenu("context", self, min_width=200)
        add_action(m, tr("Manage sources…"), lambda: self.manage_sources_requested.emit())
        m.adjustSize()
        m.popup_at(global_pos)
        self._menu = m

    @staticmethod
    def source_signature(sources) -> tuple:
        """What the rows show of each source (key, label, icon): MainWindow rebuilds them when it changes."""
        return tuple((s.key, psrc.source_label(s.key), s.icon) for s in sources)

    def set_sources(self, sources) -> None:
        """The visible purchase sources in their order (purchase_sources.visible_sources()); counts are set by
        set_source_counts. A source the user typed is shown as typed."""
        while self.src_box.count():
            it = self.src_box.takeAt(0)
            if it.widget():
                it.widget().hide()
                it.widget().deleteLater()
        self.src_rows = {}
        self.src_sig = self.source_signature(sources)
        for s in sources:
            name = psrc.source_label(s.key)
            row = NavRow(name, "0", 7, icon=("source", s.key))
            row.set_full_tip(tr("Songs bought from {source}. Set the source in Edit properties.", source=name))
            row.clicked.connect(lambda _c=False, k=s.key: self.source_clicked.emit(k))
            self._ctx_menu(row)
            row.set_rail(self.rail)
            row.setVisible(self._source_shown(s.key))
            self.src_box.addWidget(row)
            self.src_rows[s.key] = row
        self._sync_sections()

    def set_counts(self, counts: dict[str, int]) -> None:
        for k, row in self.nav.items():
            row.set_count(f"{counts.get(k, 0):,}")

    def set_playlists(self, rows: list[tuple[int, str, int]], own: list[tuple[int, str, int]] = ()) -> None:
        """`own`: moum player's playlists (id, name, songs), listed first; `rows`: moum deck's, with deck's mark."""
        while self.pl_box.count():
            it = self.pl_box.takeAt(0)
            if it.widget():
                it.widget().hide()          # deleteLater alone leaves it painted until the event loop runs
                it.widget().deleteLater()
        self.playlist_rows = {}
        self.own_playlist_rows = {}
        for pid, name, n in own:
            row = NavRow(name, f"{n:,}", 7, icon=("glyph", "nav_playlists"))
            row.clicked.connect(lambda _c=False, i=pid: self.player_playlist_clicked.emit(i))
            row.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            row.customContextMenuRequested.connect(
                lambda pos, i=pid, w=row: self.player_playlist_menu.emit(i, w.mapToGlobal(pos)))
            row.set_rail(self.rail)
            self.pl_box.addWidget(row)
            self.own_playlist_rows[pid] = row
        for pid, name, n in rows:
            row = NavRow(name, f"{n:,}", 7, icon=("glyph", "nav_deck_playlist"))
            row.set_full_tip(tr("A moum deck playlist. Read-only."))
            row.clicked.connect(lambda _c=False, i=pid: self.playlist_clicked.emit(i))
            row.set_rail(self.rail)
            row.setVisible(self._pl_on)
            self.pl_box.addWidget(row)
            self.playlist_rows[pid] = row
        self._sync_sections()

    def set_playlists_visible(self, on: bool) -> None:
        """Settings › moum deck › Show deck playlists."""
        self._pl_on = bool(on)
        self._sync_sections()

    def set_sources_visible(self, on: bool) -> None:
        self._sources_on = bool(on)
        self._sync_sections()

    def set_source_counts(self, counts: dict[str, int]) -> None:
        self._src_counts = dict(counts)
        for k, row in self.src_rows.items():
            row.set_count(f"{counts.get(k, 0):,}")
        self._sync_sections()

    def set_show_empty_sources(self, on: bool) -> None:
        self._show_empty_sources = bool(on)
        self._sync_sections()

    def select(self, view: str | None, playlist: int | None = None, source: str | None = None,
               own: int | None = None) -> None:
        for k, row in self.nav.items():
            row.set_selected(k == view and playlist is None and source is None and own is None)
        for pid, row in self.playlist_rows.items():
            row.set_selected(pid == playlist)
        for pid, row in self.own_playlist_rows.items():
            row.set_selected(pid == own)
        for k, row in self.src_rows.items():
            row.set_selected(k == source)
        if source != self._src_selected:
            self._src_selected = source
            self._sync_sections()


# ---- play bar ------------------------------------------------------------------------------------------------
class _Side(QWidget):
    """A side column of the play bar: wants `want` px, may shrink to `least` (never a hard minimum that
    would stop the window from getting narrower)."""

    def __init__(self, least: int):
        super().__init__()
        self.least = self.want = least
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)

    def set_want(self, w: int) -> None:
        if w != self.want:
            self.want = w
            self.updateGeometry()

    def sizeHint(self):
        return QSize(self.want, super().sizeHint().height())

    def minimumSizeHint(self):
        return QSize(self.least, 0)


class Transport(Tile):
    """Play bar (height 104, --tile, grid side | 1fr | side). The two side columns are equally wide
    (so the buttons stay centred): 340 at the least, more - up to what the right column needs with the
    output device name in full - when the window has room. Nothing in the right column is drawn over
    its neighbour: the device pill gives up width first (its name is elided)."""

    SIDE_MIN = 340
    CENTER_PREF = 520         # the middle column keeps at least this much before the sides grow past SIDE_MIN
    now_clicked = Signal()    # the cover / title of the song playing: show it in the list (review U-3)

    def __init__(self, parent=None):
        super().__init__("TILE", 24, parent)
        self.setFixedHeight(px(104))
        lay = QHBoxLayout(self)
        lay.setContentsMargins(px(20), 0, px(24), 0)
        lay.setSpacing(px(28))

        self._lay = lay
        left = self.left = _Side(px(self.SIDE_MIN))
        ll = QHBoxLayout(left)
        ll.setContentsMargins(0, 0, 0, 0)
        ll.setSpacing(px(14))
        self.art = ArtView(68, 14, 18)
        ll.addWidget(self.art)
        txt = QVBoxLayout()
        txt.setSpacing(0)
        txt.setContentsMargins(0, 0, 0, 0)
        self.heading = Heading("", "", 18, 1.1, -0.015)
        self.meta = Text("", 12, 600, "MUTE")
        txt.addStretch(1)
        txt.addWidget(self.heading)
        txt.addSpacing(px(4))
        txt.addWidget(self.meta)
        txt.addStretch(1)
        ll.addLayout(txt, 1)
        lay.addWidget(left)
        left.installEventFilter(self)
        self._has_now = False

        center = QWidget()
        cl = QVBoxLayout(center)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(px(8))
        cl.addStretch(1)
        btns = QHBoxLayout()
        btns.setSpacing(px(14))
        btns.addStretch(1)
        self.shuffle_btn = IconButton("shuffle", 38, 18, "toggle_acc", tr("Shuffle"))
        self.prev_btn = IconButton("prev", 42, 20, "plain", tr("Previous"))
        self.play_btn = IconButton("play", 54, 22, "acc", tr("Play / Pause (Space)"))
        self.next_btn = IconButton("next", 42, 20, "plain", tr("Next"))
        self.repeat_btn = IconButton("repeat", 38, 18, "toggle_acc", tr("Repeat"))
        for b in (self.shuffle_btn, self.prev_btn, self.play_btn, self.next_btn, self.repeat_btn):
            btns.addWidget(b)
        btns.addStretch(1)
        cl.addLayout(btns)
        seek = QWidget()
        seek.setMaximumWidth(px(620))
        sl = QHBoxLayout(seek)
        sl.setContentsMargins(0, 0, 0, 0)
        sl.setSpacing(px(12))
        self.pos_label = Text("0:00", 12, 600, "MUTE", Qt.AlignmentFlag.AlignRight, tnum=True)
        self.pos_label.setFixedWidth(px(44))
        self.seek_slider = Slider(5, 13, "TILE", inset=9.5)   # room for the knob (6.5 + 3 ring) at 0 / end
        self.seek_slider.setRange(0, 1000)
        self.seek_slider.setToolTip(tr("Seek (← →)"))
        self.dur_label = Text("0:00", 12, 600, "MUTE", tnum=True)
        self.dur_label.setFixedWidth(px(44))
        sl.addWidget(self.pos_label)
        sl.addWidget(self.seek_slider, 1)
        sl.addWidget(self.dur_label)
        srow = QHBoxLayout()
        srow.addWidget(seek)
        cl.addLayout(srow)
        cl.addStretch(1)
        lay.addWidget(center, 1)

        right = self.right = _Side(px(self.SIDE_MIN))
        rl = self._rl = QHBoxLayout(right)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(px(8))
        rl.addStretch(1)
        rl.addWidget(_Glyph("volume", 18, "INK"))
        self.volume_slider = Slider(5, 13, "TILE", inset=9.5)
        self.volume_slider.setRange(0, 100)
        self.volume_slider.setFixedWidth(px(88))
        self.volume_slider.setToolTip(tr("Volume"))
        rl.addWidget(self.volume_slider)
        # the output device: an icon only, its name in the tooltip (review U-14: rarely changed, so not spelt out)
        self.device_btn = IconButton("device", 38, 18, "plain", tr("Output device"))
        self.device_name = tr("System default")
        rl.addWidget(self.device_btn)
        self.mini_btn = IconButton("mini", 38, 18, "plain", tr("Mini player (Ctrl M)"))
        rl.addWidget(self.mini_btn)
        self.queue_btn = IconButton("queue", 38, 18, "toggle_ink", tr("Queue"))
        rl.addWidget(self.queue_btn)
        lay.addWidget(right)
        self.set_now(None)

    def _right_need(self) -> int:
        """Width the right column needs with every item at its natural size."""
        rl = self._rl
        items = [rl.itemAt(i).widget() for i in range(rl.count()) if rl.itemAt(i).widget() is not None]
        w = sum(max(x.sizeHint().width(), x.minimumWidth()) for x in items)
        return int(w + rl.spacing() * len(items))          # the gaps, the one after the stretch included

    def fit_sides(self) -> None:
        m = self._lay.contentsMargins()
        avail = self.width() - m.left() - m.right() - 2 * self._lay.spacing()
        grow = max(0, (avail - px(self.CENTER_PREF)) // 2)
        side = max(px(self.SIDE_MIN), min(self._right_need(), grow))
        self.left.set_want(side)
        self.right.set_want(side)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.fit_sides()

    def set_device_text(self, text: str) -> None:
        self.device_name = text
        self.device_btn.setAccessibleName(tr("Output device: {name}", name=text))
        self.device_btn.updateGeometry()
        self.fit_sides()

    def eventFilter(self, obj, e):
        if (obj is self.left and e.type() == QEvent.Type.MouseButtonRelease and self._has_now
                and e.button() == Qt.MouseButton.LeftButton and self.left.rect().contains(e.position().toPoint())):
            self.now_clicked.emit()
            return True
        return super().eventFilter(obj, e)

    def set_now(self, info: dict | None) -> None:
        """info: title, artist, meta, art_name, art_path - or None for "Nothing playing"."""
        self._has_now = info is not None
        self.left.setCursor(Qt.CursorShape.PointingHandCursor if info is not None else Qt.CursorShape.ArrowCursor)
        self.left.setToolTip(tr("Show the song playing (Ctrl L)") if info is not None else "")
        if info is None:
            self.heading.set_lines(tr("Nothing playing"), "—")
            self.meta.setText("")
            self.art.set_art(None, None)
        else:
            self.heading.set_lines(info["title"], info["artist"] or " ")
            self.meta.setText(info.get("meta", ""))
            self.art.set_art(info["art_name"], info.get("art_path"))

    def now_title(self) -> str:
        return self.heading.lines()[0]


# ---- Up next -------------------------------------------------------------------------------------------------
class NowCard(QWidget):
    """--accSoft card: 44 px art, NOW PLAYING / title / artist."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.title = self.artist = ""
        self.art = ArtView(44, 10, 13, parent=self)
        f1, f2, f3 = theme.font(11, 700, 0.06), theme.font(14, 700), theme.font(12, 500)
        self._lh = [QFontMetricsF(f).height() for f in (f1, f2, f3)]
        self._now_label = tr("NOW PLAYING")
        self.setFixedHeight(int(round(max(pxf(44), sum(self._lh)) + 2 * pxf(10))))
        self.art.move(px(10), int((self.height() - self.art.height()) / 2))

    def set_now(self, title: str, artist: str, art_name: str, art_path: str | None) -> None:
        self.title, self.artist = title, artist
        self.art.set_art(art_name, art_path)
        self.update()

    def paintEvent(self, e):
        p = painter(self)
        r = QRectF(self.rect())
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(qc("ACC_SOFT"))
        p.drawRoundedRect(r, pxf(16), pxf(16))
        x = pxf(10) + pxf(44) + pxf(12)
        w = r.width() - x - pxf(10)
        y = (r.height() - sum(self._lh)) / 2
        for (txt, f, tok), lh in zip(((self._now_label, theme.font(11, 700, 0.06), "MUTE"),
                                      (self.title, theme.font(14, 700), "INK"),
                                      (self.artist, theme.font(12, 500), "MUTE")), self._lh):
            p.setFont(f)
            p.setPen(qc(tok))
            p.drawText(QRectF(x, y, w, lh), int(Qt.AlignmentFlag.AlignVCenter), elide(txt, f, w))
            y += lh


class QueueModel(QAbstractListModel):
    def __init__(self):
        super().__init__()
        self.rows: list[dict] = []          # title, artist, time, art_name, art_path, item

    def set_rows(self, rows: list[dict]) -> None:
        self.beginResetModel()
        self.rows = rows
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or index.row() >= len(self.rows):
            return None
        r = self.rows[index.row()]
        if role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.AccessibleTextRole):
            return f"{r['title']}, {r['artist']}, {r['time']}"
        return None


class QueueDelegate(QStyledItemDelegate):
    """Row: drag handle (3 lines, --groove), 36 px art, title / artist · time, x (remove)."""

    def __init__(self, view: "QueueList"):
        super().__init__(view)
        self.view = view

    def sizeHint(self, option, index):
        return QSize(100, px(48) + px(2))

    def x_rect(self, rect: QRectF) -> QRectF:
        r = rect.adjusted(0, 0, 0, -pxf(2))
        s = pxf(26)
        return QRectF(r.right() - pxf(8) - s, r.center().y() - s / 2, s, s)

    def paint(self, p: QPainter, option, index):
        rows = self.view.qmodel.rows
        if index.row() >= len(rows):
            return
        d = rows[index.row()]
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        rect = QRectF(option.rect).adjusted(0, 0, 0, -pxf(2))
        hover = bool(option.state & QStyle.StateFlag.State_MouseOver)
        sel = bool(option.state & QStyle.StateFlag.State_HasFocus) and self.view.hasFocus()
        if hover or index.row() == self.view.drag_row or sel:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(qc("RAISED"))
            p.drawRoundedRect(rect, pxf(12), pxf(12))
        inner = rect.adjusted(pxf(8), pxf(6), -pxf(8), -pxf(6))
        x = inner.x()
        lw, lh, g = pxf(14), max(1.0, pxf(2)), pxf(3)
        y0 = inner.center().y() - (3 * lh + 2 * g) / 2
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(qc("GROOVE"))
        for i in range(3):
            p.drawRoundedRect(QRectF(x, y0 + i * (lh + g), lw, lh), lh / 2, lh / 2)
        x += lw + pxf(10)
        s = pxf(36)
        dpr = p.device().devicePixelRatioF()
        cache = artwork_cache()
        pm = cache.pixmap(d["art_path"], int(round(s)), pxf(8), False, dpr) if d["art_path"] else None
        if pm is None:
            pm = cache.placeholder(d["art_name"], int(round(s)), pxf(8), False, dpr, font_px=pxf(11))
        p.drawPixmap(QRectF(x, inner.center().y() - s / 2, s, s), pm, QRectF(pm.rect()))
        x += s + pxf(10)
        xr = self.x_rect(QRectF(option.rect))
        w = xr.x() - pxf(10) - x
        f1, f2 = theme.font(14, 600), theme.font(12, 500)
        h1, h2 = QFontMetricsF(f1).height(), QFontMetricsF(f2).height()
        ty = inner.center().y() - (h1 + h2) / 2
        p.setFont(f1)
        p.setPen(qc("INK"))
        p.drawText(QRectF(x, ty, w, h1), int(Qt.AlignmentFlag.AlignVCenter), elide(d["title"], f1, w))
        p.setFont(f2)
        p.setPen(qc("MUTE"))
        p.drawText(QRectF(x, ty + h1, w, h2), int(Qt.AlignmentFlag.AlignVCenter),
                   elide(f"{d['artist']} · {d['time']}", f2, w))
        over_x = hover and self.view.hover_x == index.row()
        if over_x:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(qc("PAPER"))
            p.drawEllipse(xr)
        p.setFont(theme.font(15, 500))
        p.setPen(qc("INK" if over_x else "MUTE"))
        p.drawText(xr, int(Qt.AlignmentFlag.AlignCenter), "×")
        p.restore()


class QueueList(QListView):
    """Up next rows. Drag a row (anywhere but the x) onto another to move it there - the
    mock-up's splice(from) + insert(at the drop row); a 2 px --acc line shows where it lands.
    Keyboard: Enter plays, Delete removes, Alt + Up / Down moves the current row."""

    play_row = Signal(int)
    remove_row = Signal(int)
    move_row = Signal(int, int)          # from, to (index in the resulting list)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("bare")
        self.qmodel = QueueModel()
        self.setModel(self.qmodel)
        self.setItemDelegate(QueueDelegate(self))
        self.setFrameShape(QListView.Shape.NoFrame)
        self.setUniformItemSizes(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setMouseTracking(True)
        self.viewport().setAttribute(Qt.WidgetAttribute.WA_Hover)
        self.hover_x = -1
        self.drag_row = -1                   # row being dragged (painted --raised)
        self.drop_row = -1                   # where it would land
        self._press: tuple[int, QPoint] | None = None
        self.doubleClicked.connect(lambda i: self.play_row.emit(i.row()))
        artwork_cache().ready.connect(lambda _p: self.viewport().update())
        self.setAccessibleName(tr("Queue"))
        self.setAccessibleDescription(tr("Drag to reorder. Alt Up / Alt Down moves, Delete removes, Enter plays."))

    def _x_hit(self, pos) -> int:
        idx = self.indexAt(pos)
        if idx.isValid() and self.itemDelegate().x_rect(QRectF(self.visualRect(idx))).contains(pos.toPointF()):
            return idx.row()
        return -1

    def _row_at_y(self, y: int) -> int:
        n = self.qmodel.rowCount()
        if n == 0:
            return -1
        idx = self.indexAt(QPoint(max(1, self.viewport().width() // 2), y))
        if idx.isValid():
            return idx.row()
        return 0 if y < self.visualRect(self.qmodel.index(0)).top() else n - 1

    def mouseMoveEvent(self, e):
        pos = e.position().toPoint()
        if self._press is not None and self.drag_row < 0:
            row, start = self._press
            from PySide6.QtWidgets import QApplication

            if (pos - start).manhattanLength() >= QApplication.startDragDistance():
                self.drag_row = row
                self.setCursor(Qt.CursorShape.ClosedHandCursor)
        if self.drag_row >= 0:
            drop = self._row_at_y(pos.y())
            if drop != self.drop_row:
                self.drop_row = drop
                self.viewport().update()
            # auto-scroll near the edges
            m = px(24)
            sb = self.verticalScrollBar()
            if pos.y() < m:
                sb.setValue(sb.value() - px(12))
            elif pos.y() > self.viewport().height() - m:
                sb.setValue(sb.value() + px(12))
            return
        r = self._x_hit(pos)
        if r != self.hover_x:
            self.hover_x = r
            self.viewport().update()
        super().mouseMoveEvent(e)

    def mousePressEvent(self, e):
        pos = e.position().toPoint()
        r = self._x_hit(pos)
        if r >= 0 and e.button() == Qt.MouseButton.LeftButton:
            self.remove_row.emit(r)
            return
        idx = self.indexAt(pos)
        if e.button() == Qt.MouseButton.LeftButton and idx.isValid():
            self._press = (idx.row(), pos)
        super().mousePressEvent(e)

    def mouseReleaseEvent(self, e):
        drag, drop = self.drag_row, self.drop_row
        self._press = None
        if drag >= 0:
            self.drag_row = self.drop_row = -1
            self.unsetCursor()
            self.viewport().update()
            if drop >= 0 and drop != drag:
                self.move_row.emit(drag, drop)
            return
        super().mouseReleaseEvent(e)

    def paintEvent(self, e):
        super().paintEvent(e)
        if self.drag_row >= 0 and self.drop_row >= 0 and self.drop_row != self.drag_row:
            r = self.visualRect(self.qmodel.index(self.drop_row))
            y = r.top() - pxf(1) if self.drop_row < self.drag_row else r.bottom() - pxf(1)
            p = QPainter(self.viewport())
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(qc("ACC"))
            h = pxf(2)
            p.drawRoundedRect(QRectF(pxf(4), y - h / 2 + pxf(1), r.width() - pxf(8), h), h / 2, h / 2)
            p.end()

    def keyPressEvent(self, e):
        cur = self.currentIndex()
        if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and cur.isValid():
            self.play_row.emit(cur.row())
            return
        if e.key() == Qt.Key.Key_Delete and cur.isValid():
            self.remove_row.emit(cur.row())
            return
        if (e.modifiers() & Qt.KeyboardModifier.AltModifier and e.key() in (Qt.Key.Key_Up, Qt.Key.Key_Down)
                and cur.isValid()):
            to = cur.row() + (-1 if e.key() == Qt.Key.Key_Up else 1)
            if 0 <= to < self.qmodel.rowCount():
                self.move_row.emit(cur.row(), to)
                self.setCurrentIndex(self.qmodel.index(to))
            return
        super().keyPressEvent(e)


class QueuePanel(Tile):
    """Up next (default width 320, 240-480 by dragging the border): 2-line 22 px heading + Clear, Now
    playing card, rows, empty text."""

    def sizeHint(self):
        return QSize(self._want, super().sizeHint().height())

    def set_width(self, w: int) -> None:
        """The width MainWindow wants (the user's, within limits). Only a maximum: the panel may be squeezed
        narrower when the window is, it never widens the window's minimum."""
        if w != self._want or self.maximumWidth() != w:
            self._want = w
            self.setMaximumWidth(w)
            self.updateGeometry()

    def minimumSizeHint(self):
        return QSize(0, 0)

    clear_clicked = Signal()

    def __init__(self, parent=None):
        super().__init__("TILE", 24, parent)
        # not part of the window's minimum width: MainWindow sets the width and hides the panel when
        # the window gets too narrow for it (decision D14)
        self._want = px(QUEUE_DEFAULT)
        self.setMaximumWidth(self._want)
        self.setMinimumWidth(0)
        self.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Preferred)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(px(12), px(20), px(12), px(12))
        lay.setSpacing(px(12))
        head = QHBoxLayout()
        head.setContentsMargins(px(8), 0, px(8), 0)
        self.heading = Heading(tr("Queue"), f"{trn('{n} song', '{n} songs', 0)} · 0:00", 22, 1.02, -0.02)
        head.addWidget(self.heading, 1, Qt.AlignmentFlag.AlignBottom)
        self.clear_btn = PillButton(tr("Clear"), 30, (12, 12), "RAISED", "INK", hover="WELL", size=12, weight=700)
        head.addWidget(self.clear_btn, 0, Qt.AlignmentFlag.AlignBottom)
        lay.addLayout(head)
        self.now = NowCard()
        lay.addWidget(self.now)
        self.list = QueueList()
        lay.addWidget(self.list, 1)
        self.empty = QLabel()
        self.empty.setTextFormat(Qt.TextFormat.PlainText)     # never HTML (review S8)
        self.empty.setWordWrap(True)
        self.empty.setFont(theme.font(13, 500))
        self.empty.setStyleSheet(f"color: {theme.MUTE}; background: transparent; padding: {px(12)}px {px(10)}px;")
        self.empty.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        lay.addWidget(self.empty, 0)
        # "Then playing": what follows on its own (the rest of the song list), apart from the songs added here
        self.after = QWidget()
        self.after_lay = QVBoxLayout(self.after)
        self.after_lay.setContentsMargins(px(10), 0, px(10), 0)
        self.after_lay.setSpacing(px(4))
        self.after_head = Text("", 11, 700, "MUTE", spacing_em=0.06)
        self.after_lay.addWidget(self.after_head)
        self.after_rows: list[Text] = []
        self.after_more = Text("", 12, 600, "MUTE")
        self.after.hide()
        lay.addWidget(self.after, 0)
        self.fill = QWidget()                              # takes the room under the text when there is no list
        lay.addWidget(self.fill, 1)
        self.clear_btn.clicked.connect(self.clear_clicked)

    AFTER_ROWS = 5

    def set_after(self, rows: list[str], count: int, total_sec: float) -> None:
        """The songs that follow the added ones on their own: up to AFTER_ROWS lines + the real count / time."""
        for w in self.after_rows:
            self.after_lay.removeWidget(w)
            w.hide()
            w.deleteLater()
        self.after_rows = []
        self.after_lay.removeWidget(self.after_more)
        self.after_more.hide()
        self.after.setVisible(count > 0)
        if count <= 0:
            return
        self.after_head.setText(f"{tr('Then playing')} · {trn('{n} song', '{n} songs', count)} · {fmt_time(total_sec)}")
        for t in rows[:self.AFTER_ROWS]:
            w = Text(t, 13, 500, "INK")
            w.setToolTip(plain_tip(t))
            self.after_rows.append(w)
            self.after_lay.addWidget(w)
        if count > len(self.after_rows):
            self.after_more.setText(tr("…and {n} more.", n=f"{count - len(self.after_rows):,}"))
            self.after_lay.addWidget(self.after_more)
            self.after_more.show()

    def set_rows(self, rows: list[dict], total_sec: float) -> None:
        cur = self.list.currentIndex().row()
        self.list.qmodel.set_rows(rows)
        if 0 <= cur < len(rows):
            self.list.setCurrentIndex(self.list.qmodel.index(cur))
        n = len(rows)
        self.heading.set_lines(tr("Queue"), f"{trn('{n} song', '{n} songs', n)} · {fmt_time(total_sec)}")
        self.clear_btn.setVisible(n > 0)
        self.list.setVisible(n > 0)
        self.empty.setVisible(n == 0)
        self.fill.setVisible(n == 0)
        if n == 0:
            self.empty.setText(tr("The queue is empty. Right-click a song and choose Play next or Add to queue."))

    def set_now(self, info: dict | None) -> None:
        self.now.setVisible(info is not None)
        if info is not None:
            self.now.set_now(info["title"], info["artist"], info["art_name"], info.get("art_path"))

