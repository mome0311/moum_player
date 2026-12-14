"""Settings > Library > Folder names not to read: one folder name per line (library/skip_folders.py).

Songs inside a folder with one of these names (any depth, any case) are not imported and are hidden from the
library. No file or database is changed. Shown on the overlay layer like the other Settings panels."""
from __future__ import annotations

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QPlainTextEdit, QVBoxLayout, QWidget

from ..library import skip_folders
from . import theme
from .export_panel import note
from .i18n import tr
from .theme import px
from .widgets import Heading, PillButton, Tile


class SkipFoldersPanel(QWidget):
    closed = Signal()
    saved = Signal(list)

    def __init__(self, names: list[str], parent=None):
        super().__init__(parent)
        self.setAccessibleName(tr("Folder names not to read"))
        self.setMinimumSize(px(560), px(380))
        lay = QVBoxLayout(self)
        lay.setContentsMargins(px(28), px(26), px(28), px(24))
        lay.setSpacing(px(14))
        head = QHBoxLayout()
        head.addWidget(Heading(tr("Folder names not to read"), tr("Songs are never deleted"), 30, 1.02, -0.025), 1,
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
        tl.addWidget(note(tr("Songs in folders with these names are not imported, and are hidden from the library. "
                             "The files stay where they are."), 12, 600, "INK"))
        tl.addWidget(note(tr("One folder name per line, any case, any depth. Only the whole name counts: "
                             "\"Originals\" is not \"_original\". Applies at once.")))
        self.box = QPlainTextEdit()
        self.box.setObjectName("bare")
        self.box.setFont(theme.font(14, 600))
        self.box.setPlainText("\n".join(names))
        self.box.setMinimumHeight(px(130))
        self.box.setTabChangesFocus(True)
        self.box.setAccessibleName(tr("Folder names not to read"))
        pal = theme.PALETTES[theme.current_name()]
        self.box.setStyleSheet(f"QPlainTextEdit {{ background: {pal['RAISED']}; color: {pal['INK']}; border: none; "
                               f"border-radius: {px(14)}px; padding: {px(10)}px; }}")
        tl.addWidget(self.box, 1)
        self.error = note("", 12, 600, "WARN")
        self.error.hide()
        tl.addWidget(self.error)
        tl.addWidget(note(tr("Built-in default: {names}", names=" / ".join(skip_folders.DEFAULT_NAMES)), 11))
        lay.addWidget(tile, 1)

    def lines(self) -> list[str]:
        return self.box.toPlainText().splitlines()

    def _save(self) -> None:
        names, bad = skip_folders.validate(self.lines())
        if not bad and skip_folders.too_many(self.lines()):
            self.error.setText(tr("At most {n} folder names.", n=skip_folders.MAX_NAMES))
            self.error.show()
            return
        if bad:
            self.error.setText(tr("Not a folder name: {names}. A name cannot contain slashes or : * ? \" < > |, end with a "
                                  "period, or be longer than {n} characters.", names=" , ".join(b if len(b) <= 24 else b[:23] + "…" for b in bad[:3]), n=skip_folders.MAX_LEN))
            self.error.show()
            return
        self.error.hide()
        self.saved.emit(names)

    def sizeHint(self):
        return QSize(px(820), px(560))
