"""Custom-painted building blocks of the mock-up: tiles, two-line headings, round icon buttons,
pills, segmented control, sliders, the search box, the DB pill, banner and toast, and the popup
menus. Sizes are mock-up px through theme.px(); colours are read from the live theme when painted
(the shell is rebuilt on a theme / display-size change, see MainWindow._rebuild_shell)."""
from __future__ import annotations

from PySide6.QtCore import QEvent, QPoint, QPointF, QRect, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFontMetricsF, QIcon, QKeySequence, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (QAbstractButton, QFrame, QHBoxLayout, QLabel, QLineEdit, QMenu, QPlainTextEdit,
                               QProxyStyle, QScrollArea, QSizePolicy, QSlider, QStyle, QToolTip, QWidget)

from . import icons, theme
from .i18n import tr
from .shadow import paint_shadow
from .theme import px, pxf, qc


def plain_tip(text: str) -> str:
    """A tooltip that shows `text` as it is. Qt guesses whether a tooltip is HTML, so a tag value or a path
    like "<b>…" would be drawn as markup (review S8); such text is escaped and the rest is left unchanged."""
    import html

    from PySide6.QtGui import Qt as _GuiQt

    text = "" if text is None else str(text)
    if not text or not _GuiQt.mightBeRichText(text):
        return text
    return "<qt>" + html.escape(text).replace("\n", "<br>") + "</qt>"



def painter(w: QWidget) -> QPainter:
    p = QPainter(w)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    return p


def breakable(path: str) -> str:
    """A path for a word-wrapped label: a zero-width space after each separator, so a long path wraps
    (instead of making the label - and its row - as wide as the whole path)."""
    return str(path).replace("\\", "\\​").replace("/", "/​")


def elide(text: str, font, width: float) -> str:
    return QFontMetricsF(font).elidedText(text, Qt.TextElideMode.ElideRight, max(0.0, width))


def text_width(text: str, font) -> float:
    return QFontMetricsF(font).horizontalAdvance(text)


def wrap_label(text: str = "", size: float = 13, weight: int = 500, color: str = "MUTE", wrap: bool = True,
               line: float | None = None) -> QLabel:
    """Plain text in a theme colour: never read as HTML (review S8), not selectable. `line` = a CSS line-height,
    the extra leading split above / below. The one helper behind every panel's wrapped labels (review A21)."""
    lab = QLabel(text)
    lab.setTextFormat(Qt.TextFormat.PlainText)
    if line is not None:
        extra = max(0, int(round((pxf(size) * line - QFontMetricsF(theme.font(size, weight)).height()) / 2)))
        lab.setContentsMargins(0, extra, 0, extra)
    lab.setWordWrap(wrap)
    lab.setFont(theme.font(size, weight))
    lab.setStyleSheet(f"color: {theme.PALETTES[theme.current_name()][color]}; background: transparent;")
    lab.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)
    return lab


def clear_layout(lay) -> None:
    """Remove (and delete later) every widget and sub-layout of `lay`."""
    while lay.count():
        it = lay.takeAt(0)
        w = it.widget()
        if w is not None:
            w.hide()
            w.deleteLater()
        elif it.layout() is not None:
            clear_layout(it.layout())


# ---- surfaces ------------------------------------------------------------------------------------------
class Tile(QFrame):
    """A rounded surface (README radius: tile 24, list panel 24, banner 18 ...)."""

    def __init__(self, token: str = "TILE", radius: float = 24, parent=None):
        super().__init__(parent)
        self.token, self.radius = token, radius
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)

    def paintEvent(self, e):
        p = painter(self)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(qc(self.token))
        r = pxf(self.radius)
        p.drawRoundedRect(QRectF(self.rect()), r, r)


class Text(QWidget):
    """One line of painted text: elided, optional colour token, alignment, letter spacing."""

    def __init__(self, text: str = "", size: float = 14, weight: int = 500, color: str = "INK",
                 align=Qt.AlignmentFlag.AlignLeft, spacing_em: float = 0.0, tnum: bool = False,
                 upper: bool = False, parent=None, min_chars: int = 0):
        super().__init__(parent)
        self._text = text
        self.size, self.weight, self.color, self.align = size, weight, color, align
        self.spacing_em, self.tnum, self.upper = spacing_em, tnum, upper
        self.min_chars = min_chars
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)

    def font(self):
        return theme.font(self.size, self.weight, self.spacing_em, self.tnum)

    def text(self) -> str:
        return self._text

    def setText(self, t: str) -> None:
        if t != self._text:
            self._text = t
            self.updateGeometry()
            self.update()

    def shown(self) -> str:
        return self._text.upper() if self.upper else self._text

    def sizeHint(self):
        fm = QFontMetricsF(self.font())
        return QSize(int(fm.horizontalAdvance(self.shown())) + 2, int(round(fm.height())))

    def minimumSizeHint(self):
        fm = QFontMetricsF(self.font())
        return QSize(int(fm.horizontalAdvance("M" * self.min_chars)), int(round(fm.height())))

    def paintEvent(self, e):
        p = painter(self)
        f = self.font()
        p.setFont(f)
        p.setPen(qc(self.color))
        p.drawText(QRectF(self.rect()), int(self.align | Qt.AlignmentFlag.AlignVCenter),
                   elide(self.shown(), f, self.width()))


class Heading(QWidget):
    """The README's two-line heading: same size, 800, line 1 --ink / line 2 --soft, tight line
    height and negative letter spacing; each line elided."""

    def __init__(self, l1: str = "", l2: str = "", size: float = 30, line_height: float = 1.02,
                 spacing_em: float = -0.025, parent=None, color2: str = "SOFT"):
        super().__init__(parent)
        self._l1, self._l2 = l1, l2
        self.size, self.lh, self.spacing_em, self.color2 = size, line_height, spacing_em, color2
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)

    def set_lines(self, l1: str, l2: str) -> None:
        if (l1, l2) != (self._l1, self._l2):
            self._l1, self._l2 = l1, l2
            self.setAccessibleName(f"{l1}, {l2}")
            self.updateGeometry()
            self.update()

    def lines(self) -> tuple[str, str]:
        return self._l1, self._l2

    def font(self):
        return theme.font(self.size, 800, self.spacing_em)

    def line_px(self) -> float:
        return pxf(self.size) * self.lh

    def sizeHint(self):
        f = self.font()
        w = max(text_width(self._l1, f), text_width(self._l2, f))
        return QSize(int(w) + 2, int(round(self.line_px() * (2 if self._l2 is not None else 1))))

    def minimumSizeHint(self):
        """The text stays readable: a layout squeezes the controls next to it first; only a very long title
        (wider than `keep_px`) may shrink and be elided."""
        if self.keep_px <= 40:
            return QSize(px(40), self.sizeHint().height())
        return QSize(min(self.sizeHint().width(), px(self.keep_px)), self.sizeHint().height())

    keep_px = 40                  # a page header sets more (LibraryPage: 260)

    def paintEvent(self, e):
        p = painter(self)
        f = self.font()
        p.setFont(f)
        lh = self.line_px()
        fm = QFontMetricsF(f)
        # CSS line box: the glyphs sit centred in a line of `lh`
        base = (lh - (fm.ascent() + fm.descent())) / 2 + fm.ascent()
        for i, (txt, tok) in enumerate(((self._l1, "INK"), (self._l2, self.color2))):
            if not txt:
                continue
            p.setPen(qc(tok))
            p.drawText(QPointF(0, i * lh + base), elide(txt, f, self.width()))


class Dot(QWidget):
    def __init__(self, size: float, token: str, inner: float = 0, inner_token: str = "TILE", parent=None):
        super().__init__(parent)
        self.d, self.token, self.inner, self.inner_token = size, token, inner, inner_token
        self.setFixedSize(px(size), px(size))
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

    def paintEvent(self, e):
        p = painter(self)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(qc(self.token))
        p.drawEllipse(QRectF(self.rect()))
        if self.inner:
            d = pxf(self.inner)
            c = QRectF(self.rect()).center()
            p.setBrush(qc(self.inner_token))
            p.drawEllipse(QRectF(c.x() - d / 2, c.y() - d / 2, d, d))


class LogoMark(QWidget):
    """The brand mark (ui/assets/logo_mark.svg) at `size` mock-up px, rendered at the device pixel ratio and
    cached (icons.logo_pixmap). Falls back to the old drawn teal disc if the asset is missing."""

    def __init__(self, size: float, parent=None):
        super().__init__(parent)
        self.d = size
        self.setFixedSize(px(size), px(size))
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAccessibleName(tr("moum player logo"))

    def paintEvent(self, e):
        p = painter(self)
        pm = icons.logo_pixmap(self.width(), self.devicePixelRatioF())
        if pm is None:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(qc("ACC"))
            p.drawEllipse(QRectF(self.rect()))
            c = QRectF(self.rect()).center()
            d = self.width() / 3
            p.setBrush(qc("GROUND"))
            p.drawEllipse(QRectF(c.x() - d / 2, c.y() - d / 2, d, d))
        else:
            p.drawPixmap(QRectF(self.rect()), pm, QRectF(pm.rect()))


# ---- buttons -------------------------------------------------------------------------------------------------
class _Button(QAbstractButton):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self._kbd_focus = False

    def focusInEvent(self, e):
        self._kbd_focus = e.reason() in (Qt.FocusReason.TabFocusReason, Qt.FocusReason.BacktabFocusReason)
        super().focusInEvent(e)

    def hovered(self) -> bool:
        return self.isEnabled() and self.underMouse()

    def keyPressEvent(self, e):
        # arrows are not for moving between buttons here: they go up to the window (↑ ↓ select a
        # song, README "Keyboard")
        if e.key() in (Qt.Key.Key_Up, Qt.Key.Key_Down, Qt.Key.Key_Left, Qt.Key.Key_Right):
            e.ignore()
            return
        super().keyPressEvent(e)

    def _focus_ring(self, p: QPainter, path: QPainterPath) -> None:
        if self.hasFocus() and self._kbd_focus:
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(qc("ACC"), pxf(2)))
            p.drawPath(path)

    def event(self, e):
        if e.type() in (QEvent.Type.HoverEnter, QEvent.Type.HoverLeave):
            self.update()
        return super().event(e)


class IconButton(_Button):
    """Round icon button (transport, queue toggle, back, more ...).

    kind: "plain" (hover --raised), "acc" (filled --acc, --accInk icon: Play), "tile" (filled --tile),
    "toggle_acc" (checked = --acc icon + dot below: Shuffle / Repeat), "toggle_ink" (checked = --ink
    disc with --paper icon: queue toggle). `square` gives the menu bar's 40x28 / radius 8 shape."""

    def __init__(self, glyph: str, size: float = 38, icon_size: float = 18, kind: str = "plain",
                 tooltip: str = "", parent=None, square: tuple | None = None, color: str = "INK"):
        super().__init__(parent)
        self.glyph, self.d, self.icon_px, self.kind, self.square, self.color = glyph, size, icon_size, kind, square, color
        self.badge = ""             # "1" for repeat-one
        if square:
            self.setFixedSize(px(square[0]), px(square[1]))
        else:
            self.setFixedSize(px(size), px(size))
        self.setCheckable(kind.startswith("toggle"))
        if tooltip:
            self.setToolTip(tooltip)
        self._sync_icon()

    def set_glyph(self, glyph: str) -> None:
        if glyph != self.glyph:
            self.glyph = glyph
            self._sync_icon()
            self.update()

    def _sync_icon(self) -> None:
        self.setIcon(icons.qicon(self.glyph, theme.INK) if self.glyph else QIcon())

    def _shape(self) -> QPainterPath:
        path = QPainterPath()
        r = QRectF(self.rect())
        if self.square:
            rad = pxf(self.square[2] if len(self.square) > 2 else 8)
            path.addRoundedRect(r, rad, rad)
        else:
            path.addEllipse(r.adjusted(0.5, 0.5, -0.5, -0.5))
        return path

    def paintEvent(self, e):
        p = painter(self)
        if not self.isEnabled():
            p.setOpacity(0.4)
        path = self._shape()
        fg = self.color
        bg = None
        if self.kind == "acc":
            bg, fg = "ACC", "ACC_INK"
        elif self.kind == "tile":
            bg = "RAISED" if self.hovered() else "TILE"
        elif self.kind == "toggle_ink" and self.isChecked():
            bg, fg = "INK", "PAPER"
        elif self.hovered() or self.isDown():
            bg = "RAISED"
        if self.kind == "toggle_acc" and self.isChecked():
            fg = "ACC"
        if bg:
            c = QColor(qc(bg))
            if self.kind == "acc" and self.hovered():
                c = c.lighter(108)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(c)
            if self.kind == "acc" and self.isDown():
                p.save()
                p.translate(QRectF(self.rect()).center())
                p.scale(0.96, 0.96)
                p.translate(-QRectF(self.rect()).center())
                p.drawPath(path)
                p.restore()
            else:
                p.drawPath(path)
        if self.glyph:
            s = pxf(self.icon_px)
            c = QRectF(self.rect()).center()
            icons.draw(p, self.glyph, qc(fg).name(), QRectF(c.x() - s / 2, c.y() - s / 2, s, s), self.devicePixelRatioF())
        if self.kind == "toggle_acc":
            if self.isChecked() and getattr(self, "show_dot", True):
                d = pxf(4)
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(qc("ACC"))
                p.drawEllipse(QRectF(self.width() / 2 - d / 2, self.height() - pxf(2) - d, d, d))
        if self.badge:              # repeat-one's "1", the number of songs in the queue (review U-4)
            f = theme.font(9, 800)
            p.setFont(f)
            p.setPen(qc("ACC"))
            fm = QFontMetricsF(f)
            p.drawText(QPointF(self.width() - pxf(2) - fm.horizontalAdvance(self.badge), pxf(3) + fm.ascent()),
                       self.badge)
        self._focus_ring(p, path)



class WindowButton(_Button):
    """Menu bar window controls (40x28, radius 8): minimise line, maximise square, close x
    (hover --warn with white x)."""

    def __init__(self, kind: str, parent=None):
        super().__init__(parent)
        self.kind = kind
        self.nc_hover = False          # set by the native frame (Windows 11 snap layouts)
        self.setFixedSize(px(40), px(28))
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setCursor(Qt.CursorShape.ArrowCursor)
        self.setToolTip({"min": tr("Minimise"), "max": tr("Maximise"), "close": tr("Close")}[kind])
        self.setAccessibleName({"min": tr("Minimise"), "max": tr("Maximise"), "close": tr("Close")}[kind])

    def paintEvent(self, e):
        p = painter(self)
        hov = self.hovered() or self.nc_hover
        fg = qc("INK")
        if hov:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(qc("WARN") if self.kind == "close" else qc("RAISED"))
            p.drawRoundedRect(QRectF(self.rect()), pxf(8), pxf(8))
            if self.kind == "close":
                fg = QColor("#ffffff")
        c = QRectF(self.rect()).center()
        if self.kind == "min":
            w, h = pxf(11), max(1.0, pxf(1.5))
            p.fillRect(QRectF(c.x() - w / 2, c.y() - h / 2, w, h), fg)
        elif self.kind == "max":
            s, b = pxf(10), max(1.0, pxf(1.5))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(fg, b))
            win = self.window()
            maxed = win is not None and win.isMaximized()
            want = tr("Restore down") if maxed else tr("Maximise")
            if self.toolTip() != want:
                self.setToolTip(want)
                self.setAccessibleName(want)
            if maxed:
                # "restore": a front square, and only the top / right edges of the square behind it (the
                # hidden part is not drawn, so the two outlines do not cross)
                o = pxf(2.5)
                side = s - o
                front = QRectF(c.x() - s / 2 + b / 2, c.y() - s / 2 + o + b / 2, side - b, side - b)
                p.drawRoundedRect(front, pxf(1.5), pxf(1.5))
                back = QPainterPath()
                x0, y0 = front.left() + o, front.top() - o          # the back square's top-left
                x1, y1 = front.right() + o, front.bottom() - o      # its bottom-right
                back.moveTo(x0, front.top())
                back.lineTo(x0, y0)
                back.lineTo(x1, y0)
                back.lineTo(x1, y1)
                back.lineTo(front.right(), y1)
                p.drawPath(back)
            else:
                p.drawRoundedRect(QRectF(c.x() - s / 2 + b / 2, c.y() - s / 2 + b / 2, s - b, s - b), pxf(2), pxf(2))
        else:
            f = theme.font(17, 500)
            p.setFont(f)
            p.setPen(fg)
            p.drawText(QRectF(self.rect()), int(Qt.AlignmentFlag.AlignCenter), "×")


class PillButton(_Button):
    """Text pill (radius 999): Columns, Play / Shuffle, Clear, Locate…, Clear search …"""

    def __init__(self, text: str, height: float = 40, pad: tuple = (16, 16), bg: str = "TILE",
                 fg: str = "INK", hover: str | None = "RAISED", size: float = 13, weight: int = 700,
                 glyph: str = "", glyph_size: float = 16, gap: float = 8, max_width: float = 0, parent=None,
                 border: str = ""):
        super().__init__(parent)
        self.setText(text)
        self.h, self.pad, self.bg, self.fg, self.hover = height, pad, bg, fg, hover
        self.fsize, self.weight, self.glyph, self.glyph_size, self.gap = size, weight, glyph, glyph_size, gap
        self.max_w, self.border = max_width, border
        self.setFixedHeight(px(height))
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)

    def font(self):
        return theme.font(self.fsize, self.weight)

    def sizeHint(self):
        w = pxf(self.pad[0]) + pxf(self.pad[1]) + text_width(self.text(), self.font())
        if self.glyph:
            w += pxf(self.glyph_size) + pxf(self.gap)
        if self.max_w:
            w = min(w, pxf(self.max_w))
        return QSize(int(round(w)) + 1, px(self.h))

    def paintEvent(self, e):
        p = painter(self)
        if not self.isEnabled() and getattr(self, "fade_disabled", True):
            p.setOpacity(0.45)
        r = QRectF(self.rect())
        path = QPainterPath()
        path.addRoundedRect(r, r.height() / 2, r.height() / 2)
        bg = self.hover if (self.hover and self.hovered()) else self.bg
        if bg:
            c = QColor(qc(bg))
            if self.hover == "bright" and self.hovered():
                c = QColor(qc(self.bg)).lighter(108)
            if self.isDown():                         # pressed: one step deeper
                c = c.lighter(115) if theme.is_dark() else c.darker(108)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(c)
            p.drawPath(path)
        if self.border:
            bw = pxf(1.5)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(qc(self.border), bw))
            p.drawRoundedRect(r.adjusted(bw / 2, bw / 2, -bw / 2, -bw / 2), r.height() / 2, r.height() / 2)
        x = pxf(self.pad[0])
        if self.glyph:
            s = pxf(self.glyph_size)
            icons.draw(p, self.glyph, qc(self.fg).name(), QRectF(x, (r.height() - s) / 2, s, s), self.devicePixelRatioF())
            x += s + pxf(self.gap)
        f = self.font()
        p.setFont(f)
        p.setPen(qc(self.fg))
        avail = r.width() - x - pxf(self.pad[1])
        p.drawText(QRectF(x, 0, avail + 1, r.height()), int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                   elide(self.text(), f, avail + 1))
        self._focus_ring(p, path)


class Segmented(QWidget):
    """README segmented control: --tile / --well track (padding 3), options 8/14 padding (settings 7/14),
    13/700, selected ink. Options in `disabled` are drawn faded and cannot be picked (their reason is the
    tooltip). Keyboard: Tab focus, ← → pick the neighbour."""

    changed = Signal(str)

    def __init__(self, options: list[tuple[str, str]], current: str, parent=None, track: str = "TILE",
                 vpad: float = 8, disabled: dict | None = None):
        super().__init__(parent)
        options = [(k, tr(lbl)) for k, lbl in options]          # option names are translated here
        self.options, self.current, self.track = options, current, track
        self.disabled = dict(disabled or {})          # key -> reason
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self._hover = -1
        self._kbd_focus = False
        f = theme.font(13, 700)
        self._w = [pxf(14) * 2 + text_width(lbl, f) for _k, lbl in options]
        self.setFixedSize(int(round(sum(self._w) + pxf(2) * (len(options) - 1) + pxf(3) * 2)) + 1,
                          int(round(pxf(3) * 2 + pxf(vpad) * 2 + QFontMetricsF(f).height())))
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName(" / ".join(lbl for _k, lbl in options))
        self._sync_a11y()

    def _sync_a11y(self) -> None:
        lbl = next((l for k, l in self.options if k == self.current), "")
        self.setAccessibleDescription(tr("Selected: {name}", name=lbl))

    def _rects(self) -> list[QRectF]:
        out, x = [], pxf(3)
        for w in self._w:
            out.append(QRectF(x, pxf(3), w, self.height() - pxf(6)))
            x += w + pxf(2)
        return out

    def set_current(self, key: str) -> None:
        if key != self.current:
            self.current = key
            self._sync_a11y()
            self.update()

    def _pick(self, k: str) -> None:
        if k in self.disabled or not self.isEnabled():
            return
        if k != self.current:
            self.current = k
            self._sync_a11y()
            self.update()
            self.changed.emit(k)

    def _index_at(self, pos) -> int:
        for i, r in enumerate(self._rects()):
            if r.contains(pos):
                return i
        return -1

    def mousePressEvent(self, e):
        i = self._index_at(e.position())
        if i >= 0:
            self._pick(self.options[i][0])

    def mouseMoveEvent(self, e):
        i = self._index_at(e.position())
        if i != self._hover:
            self._hover = i
            k = self.options[i][0] if i >= 0 else None
            self.setToolTip(self.disabled.get(k, "") if k else "")
            self.update()

    def leaveEvent(self, e):
        self._hover = -1
        self.update()

    def focusInEvent(self, e):
        self._kbd_focus = e.reason() in (Qt.FocusReason.TabFocusReason, Qt.FocusReason.BacktabFocusReason)
        self.update()
        super().focusInEvent(e)

    def focusOutEvent(self, e):
        self.update()
        super().focusOutEvent(e)

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key.Key_Left, Qt.Key.Key_Right):
            keys = [k for k, _l in self.options if k not in self.disabled]
            if self.current in keys and keys:
                i = keys.index(self.current) + (1 if e.key() == Qt.Key.Key_Right else -1)
                self._pick(keys[max(0, min(len(keys) - 1, i))])
            return
        super().keyPressEvent(e)

    def paintEvent(self, e):
        p = painter(self)
        if not self.isEnabled():
            p.setOpacity(0.45)
        r = QRectF(self.rect())
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(qc(self.track))
        p.drawRoundedRect(r, r.height() / 2, r.height() / 2)
        f = theme.font(13, 700)
        p.setFont(f)
        for i, ((k, lbl), rr) in enumerate(zip(self.options, self._rects())):
            on = k == self.current
            off = k in self.disabled
            if on:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(qc("INK"))
                p.drawRoundedRect(rr, rr.height() / 2, rr.height() / 2)
            elif i == self._hover and not off and self.isEnabled():
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(qc("RAISED"))
                p.drawRoundedRect(rr, rr.height() / 2, rr.height() / 2)
            p.save()
            if off:
                p.setOpacity(p.opacity() * 0.45)
            p.setPen(qc("PAPER" if on else "INK"))
            p.drawText(rr, int(Qt.AlignmentFlag.AlignCenter), lbl)
            p.restore()
        if self.hasFocus() and self._kbd_focus:
            w = pxf(2)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(qc("ACC"), w))
            p.drawRoundedRect(r.adjusted(w / 2, w / 2, -w / 2, -w / 2), (r.height() - w) / 2, (r.height() - w) / 2)


class Toggle(_Button):
    """README toggle: 44 x 26 track (on --acc, off --well), 22 px --paper knob with a soft shadow."""

    def __init__(self, on: bool = False, name: str = "", parent=None):
        super().__init__(parent)
        self.setCheckable(True)
        self.setChecked(on)
        self.setFixedSize(px(44), px(26))
        if name:
            self.setAccessibleName(tr(name))
        self.toggled.connect(lambda _on: self.update())

    def paintEvent(self, e):
        p = painter(self)
        if not self.isEnabled():
            p.setOpacity(0.45)
        r = QRectF(self.rect())
        path = QPainterPath()
        path.addRoundedRect(r, r.height() / 2, r.height() / 2)
        p.setPen(Qt.PenStyle.NoPen)
        c = QColor(qc("ACC" if self.isChecked() else "WELL"))
        if self.hovered():
            c = c.lighter(106) if not theme.is_dark() else c.lighter(115)
        p.setBrush(c)
        p.drawPath(path)
        k = pxf(22)
        x = pxf(20) if self.isChecked() else pxf(2)
        knob = QRectF(x, (r.height() - k) / 2, k, k)
        p.setBrush(QColor(0, 0, 0, 50))
        p.drawEllipse(knob.translated(0, pxf(1)).adjusted(-pxf(0.5), -pxf(0.5), pxf(0.5), pxf(0.5)))
        p.setBrush(qc("PAPER"))
        p.drawEllipse(knob)
        if self.hasFocus() and self._kbd_focus:
            w = pxf(2)
            ring = QPainterPath()
            ring.addRoundedRect(r.adjusted(w / 2, w / 2, -w / 2, -w / 2), (r.height() - w) / 2, (r.height() - w) / 2)
            self._focus_ring(p, ring)


class ProgressBar(QWidget):
    """A flat bar: --well track, fill (--ink / --acc), height `h`, radius h/2."""

    def __init__(self, h: float = 5, fill: str = "INK", parent=None, track: str = "WELL"):
        super().__init__(parent)
        self.h, self.fill, self.frac, self.track = h, fill, 0.0, track
        self.setFixedHeight(px(h))
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def set_frac(self, f: float) -> None:
        f = max(0.0, min(1.0, float(f)))
        if f != self.frac:
            self.frac = f
            self.update()

    def paintEvent(self, e):
        p = painter(self)
        r = QRectF(self.rect())
        rad = r.height() / 2
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(qc(self.track))
        p.drawRoundedRect(r, rad, rad)
        if self.frac > 0:
            p.setBrush(qc(self.fill))
            p.drawRoundedRect(QRectF(0, 0, max(r.height(), r.width() * self.frac), r.height()), rad, rad)


# ---- sliders ------------------------------------------------------------------------------------------------
class Slider(QSlider):
    """The mock-up's slider: groove 5 px --well, fill --ink, knob 13 px with a 3 px ring of the
    surface colour; a click jumps to the point (and starts a drag)."""

    def __init__(self, groove: float = 5, knob: float = 13, ring_token: str = "TILE", show_knob: bool = True,
                 height: float = 20, parent=None, inset: float = 0):
        super().__init__(Qt.Orientation.Horizontal, parent)
        self.groove, self.knob, self.ring_token, self.show_knob = groove, knob, ring_token, show_knob
        self.inset = inset                    # room for the knob at both ends (mock-up px)
        self.setFixedHeight(px(height))
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        # seek bar marks (moum deck's hot cues / loops), in seconds of a `mark_len` long song
        self.cues: list[tuple[float, str, str]] = []      # (sec, colour, label)
        self.loops: list[tuple[float, float]] = []
        self.mark_len = 0.0

    def set_marks(self, cues: list[tuple[float, str, str]], loops: list[tuple[float, float]]) -> None:
        if cues != self.cues or loops != self.loops:
            self.cues, self.loops = list(cues), list(loops)
            self.update()

    def set_mark_length(self, sec: float) -> None:
        if abs(sec - self.mark_len) > 1e-3:
            self.mark_len = float(sec)
            self.update()

    def _mark_x(self, sec: float) -> float:
        i = pxf(self.inset)
        return i + (float(self.width()) - 2 * i) * min(1.0, max(0.0, sec / self.mark_len))

    def cue_at(self, x: float) -> tuple[float, str, str] | None:
        """The cue drawn under / next to x (within 6 px), for the tooltip."""
        if self.mark_len <= 0:
            return None
        best = min(self.cues, key=lambda c: abs(self._mark_x(c[0]) - x), default=None)
        return best if best is not None and abs(self._mark_x(best[0]) - x) <= pxf(6) else None

    def event(self, e):
        if e.type() == QEvent.Type.ToolTip and self.cues:
            c = self.cue_at(e.pos().x())
            if c is not None:
                QToolTip.showText(e.globalPos(), c[2], self)
                return True
        return super().event(e)

    def _value_at(self, x: float) -> int:
        i = pxf(self.inset)
        w = max(1.0, float(self.width()) - 2 * i)
        frac = min(1.0, max(0.0, (x - i) / w))
        return int(round(self.minimum() + frac * (self.maximum() - self.minimum())))

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self.setSliderDown(True)
            self.setValue(self._value_at(e.position().x()))
            e.accept()
        else:
            super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        if self.isSliderDown():
            self.setValue(self._value_at(e.position().x()))
            e.accept()

    def mouseReleaseEvent(self, e):
        if self.isSliderDown():
            self.setSliderDown(False)
            e.accept()

    def frac(self) -> float:
        span = self.maximum() - self.minimum()
        return (self.value() - self.minimum()) / span if span else 0.0

    def paintEvent(self, e):
        p = painter(self)
        if not self.isEnabled():
            p.setOpacity(0.45)
        i = pxf(self.inset)
        p.translate(i, 0)
        w, h = float(self.width()) - 2 * i, float(self.height())
        g = pxf(self.groove)
        y = (h - g) / 2
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(qc("WELL"))
        p.drawRoundedRect(QRectF(0, y, w, g), g / 2, g / 2)
        fx = w * self.frac()
        if fx > 0:
            p.setBrush(qc("INK"))
            p.drawRoundedRect(QRectF(0, y, fx, g), g / 2, g / 2)
        if self.mark_len > 0 and (self.cues or self.loops):
            L = self.mark_len
            band = qc("ACC", 0.45)
            for a, b in self.loops:                       # loops: a band over the groove
                x0, x1 = w * min(1.0, a / L), w * min(1.0, b / L)
                p.setBrush(band)
                p.drawRoundedRect(QRectF(x0, y - pxf(1), max(pxf(3), x1 - x0), g + pxf(2)), pxf(2), pxf(2))
            tw, th = pxf(3), min(h, g + pxf(9))
            for sec, color, _l in self.cues:              # hot cues: a short bar in the cue's colour
                c = QColor(color) if color and QColor.isValidColorName(color) else qc("ACC")
                x = w * min(1.0, max(0.0, sec / L))
                p.setBrush(c)
                p.drawRoundedRect(QRectF(x - tw / 2, (h - th) / 2, tw, th), tw / 2, tw / 2)
        if self.show_knob:
            k, ring = pxf(self.knob), pxf(3)
            cx = min(max(fx, 0.0), w)
            p.setBrush(qc(self.ring_token))
            p.drawEllipse(QPointF(cx, h / 2), k / 2 + ring, k / 2 + ring)
            p.setBrush(qc("INK"))
            p.drawEllipse(QPointF(cx, h / 2), k / 2, k / 2)


# ---- search box ------------------------------------------------------------------------------------------------
class SearchBox(QFrame):
    """Pill search field: icon, bare QLineEdit, "Ctrl F" badge when empty / round x when not;
    2 px --acc outline while focused. `edit` is the QLineEdit."""

    def __init__(self, placeholder: str, parent=None, short_placeholder: str = ""):
        super().__init__(parent)
        self._full_ph = placeholder
        self._short_ph = short_placeholder
        self.edit = QLineEdit(self)
        self.edit.setObjectName("bare")
        self.edit.setFont(theme.font(14, 500))
        self.edit.setPlaceholderText(placeholder)
        self.edit.setFrame(False)
        self.edit.installEventFilter(self)
        self.clear_btn = _ClearX(self)
        self.clear_btn.clicked.connect(self._clear)
        self.badge = Text("Ctrl F", 11, 700, "MUTE", Qt.AlignmentFlag.AlignCenter)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(px(16), 0, px(8), 0)
        lay.setSpacing(px(8))
        self.icon = _Glyph("search", 16, "MUTE")
        lay.addWidget(self.icon)
        lay.addWidget(self.edit, 1)
        lay.addWidget(self.badge)
        lay.addWidget(self.clear_btn)
        f = theme.font(11, 700)
        self.badge.setFixedSize(int(text_width("Ctrl F", f) + pxf(16)) + 1, int(QFontMetricsF(f).height() + pxf(4)))
        self.badge.paintEvent = self._paint_badge
        self.setFixedHeight(px(40))
        self.setMinimumWidth(px(130))
        self.setMaximumWidth(px(340))
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self.edit.textChanged.connect(self._sync)
        self._sync()

    def sizeHint(self):
        return QSize(px(340), px(40))

    def _fit_placeholder(self) -> None:
        """The full hint when it fits the field, else the short one - never a clipped "...". """
        if not self._short_ph:
            return
        avail = self.edit.width() - px(4)
        full_fits = text_width(self._full_ph, self.edit.font()) <= avail
        want = self._full_ph if full_fits else self._short_ph
        if self.edit.placeholderText() != want:
            self.edit.setPlaceholderText(want)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._fit_placeholder()

    def showEvent(self, e):
        super().showEvent(e)
        self._fit_placeholder()

    def _paint_badge(self, e):
        p = painter(self.badge)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(qc("RAISED"))
        p.drawRoundedRect(QRectF(self.badge.rect()), pxf(6), pxf(6))
        p.setFont(theme.font(11, 700))
        p.setPen(qc("MUTE"))
        p.drawText(QRectF(self.badge.rect()), int(Qt.AlignmentFlag.AlignCenter), "Ctrl F")

    def sync(self) -> None:
        """Redraw the badge / clear button from the text. Needed after the text was set with the edit's signals
        blocked (they are what normally keeps the two in step)."""
        has = bool(self.edit.text())
        self.badge.setVisible(not has)
        self.clear_btn.setVisible(has)
        self.update()

    def _sync(self, *_a) -> None:
        self.sync()

    def _clear(self) -> None:
        self.edit.clear()
        self.edit.setFocus()

    def eventFilter(self, obj, e):
        if obj is self.edit and e.type() in (QEvent.Type.FocusIn, QEvent.Type.FocusOut):
            self.update()
        return False

    def mousePressEvent(self, e):
        self.edit.setFocus()

    def paintEvent(self, e):
        p = painter(self)
        r = QRectF(self.rect())
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(qc("PAPER"))
        p.drawRoundedRect(r, r.height() / 2, r.height() / 2)
        if self.edit.hasFocus():
            w = pxf(2)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(qc("ACC"), w))
            p.drawRoundedRect(r.adjusted(w / 2, w / 2, -w / 2, -w / 2), (r.height() - w) / 2, (r.height() - w) / 2)


class _Glyph(QWidget):
    def __init__(self, glyph: str, size: float, color: str, parent=None):
        super().__init__(parent)
        self.glyph, self.color = glyph, color
        self.setFixedSize(px(size), px(size))
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

    def paintEvent(self, e):
        p = painter(self)
        icons.draw(p, self.glyph, qc(self.color).name(), QRectF(self.rect()), self.devicePixelRatioF())


class _ClearX(_Button):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(px(26), px(26))
        self.setToolTip(tr("Clear"))
        self.setAccessibleName(tr("Clear search"))
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)

    def paintEvent(self, e):
        p = painter(self)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(qc("RAISED"))
        p.drawEllipse(QRectF(self.rect()))
        p.setFont(theme.font(14, 500))
        p.setPen(qc("INK"))
        p.drawText(QRectF(self.rect()), int(Qt.AlignmentFlag.AlignCenter), "×")


class Chip(_Button):
    """Filter chip (--accSoft, x): "Artist: Neon Tidal  x"."""

    def __init__(self, text: str, parent=None):
        super().__init__(parent)
        self.setText(text)
        self.setFixedHeight(px(32))

    def sizeHint(self):
        return QSize(int(pxf(14) + text_width(self.text(), theme.font(13, 700)) + pxf(8)
                         + text_width("×", theme.font(15, 500)) + pxf(12)) + 1, px(32))

    def paintEvent(self, e):
        p = painter(self)
        r = QRectF(self.rect())
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(qc("ACC_SOFT"))
        p.drawRoundedRect(r, r.height() / 2, r.height() / 2)
        f = theme.font(13, 700)
        p.setFont(f)
        p.setPen(qc("INK"))
        xw = text_width("×", theme.font(15, 500))
        p.drawText(QRectF(pxf(14), 0, r.width() - pxf(14) - pxf(20) - xw, r.height()),
                   int(Qt.AlignmentFlag.AlignVCenter), elide(self.text(), f, r.width() - pxf(34) - xw))
        p.setFont(theme.font(15, 500))
        p.setPen(qc("MUTE"))
        p.drawText(QRectF(r.width() - pxf(12) - xw, 0, xw, r.height()), int(Qt.AlignmentFlag.AlignVCenter), "×")


# ---- status: DB pill, banner, toast ------------------------------------------------------------------------------
class DbPill(QWidget):
    """Sidebar foot: 7 px dot + "moum deck · connected" (11/700) on --raised, tooltip = explanation.
    Compact (the sidebar's icon-only rail): just a round 28 px badge with the dot; the tooltip then says the
    label too. Clicking it emits clicked (the moum deck pill opens Settings › moum deck, review U-15). Tab
    reaches it too, and Enter or Space presses it (review of UX 2, point 6)."""

    clicked = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self._kbd_focus = False
        self.label, self.dot = tr("moum deck · connected"), "ACC"
        self.tip = ""
        self.compact = False
        self.setFixedHeight(px(28))
        self.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)

    def set_state(self, label: str, dot: str, tip: str) -> None:
        self.label, self.dot, self.tip = label, dot, tip
        self._sync_tip()
        self.setAccessibleName(f"{label}. {tip}")
        self.updateGeometry()
        self.update()

    def set_compact(self, on: bool) -> None:
        if on == self.compact:
            return
        self.compact = on
        if on:
            self.setFixedSize(px(28), px(28))
        else:
            self.setMinimumSize(0, 0)
            self.setMaximumSize(16777215, 16777215)
            self.setFixedHeight(px(28))
        self._sync_tip()
        self.updateGeometry()
        self.update()

    def _sync_tip(self) -> None:
        if not self.compact:
            self.setToolTip(self.tip)
        else:
            self.setToolTip(f"{self.label}\n{self.tip}" if self.tip else self.label)

    def sizeHint(self):
        if self.compact:
            return QSize(px(28), px(28))
        return QSize(int(pxf(10) * 2 + pxf(7) + pxf(8) + text_width(self.label, theme.font(11, 700))) + 1, px(28))

    def minimumSizeHint(self):
        # may get narrower than its text (elided) when the sidebar is dragged narrow
        return QSize(px(28) if self.compact else px(60), px(28))

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
            e.accept()
        else:
            super().mousePressEvent(e)

    _PRESS_KEYS = (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space)

    def event(self, e):
        # Space is also play / pause in the window: while this has the focus, the key presses it instead
        if e.type() == QEvent.Type.ShortcutOverride and e.key() in self._PRESS_KEYS and not e.modifiers():
            e.accept()
            return True
        return super().event(e)

    def keyPressEvent(self, e):
        if e.key() in self._PRESS_KEYS and not e.modifiers():
            self.clicked.emit()
            e.accept()
        else:
            super().keyPressEvent(e)

    def focusInEvent(self, e):
        self._kbd_focus = e.reason() in (Qt.FocusReason.TabFocusReason, Qt.FocusReason.BacktabFocusReason)
        self.update()
        super().focusInEvent(e)

    def focusOutEvent(self, e):
        self.update()
        super().focusOutEvent(e)

    def paintEvent(self, e):
        p = painter(self)
        r = QRectF(self.rect())
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(qc("RAISED"))
        p.drawRoundedRect(r, r.height() / 2, r.height() / 2)
        if self.hasFocus() and self._kbd_focus:
            w = pxf(2)
            p.setPen(QPen(qc("ACC"), w))
            p.drawRoundedRect(r.adjusted(w / 2, w / 2, -w / 2, -w / 2), (r.height() - w) / 2, (r.height() - w) / 2)
            p.setPen(Qt.PenStyle.NoPen)
        if self.compact:
            d = pxf(9)
            p.setBrush(qc(self.dot))
            p.drawEllipse(QRectF((r.width() - d) / 2, (r.height() - d) / 2, d, d))
            return
        d = pxf(7)
        p.setBrush(qc(self.dot))
        p.drawEllipse(QRectF(pxf(10), (r.height() - d) / 2, d, d))
        f = theme.font(11, 700)
        p.setFont(f)
        p.setPen(qc("INK"))
        x = pxf(10) + d + pxf(8)
        p.drawText(QRectF(x, 0, r.width() - x - pxf(10), r.height()), int(Qt.AlignmentFlag.AlignVCenter),
                   elide(self.label, f, r.width() - x - pxf(10)))


class Banner(Tile):
    """noDb / locked banner: --tile radius 18, dot + 14 px text + ink button (Locate… / Retry)."""

    def __init__(self, parent=None):
        super().__init__("TILE", 18, parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(px(18), px(12), px(12), px(12))
        lay.setSpacing(px(14))
        self.dot = Dot(10, "WARN")
        self.label = QLabel()
        self.label.setTextFormat(Qt.TextFormat.PlainText)     # never HTML (review S8)
        self.label.setWordWrap(True)
        self.label.setFont(theme.font(14, 500))
        self.label.setStyleSheet(f"color: {theme.INK}; background: transparent;")
        self.button = PillButton(tr("Retry"), 34, (16, 16), "INK", "PAPER", hover=None, size=13, weight=700)
        lay.addWidget(self.dot, 0, Qt.AlignmentFlag.AlignVCenter)
        lay.addWidget(self.label, 1)
        lay.addWidget(self.button, 0, Qt.AlignmentFlag.AlignVCenter)

    def text(self) -> str:
        return self.label.text()

    def set_content(self, text: str, dot: str, button: str | None) -> None:
        self.label.setText(text)
        self.dot.token = dot
        self.dot.update()
        self.button.setVisible(bool(button))
        if button:
            self.button.setText(button)
            self.button.updateGeometry()


class Toast(QWidget):
    """Bottom-centre --ink pill (bottom 136, max 860): dot + message 14/500 + optional buttons
    (primary = --paper pill "How to install" / "Undo", secondary = 1.5 px --soft outline "Skip").
    Lives on the window's overlay layer; hides itself after `timeout_ms` (0 = stays until a
    button or a click). `kind` lets the window tell its toasts apart (e.g. "unplayable")."""

    M = 32                                            # transparent margin for the shadow
    dismissed = Signal()                              # a click on the body hid this toast

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.message = ""
        self.kind = ""
        self.dot_token = "WARN"
        self.buttons: list[PillButton] = []
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.hide)
        m = px(self.M)
        self.lay = QHBoxLayout(self)
        self.lay.setSpacing(px(14))
        self.dot = Dot(10, "WARN")
        self.label = QLabel("")
        self.label.setTextFormat(Qt.TextFormat.PlainText)     # never HTML (review S8)
        self.label.setWordWrap(True)                  # long messages wrap (max 860 wide, like the CSS)
        self.label.setFont(theme.font(14, 500))
        self.label.setStyleSheet(f"color: {theme.PAPER}; background: transparent;")
        self.label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.lay.addWidget(self.dot, 0, Qt.AlignmentFlag.AlignVCenter)
        self.lay.addWidget(self.label, 1)
        self._m = m
        self.bottom_fn = None                          # () -> px from the bottom edge to the pill (default 136)
        self.avoid_fn = None                           # () -> QRect (parent coordinates) the pill must not cover
        self.setAccessibleName(tr("Notification"))
        parent.installEventFilter(self)
        self.hide()

    def eventFilter(self, obj, e):
        if obj is self.parentWidget() and e.type() == QEvent.Type.Resize and self.isVisible():
            self._place()
        return False

    def show_message(self, text: str, timeout_ms: int = 7000, actions=(), dot: str = "WARN", kind: str = "") -> None:
        """actions: [(label, callback, primary: bool)]; a button press hides the toast first."""
        self.message, self.kind, self.dot_token = text, kind, dot
        self.dot.token = dot
        self.label.setText(text)
        self.setToolTip(plain_tip(text))           # review R1 after S8: never HTML
        self.setAccessibleName(text)
        self.setAccessibleDescription(", ".join(tr(a[0]) for a in actions))
        for b in self.buttons:
            self.lay.removeWidget(b)
            b.hide()
            b.deleteLater()
        self.buttons = []
        for label, cb, primary in actions:
            label = tr(label)
            if primary:
                b = PillButton(label, 32, (14, 14), "PAPER", "INK", hover=None, size=13, weight=700)
            else:
                b = PillButton(label, 32, (14, 14), "", "PAPER", hover=None, size=13, weight=700, border="SOFT")
            b.clicked.connect(lambda _c=False, cb=cb: (self.hide(), cb()))
            self.lay.addWidget(b)
            self.buttons.append(b)
        m = self._m
        self.lay.setContentsMargins(m + px(18), m + px(10), m + (px(10) if actions else px(18)), m + px(10))
        self.dot.update()
        self._place()
        self.show()
        self.raise_()
        self.update()
        self.timer.stop()
        if timeout_ms:
            self.timer.start(timeout_ms)

    def button(self, label: str) -> "PillButton | None":
        return next((b for b in self.buttons if b.text() == label), None)

    def _place(self) -> None:
        par = self.parentWidget()
        m = self._m
        f = theme.font(14, 500)
        lm = self.lay.contentsMargins()
        sp = self.lay.spacing()
        fixed = lm.left() - m + lm.right() - m + self.dot.width() + sp
        fixed += sum(b.sizeHint().width() + sp for b in self.buttons)
        max_w = min(px(860), par.width() - px(32))
        text_w = int(text_width(self.message, f)) + 2
        lw = max(px(80), min(text_w, max_w - fixed))
        self.label.setFixedWidth(lw)
        lh = self.label.heightForWidth(lw)
        inner_h = max(lh + px(20), px(52) if self.buttons else px(40))
        w = fixed + lw + 2 * m
        h = inner_h + 2 * m
        bottom = self.bottom_fn() if self.bottom_fn is not None else px(136)
        x, y = int((par.width() - w) / 2), int(par.height() - bottom - inner_h - m)
        keep = self.avoid_fn() if self.avoid_fn is not None else None
        if keep is not None and keep.isValid():
            y = self._clear_of(keep, y, inner_h, par.height())
        self.setGeometry(x, y, int(w), int(h))

    def _clear_of(self, keep, y: int, inner_h: int, par_h: int) -> int:
        """Move the pill (top edge `y` incl. the shadow margin) so that it does not cover `keep` (an open panel with
        its buttons): under it, else over it - whichever side has room - else at the very top of the window."""
        m, gap = self._m, px(12)
        top, bottom = y + m, y + m + inner_h
        if bottom <= keep.top() or top >= keep.bottom():
            return y
        below = par_h - keep.bottom()
        above = keep.top()
        need = inner_h + 2 * gap
        if below >= need and below >= above:
            return keep.bottom() + gap - m
        if above >= need:
            return keep.top() - gap - inner_h - m
        return gap - m

    def paintEvent(self, e):
        p = painter(self)
        m = self._m
        r = QRectF(self.rect()).adjusted(m, m, -m, -m)
        paint_shadow(p, r, r.height() / 2, theme.SHADOW_TOAST)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(qc("INK"))
        rad = r.height() / 2                         # radius 999: a stadium, also on two lines
        p.drawRoundedRect(r, rad, rad)

    def mousePressEvent(self, e):
        m = self._m
        if QRectF(self.rect()).adjusted(m, m, -m, -m).contains(e.position()):
            self.hide()
            self.dismissed.emit()
        else:
            e.ignore()


# ---- popup menus ------------------------------------------------------------------------------------------------
class _MenuStyle(QProxyStyle):
    """Draws QMenu items the mock-up way. Three looks, chosen by the menu's `look`:
      "bar"     menu bar menus: 18 px check column (--acc ✓), 13/600 label, 11/600 shortcut, 1 px
                --raised separators;
      "context" right-click menus: 14 px labels (first item 700), 6 px gaps instead of lines;
      "checks"  the Columns popover: 18 px checkboxes (--acc when on), 14/600 labels."""

    def _menu(self, w):
        return w if isinstance(w, PopupMenu) else None

    def pixelMetric(self, m, opt=None, w=None):
        menu = self._menu(w)
        if menu is not None:
            if m in (QStyle.PixelMetric.PM_MenuPanelWidth, QStyle.PixelMetric.PM_MenuDesktopFrameWidth):
                return 0
            if m in (QStyle.PixelMetric.PM_MenuHMargin, QStyle.PixelMetric.PM_MenuVMargin):
                return 0
            if m == QStyle.PixelMetric.PM_SmallIconSize:
                return 0
        return super().pixelMetric(m, opt, w)

    def styleHint(self, h, opt=None, w=None, ret=None):
        if h == QStyle.StyleHint.SH_Menu_SubMenuPopupDelay:
            return 150
        return super().styleHint(h, opt, w, ret)

    def sizeFromContents(self, ct, opt, sz, w=None):
        menu = self._menu(w)
        if menu is not None and ct == QStyle.ContentsType.CT_MenuItem:
            look = menu.look
            if opt.menuItemType == opt.MenuItemType.Separator:
                return QSize(sz.width(), px(11) if look == "bar" else px(5))
            label, _tab, key = opt.text.partition("\t")
            if look == "bar":
                w0 = pxf(10) + pxf(18) + pxf(8) + text_width(label, theme.font(13, 600)) + pxf(8)
                if key:
                    w0 += pxf(20) + text_width(key, theme.font(11, 600))
                w0 += pxf(10)
                h0 = QFontMetricsF(theme.font(13, 600)).height() + pxf(14)
            elif look == "checks":
                w0 = pxf(10) + pxf(18) + pxf(10) + text_width(label, theme.font(14, 600)) + pxf(10)
                h0 = QFontMetricsF(theme.font(14, 600)).height() + pxf(16) + pxf(2)
            else:
                w0 = pxf(12) + text_width(label, theme.font(14, 700)) + pxf(12)
                if key:
                    w0 += pxf(16) + text_width(key, theme.font(11, 600))
                h0 = QFontMetricsF(theme.font(14, 500)).height() + pxf(16) + pxf(1)
            return QSize(int(round(w0)) + 1, int(round(h0)))
        return super().sizeFromContents(ct, opt, sz, w)

    def drawPrimitive(self, pe, opt, p, w=None):
        if self._menu(w) is not None and pe in (QStyle.PrimitiveElement.PE_PanelMenu,
                                                QStyle.PrimitiveElement.PE_FrameMenu):
            return
        super().drawPrimitive(pe, opt, p, w)

    def drawControl(self, ce, opt, p, w=None):
        menu = self._menu(w)
        if menu is None or ce not in (QStyle.ControlElement.CE_MenuItem, QStyle.ControlElement.CE_MenuEmptyArea):
            return super().drawControl(ce, opt, p, w)
        if ce == QStyle.ControlElement.CE_MenuEmptyArea:
            return
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        r = QRectF(opt.rect)
        look = menu.look
        if opt.menuItemType == opt.MenuItemType.Separator:
            if look == "bar":
                p.fillRect(QRectF(r.x() + pxf(8), r.center().y() - 0.5, r.width() - pxf(16), max(1.0, pxf(1))),
                           qc("RAISED"))
            p.restore()
            return
        enabled = bool(opt.state & QStyle.StateFlag.State_Enabled)
        selected = bool(opt.state & QStyle.StateFlag.State_Selected) and enabled
        label, _tab, key = opt.text.partition("\t")
        label = label.replace("&&", "\x00").replace("&", "").replace("\x00", "&")
        if look == "context":
            r = r.adjusted(0, pxf(1), 0, 0)
        elif look == "checks":
            r = r.adjusted(0, pxf(1), 0, -pxf(1))
        if selected:
            rad = pxf(9) if look == "bar" else pxf(10)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(qc("RAISED"))
            p.drawRoundedRect(r, rad, rad)
        if not enabled:
            p.setOpacity(0.42)
        checked = bool(opt.checked)
        if look == "bar":
            x = r.x() + pxf(10)
            if checked:
                p.setFont(theme.font(12, 800))
                p.setPen(qc("ACC"))
                p.drawText(QRectF(x, r.y(), pxf(18), r.height()), int(Qt.AlignmentFlag.AlignVCenter), "✓")
            x += pxf(18) + pxf(8)
            f = theme.font(13, 600)
            p.setFont(f)
            p.setPen(qc("INK"))
            kw = text_width(key, theme.font(11, 600)) if key else 0
            p.drawText(QRectF(x, r.y(), r.right() - x - pxf(10) - kw, r.height()), int(Qt.AlignmentFlag.AlignVCenter),
                       label)
            if key:
                p.setFont(theme.font(11, 600))
                p.setPen(qc("MUTE"))
                p.drawText(QRectF(r.right() - pxf(10) - kw - 1, r.y(), kw + 2, r.height()),
                           int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight), key)
        elif look == "checks":
            x = r.x() + pxf(10)
            s = pxf(18)
            box = QRectF(x, r.center().y() - s / 2, s, s)
            bw = pxf(2)
            p.setPen(QPen(qc("ACC" if checked else "GROOVE"), bw))
            p.setBrush(qc("ACC") if checked else Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(box.adjusted(bw / 2, bw / 2, -bw / 2, -bw / 2), pxf(5) - bw / 2, pxf(5) - bw / 2)
            if checked:
                p.setFont(theme.font(11, 800))
                p.setPen(qc("ACC_INK"))
                p.drawText(box, int(Qt.AlignmentFlag.AlignCenter), "✓")
            p.setFont(theme.font(14, 600))
            p.setPen(qc("INK"))
            p.drawText(QRectF(x + s + pxf(10), r.y(), r.right() - x - s - pxf(20), r.height()),
                       int(Qt.AlignmentFlag.AlignVCenter), label)
        else:
            first = menu.actions() and opt.text == menu.actions()[0].text() and menu.bold_first
            f = theme.font(14, 700 if first else 500)
            p.setFont(f)
            p.setPen(qc("INK"))
            kw = text_width(key, theme.font(11, 600)) if key else 0
            p.drawText(QRectF(r.x() + pxf(12), r.y(), r.width() - pxf(24) - kw, r.height()),
                       int(Qt.AlignmentFlag.AlignVCenter), label)
            if key:
                p.setFont(theme.font(11, 600))
                p.setPen(qc("MUTE"))
                p.drawText(QRectF(r.right() - pxf(12) - kw - 1, r.y(), kw + 2, r.height()),
                           int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight), key)
        p.restore()


_menu_style: _MenuStyle | None = None


def menu_style() -> _MenuStyle:
    global _menu_style
    if _menu_style is None:
        _menu_style = _MenuStyle("Fusion")
    return _menu_style


class PopupMenu(QMenu):
    """QMenu (keyboard navigation, mnemonics, accessibility) drawn like the mock-up: --paper,
    rounded 14-16, 6-8 px padding, soft shadow. `look` = "bar" | "context" | "checks"."""

    def __init__(self, look: str = "bar", parent=None, min_width: float = 0, width: float = 0,
                 bold_first: bool = False):
        super().__init__(parent)
        self.look = look
        self.bold_first = bold_first
        self.radius = 14 if look == "bar" else 16
        self.pad = 8 if look == "checks" else 6
        self.shadow_m = 36                          # transparent margin for the shadow
        self.setWindowFlags(self.windowFlags() | Qt.WindowType.FramelessWindowHint
                            | Qt.WindowType.NoDropShadowWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setStyle(menu_style())
        self._inset_l = self._inset_t = None          # shadow room left / above the panel (None: full margin)
        self._apply_margins()
        self.setToolTipsVisible(True)
        self._min_w, self._w = min_width, width
        self.setFont(theme.font(13, 600))

    def sizeHint(self):
        s = super().sizeHint()
        m = self.contentsMargins()
        inner = s.width() - m.left() - m.right()
        if self._w:                                   # the mock-up's width; a longer item (a translation) widens it
            inner = max(inner, px(self._w) - 2 * px(self.pad)) if self.look == "context" else px(self._w) - 2 * px(self.pad)
        elif self._min_w:
            inner = max(inner, px(self._min_w) - 2 * px(self.pad))
        return QSize(inner + m.left() + m.right(), s.height())

    def mouseReleaseEvent(self, e):
        if self.look == "checks":                     # the Columns popover stays open while toggling
            a = self.actionAt(e.position().toPoint())
            if a is not None and a.isEnabled() and a.isCheckable():
                a.trigger()
                self.update()
                return
        super().mouseReleaseEvent(e)

    def _insets(self) -> tuple[int, int]:
        m = px(self.shadow_m)
        il = m if self._inset_l is None else self._inset_l
        it = (m - px(14)) if self._inset_t is None else self._inset_t
        return il, it

    def _apply_margins(self) -> None:
        m, p = px(self.shadow_m), px(self.pad)
        il, it = self._insets()
        self.setContentsMargins(il + p, it + p, m + p, m + px(14) + p)

    def panel_rect(self) -> QRectF:
        m = px(self.shadow_m)
        il, it = self._insets()
        return QRectF(self.rect()).adjusted(il, it, -m, -m - px(14))

    def popup_at(self, global_pos: QPoint) -> None:
        """Open with the panel's top-left at `global_pos` (shadow margin compensated). Next to the left /
        top edge of a screen the shadow room on that side is trimmed: the menu window's top-left must stay
        on the screen of `global_pos`, or Qt opens it on the neighbouring monitor (a maximized window's
        File menu showing up on the display to the left)."""
        from PySide6.QtGui import QGuiApplication

        m = px(self.shadow_m)
        scr = QGuiApplication.screenAt(global_pos) or self.screen()
        g = scr.availableGeometry() if scr is not None else None   # Qt keeps popups out of the taskbar strip
        il, it = m, m - px(14)
        if g is not None:
            il = max(0, min(il, global_pos.x() - g.left()))
            it = max(0, min(it, global_pos.y() - g.top()))
        self._inset_l, self._inset_t = il, it
        self._apply_margins()
        self.adjustSize()
        if scr is not None and self.windowHandle() is not None:
            self.windowHandle().setScreen(scr)
        self.popup(QPoint(global_pos.x() - il, global_pos.y() - it))

    def paintEvent(self, e):
        p = painter(self)
        r = self.panel_rect()
        rad = pxf(self.radius)
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
        p.fillRect(self.rect(), Qt.GlobalColor.transparent)
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
        spec = theme.SHADOW_MENU if self.look != "checks" else (12, 32, (30, 20, 10, 0.22))
        paint_shadow(p, r, rad, (pxf(spec[0]), pxf(spec[1]), spec[2]))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(qc("PAPER"))
        p.drawRoundedRect(r, rad, rad)
        p.end()
        super().paintEvent(e)


def add_action(menu: QMenu, text: str, slot=None, shortcut: str = "", key_text: str = "", checkable: bool = False,
               checked: bool = False, enabled: bool = True, tip: str = "", parent=None):
    """Menu item with the shortcut text the mock-up shows ("Ctrl 1"), independent of Qt's
    QKeySequence rendering. `shortcut` (a QKeySequence string) makes it live."""
    from PySide6.QtGui import QAction

    a = QAction(text + (("\t" + key_text) if key_text else ""), parent or menu)
    if shortcut:
        a.setShortcut(QKeySequence(shortcut))
        a.setShortcutVisibleInContextMenu(False)
    if checkable:
        a.setCheckable(True)
        a.setChecked(checked)
    a.setEnabled(enabled)
    if tip:
        a.setToolTip(tip)
        a.setStatusTip(tip)
    if slot is not None:
        a.triggered.connect(slot)
    menu.addAction(a)
    return a



# ---- form controls (Edit properties) -------------------------------------------------------------------------
class CheckBox(_Button):
    """18 px box (radius 5, 2 px --groove border; on = --acc fill with an --accInk ✓) + 14/600 label."""

    def __init__(self, text: str, parent=None):
        super().__init__(parent)
        self.setText(text)
        self.setCheckable(True)
        self.setFixedHeight(px(26))
        self.setAccessibleName(text)

    def sizeHint(self):
        return QSize(int(pxf(18) + pxf(10) + text_width(self.text(), theme.font(14, 600))) + 2, px(26))

    def paintEvent(self, e):
        p = painter(self)
        s, bw = pxf(18), pxf(2)
        box = QRectF(0, (self.height() - s) / 2, s, s)
        on = self.isChecked()
        p.setPen(QPen(qc("ACC" if on else "GROOVE"), bw))
        p.setBrush(qc("ACC") if on else Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(box.adjusted(bw / 2, bw / 2, -bw / 2, -bw / 2), pxf(5) - bw / 2, pxf(5) - bw / 2)
        if on:
            p.setFont(theme.font(11, 800))
            p.setPen(qc("ACC_INK"))
            p.drawText(box, int(Qt.AlignmentFlag.AlignCenter), "✓")
        p.setFont(theme.font(14, 600))
        p.setPen(qc("INK"))
        p.drawText(QRectF(s + pxf(10), 0, self.width() - s - pxf(10), self.height()),
                   int(Qt.AlignmentFlag.AlignVCenter), self.text())
        if self.hasFocus() and self._kbd_focus:
            path = QPainterPath()
            path.addRoundedRect(box.adjusted(-pxf(2), -pxf(2), pxf(2), pxf(2)), pxf(6), pxf(6))
            self._focus_ring(p, path)


class ChoiceChip(PillButton):
    """Source chip (32 px, 13/700): selected = --ink with --paper text, else --raised."""

    def __init__(self, text: str, parent=None):
        super().__init__(text, 32, (14, 14), "RAISED", "INK", hover=None, size=13, weight=700, parent=parent)
        self.setCheckable(True)
        self.toggled.connect(self._sync)

    def _sync(self, on: bool) -> None:
        self.bg, self.fg = ("INK", "PAPER") if on else ("RAISED", "INK")
        self.update()


class _FieldEdit(QLineEdit):
    """A QLineEdit that shows the START of a long value: Qt leaves the cursor at the end after setText, so a
    long title in a narrow field showed only its tail ("・ステップ (feat. …)"). While the user is typing in it
    (focused) nothing is moved."""

    def setText(self, text):
        super().setText(text)
        if not self.hasFocus():
            self.setCursorPosition(0)


def field(text: str = "") -> QLineEdit:
    """Edit properties input: height 40, --raised, radius 12, 14/600, 2 px --acc ring on focus
    (QSS `QLineEdit#field`, see theme.build_stylesheet)."""
    e = _FieldEdit()
    e.setText(text)
    e.setObjectName("field")
    e.setFont(theme.font(14, 600))
    e.setFixedHeight(px(40))
    e.setMinimumWidth(0)
    e.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
    return e


class NoteField(QPlainTextEdit):
    """Edit properties' Comment (U-9): a few lines, styled like `field` (QSS `QPlainTextEdit#field`), with the
    QLineEdit calls the dialog uses (text / setText / setPlaceholderText / returnPressed). Enter makes a new line
    (a comment may have several); Ctrl+Enter is "Save", like Enter in the other fields. Tab moves on, it does not
    type a tab."""

    returnPressed = Signal()

    def __init__(self, text: str = "", lines: int = 3, parent=None):
        super().__init__(parent)
        self.setObjectName("field")
        self.setFont(theme.font(14, 600))
        self.setTabChangesFocus(True)
        self.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
        self.setPlainText(text)
        fm = QFontMetricsF(self.font())
        # padding 6 + border 2 on each side, and the document's own margin (4 by default) above and below
        self.setFixedHeight(int(fm.lineSpacing() * lines + 2 * self.document().documentMargin() + px(18)))
        self.setMinimumWidth(0)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def text(self) -> str:
        return self.toPlainText()

    def setText(self, text: str) -> None:
        self.setPlainText(text or "")

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and e.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self.returnPressed.emit()
            e.accept()
            return
        super().keyPressEvent(e)


class DropHint(QWidget):
    """Shown while music is dragged over the window (P2 import): the overlay's veil, a 2 px --acc
    frame inset 16 (radius 24, like the tiles) and a --paper pill "Drop to import" in the middle.
    Transparent for the mouse, so the window keeps receiving the drag."""

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAccessibleName(tr("Drop to import"))

    def paintEvent(self, e):
        from .i18n import tr

        p = painter(self)
        p.fillRect(self.rect(), QColor(20, 19, 18, int(0.22 * 255)))
        w = pxf(2)
        r = QRectF(self.rect()).adjusted(pxf(16) + w / 2, pxf(16) + w / 2, -pxf(16) - w / 2, -pxf(16) - w / 2)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(qc("ACC"), w))
        p.drawRoundedRect(r, pxf(24), pxf(24))
        f1, f2 = theme.font(18, 800), theme.font(13, 500)
        t1 = tr("Drop to import")
        t2 = tr("Folders, music files or an iTunes library XML.")
        wdt = max(text_width(t1, f1), text_width(t2, f2)) + pxf(56)
        h = QFontMetricsF(f1).height() + QFontMetricsF(f2).height() + pxf(36)
        box = QRectF((self.width() - wdt) / 2, (self.height() - h) / 2, wdt, h)
        paint_shadow(p, box, pxf(28), (pxf(12), pxf(32), (30, 20, 10, 0.25)))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(qc("PAPER"))
        p.drawRoundedRect(box, pxf(28), pxf(28))
        p.setFont(f1)
        p.setPen(qc("INK"))
        y = box.y() + pxf(18)
        h1 = QFontMetricsF(f1).height()
        p.drawText(QRectF(box.x(), y, box.width(), h1), int(Qt.AlignmentFlag.AlignCenter), t1)
        p.setFont(f2)
        p.setPen(qc("MUTE"))
        p.drawText(QRectF(box.x(), y + h1, box.width(), QFontMetricsF(f2).height()), int(Qt.AlignmentFlag.AlignCenter), t2)


def relayout_overlay(panel: QWidget) -> None:
    """A panel whose content changed size: let the Overlay holding it place it again."""
    w = panel.parentWidget()
    while w is not None and not isinstance(w, Overlay):
        w = w.parentWidget()
    if w is not None:
        w._place()
        w.update()


class FitScroll(QScrollArea):
    """A panel's scrolling middle: its size hint is the content's own size, so the panel keeps its natural height,
    and when the window is too short the panel shrinks around the pinned head / foot while this part scrolls.
    The content never goes below its natural height (it scrolls instead of squeezing its rows)."""

    def __init__(self, body: QWidget, content_width: int = 0, min_h: int = 120, parent=None):
        super().__init__(parent)
        self.body = body
        self.content_width = content_width          # 0: the body's own width hint
        self.min_h = min_h
        self.setObjectName("bare")
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.viewport().setAutoFillBackground(False)
        body.setAutoFillBackground(False)
        self.setWidget(body)
        body.setAutoFillBackground(False)
        body.installEventFilter(self)

    def eventFilter(self, obj, e):
        if obj is self.body and e.type() == QEvent.Type.LayoutRequest:
            self.body.setMinimumHeight(0)          # content came or went: measure it again
            QTimer.singleShot(0, self._refit)
        return False

    def _refit(self) -> None:
        try:
            self._sync()
            self.updateGeometry()
            relayout_overlay(self)
        except RuntimeError:
            pass

    def _body_height(self, w: int) -> int:
        lay = self.body.layout()
        if lay is None:
            return self.body.sizeHint().height()
        return max(lay.heightForWidth(w) if lay.hasHeightForWidth() else 0, lay.sizeHint().height())

    def _sync(self) -> None:
        vp = self.viewport()
        w = vp.width() or self.content_width or self.body.sizeHint().width()
        self.body.setMinimumHeight(self._body_height(max(1, w)))      # the viewport is already net of the bar

    def sizeHint(self):
        w = self.content_width or self.body.sizeHint().width()
        self.body.setMinimumHeight(0)
        h = self._body_height(max(1, w))
        self.body.setMinimumHeight(h)
        return QSize(w, h)

    def minimumSizeHint(self):
        return QSize(0, px(self.min_h))

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._sync()


class Overlay(QWidget):
    """Window-modal layer (docs/UI_U0_PLAN.md D3): covers the whole window with the mock-up's
    veil rgba(20,19,18,0.38), centres a --paper panel (radius 28, shadow 0 30 80 rgba(20,15,10,.35))
    and keeps Tab inside it. Esc or a click on the veil = `cancelled`.

    The panel sits in a scroll area: when the window is shorter than the panel's own minimum height,
    the panel keeps that height and scrolls - it is never squeezed so its rows run into each other."""

    cancelled = Signal()

    def __init__(self, parent: QWidget, panel: QWidget, name: str, radius: float = 28, bg: str = "PAPER",
                 modal_close: bool = True):
        super().__init__(parent)
        self.panel = panel
        self.radius = radius
        self.bg = bg
        self.modal_close = modal_close            # False: Esc / a click on the veil do nothing (export running)
        sc = self._scroll = QScrollArea(self)
        sc.setObjectName("bare")
        sc.setFrameShape(QFrame.Shape.NoFrame)
        sc.setWidgetResizable(False)
        sc.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        sc.setAutoFillBackground(False)
        sc.viewport().setAutoFillBackground(False)
        sc.setWidget(panel)
        panel.setAutoFillBackground(False)        # setWidget turns it on: a square fill over the rounded panel
        self.setAttribute(Qt.WidgetAttribute.WA_NoMousePropagation)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName(name)
        self.setGeometry(parent.rect())
        parent.installEventFilter(self)
        panel.show()
        self._place()

    def eventFilter(self, obj, e):
        if obj is self.parentWidget() and e.type() == QEvent.Type.Resize:
            self.setGeometry(obj.rect())
        return False

    def set_panel(self, panel: QWidget) -> None:
        """Swap the panel (e.g. the edit form -> its confirmation)."""
        if self.panel is not None and self.panel is not panel:
            old = self._scroll.takeWidget()
            if old is not None:
                old.setParent(self)               # kept (the edit form comes back after its confirmation)
                old.hide()
        self.panel = panel
        self._scroll.setWidget(panel)
        panel.setAutoFillBackground(False)
        panel.show()
        self._place()
        self.update()

    def panel_rect(self) -> QRect:
        """Where the panel shows (overlay coordinates)."""
        return self._scroll.geometry()

    def _place(self) -> None:
        p, sc = self.panel, self._scroll
        p.adjustSize()
        hint = p.sizeHint()
        avail_h, avail_w = self.height() - px(32), self.width() - px(32)
        w = min(hint.width(), avail_w)
        if p.minimumWidth() == p.maximumWidth():
            w = p.width()
        lay = p.layout()
        min_h = max(p.minimumHeight(), lay.minimumSize().height() if lay is not None else 0)
        ph = max(min(hint.height(), avail_h), min_h)
        vis = max(1, min(ph, avail_h))
        scrolls = ph > vis
        sc.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded if scrolls
                                      else Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        sb = sc.verticalScrollBar().sizeHint().width() if scrolls else 0
        sc.setGeometry(int((self.width() - w) / 2), int((self.height() - vis) / 2), w, vis)
        p.resize(w - sb, ph)

    def resizeEvent(self, e):
        self._place()

    def paintEvent(self, e):
        p = painter(self)
        p.fillRect(self.rect(), QColor(20, 19, 18, int(0.38 * 255)))
        r = QRectF(self.panel_rect())
        paint_shadow(p, r, pxf(self.radius), (pxf(30), pxf(80), (20, 15, 10, 0.35)))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(qc(self.bg))
        p.drawRoundedRect(r, pxf(self.radius), pxf(self.radius))

    def mousePressEvent(self, e):
        if not self.panel_rect().contains(e.position().toPoint()) and self.modal_close:
            self.cancelled.emit()

    def keyPressEvent(self, e):
        if e.key() == Qt.Key.Key_Escape:
            if self.modal_close:
                self.cancelled.emit()
            return
        super().keyPressEvent(e)

    def focus_chain(self) -> list[QWidget]:
        out = []
        for w in self.panel.findChildren(QWidget):
            if (w.isVisibleTo(self.panel) and w.isEnabled()
                    and w.focusPolicy() & Qt.FocusPolicy.TabFocus == Qt.FocusPolicy.TabFocus):
                out.append(w)
        return out

    def focusNextPrevChild(self, nxt: bool) -> bool:
        chain = self.focus_chain()
        if not chain:
            return True
        from PySide6.QtWidgets import QApplication

        cur = QApplication.focusWidget()
        i = chain.index(cur) if cur in chain else -1
        target = chain[(i + (1 if nxt else -1)) % len(chain)]
        target.setFocus(Qt.FocusReason.TabFocusReason if nxt else Qt.FocusReason.BacktabFocusReason)
        return True
