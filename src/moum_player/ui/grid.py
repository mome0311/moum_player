"""Albums / Artists / Playlists as a grid of cards (`repeat(auto-fill, minmax(168px, 1fr))`,
gap 22 / 18, padding 20) or as a list (44 px thumbnail + name + meta + total time). One QListView
with a painting delegate; covers are requested only for the cards that are painted."""
from __future__ import annotations

from dataclasses import dataclass, field

from PySide6.QtCore import QAbstractListModel, QModelIndex, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QFontMetricsF, QPainter, QPen
from PySide6.QtWidgets import QAbstractItemView, QListView, QStyle, QStyledItemDelegate

from . import theme
from .artwork_cache import artwork_cache
from .theme import px, pxf, qc
from .widgets import elide


@dataclass
class Card:
    title: str
    sub: str
    meta: str
    dur: str
    art_name: str                    # placeholder colour / initials come from this
    art_path: str | None = None      # file whose cover is shown (None: placeholder only)
    circle: bool = False             # artists
    payload: object = field(default=None, repr=False)


class CardModel(QAbstractListModel):
    def __init__(self):
        super().__init__()
        self.cards: list[Card] = []

    def set_cards(self, cards: list[Card]) -> None:
        self.beginResetModel()
        self.cards = cards
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.cards)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or index.row() >= len(self.cards):
            return None
        c = self.cards[index.row()]
        if role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.AccessibleTextRole):
            return f"{c.title}, {c.sub}" if role == Qt.ItemDataRole.AccessibleTextRole else c.title
        return None


def _title_font():
    return theme.font(15, 700)


def _sub_font():
    return theme.font(13, 500)


def _line(font) -> float:
    return QFontMetricsF(font).height()


class CardDelegate(QStyledItemDelegate):
    def __init__(self, view: "GridView"):
        super().__init__(view)
        self.view = view

    def sizeHint(self, option, index):
        return self.view.cell_size()

    def _art(self, p: QPainter, c: Card, r: QRectF, radius: float, big: bool) -> None:
        dpr = p.device().devicePixelRatioF()
        size = int(round(r.width()))
        cache = artwork_cache()
        pm = cache.pixmap(c.art_path, size, radius, c.circle, dpr) if c.art_path else None
        if pm is None:
            if big:
                pm = cache.placeholder(c.art_name, size, radius, c.circle, dpr, font_px=pxf(26),
                                       corner=not c.circle, pad=pxf(12))
            else:
                pm = cache.placeholder(c.art_name, size, radius, c.circle, dpr, font_px=pxf(13))
        p.drawPixmap(r, pm, QRectF(pm.rect()))

    def paint(self, p: QPainter, option, index):
        row = index.row()
        cards = self.view.cmodel.cards
        if row >= len(cards):
            return
        c = cards[row]
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        hover = bool(option.state & QStyle.StateFlag.State_MouseOver)
        sel = bool(option.state & QStyle.StateFlag.State_HasFocus) and self.view.hasFocus()
        if self.view.mode == "grid":
            self._paint_card(p, QRectF(option.rect), c, hover, sel)
        else:
            self._paint_row(p, QRectF(option.rect), c, hover, sel)
        p.restore()

    def _paint_card(self, p: QPainter, rect: QRectF, c: Card, hover: bool, sel: bool) -> None:
        cw = self.view.card_width()
        rect = QRectF(self.view.card_x(rect.x()), rect.y(), cw, rect.height())
        art = QRectF(rect.x(), rect.y(), cw, cw)
        radius = pxf(18)
        self._art(p, c, art, radius, True)
        if hover or sel:
            # the ring is drawn inside the card: Qt repaints only the item's rect, so a ring
            # outside it was clipped by the neighbours and left traces when the hover moved on
            ring = pxf(3)
            pen = QPen(qc("ACC"), ring)
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            r = art.adjusted(ring / 2, ring / 2, -ring / 2, -ring / 2)
            if c.circle:
                p.drawEllipse(r)
            else:
                p.drawRoundedRect(r, radius - ring / 2, radius - ring / 2)
        tf, sf = _title_font(), _sub_font()
        y = art.bottom() + pxf(10)
        align = Qt.AlignmentFlag.AlignHCenter if c.circle else Qt.AlignmentFlag.AlignLeft
        p.setFont(tf)
        p.setPen(qc("INK"))
        p.drawText(QRectF(rect.x(), y, cw, _line(tf)), int(align | Qt.AlignmentFlag.AlignVCenter),
                   elide(c.title, tf, cw))
        y += _line(tf) + pxf(2)
        p.setFont(sf)
        p.setPen(qc("MUTE"))
        p.drawText(QRectF(rect.x(), y, cw, _line(sf)), int(align | Qt.AlignmentFlag.AlignVCenter),
                   elide(c.sub, sf, cw))

    def _paint_row(self, p: QPainter, rect: QRectF, c: Card, hover: bool, sel: bool) -> None:
        r = rect.adjusted(0, 0, 0, 0)
        if hover or sel:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(qc("RAISED"))
            p.drawRoundedRect(r, pxf(12), pxf(12))
        inner = r.adjusted(pxf(12), pxf(6), -pxf(12), -pxf(6))
        s = pxf(44)
        self._art(p, c, QRectF(inner.x(), inner.center().y() - s / 2, s, s), pxf(10), False)
        gap = pxf(14)
        meta_w, dur_w = pxf(120), pxf(80)
        x = inner.x() + s + gap
        name_w = inner.right() - x - gap - meta_w - gap - dur_w
        tf, sf = _title_font(), _sub_font()
        top = inner.center().y() - (_line(tf) + _line(sf)) / 2
        p.setFont(tf)
        p.setPen(qc("INK"))
        p.drawText(QRectF(x, top, name_w, _line(tf)), int(Qt.AlignmentFlag.AlignVCenter), elide(c.title, tf, name_w))
        p.setFont(sf)
        p.setPen(qc("MUTE"))
        p.drawText(QRectF(x, top + _line(tf), name_w, _line(sf)), int(Qt.AlignmentFlag.AlignVCenter),
                   elide(c.sub, sf, name_w))
        mx = x + name_w + gap
        p.drawText(QRectF(mx, inner.y(), meta_w, inner.height()), int(Qt.AlignmentFlag.AlignVCenter),
                   elide(c.meta, sf, meta_w))
        p.setFont(theme.font(13, 500, tnum=True))
        p.drawText(QRectF(mx + meta_w + gap, inner.y(), dur_w, inner.height()),
                   int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight), c.dur)


class GridView(QListView):
    """`activated(card)` on click / Enter; `menu_card(card, global pos)` on right-click."""

    activated_card = Signal(object)
    menu_card = Signal(object, object)

    def __init__(self, mode: str = "grid", parent=None):
        super().__init__(parent)
        self.setObjectName("bare")
        self.cmodel = CardModel()
        self.setModel(self.cmodel)
        self.setItemDelegate(CardDelegate(self))
        self.setFrameShape(QListView.Shape.NoFrame)
        self.setUniformItemSizes(True)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setMouseTracking(True)
        self.viewport().setAttribute(Qt.WidgetAttribute.WA_Hover)
        self.viewport().setCursor(Qt.CursorShape.PointingHandCursor)
        self.mode = ""
        self._cw = float(px(168))
        self.clicked.connect(self._clicked)
        self._repaint = QTimer(self)
        self._repaint.setSingleShot(True)
        self._repaint.setInterval(30)
        self._repaint.timeout.connect(self.viewport().update)
        artwork_cache().ready.connect(lambda _p: self._repaint.isActive() or self._repaint.start())
        # IconMode can leave the scroll bar shown with nothing to scroll; hide it explicitly then
        self.verticalScrollBar().rangeChanged.connect(self._sb_range)
        self.set_mode(mode)

    def _sb_range(self, lo: int, hi: int) -> None:
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff if hi <= lo
                                        else Qt.ScrollBarPolicy.ScrollBarAsNeeded)

    def set_mode(self, mode: str) -> None:
        if mode == self.mode:
            return
        self.mode = mode
        if mode == "grid":
            self.setViewMode(QListView.ViewMode.IconMode)
            self.setMovement(QListView.Movement.Static)
            self.setResizeMode(QListView.ResizeMode.Adjust)
            self.setWrapping(True)
            self.setFlow(QListView.Flow.LeftToRight)
            self.setLayoutMode(QListView.LayoutMode.Batched)
            self.setBatchSize(400)
            self.setSpacing(0)
            self.setViewportMargins(px(20), px(20), px(20), 0)
            self.verticalScrollBar().setSingleStep(px(60))
        else:
            self.setViewMode(QListView.ViewMode.ListMode)
            self.setWrapping(False)
            self.setFlow(QListView.Flow.TopToBottom)
            self.setResizeMode(QListView.ResizeMode.Adjust)
            self.setLayoutMode(QListView.LayoutMode.SinglePass)
            self.setSpacing(0)
            self.setGridSize(QSize())
            self.setViewportMargins(px(8), px(10), px(8), px(10))
            self.verticalScrollBar().setSingleStep(px(56))
        self._relayout()

    def card_width(self) -> float:
        return self._cw

    def card_x(self, cell_x: float) -> float:
        """Left edge of the card in the grid cell starting at `cell_x` (viewport coordinates)."""
        if self.mode != "grid" or not getattr(self, "_cell_w", 0):
            return cell_x
        col = int(round((cell_x + self.horizontalOffset()) / self._cell_w))
        return col * (self._cw + self._gx) - self.horizontalOffset()

    def cell_size(self) -> QSize:
        if self.mode == "grid":
            h = self._cw + pxf(10) + _line(_title_font()) + pxf(2) + _line(_sub_font())
            return QSize(int(self._cw), int(round(h)))
        return QSize(max(1, self.viewport().width()), px(56))

    def _relayout(self) -> None:
        if self.mode == "grid":
            # width without the scroll bar's 6 px, whether it is shown or not: the layout must not
            # depend on the scroll bar (which depends on the layout)
            m = self.viewportMargins()
            w = self.width() - m.left() - m.right() - px(6)
            gx, gy, mn = pxf(18), pxf(22), pxf(168)
            n = max(1, int((w + gx) // (mn + gx)))
            self._cw = max(1.0, (w - gx * (n - 1)) / n)
            self._n, self._gx = n, gx
            cell = self.cell_size()
            # Qt's grid cells are w / n wide (it wraps when a cell would cross the edge); each card
            # is shifted inside its cell so the columns get the CSS gap (see card_x)
            self._cell_w = max(1, int(w // n))
            self.setGridSize(QSize(self._cell_w, int(cell.height() + gy)))
        self.doItemsLayout()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._relayout()

    def visualRect(self, index):
        r = super().visualRect(index)
        if self.mode == "grid" and r.isValid():
            cell = self.cell_size()
            r.moveLeft(int(self.card_x(r.x())))
            r.setSize(cell)
        return r

    def _clicked(self, index) -> None:
        if index.isValid() and index.row() < len(self.cmodel.cards):
            self.activated_card.emit(self.cmodel.cards[index.row()])

    def contextMenuEvent(self, e):
        index = self.indexAt(e.pos())
        if index.isValid() and index.row() < len(self.cmodel.cards):
            self.setCurrentIndex(index)
            self.menu_card.emit(self.cmodel.cards[index.row()], e.globalPos())
            e.accept()
            return
        super().contextMenuEvent(e)

    def event(self, e):
        # arrows move between the cards here (elsewhere ← → seek, see MainWindow)
        if e.type() == e.Type.ShortcutOverride and e.modifiers() == Qt.KeyboardModifier.NoModifier and e.key() in (
                Qt.Key.Key_Left, Qt.Key.Key_Right, Qt.Key.Key_Up, Qt.Key.Key_Down):
            e.accept()
            return True
        return super().event(e)

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and self.currentIndex().isValid():
            self._clicked(self.currentIndex())
            return
        super().keyPressEvent(e)

