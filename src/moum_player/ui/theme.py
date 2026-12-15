"""Design tokens, display size (zoom) and fonts.

Colours are the final values of the mock-up README (`mock/.../design_handoff_moum_player/README.md`,
"Design Tokens"): the warm beige / warm charcoal surfaces of moum deck v4 plus moum player's own
teal accent (deliberately not deck's S2 orange or DDJ blue).

Display size: every size in the UI is written in the mock-up's px and passed through `px()`, which
multiplies by the display size (80-125 %). Qt's own high-DPI scaling (the OS scale, 125 % / 150 %)
comes on top of that, so the real size is  design px x display size x OS scale.

Font: Inter Tight (SIL OFL 1.1), bundled in ui/fonts/, with CJK fallbacks.
"""
from __future__ import annotations

import zlib
from pathlib import Path

FONT_DIR = Path(__file__).resolve().parent / "fonts"
FONT_FAMILY = "Inter Tight"

# CJK fallbacks per platform. A family that is NOT installed is expensive: Qt then scans every installed font
# for an alias (seconds on a PC with thousands of fonts), so on Windows only the installed ones are listed -
# found by their files, which costs nothing (asking Qt's font database would itself load every font).
_WIN_CJK = (("Yu Gothic UI", ("YuGothR.ttc", "YuGothM.ttc", "YuGothB.ttc")), ("Yu Gothic", ("YuGothR.ttc",)),
            ("Meiryo UI", ("meiryo.ttc",)), ("Meiryo", ("meiryo.ttc",)), ("MS Gothic", ("msgothic.ttc",)))
_MAC_CJK = ["Hiragino Sans", "Hiragino Kaku Gothic ProN"]
_OTHER_CJK = ["Noto Sans CJK JP", "Noto Sans JP"]


def _cjk_fallbacks() -> list[str]:
    import os
    import sys

    if sys.platform == "win32":
        dirs = [Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"]
        if os.environ.get("LOCALAPPDATA"):
            dirs.append(Path(os.environ["LOCALAPPDATA"]) / "Microsoft" / "Windows" / "Fonts")
        out = [fam for fam, files in _WIN_CJK if any((d / f).is_file() for d in dirs for f in files)]
        return out or ["Yu Gothic UI", "Meiryo UI"]
    if sys.platform == "darwin":
        return list(_MAC_CJK)
    return list(_OTHER_CJK)


CJK_FALLBACKS = _cjk_fallbacks()

# README "Colors". LOCKED is the same in both themes.
LIGHT = {
    "GROUND": "#d4ccc3", "TILE": "#c9c0b6", "RAISED": "#e3ddd5", "PAPER": "#f8f6f2",
    "WELL": "#b9afa4", "GROOVE": "#a3998e", "INK": "#141312", "MUTE": "#5d564e", "SOFT": "#857c72",
    "ACC": "#0b7f78", "ACC_INK": "#ffffff", "ACC_SOFT": "#cfe3df", "WARN": "#e8453c", "LOCKED": "#e0a400",
}
DARK = {
    "GROUND": "#161514", "TILE": "#22201e", "RAISED": "#2f2c29", "PAPER": "#1b1a18",
    "WELL": "#3b3733", "GROOVE": "#57514b", "INK": "#f1ede8", "MUTE": "#ada59c", "SOFT": "#7f786f",
    "ACC": "#3cc4b8", "ACC_INK": "#0b1413", "ACC_SOFT": "#1d3734", "WARN": "#ff6b5e", "LOCKED": "#e0a400",
}
PALETTES = {"light": LIGHT, "dark": DARK}
THEME_NAMES = ("light", "dark")
DEFAULT_THEME = "dark"            # a new install starts dark; settings.py keeps a light the person picked
# placeholder artwork colours (README "仮アート色"): one colour + the initials
ART_COLORS = ("#e9b949", "#9aa7b0", "#d9764a", "#6f7f73", "#b9a38c", "#3d4a5c", "#a8645a", "#7c8fa6")
# shadows (README "Radius / Shadow"): (y offset, blur, rgba)
SHADOW_MENU = (14, 36, (30, 20, 10, 0.25))
SHADOW_ART = (18, 40, (30, 20, 10, 0.25))
SHADOW_TOAST = (12, 32, (30, 20, 10, 0.25))

ZOOM_STEPS = (80, 90, 100, 110, 125)

_name = DEFAULT_THEME
_zoom = 1.0
STYLESHEET = ""
# current tokens as module attributes (theme.INK, theme.ACC ...), set by apply()
GROUND = TILE = RAISED = PAPER = WELL = GROOVE = INK = MUTE = SOFT = ""
ACC = ACC_INK = ACC_SOFT = WARN = LOCKED = ""
ACCENT = ON_ACCENT = ERROR = ""          # older names, kept as aliases


def current_name() -> str:
    return _name


def normalize(name) -> str:
    return name if name in PALETTES else DEFAULT_THEME


def is_dark() -> bool:
    return _name == "dark"


def apply(name: str) -> str:
    """Make `name` the live theme (tokens + stylesheet). Returns the normalised name."""
    global _name, ACCENT, ON_ACCENT, ERROR
    _name = normalize(name)
    globals().update(PALETTES[_name])
    ACCENT, ON_ACCENT, ERROR = ACC, ACC_INK, WARN
    _qcolors.clear()
    _rebuild()
    return _name


# ---- display size ----------------------------------------------------------------------------------
def normalize_zoom(pct) -> int:
    try:
        pct = int(pct)
    except (TypeError, ValueError):
        return 100
    return pct if pct in ZOOM_STEPS else 100


def zoom_pct() -> int:
    return int(round(_zoom * 100))


def zoom() -> float:
    return _zoom


def set_zoom(pct) -> int:
    global _zoom
    pct = normalize_zoom(pct)
    _zoom = pct / 100
    _rebuild()
    return pct


def step_zoom(pct: int, direction: int) -> int:
    """The next display size up (+1) / down (-1); 0 = 100 %."""
    if direction == 0:
        return 100
    i = ZOOM_STEPS.index(normalize_zoom(pct))
    return ZOOM_STEPS[max(0, min(len(ZOOM_STEPS) - 1, i + direction))]


def px(n: float) -> int:
    """A mock-up px value at the current display size (rounded, never 0 for a non-zero value)."""
    v = int(round(n * _zoom))
    return v if v or not n else (1 if n > 0 else -1)


def pxf(n: float) -> float:
    return n * _zoom


# ---- colours ----------------------------------------------------------------------------------------
_qcolors: dict = {}


def qc(token: str, alpha: float | None = None):
    """QColor of a token name ("INK") or a literal "#rrggbb". A copy: the cache must never be changed by a
    caller (a setAlphaF on a shared colour once made every accent in the app translucent)."""
    from PySide6.QtGui import QColor

    key = (token, alpha)
    c = _qcolors.get(key)
    if c is None:
        c = QColor(PALETTES[_name].get(token, token))
        if alpha is not None:
            c.setAlphaF(alpha)
        _qcolors[key] = c
    return QColor(c)


def art_color(name: str) -> str:
    """Stable placeholder colour for an album / artist / playlist name."""
    return ART_COLORS[zlib.crc32((name or "").casefold().encode("utf-8")) % len(ART_COLORS)]


def initials(name: str) -> str:
    """Up to two initials like the mock-up (`ini`): first letters of the words that start with a
    letter or digit. Names without such words (e.g. Japanese) use their first character."""
    words = [w for w in (name or "").split() if w[:1].isascii() and w[:1].isalnum()]
    if words:
        return "".join(w[0] for w in words[:2]).upper()
    s = (name or "").strip()
    return s[:1].upper()


# ---- fonts --------------------------------------------------------------------------------------------
_loaded: str | None = None


def load_fonts() -> str:
    global _loaded
    if _loaded is not None:
        return _loaded
    from PySide6.QtGui import QFontDatabase, QGuiApplication

    family = ""
    for path in sorted(FONT_DIR.glob("InterTight-*.ttf")):
        fid = QFontDatabase.addApplicationFont(str(path))
        if fid >= 0 and not family:
            fams = QFontDatabase.applicationFontFamilies(fid)
            family = fams[0] if fams else ""
    _loaded = family or "Segoe UI"
    if QGuiApplication.instance() is not None:
        QGuiApplication.setFont(font(13, 500))
    return _loaded


_fonts: dict = {}


def font(size: float, weight: int = 500, spacing_em: float = 0.0, tnum: bool = False, scaled: bool = True):
    """Inter Tight at `size` mock-up px (x display size unless scaled=False), weight 400-800,
    letter spacing in em (README: headings -0.02..-0.035em, small labels 0.06em)."""
    from PySide6.QtGui import QFont

    key = (size, weight, spacing_em, tnum, scaled, _zoom)
    f = _fonts.get(key)
    if f is not None:
        return QFont(f)
    f = QFont(load_fonts() if _loaded is None else _loaded)
    f.setFamilies([f.family(), *CJK_FALLBACKS])
    pxs = size * (_zoom if scaled else 1.0)
    f.setPixelSize(max(1, int(round(pxs))))
    f.setWeight(QFont.Weight(weight))
    f.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
    if spacing_em:
        f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, spacing_em * pxs)
    if tnum:
        try:
            f.setFeature(QFont.Tag("tnum"), 1)
        except (AttributeError, TypeError):  # Qt < 6.7: no OpenType feature API
            pass
    _fonts[key] = f
    return QFont(f)


# ---- start-up: the system font list ----------------------------------------------------------------------
# On Windows the first text drawn makes Qt read the list of every installed font, and the first Japanese
# text makes it look through all of them for fallbacks. On a PC with thousands of fonts that is several
# seconds, whatever the library size (measured: 5,800 families -> ~10 s with Qt's default DirectWrite
# font database, ~6 s with the GDI one). So:
#  * WINDOWS_PLATFORM: Qt's GDI font database, which draws the bundled Inter Tight / Yu Gothic the same
#    (main.py sets it before the QApplication; an explicit QT_QPA_PLATFORM wins);
#  * only installed CJK fallbacks are listed (CJK_FALLBACKS above);
#  * main.py shows a kept picture of the splash before any text is drawn (ui/splash.py, CachedSplash).
# A worker thread does not help: PySide6 keeps the Python lock during these Qt calls.
WINDOWS_PLATFORM = "windows:fontengine=gdi"


def platform_default() -> str | None:
    """The QT_QPA_PLATFORM value moum player starts with (None: Qt's own default)."""
    import os
    import sys

    if sys.platform == "win32" and not os.environ.get("QT_QPA_PLATFORM"):
        return WINDOWS_PLATFORM
    return None


def no_ghosting() -> None:
    """Windows: while the font list loads, the kept splash picture is not repainted for a few seconds;
    do not let Windows grey it out as "Not responding" (DisableProcessWindowsGhosting)."""
    import sys

    if sys.platform == "win32":
        try:
            import ctypes

            ctypes.windll.user32.DisableProcessWindowsGhosting()
        except Exception:  # noqa: BLE001
            pass


# ---- stylesheet ------------------------------------------------------------------------------------------
def build_stylesheet() -> str:
    """Only what custom painting does not cover: scroll bars, tool tips and the bare line edits.
    No universal `QWidget {}` rule: it would override the custom-painted widgets and menus."""
    t = PALETTES[_name]
    sb, r = px(6), px(3)
    return f"""
QToolTip {{ background: {t['PAPER']}; color: {t['INK']}; border: 1px solid {t['GROOVE']}; padding: {px(4)}px {px(6)}px;
    font-size: {px(12)}px; }}
QScrollBar:vertical {{ background: transparent; width: {sb}px; margin: 0; border: none; }}
QScrollBar::handle:vertical {{ background: {t['GROOVE']}; border-radius: {r}px; min-height: {px(28)}px; }}
QScrollBar:horizontal {{ background: transparent; height: {sb}px; margin: 0; border: none; }}
QScrollBar::handle:horizontal {{ background: {t['GROOVE']}; border-radius: {r}px; min-width: {px(28)}px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; width: 0; border: none; background: none; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: none; }}
QLineEdit#bare {{ background: transparent; border: none; padding: 0; color: {t['INK']};
    selection-background-color: {t['ACC']}; selection-color: {t['ACC_INK']}; }}
QLineEdit#field {{ background: {t['RAISED']}; color: {t['INK']}; border: {px(2)}px solid transparent;
    border-radius: {px(12)}px; padding: 0 {px(12)}px; selection-background-color: {t['ACC']};
    selection-color: {t['ACC_INK']}; }}
QLineEdit#field:focus {{ border: {px(2)}px solid {t['ACC']}; }}
QLineEdit#field[invalid="true"] {{ border: {px(2)}px solid {t['WARN']}; }}
QPlainTextEdit#field {{ background: {t['RAISED']}; color: {t['INK']}; border: {px(2)}px solid transparent;
    border-radius: {px(12)}px; padding: {px(6)}px {px(8)}px; selection-background-color: {t['ACC']};
    selection-color: {t['ACC_INK']}; }}
QPlainTextEdit#field:focus {{ border: {px(2)}px solid {t['ACC']}; }}
QAbstractScrollArea#bare {{ background: transparent; border: none; }}
QListView#bare {{ background: transparent; border: none; outline: 0; }}
"""


def palette():
    """QPalette for widgets that are not custom painted (line edit text, tool tips, focus)."""
    from PySide6.QtGui import QPalette

    pal = QPalette()
    roles = QPalette.ColorRole
    for role, token in ((roles.Window, "GROUND"), (roles.Base, "PAPER"), (roles.AlternateBase, "PAPER"),
                        (roles.Text, "INK"), (roles.WindowText, "INK"), (roles.ButtonText, "INK"),
                        (roles.Button, "RAISED"), (roles.Highlight, "ACC"), (roles.HighlightedText, "ACC_INK"),
                        (roles.ToolTipBase, "PAPER"), (roles.ToolTipText, "INK"), (roles.PlaceholderText, "SOFT"),
                        (roles.Link, "ACC")):
        pal.setColor(role, qc(token))
    return pal


def _rebuild() -> None:
    global STYLESHEET
    _fonts.clear()
    STYLESHEET = build_stylesheet()


def install(app) -> None:
    """Push the live theme to the application (stylesheet, palette, default font)."""
    app.setPalette(palette())
    app.setStyleSheet(STYLESHEET)
    app.setFont(font(13, 500))


apply(DEFAULT_THEME)
