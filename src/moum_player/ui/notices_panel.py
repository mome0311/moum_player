"""Help › Third-party notices (and Settings › About › Third-party notices): the licence of moum player and
of what it uses, read from THIRD_PARTY_NOTICE.md (shown as Markdown), on the overlay layer."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QScrollArea, QVBoxLayout, QWidget

from .. import __version__
from . import theme
from .i18n import tr
from .theme import px
from .widgets import Heading, PillButton, Tile

ROOT = Path(__file__).resolve().parents[3]
FILES = (ROOT / "THIRD_PARTY_NOTICE.md", Path(__file__).resolve().parent / "fonts" / "THIRD_PARTY_NOTICE.md")


def notices_text() -> str:
    parts = []
    for f in FILES:
        try:
            parts.append(f.read_text(encoding="utf-8"))
        except OSError:
            continue
    if not parts:
        parts.append("moum player is licensed under the GNU General Public License, version 3 or later.\n\n"
                     "Inter Tight: SIL Open Font License 1.1.")
    return "\n\n---\n\n".join(parts)


class NoticesPanel(QWidget):
    closed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAccessibleName(tr("Third-party notices"))
        self.setMinimumSize(px(560), px(360))
        lay = QVBoxLayout(self)
        lay.setContentsMargins(px(28), px(26), px(28), px(24))
        lay.setSpacing(px(16))
        head = QHBoxLayout()
        head.addWidget(Heading(tr("Third-party notices"), f"moum player v{__version__}", 30, 1.02, -0.025), 1,
                       Qt.AlignmentFlag.AlignTop)
        self.done_btn = PillButton(tr("Done"), 40, (20, 20), "INK", "PAPER", hover="bright", size=14, weight=700)
        self.done_btn.clicked.connect(self.closed)
        head.addWidget(self.done_btn, 0, Qt.AlignmentFlag.AlignTop)
        lay.addLayout(head)
        tile = Tile("PAPER", 22)
        tl = QVBoxLayout(tile)
        tl.setContentsMargins(px(24), px(16), px(12), px(16))
        scroll = QScrollArea()
        scroll.setObjectName("bare")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.viewport().setAutoFillBackground(False)
        self.text = QLabel()
        self.text.setTextFormat(Qt.TextFormat.PlainText)     # never HTML (review S8)
        self.text.setTextFormat(Qt.TextFormat.MarkdownText)
        self.text.setText(notices_text())
        self.text.setWordWrap(True)
        self.text.setFont(theme.font(13, 500))
        self.text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse
                                          | Qt.TextInteractionFlag.TextSelectableByKeyboard)
        self.text.setStyleSheet(f"color: {theme.INK}; background: transparent; padding-right: {px(12)}px;")
        self.text.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self.text.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.text.setAccessibleName(tr("Third-party notices text"))
        scroll.setWidget(self.text)
        tl.addWidget(scroll)
        lay.addWidget(tile, 1)

    def sizeHint(self):
        return QSize(px(860), px(680))
