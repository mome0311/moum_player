"""The name panel of "New playlist" and "Rename playlist" (same overlay language as the tidy panels: --paper,
radius 28). One text field; Enter = OK, Esc / Cancel = nothing happens."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QVBoxLayout

from .edit_dialog import Panel
from .i18n import tr
from .theme import px
from .tidy_panels import _Foot, label
from .widgets import Heading, field

NAME_MAX = 200


class PlaylistNamePanel(Panel):
    closed = Signal()
    named = Signal(str)

    def __init__(self, title: str, sub: str, name: str = "", ok_text: str = "", note: str = "", parent=None):
        super().__init__(480, parent)
        self.setAccessibleName(title)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(px(28), px(28), px(28), px(28))
        lay.setSpacing(px(16))
        lay.addWidget(Heading(title, sub, 26, 1.05, -0.02))
        self.edit = field(name)
        self.edit.setMaxLength(NAME_MAX)
        self.edit.setPlaceholderText(tr("Playlist name"))
        self.edit.setAccessibleName(tr("Playlist name"))
        lay.addWidget(self.edit)
        self.foot = _Foot(note or tr("Saved in the moum player library."), ok_text or tr("Create"))
        lay.addLayout(self.foot)
        self.cancel_btn, self.ok_btn = self.foot.cancel_btn, self.foot.ok_btn
        self.cancel_btn.clicked.connect(self.closed)
        self.ok_btn.clicked.connect(self.accept)
        self.edit.returnPressed.connect(self.accept)
        self.edit.textChanged.connect(self._sync)
        self._sync()

    def value(self) -> str:
        return " ".join(self.edit.text().split())

    def _sync(self, *_a) -> None:
        self.ok_btn.setEnabled(bool(self.value()))

    def accept(self) -> None:
        if self.value():
            self.named.emit(self.value())

    def first_field(self):
        return self.edit

    def focus_name(self) -> None:
        self.edit.setFocus(Qt.FocusReason.PopupFocusReason)
        self.edit.selectAll()
