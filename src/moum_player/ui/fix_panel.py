"""Fix garbled tags (P2): the suggested repairs of tag text that looks garbled - Japanese written as
Shift_JIS into a Latin-1 tag ("ƒeƒXƒg" -> "テスト"), UTF-8 read as Latin-1 ("CafÃ©" -> "Café") - each
with a tick. Fix stores the ticked repairs as moum player overrides (player.db); the files and moum
deck are not changed. Same overlay language as Edit properties: 640 wide, --paper, radius 28."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QScrollArea, QVBoxLayout, QWidget

from . import theme
from .edit_dialog import _Panel
from .i18n import tr, trn
from .theme import px
from .widgets import CheckBox, Heading, PillButton, Text

FIELD_LABELS = {"title": "Title", "artist": "Artist", "album": "Album", "album_artist": "Album artist",
                "genre": "Genre"}
MAX_ROWS = 500                     # the list shows this many; Fix applies to all ticked ones


class _FixRow(QWidget):
    def __init__(self, track, field: str, shown: str, fixed: str):
        super().__init__()
        self.track, self.field, self.fixed = track, field, fixed
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, px(6), 0, px(6))
        lay.setSpacing(px(12))
        self.check = CheckBox("")
        self.check.setChecked(True)
        self.check.setFixedWidth(px(22))
        self.check.setAccessibleName(f"{tr(FIELD_LABELS.get(field, field))}: {fixed}")
        lay.addWidget(self.check, 0, Qt.AlignmentFlag.AlignTop)
        col = QVBoxLayout()
        col.setSpacing(px(2))
        col.addWidget(Text(f"{tr(FIELD_LABELS.get(field, field))} · {track.path.replace(chr(92), '/').rsplit('/', 1)[-1]}",
                           11, 700, "MUTE", spacing_em=0.04))
        from ..library.mojibake import printable

        lab = QLabel(f"{printable(shown)}  →  {fixed}")
        lab.setTextFormat(Qt.TextFormat.PlainText)
        lab.setWordWrap(True)
        lab.setFont(theme.font(14, 600))
        lab.setStyleSheet(f"color: {theme.INK}; background: transparent;")
        col.addWidget(lab)
        lay.addLayout(col, 1)


class FixGarbledPanel(_Panel):
    """found: [(track, {field: (shown, suggested)})]."""

    closed = Signal()
    apply_requested = Signal(list)

    def __init__(self, found: list[tuple], read_only_reason: str = "", parent=None):
        super().__init__(640, parent)
        self.found = found
        self.setAccessibleName(tr("Fix garbled tags"))
        lay = QVBoxLayout(self)
        lay.setContentsMargins(px(28), px(28), px(28), px(28))
        lay.setSpacing(px(16))
        n = len(found)
        self.heading = Heading(tr("Fix garbled tags"), trn("{n:,} song", "{n:,} songs", n), 26, 1.05, -0.02)
        lay.addWidget(self.heading)
        intro = QLabel(tr("These tags look like Japanese (or accented) text read with the wrong encoding. The "
                          "suggestion is the same bytes read the right way. Untick what should stay as it is."))
        intro.setTextFormat(Qt.TextFormat.PlainText)     # never HTML (review S8)
        intro.setWordWrap(True)
        intro.setFont(theme.font(14, 500))
        intro.setStyleSheet(f"color: {theme.INK}; background: transparent;")
        lay.addWidget(intro)
        body = QWidget()
        body.setObjectName("fixBody")
        body.setStyleSheet("#fixBody { background: transparent; }")
        bl = QVBoxLayout(body)
        bl.setContentsMargins(0, 0, px(8), 0)
        bl.setSpacing(0)
        self.rows: list[_FixRow] = []
        for t, fx in found:
            for f, (shown, fixed) in fx.items():
                if len(self.rows) >= MAX_ROWS:
                    break
                r = _FixRow(t, f, shown, fixed)
                r.check.toggled.connect(self._sync)
                self.rows.append(r)
                bl.addWidget(r)
        bl.addStretch(1)
        self.scroll = QScrollArea()
        self.scroll.setObjectName("bare")
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.viewport().setAutoFillBackground(False)
        self.scroll.setWidget(body)
        self.scroll.setMinimumHeight(px(min(360, 64 * max(1, len(self.rows)))))
        lay.addWidget(self.scroll, 1)
        foot = QHBoxLayout()
        foot.setSpacing(px(12))
        note = QLabel(tr("Saved to the moum player library. The files and moum deck are not changed."))
        note.setTextFormat(Qt.TextFormat.PlainText)     # never HTML (review S8)
        note.setWordWrap(True)
        note.setFont(theme.font(12, 500))
        note.setStyleSheet(f"color: {theme.MUTE}; background: transparent;")
        foot.addWidget(note, 1)
        self.cancel_btn = PillButton(tr("Cancel"), 44, (20, 20), "RAISED", "INK", hover="WELL", size=14)
        self.fix_btn = PillButton(tr("Fix"), 44, (24, 24), "ACC", "ACC_INK", hover="bright", size=14)
        self.cancel_btn.setAccessibleName(tr("Cancel"))
        foot.addWidget(self.cancel_btn)
        foot.addWidget(self.fix_btn)
        lay.addLayout(foot)
        self.cancel_btn.clicked.connect(self.closed)
        self.fix_btn.clicked.connect(self.request_apply)
        self.read_only_reason = read_only_reason
        if read_only_reason:
            self.fix_btn.setToolTip(read_only_reason)
        self._sync()

    def picks(self) -> list[tuple]:
        """[(track, {field: repaired})] for the ticked rows (and, past MAX_ROWS, every other suggestion)."""
        by_track: dict[int, tuple] = {}
        listed = set()
        for r in self.rows:
            listed.add((id(r.track), r.field))
            if r.check.isChecked():
                by_track.setdefault(id(r.track), (r.track, {}))[1][r.field] = r.fixed
        for t, fx in self.found:
            for f, (_s, fixed) in fx.items():
                if (id(t), f) not in listed:
                    by_track.setdefault(id(t), (t, {}))[1][f] = fixed
        return list(by_track.values())

    def _sync(self, *_a) -> None:
        n = sum(1 for r in self.rows if r.check.isChecked()) + sum(
            len(fx) for _t, fx in self.found) - len(self.rows)
        self.fix_btn.setText(tr("Fix {n}", n=f"{n:,}") if n else tr("Fix"))
        self.fix_btn.updateGeometry()
        self.fix_btn.setEnabled(n > 0 and not self.read_only_reason)

    def request_apply(self) -> None:
        if self.fix_btn.isEnabled():
            self.apply_requested.emit(self.picks())

    def sizeHint(self):
        from PySide6.QtCore import QSize

        h = super().sizeHint().height()
        return QSize(self.width(), min(h, px(720)))
