"""Splash (README "Splash", S1 desktop 560 x 340): frameless and translucent, so radius 24 and the shadow
(0 30px 80px rgba(60,50,40,.22)) are drawn as in the mock-up.

--ground, padding 36/40/32: a 76 px teal disc (26 px --ground dot) + the two-line 52 px "moum / player";
at the foot a 5 px bar (--well / --ink), the current step 13/600 with the % on the right, and the moum
deck DB state (7 px dot + 11/700 caps) with the version.

The steps follow the real start-up (main.py / MainWindow(startup=...)): Opening library (settings and
player.db) → Reading moum deck database → Checking N files (the player's edits applied and the library
cache built: decision D11) → Loading artwork (covers of the first screen, at most ~1 s) → Ready."""
from __future__ import annotations

from PySide6.QtCore import QRectF, Qt
from PySide6.QtWidgets import QApplication, QHBoxLayout, QVBoxLayout, QWidget

from .. import __version__
from ..library import models as lm
from . import icons
from .shadow import paint_shadow
from .theme import px, pxf, qc
from .widgets import Dot, Heading, ProgressBar, Text, painter

M = 56                                         # margin for the shadow (mock-up px)
SHADOW = (30, 80, (60, 50, 40, 0.22))
DB_TEXT = {None: ("MOUM DECK DB · LOOKING…", "GROOVE"), lm.OK: ("MOUM DECK DB · CONNECTED", "ACC"),
           lm.MISSING: ("MOUM DECK DB · NOT FOUND", "WARN"), lm.LOCKED: ("MOUM DECK DB · LOCKED", "LOCKED")}


class Splash(QWidget):
    def __init__(self):
        super().__init__(None, Qt.WindowType.SplashScreen | Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setWindowIcon(icons.app_icon())
        self.setWindowTitle("moum player")
        self.setAccessibleName("moum player is starting")
        m = px(M)
        self.setFixedSize(px(560) + 2 * m, px(340) + 2 * m)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(m + px(40), m + px(36), m + px(40), m + px(32))
        lay.setSpacing(0)
        logo = QHBoxLayout()
        logo.setSpacing(px(22))
        logo.addWidget(Dot(76, "ACC", 26, "GROUND"))
        logo.addWidget(Heading("moum", "player", 52, 0.98, -0.035), 1)
        lay.addLayout(logo)
        lay.addStretch(1)
        self.bar = ProgressBar(5, "INK")
        lay.addWidget(self.bar)
        lay.addSpacing(px(10))
        row = QHBoxLayout()
        row.setSpacing(px(12))
        self.step_label = Text("Opening library…", 13, 600, "INK")
        self.pct_label = Text("0%", 13, 600, "MUTE", Qt.AlignmentFlag.AlignRight, tnum=True)
        row.addWidget(self.step_label, 1)
        row.addWidget(self.pct_label)
        lay.addLayout(row)
        lay.addSpacing(px(22))
        foot = QHBoxLayout()
        foot.setSpacing(px(8))
        self.db_dot = Dot(7, "GROOVE")
        self.db_label = Text(DB_TEXT[None][0], 11, 700, "MUTE", spacing_em=0.06)
        foot.addWidget(self.db_dot, 0, Qt.AlignmentFlag.AlignVCenter)
        foot.addWidget(self.db_label, 1)
        foot.addWidget(Text(f"v{__version__}", 11, 700, "MUTE", spacing_em=0.06))
        lay.addLayout(foot)
        self.frac = 0.0
        self.text = ""

    def center_on_screen(self) -> None:
        scr = self.screen() or QApplication.primaryScreen()
        if scr is not None:
            g = scr.availableGeometry()
            self.move(g.center().x() - self.width() // 2, g.center().y() - self.height() // 2)

    def step(self, text: str, frac: float, db_state=None) -> None:
        """Show a start-up step. `db_state`: lm.OK / MISSING / LOCKED / other (error), or None = unchanged."""
        self.text = text
        self.frac = max(self.frac, min(1.0, frac))
        self.step_label.setText(text + ("…" if self.frac < 1.0 else ""))
        self.pct_label.setText(f"{round(self.frac * 100)}%")
        self.bar.set_frac(self.frac)
        self.setAccessibleDescription(f"{text}, {round(self.frac * 100)}%")
        if db_state is not None:
            label, dot = DB_TEXT.get(db_state, ("MOUM DECK DB · ERROR", "WARN"))
            self.db_label.setText(label)
            self.db_dot.token = dot
            self.db_dot.update()
        if self.isVisible():
            self.repaint()
            QApplication.processEvents()

    def finish(self) -> None:
        self.close()
        self.deleteLater()

    def panel_image(self):
        pm = self.grab()
        d = pm.devicePixelRatio()
        m = px(M)
        out = pm.copy(int(m * d), int(m * d), int((self.width() - 2 * m) * d), int((self.height() - 2 * m) * d))
        out.setDevicePixelRatio(d)
        return out

    def paintEvent(self, e):
        p = painter(self)
        m = px(M)
        r = QRectF(self.rect()).adjusted(m, m, -m, -m)
        rad = pxf(24)
        paint_shadow(p, r, rad, (pxf(SHADOW[0]), pxf(SHADOW[1]), SHADOW[2]))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(qc("GROUND"))
        p.drawRoundedRect(r, rad, rad)
