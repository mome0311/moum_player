"""Settings > Library > Artist name exceptions: two plain lists, one name per line.

  Don't split   names that must stay whole in a credit ("Tyler, the Creator", "Lil Nas X").
  Also split on exact credits that are cut at "&" / "," / "and" too ("Avicii & Chris Martin").

Display only: the lists steer how the Artists page groups names (library/artist_credit.py); no tag, file or
database is changed. Shown on the overlay layer like the other Settings panels."""
from __future__ import annotations

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QPlainTextEdit, QVBoxLayout, QWidget

from ..library.artist_credit import BUILTIN_DONT_SPLIT
from . import theme
from .i18n import tr
from .theme import px
from .export_panel import label, note
from .widgets import Heading, PillButton, Tile


def _box(text: str, name: str) -> QPlainTextEdit:
    b = QPlainTextEdit()
    b.setObjectName("bare")
    b.setFont(theme.font(14, 600))
    b.setPlainText(text)
    b.setMinimumHeight(px(130))
    b.setTabChangesFocus(True)
    b.setAccessibleName(name)
    pal = theme.PALETTES[theme.current_name()]
    b.setStyleSheet(f"QPlainTextEdit {{ background: {pal['RAISED']}; color: {pal['INK']}; border: none; "
                    f"border-radius: {px(14)}px; padding: {px(10)}px; }}")
    return b


class ArtistExceptionsPanel(QWidget):
    closed = Signal()
    saved = Signal(list, list)            # (don't split, also split)

    def __init__(self, dont_split: list[str], also_split: list[str], parent=None):
        super().__init__(parent)
        self.setAccessibleName(tr("Artist name exceptions"))
        self.setMinimumSize(px(560), px(420))
        lay = QVBoxLayout(self)
        lay.setContentsMargins(px(28), px(26), px(28), px(24))
        lay.setSpacing(px(14))
        head = QHBoxLayout()
        head.addWidget(Heading(tr("Artist name exceptions"),
                               tr("Display only"), 30, 1.02, -0.025), 1,
                       Qt.AlignmentFlag.AlignTop)
        self.cancel_btn = PillButton(tr("Cancel"), 40, (20, 20), "", "INK", hover="WELL", size=14, weight=700)
        self.cancel_btn.clicked.connect(self.closed)
        self.save_btn = PillButton(tr("Save"), 40, (20, 20), "INK", "PAPER", hover="bright", size=14, weight=700)
        self.save_btn.clicked.connect(self._save)
        head.addWidget(self.cancel_btn, 0, Qt.AlignmentFlag.AlignTop)
        head.addSpacing(px(8))
        head.addWidget(self.save_btn, 0, Qt.AlignmentFlag.AlignTop)
        lay.addLayout(head)
        tile = Tile("TILE", 22)
        tl = QVBoxLayout(tile)
        tl.setContentsMargins(px(24), px(18), px(24), px(18))
        tl.setSpacing(px(8))
        tl.addWidget(note(tr("Songs, tags and files are never changed."), 12, 600, "INK"))
        tl.addSpacing(px(6))
        tl.addWidget(label("DON'T SPLIT"))
        tl.addWidget(note(tr("Names that stay one artist, one per line. Example: Tyler, the Creator")))
        self.dont_box = _box("\n".join(dont_split), tr("Don't split"))
        tl.addWidget(self.dont_box, 1)
        tl.addSpacing(px(6))
        tl.addWidget(label("ALSO SPLIT ON"))
        tl.addWidget(note(tr("Whole credits to split at \"&\", \",\" and \"and\" too, one per line. Example: "
                             "Avicii & Chris Martin (main Avicii, featured Chris Martin)")))
        self.also_box = _box("\n".join(also_split), tr("Also split on"))
        tl.addWidget(self.also_box, 1)
        tl.addSpacing(px(6))
        tl.addWidget(note(tr("Already built in: {names}", names=" / ".join(BUILTIN_DONT_SPLIT)), 11))
        lay.addWidget(tile, 1)

    @staticmethod
    def lines(box: QPlainTextEdit) -> list[str]:
        return [ln for ln in (" ".join(x.split()) for x in box.toPlainText().splitlines()) if ln]

    def _save(self) -> None:
        self.saved.emit(self.lines(self.dont_box), self.lines(self.also_box))

    def sizeHint(self):
        return QSize(px(820), px(700))
