"""整理・掃除 panels (same overlay language as Fix garbled tags: 640 wide, --paper, radius 28):

  * MergeArtistsPanel - artist names written in different ways (case, full-width, spaces, "The "):
    per group a tick and the spelling to keep (default: the most used one). "feat." names are only
    listed as a hint, unticked. Applied as moum player overrides (and, when ticked, the player's own
    songs' file tags).
  * OrganisePanel - the moves "Organise files" would do (from -> to), plus what is left alone and why.
"""
from __future__ import annotations

import os

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import QButtonGroup, QGridLayout, QHBoxLayout, QLabel, QScrollArea, QVBoxLayout, QWidget

from . import theme
from .edit_dialog import _Panel
from .i18n import tr, trn
from .theme import px
from .widgets import CheckBox, ChoiceChip, Heading, PillButton, Text

MAX_GROUPS = 300
MAX_MOVES = 400


def _label(text: str, size: float = 14, weight: int = 500, color: str = "INK") -> QLabel:
    lab = QLabel(text)
    lab.setTextFormat(Qt.TextFormat.PlainText)
    lab.setWordWrap(True)
    lab.setFont(theme.font(size, weight))
    lab.setStyleSheet(f"color: {getattr(theme, color)}; background: transparent;")
    return lab


def _scroll(body: QWidget, rows: int, row_h: int) -> QScrollArea:
    body.setObjectName("cleanBody")
    body.setStyleSheet("#cleanBody { background: transparent; }")
    sc = QScrollArea()
    sc.setObjectName("bare")
    sc.setWidgetResizable(True)
    sc.setFrameShape(QScrollArea.Shape.NoFrame)
    sc.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    sc.viewport().setAutoFillBackground(False)
    sc.setWidget(body)
    sc.setMinimumHeight(px(min(380, row_h * max(1, rows))))
    return sc


class _Foot(QHBoxLayout):
    def __init__(self, note: str, action: str):
        super().__init__()
        self.setSpacing(px(12))
        self.note = _label(note, 12, 500, "MUTE")
        self.addWidget(self.note, 1)
        self.cancel_btn = PillButton(tr("Cancel"), 44, (20, 20), "RAISED", "INK", hover="WELL", size=14)
        self.cancel_btn.setAccessibleName(tr("Cancel"))
        self.ok_btn = PillButton(action, 44, (24, 24), "ACC", "ACC_INK", hover="bright", size=14)
        self.addWidget(self.cancel_btn)
        self.addWidget(self.ok_btn)


# ---- artist variants ------------------------------------------------------------------------------------------
class _GroupRow(QWidget):
    """One artist: tick (merge or not), the spellings as chips (the picked one is kept), the feat. hints."""

    changed = Signal()

    def __init__(self, group):
        super().__init__()
        self.group = group
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, px(8), 0, px(10))
        lay.setSpacing(px(8))
        head = QHBoxLayout()
        head.setSpacing(px(10))
        self.check = CheckBox("")
        self.check.setChecked(True)
        self.check.setFixedWidth(px(22))
        self.check.setAccessibleName(tr("Merge {name}", name=group.keep))
        head.addWidget(self.check, 0, Qt.AlignmentFlag.AlignVCenter)
        n = group.songs
        head.addWidget(Text(f"{trn('{n} spelling', '{n} spellings', len(group.spellings))} · {trn('{n:,} song', '{n:,} songs', n)}",
                            11, 700, "MUTE", spacing_em=0.04), 1)
        lay.addLayout(head)
        grid = QGridLayout()
        grid.setContentsMargins(px(32), 0, 0, 0)
        grid.setHorizontalSpacing(px(8))
        grid.setVerticalSpacing(px(6))
        self.buttons = QButtonGroup(self)
        self.buttons.setExclusive(True)
        self.chips: list[tuple[str, ChoiceChip]] = []
        for i, (name, cnt) in enumerate(group.spellings):
            chip = ChoiceChip(f"{name}  ·  {cnt:,}")
            chip.max_w = 260
            chip.setToolTip(tr("Click to keep this spelling."))
            chip.setAccessibleName(name)
            self.buttons.addButton(chip, i)
            grid.addWidget(chip, i // 2, i % 2, Qt.AlignmentFlag.AlignLeft)
            self.chips.append((name, chip))
        self.chips[0][1].setChecked(True)
        lay.addLayout(grid)
        self.feat_checks: list[tuple[str, CheckBox]] = []
        for name, cnt in group.feat:
            row = QHBoxLayout()
            row.setContentsMargins(px(32), 0, 0, 0)
            cb = CheckBox(f"{name}  ·  {cnt:,}")
            cb.setToolTip(tr("A name with \"feat.\" is not merged unless you tick it. Ticked, it becomes the "
                             "kept spelling and the featured artist is no longer in the name."))
            row.addWidget(cb)
            row.addStretch(1)
            lay.addLayout(row)
            self.feat_checks.append((name, cb))
            cb.toggled.connect(self.changed)
        self.check.toggled.connect(self._sync)
        self.buttons.idToggled.connect(lambda *_a: self.changed.emit())
        self._sync(True)

    def _sync(self, on: bool) -> None:
        for _n, c in self.chips:
            c.setEnabled(on)
        for _n, c in self.feat_checks:
            c.setEnabled(on)
        self.changed.emit()

    def keep(self) -> str:
        i = self.buttons.checkedId()
        return self.group.spellings[i if i >= 0 else 0][0]

    def renames(self) -> dict[str, str]:
        if not self.check.isChecked():
            return {}
        k = self.keep()
        out = {name: k for name, _c in self.group.spellings if name != k}
        out.update({name: k for name, cb in self.feat_checks if cb.isChecked()})
        return out


class MergeArtistsPanel(_Panel):
    """groups: artist_variants.VariantGroup list. apply_requested(renames {old: kept}, write_tags)."""

    closed = Signal()
    apply_requested = Signal(dict, bool)

    def __init__(self, groups, own_songs: int = 0, read_only_reason: str = "", parent=None):
        super().__init__(640, parent)
        self.setAccessibleName(tr("Merge artist names"))
        lay = QVBoxLayout(self)
        lay.setContentsMargins(px(28), px(28), px(28), px(28))
        lay.setSpacing(px(16))
        n = len(groups)
        lay.addWidget(Heading(tr("Merge artist names"), trn("{n:,} artist", "{n:,} artists", n), 26, 1.05, -0.02))
        lay.addWidget(_label(tr("These artist names differ only in upper / lower case, full-width letters, spaces "
                                "or \"The\". Pick the spelling to keep; untick an artist to leave it as it is.")))
        body = QWidget()
        bl = QVBoxLayout(body)
        bl.setContentsMargins(0, 0, px(8), 0)
        bl.setSpacing(0)
        self.rows: list[_GroupRow] = []
        for g in groups[:MAX_GROUPS]:
            r = _GroupRow(g)
            r.changed.connect(self._sync)
            self.rows.append(r)
            bl.addWidget(r)
        bl.addStretch(1)
        self.scroll = _scroll(body, len(self.rows), 96)
        lay.addWidget(self.scroll, 1)
        self.write_tags = CheckBox(tr("Also write the name into the music files"))
        self.write_tags.setToolTip(tr("The tags inside the files are rewritten. The moum deck database is not changed."))
        self.write_tags.setEnabled(own_songs > 0)
        lay.addWidget(self.write_tags)
        self.foot = _Foot(tr("Saved to the moum player library. moum deck is not changed. Undo is offered "
                             "afterwards."), tr("Merge"))
        lay.addLayout(self.foot)
        self.cancel_btn, self.merge_btn = self.foot.cancel_btn, self.foot.ok_btn
        self.cancel_btn.clicked.connect(self.closed)
        self.merge_btn.clicked.connect(self.request_apply)
        self.read_only_reason = read_only_reason
        if read_only_reason:
            self.merge_btn.setToolTip(read_only_reason)
        self._sync()

    def renames(self) -> dict[str, str]:
        out: dict[str, str] = {}
        for r in self.rows:
            out.update(r.renames())
        return out

    def _sync(self, *_a) -> None:
        n = sum(1 for r in self.rows if r.check.isChecked())
        self.merge_btn.setText(tr("Merge {n}", n=f"{n:,}") if n else tr("Merge"))
        self.merge_btn.updateGeometry()
        self.merge_btn.setEnabled(n > 0 and not self.read_only_reason)

    def request_apply(self) -> None:
        if self.merge_btn.isEnabled():
            self.apply_requested.emit(self.renames(), self.write_tags.isChecked())

    def sizeHint(self):
        return QSize(self.width(), min(super().sizeHint().height(), px(740)))


# ---- organise files -------------------------------------------------------------------------------------------
SKIP_TEXT = {
    "outside": "{n} outside the library folder: left where they are.",
    "identical": "{n} not moved: an identical file is already where they would go.",
    "missing": "{n} not moved: the file was not found.",
    "playing": "{n} not moved: playing now.",
}


class _MoveRow(QWidget):
    def __init__(self, src: str, dst: str, root: str, deck: bool = False, deck_auto: bool = True):
        super().__init__()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, px(6), 0, px(6))
        lay.setSpacing(px(2))

        def rel(p: str) -> str:
            try:
                return os.path.relpath(p, root).replace("\\", "/")
            except ValueError:
                return p

        top = QHBoxLayout()
        top.setSpacing(px(8))
        top.addWidget(_label(rel(src), 12, 600, "MUTE"), 1)
        self.deck_tag = None
        if deck:                                         # a moum deck song: moum deck's row follows the file
            self.deck_tag = _label(tr("moum deck"), 11, 700, "ACC")
            self.deck_tag.setToolTip(tr("A moum deck song. moum deck is updated automatically after the move.") if deck_auto
                                     else tr("A moum deck song."))
            top.addWidget(self.deck_tag, 0, Qt.AlignmentFlag.AlignRight)
        lay.addLayout(top)
        lay.addWidget(_label("→  " + rel(dst), 14, 600))


class OrganisePanel(_Panel):
    """plan: organise.Plan; root: the library folder; layout_name: the layout shown."""

    closed = Signal()
    apply_requested = Signal()

    def __init__(self, plan, root: str, layout_text: str, read_only_reason: str = "", parent=None, title: str = "",
                 intro: str = "", deck_auto: bool = True):
        super().__init__(640, parent)
        self.plan = plan
        title = title or tr("Organise files")
        self.setAccessibleName(title)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(px(28), px(28), px(28), px(28))
        lay.setSpacing(px(16))
        n = len(plan.moves)
        lay.addWidget(Heading(title, trn("{n:,} file to move", "{n:,} files to move", n), 26, 1.05, -0.02))
        lay.addWidget(_label(intro or tr("Moves the songs moum player imported into the library folder to match their "
                                         "tags, in the folder layout {layout}. Empty folders left behind are removed.",
                                         layout=layout_text)))
        nd = int(getattr(plan, "deck_moves", 0))
        held = len(plan.skipped.get("deck", ()))
        self.deck_note = None
        if held:                                          # moum deck is open: its songs stay where they are
            self.deck_note = _label(trn("{n} moum deck song is not moved while moum deck is open. Close moum deck, then "
                                        "run this again.",
                                        "{n} moum deck songs are not moved while moum deck is open. Close moum deck, "
                                        "then run this again.", held), 13, 600, "WARN")
            lay.addWidget(self.deck_note)
        if nd:
            if deck_auto:
                self.deck_note = _label(trn("{n} of them is a moum deck song. moum deck will be updated automatically "
                                            "after the move.",
                                            "{n} of them are moum deck songs. moum deck will be updated automatically "
                                            "after the move.", nd), 13, 600, "ACC")
            else:
                self.deck_note = _label(trn("{n} of them is a moum deck song. Automatic updating of moum deck is off: "
                                            "update it afterwards with Export > moum deck on this PC.",
                                            "{n} of them are moum deck songs. Automatic updating of moum deck is off: "
                                            "update them afterwards with Export > moum deck on this PC.", nd),
                                        13, 600, "WARN")
            lay.addWidget(self.deck_note)
        body = QWidget()
        bl = QVBoxLayout(body)
        bl.setContentsMargins(0, 0, px(8), 0)
        bl.setSpacing(0)
        for m in plan.moves[:MAX_MOVES]:
            bl.addWidget(_MoveRow(m.src, m.dst, root, bool(getattr(m, "deck", False)), deck_auto))
        if n > MAX_MOVES:
            bl.addWidget(_label(tr("…and {n} more.", n=f"{n - MAX_MOVES:,}"), 12, 600, "MUTE"))
        extra = []
        if plan.in_place:
            extra.append(tr("{n} already in place.", n=f"{plan.in_place:,}"))
        for reason, paths in plan.skipped.items():
            if reason == "deck":
                continue                                  # said above, in the note
            extra.append(tr(SKIP_TEXT.get(reason, reason + ": {n}"), n=f"{len(paths):,}"))
        if extra:
            info = _label("\n".join(extra), 12, 600, "MUTE")
            info.setContentsMargins(0, px(10), 0, 0)
            bl.addWidget(info)
        bl.addStretch(1)
        self.scroll = _scroll(body, min(n, 8) + (1 if extra else 0), 52)
        lay.addWidget(self.scroll, 1)
        self.foot = _Foot(tr("Files are moved, never overwritten. Undo is offered afterwards."),
                          tr("Move {n}", n=f"{n:,}") if n else tr("Move"))
        lay.addLayout(self.foot)
        self.cancel_btn, self.move_btn = self.foot.cancel_btn, self.foot.ok_btn
        self.move_btn.setEnabled(n > 0 and not read_only_reason)
        if read_only_reason:
            self.move_btn.setToolTip(read_only_reason)
        self.cancel_btn.clicked.connect(self.closed)
        self.move_btn.clicked.connect(lambda: self.apply_requested.emit() if self.move_btn.isEnabled() else None)

    def sizeHint(self):
        return QSize(self.width(), min(super().sizeHint().height(), px(740)))
