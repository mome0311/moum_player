"""Splash (README "Splash", 560 x 340): frameless and translucent, so radius 24 and the shadow
(0 30px 80px rgba(60,50,40,.22)) are drawn by the app.

The panel is the delivered artwork (ui/assets/splash_art.png / @2x, the "artwork" layer of
_design/splash/splash_dark.svg: dark background, mark, "moum player" wordmark, decoration), the same in both
themes. The "live" layer is drawn here with the DARK palette whatever the current theme is: a 5 px bar
(y 241, x 40-520), the current step 13/600 (baseline 270) with the % on the right, and the moum deck DB state
(7 px dot + 11/700 caps, baseline 307) with the version.

The steps follow the real start-up (main.py / MainWindow(startup=...)): Opening library (settings and
player.db) → Reading moum deck database → Checking N files (the player's edits applied and the library
cache built: decision D11) → Loading artwork (covers of the first screen, at most ~1 s) → Ready."""
from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QFontMetricsF, QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import QApplication, QWidget

from .. import __version__
from ..library import models as lm
from . import icons
from .i18n import tr
from .shadow import paint_shadow
from . import theme
from .theme import DARK, px, pxf, qc
from .widgets import Dot, ProgressBar, Text, painter

M = 56                                         # margin for the shadow (mock-up px)
SHADOW = (30, 80, (60, 50, 40, 0.22))
W, H = 560, 340
ART_BG = DARK["GROUND"]
# DB state -> (text, dot colour); colours are the DARK palette (the splash is dark in both themes)
DB_TEXT = {None: ("MOUM DECK DB · LOOKING…", DARK["GROOVE"]), lm.OK: ("MOUM DECK DB · CONNECTED", DARK["ACC"]),
           lm.MISSING: ("MOUM DECK DB · NOT FOUND", DARK["WARN"]),
           lm.LOCKED: ("MOUM DECK DB · LOCKED", DARK["LOCKED"])}
DB_ERROR = ("MOUM DECK DB · ERROR", DARK["WARN"])
# the live layer's geometry in the delivered SVG (mock-up px, panel coordinates)
BAR_Y, BAR_H, X0, X1 = 241, 5, 40, 520
STEP_BASE, FOOT_BASE = 270, 307


_art_cache: dict = {}


def _art_pixmap(scale: float) -> QPixmap | None:
    """The panel artwork for `scale` (device pixel ratio x display size): the @2x file above 1.0, cached;
    None if missing."""
    name = "splash_art@2x.png" if scale > 1.0 else "splash_art.png"
    path = icons.ASSETS / name
    if not path.is_file():
        path = icons.ASSETS / "splash_art.png"
    if path not in _art_cache:
        pm = QPixmap(str(path)) if path.is_file() else QPixmap()
        _art_cache[path] = None if pm.isNull() else pm
    return _art_cache[path]


class Splash(QWidget):
    def __init__(self):
        super().__init__(None, Qt.WindowType.SplashScreen | Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setWindowIcon(icons.app_icon())
        self.setWindowTitle(tr("moum player"))
        self.setAccessibleName(tr("moum player is starting"))
        m = px(M)
        self.setFixedSize(px(W) + 2 * m, px(H) + 2 * m)
        self.bar = ProgressBar(BAR_H, DARK["INK"], self, track=DARK["WELL"])
        self.step_label = Text(tr("Opening library…"), 13, 600, DARK["INK"], parent=self)
        self.pct_label = Text("0%", 13, 600, DARK["MUTE"], Qt.AlignmentFlag.AlignRight, tnum=True, parent=self)
        self.db_dot = Dot(7, DB_TEXT[None][1], parent=self)
        self.db_label = Text(tr(DB_TEXT[None][0]), 11, 700, DARK["MUTE"], spacing_em=0.06, parent=self)
        self.ver_label = Text(f"v{__version__}", 11, 700, DARK["MUTE"], Qt.AlignmentFlag.AlignRight,
                              spacing_em=0.06, parent=self)
        self.frac = 0.0
        self.text = ""
        self._place()

    def _place(self) -> None:
        """Put the live widgets where the delivered SVG has them (baselines, not boxes)."""
        m = px(M)

        def put(w: Text, x: float, base: float, width: float) -> None:
            fm = QFontMetricsF(w.font())
            h = int(round(fm.height()))
            w.setGeometry(m + px(x), m + int(round(pxf(base) - fm.ascent())), px(width), h)

        self.bar.setGeometry(m + px(X0), m + px(BAR_Y), px(X1 - X0), px(BAR_H))
        put(self.step_label, X0, STEP_BASE, 380)
        put(self.pct_label, X1 - 80, STEP_BASE, 80)
        put(self.db_label, 55, FOOT_BASE, 330)
        put(self.ver_label, X1 - 100, FOOT_BASE, 100)
        d = px(7)
        self.db_dot.move(m + int(round(pxf(43.5) - d / 2)), m + int(round(pxf(303) - d / 2)))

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
            label, dot = DB_TEXT.get(db_state, DB_ERROR)
            self.db_label.setText(tr(label))
            self.db_dot.token = dot
            self.db_dot.update()
        if self.isVisible():
            self.repaint()
            QApplication.processEvents()

    def finish(self) -> None:
        self.close()
        self.deleteLater()

    def save_cache(self) -> None:
        """Keep a picture of this splash for the next start (CachedSplash), unless the one kept already
        matches. Called once it is drawn; never a reason not to start."""
        try:
            key = _cache_key(self.devicePixelRatioF())
            img, meta = _cache_files()
            if img.is_file() and meta.is_file() and json.loads(meta.read_text(encoding="utf-8")) == key:
                return
            pm = self.grab()
            img.parent.mkdir(parents=True, exist_ok=True)
            if pm.save(str(img), "PNG"):
                meta.write_text(json.dumps(key), encoding="utf-8")
        except Exception:  # noqa: BLE001
            pass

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
        art = _art_pixmap(self.devicePixelRatioF() * theme.zoom())
        if art is None:                                   # asset missing: the plain dark panel
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(qc(ART_BG))
            p.drawRoundedRect(r, rad, rad)
            return
        clip = QPainterPath()
        clip.addRoundedRect(r, rad, rad)
        p.setClipPath(clip)
        p.drawPixmap(r, art, QRectF(art.rect()))


# ---- the splash before any text can be drawn -------------------------------------------------------------------
# Drawing the splash's text needs Qt's list of installed fonts, which takes seconds on a PC with thousands of
# fonts (ui/theme.py, warm_fonts_async). Until then a picture of the splash kept from the last start is shown,
# so the app answers at once; the real splash replaces it as soon as it can be drawn.
CACHE_ART = 2                                          # bump when the splash artwork changes


def _cache_files() -> tuple[Path, Path]:
    from .. import paths

    d = paths.app_data_dir()
    return d / "splash_cache.png", d / "splash_cache.json"


def _cache_key(dpr: float) -> dict:
    from . import theme

    # the splash is dark in both themes, so the theme is not part of the key
    from .i18n import language

    # the kept picture has the start-up text in it: one per language
    return {"version": __version__, "art": CACHE_ART, "zoom": theme.zoom_pct(), "dpr": round(dpr, 3),
            "lang": language()}


class CachedSplash(QWidget):
    """A frameless window showing the kept splash picture (no text drawing, so no fonts needed)."""

    def __init__(self, pm: QPixmap):
        super().__init__(None, Qt.WindowType.SplashScreen | Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setWindowTitle(tr("moum player"))
        self.setAccessibleName(tr("moum player is starting"))
        self.pm = pm
        d = pm.devicePixelRatio() or 1.0
        self.setFixedSize(int(round(pm.width() / d)), int(round(pm.height() / d)))

    @classmethod
    def show_if_kept(cls) -> "CachedSplash | None":
        """Show the kept picture when it was made for this display size / screen scale."""
        try:
            img, meta = _cache_files()
            if not (img.is_file() and meta.is_file()):
                return None
            scr = QApplication.primaryScreen()
            dpr = scr.devicePixelRatio() if scr is not None else 1.0
            if json.loads(meta.read_text(encoding="utf-8")) != _cache_key(dpr):
                return None
            pm = QPixmap(str(img))
            if pm.isNull():
                return None
            pm.setDevicePixelRatio(dpr)
            w = cls(pm)
            if scr is not None:
                g = scr.availableGeometry()
                w.move(g.center().x() - w.width() // 2, g.center().y() - w.height() // 2)
            w.show()
            w.repaint()
            QApplication.processEvents()
            return w
        except Exception:  # noqa: BLE001 - only a nicer start
            return None

    def paintEvent(self, e):
        p = QPainter(self)
        p.drawPixmap(0, 0, self.pm)
        p.end()
