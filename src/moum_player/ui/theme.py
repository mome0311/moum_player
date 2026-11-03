"""Design tokens. Surfaces and text use the same palette as moum deck (warm beige light /
warm charcoal dark: GROUND, TILE, RAISED, PAPER, WELL, GROOVE, INK, MUTE, SOFT). The accent is
moum player's own teal - deliberately not deck's S2 orange or DDJ blue.

Font: Inter Tight (SIL OFL 1.1), bundled in ui/fonts/, with CJK fallbacks.
"""
from __future__ import annotations

from pathlib import Path

FONT_DIR = Path(__file__).resolve().parent / "fonts"
FONT_FAMILY = "Inter Tight"
CJK_FALLBACKS = ["Yu Gothic UI", "Meiryo UI", "Meiryo", "Hiragino Sans", "Hiragino Kaku Gothic ProN",
                 "Noto Sans CJK JP", "Noto Sans JP", "MS Gothic"]

LIGHT = {
    "GROUND": "#d4ccc3", "TILE": "#c9c0b6", "RAISED": "#e3ddd5", "PAPER": "#f8f6f2",
    "WELL": "#b9afa4", "GROOVE": "#a3998e", "INK": "#141312", "MUTE": "#5d564e", "SOFT": "#857c72",
    "ACCENT": "#0f8f7e", "ON_ACCENT": "#ffffff", "ERROR": "#c9302c",
}
DARK = {
    "GROUND": "#171410", "TILE": "#221e1a", "RAISED": "#3a342e", "PAPER": "#2d2823",
    "WELL": "#12100e", "GROOVE": "#5c5349", "INK": "#ebe4d8", "MUTE": "#aaa196", "SOFT": "#8a8176",
    "ACCENT": "#2dd4bf", "ON_ACCENT": "#04201c", "ERROR": "#ff6b63",
}
PALETTES = {"light": LIGHT, "dark": DARK}
THEME_NAMES = ("light", "dark")
DEFAULT_THEME = "light"

_name = DEFAULT_THEME
STYLESHEET = ""
# current tokens as module attributes (theme.INK, theme.ACCENT ...), set by apply()
GROUND = TILE = RAISED = PAPER = WELL = GROOVE = INK = MUTE = SOFT = ACCENT = ON_ACCENT = ERROR = ""


def current_name() -> str:
    return _name


def normalize(name) -> str:
    return name if name in PALETTES else DEFAULT_THEME


def apply(name: str) -> str:
    global _name, STYLESHEET
    _name = normalize(name)
    globals().update(PALETTES[_name])
    STYLESHEET = build_stylesheet()
    return _name


_loaded: str | None = None


def load_fonts() -> str:
    global _loaded
    if _loaded is not None:
        return _loaded
    from PySide6.QtGui import QFont, QFontDatabase, QGuiApplication

    family = ""
    for path in sorted(FONT_DIR.glob("InterTight-*.ttf")):
        fid = QFontDatabase.addApplicationFont(str(path))
        if fid >= 0 and not family:
            fams = QFontDatabase.applicationFontFamilies(fid)
            family = fams[0] if fams else ""
    _loaded = family or "Segoe UI"
    if QGuiApplication.instance() is not None:
        f = QFont(_loaded)
        f.setFamilies([_loaded, *CJK_FALLBACKS])
        f.setPixelSize(13)
        f.setWeight(QFont.Weight(500))
        QGuiApplication.setFont(f)
    return _loaded


def font(px: int, weight: int = 500):
    from PySide6.QtGui import QFont

    f = QFont(load_fonts())
    f.setFamilies([f.family(), *CJK_FALLBACKS])
    f.setPixelSize(max(1, int(px)))
    f.setWeight(QFont.Weight(weight))
    return f


def build_stylesheet() -> str:
    t = PALETTES[_name]
    return f"""
QWidget {{ background: {t['GROUND']}; color: {t['INK']}; }}
QToolTip {{ background: {t['PAPER']}; color: {t['INK']}; border: 1px solid {t['GROOVE']}; padding: 4px; }}
QFrame#panel {{ background: {t['TILE']}; border-radius: 10px; }}
QFrame#panel QLabel {{ background: transparent; }}
QListWidget#nav {{ background: {t['TILE']}; border: none; border-radius: 10px; padding: 6px; outline: 0; }}
QListWidget#nav::item {{ padding: 8px 12px; border-radius: 7px; color: {t['MUTE']}; font-weight: 600; }}
QListWidget#nav::item:selected {{ background: {t['ACCENT']}; color: {t['ON_ACCENT']}; }}
QListWidget#nav::item:hover:!selected {{ background: {t['RAISED']}; color: {t['INK']}; }}
QTableView, QListView {{ background: {t['PAPER']}; alternate-background-color: {t['PAPER']};
    border: none; border-radius: 10px; gridline-color: {t['PAPER']}; outline: 0;
    selection-background-color: {t['RAISED']}; selection-color: {t['INK']}; }}
QTableView::item {{ padding: 2px 6px; }}
QHeaderView {{ background: {t['PAPER']}; }}
QHeaderView::section {{ background: {t['PAPER']}; color: {t['MUTE']}; border: none;
    border-bottom: 1px solid {t['RAISED']}; padding: 6px; font-weight: 600; }}
QLineEdit, QComboBox {{ background: {t['PAPER']}; border: 1px solid {t['GROOVE']}; border-radius: 8px;
    padding: 5px 8px; selection-background-color: {t['ACCENT']}; selection-color: {t['ON_ACCENT']}; }}
QLineEdit:focus, QComboBox:focus {{ border: 1px solid {t['ACCENT']}; }}
QComboBox QAbstractItemView {{ background: {t['PAPER']}; selection-background-color: {t['ACCENT']};
    selection-color: {t['ON_ACCENT']}; border: 1px solid {t['GROOVE']}; }}
QPushButton, QToolButton {{ background: {t['RAISED']}; border: none; border-radius: 8px; padding: 6px 10px; }}
QPushButton:hover, QToolButton:hover {{ background: {t['WELL']}; }}
QToolButton:checked {{ background: {t['ACCENT']}; color: {t['ON_ACCENT']}; }}
QToolButton#play {{ background: {t['ACCENT']}; border-radius: 20px; }}
QSlider::groove:horizontal {{ height: 4px; background: {t['WELL']}; border-radius: 2px; }}
QSlider::sub-page:horizontal {{ background: {t['ACCENT']}; border-radius: 2px; }}
QSlider::handle:horizontal {{ background: {t['INK']}; width: 12px; height: 12px; margin: -4px 0; border-radius: 6px; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 0; }}
QScrollBar::handle:vertical {{ background: {t['GROOVE']}; border-radius: 5px; min-height: 24px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; width: 0; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; }}
QScrollBar::handle:horizontal {{ background: {t['GROOVE']}; border-radius: 5px; min-width: 24px; }}
QMenu {{ background: {t['PAPER']}; border: 1px solid {t['GROOVE']}; padding: 4px; }}
QMenu::item {{ padding: 6px 18px; border-radius: 5px; }}
QMenu::item:selected {{ background: {t['ACCENT']}; color: {t['ON_ACCENT']}; }}
QMenuBar {{ background: {t['GROUND']}; }}
QMenuBar::item:selected {{ background: {t['RAISED']}; }}
QStatusBar {{ background: {t['GROUND']}; color: {t['MUTE']}; }}
QLabel#muted {{ color: {t['MUTE']}; }}
QLabel#title {{ font-size: 15px; font-weight: 700; }}
QLabel#banner {{ background: {t['RAISED']}; color: {t['INK']}; border-radius: 8px; padding: 8px 12px; }}
QSplitter::handle {{ background: {t['GROUND']}; }}
"""


apply(DEFAULT_THEME)
