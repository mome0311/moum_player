"""Mini player (README "ミニプレイヤー"): its own top-level window, frameless and translucent so the
mock-up's radius 20 and shadow (0 24px 60px rgba(40,30,20,.28)) are drawn as designed (decision D1: C).

440 wide, --tile, padding 10/14/16, gap 10:
  title row 24 px   logo mark 14 · "moum player" 12/700 --mute · pin (on = --acc) · ⤢ full player · ×
  grid 112 | 1fr    cover 112 (radius 16) / two-line 18 px heading, seek (groove 4, knob 12), elapsed /
                    −remaining 11 px, Shuffle 32 / Prev 36 / Play 44 (--acc) / Next 36 / Repeat 32, volume 64

It only shows state and emits signals; MainWindow drives it (same engine, same state). Drag it by its
title row. Sizes go through theme.px(), so the display size applies (MainWindow rebuilds it)."""
from __future__ import annotations

from PySide6.QtCore import QPoint, QRectF, Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QVBoxLayout, QWidget

from . import icons
from .i18n import tr
from .shadow import paint_shadow
from .shell import ArtView
from .theme import px, pxf, qc
from .widgets import Dot, Heading, IconButton, LogoMark, Slider, Text, painter

SHADOW = (24, 60, (40, 30, 20, 0.28))
# Transparent margins around the panel for the shadow (mock-up px). The shadow reaches `blur` beyond the panel on
# every side and is moved down by its y offset, so it needs blur - y above, blur at the sides and blur + y below; a
# single 44 px margin cut it off at the sides and the bottom.
M_TOP = SHADOW[1] - SHADOW[0]
M_SIDE = SHADOW[1]
M_BOTTOM = SHADOW[1] + SHADOW[0]
M = M_SIDE                 # kept for callers that only need the side margin


class _TitleRow(QWidget):
    def __init__(self, owner: "MiniPlayer"):
        super().__init__()
        self.owner = owner
        self.setFixedHeight(px(26))           # as tall as its 26 px buttons (they were cut by 2 px)

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            h = self.window().windowHandle()
            if h is not None and not h.startSystemMove():
                self.owner._drag = e.globalPosition().toPoint() - self.window().pos()

    def mouseMoveEvent(self, e):
        d = self.owner._drag
        if d is not None:
            self.window().move(e.globalPosition().toPoint() - d)

    def mouseReleaseEvent(self, e):
        self.owner._drag = None


class MiniPlayer(QWidget):
    expand_clicked = Signal()
    close_clicked = Signal()
    pin_toggled = Signal(bool)
    moved = Signal(QPoint)

    def __init__(self, pinned: bool = True, parent=None):
        super().__init__(parent, Qt.WindowType.Window | Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setWindowTitle(tr("moum player"))
        self.setWindowIcon(icons.app_icon())
        self.setAccessibleName(tr("moum player mini player"))
        self.pinned = bool(pinned)
        if self.pinned:
            self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)
        self._drag = None
        ms, mt, mb = px(M_SIDE), px(M_TOP), px(M_BOTTOM)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(ms + px(14), mt + px(10), ms + px(14), mb + px(16))
        outer.setSpacing(px(10))

        self.title_row = _TitleRow(self)
        tl = QHBoxLayout(self.title_row)
        tl.setContentsMargins(0, 0, 0, 0)
        tl.setSpacing(px(8))
        self.logo = LogoMark(14)
        tl.addWidget(self.logo)
        tl.addWidget(Text(tr("moum player"), 12, 700, "MUTE"))
        tl.addStretch(1)
        self.pin_btn = IconButton("pin", icon_size=14, square=(26, 26, 8), tooltip=tr("Keep on top"))
        self.pin_btn.setCheckable(True)
        self.pin_btn.setChecked(self.pinned)
        self.pin_btn.setAccessibleName(tr("Keep on top"))
        self.pin_btn.toggled.connect(self._pin)
        self.expand_btn = IconButton("expand", icon_size=14, square=(26, 26, 8), tooltip=tr("Full player (Ctrl M)"))
        self.expand_btn.setAccessibleName(tr("Full player"))
        self.close_btn = IconButton("close", icon_size=11, square=(26, 26, 8), tooltip=tr("Close"))
        self.close_btn.setAccessibleName(tr("Close mini player"))
        for b in (self.pin_btn, self.expand_btn, self.close_btn):
            tl.addWidget(b)
        self.expand_btn.clicked.connect(self.expand_clicked)
        self.close_btn.clicked.connect(self.close_clicked)
        outer.addWidget(self.title_row)

        grid = QHBoxLayout()
        grid.setSpacing(px(16))
        self.art = ArtView(112, 16, 20, corner=True, pad=10)
        grid.addWidget(self.art, 0, Qt.AlignmentFlag.AlignVCenter)
        col = QVBoxLayout()
        col.setSpacing(px(10))
        self.heading = Heading(tr("Nothing playing"), "—", 18, 1.08, -0.015)
        col.addWidget(self.heading)
        seek = QVBoxLayout()
        seek.setSpacing(px(2))
        self.seek_slider = Slider(4, 12, "TILE", height=16, inset=9)
        self.seek_slider.setRange(0, 1000)
        self.seek_slider.setAccessibleName(tr("Seek"))
        seek.addWidget(self.seek_slider)
        times = QHBoxLayout()
        self.pos_label = Text("0:00", 11, 600, "MUTE", tnum=True)
        self.dur_label = Text("0:00", 11, 600, "MUTE", Qt.AlignmentFlag.AlignRight, tnum=True)
        times.addWidget(self.pos_label)
        times.addStretch(1)
        times.addWidget(self.dur_label)
        seek.addLayout(times)
        col.addLayout(seek)
        ctl = QHBoxLayout()
        ctl.setSpacing(px(6))
        self.shuffle_btn = IconButton("shuffle", 32, 15, "toggle_acc", tr("Shuffle"))
        self.prev_btn = IconButton("prev", 36, 17, "plain", tr("Previous"))
        self.play_btn = IconButton("play", 44, 18, "acc", tr("Play / Pause (Space)"))
        self.next_btn = IconButton("next", 36, 17, "plain", tr("Next"))
        self.repeat_btn = IconButton("repeat", 32, 15, "toggle_acc", tr("Repeat"))
        self.shuffle_btn.show_dot = self.repeat_btn.show_dot = False     # the mock-up's mini player: colour only
        for b, n in ((self.shuffle_btn, tr("Shuffle")), (self.prev_btn, tr("Previous")), (self.play_btn, tr("Play")),
                     (self.next_btn, tr("Next")), (self.repeat_btn, tr("Repeat"))):
            b.setAccessibleName(n)
            ctl.addWidget(b)
        ctl.addStretch(1)
        self.volume_slider = Slider(4, 12, "TILE", show_knob=False, height=16)
        self.volume_slider.setRange(0, 100)
        self.volume_slider.setFixedWidth(px(64))
        self.volume_slider.setToolTip(tr("Volume"))
        self.volume_slider.setAccessibleName(tr("Volume"))
        ctl.addWidget(self.volume_slider)
        col.addLayout(ctl)
        grid.addLayout(col, 1)
        outer.addLayout(grid)
        self.setFixedWidth(px(440) + 2 * ms)
        self.adjustSize()
        self.setFixedHeight(self.sizeHint().height())

    def panel_rect(self) -> QRectF:
        ms, mt, mb = px(M_SIDE), px(M_TOP), px(M_BOTTOM)
        return QRectF(self.rect()).adjusted(ms, mt, -ms, -mb)

    def _pin(self, on: bool) -> None:
        from ..platform.topmost import set_topmost

        self.pinned = bool(on)
        self.pin_btn.color = "ACC" if on else "INK"
        self.pin_btn.setToolTip(tr("Keep on top: on") if on else tr("Keep on top: off"))
        self.pin_btn.update()
        set_topmost(self, self.pinned)
        self.pin_toggled.emit(self.pinned)

    def showEvent(self, e):
        super().showEvent(e)
        self.pin_btn.color = "ACC" if self.pinned else "INK"
        from .. import win_taskbar

        win_taskbar.apply_to_window(self)               # own taskbar identity (jump list / relaunch)

    def set_now(self, info: dict | None) -> None:
        if info is None:
            self.heading.set_lines(tr("Nothing playing"), "—")
            self.art.set_art(None, None)
        else:
            self.heading.set_lines(info["title"], info["artist"] or " ")
            self.art.set_art(info["art_name"], info.get("art_path"))

    def moveEvent(self, e):
        super().moveEvent(e)
        self.moved.emit(self.pos())

    def paintEvent(self, e):
        p = painter(self)
        r = self.panel_rect()
        rad = pxf(20)
        paint_shadow(p, r, rad, (pxf(SHADOW[0]), pxf(SHADOW[1]), SHADOW[2]))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(qc("TILE"))
        p.drawRoundedRect(r, rad, rad)

    def panel_image(self):
        """The panel without its shadow margin (screenshots)."""
        pm = self.grab()
        d = pm.devicePixelRatio()
        r = self.panel_rect()
        out = pm.copy(int(r.x() * d), int(r.y() * d), int(r.width() * d), int(r.height() * d))
        out.setDevicePixelRatio(d)
        return out
