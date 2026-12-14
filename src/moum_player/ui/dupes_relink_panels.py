"""Clean-up panels (Edit › Find duplicates… / Find missing files…), in the language of Fix garbled
tags: 680 wide overlay, a heading with the count, an explanation, a scrolling list with a tick per
row, a note on what is (not) changed, Cancel + the action button with its count."""
from __future__ import annotations

import os

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QScrollArea, QVBoxLayout, QWidget

from . import theme
from .edit_dialog import _Panel
from .i18n import tr, trn
from .song_list import fmt_time
from .theme import px
from .widgets import CheckBox, Heading, PillButton, Text, plain_tip

MAX_GROUPS = 300                  # groups listed (Hide acts on the listed ticks only)
MAX_ROWS = 500


def _label(text: str, size: float = 14, weight: int = 600, color: str = "INK") -> QLabel:
    lab = QLabel(text)
    lab.setTextFormat(Qt.TextFormat.PlainText)
    lab.setWordWrap(True)
    lab.setFont(theme.font(size, weight))
    lab.setStyleSheet(f"color: {getattr(theme, color)}; background: transparent;")
    return lab


def _short(path: str, keep: int = 3) -> str:
    parts = path.replace("\\", "/").split("/")
    return ("…/" if len(parts) > keep else "") + "/".join(parts[-keep:])


def _scroll(body: QWidget, rows: int, row_h: int = 64) -> QScrollArea:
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


class _CleanPanel(_Panel):
    closed = Signal()

    def __init__(self, title: str, sub: str, intro: str, note: str, action: str, read_only_reason: str = ""):
        super().__init__(680)
        self.setAccessibleName(title)
        self.read_only_reason = read_only_reason
        lay = self.lay = QVBoxLayout(self)
        lay.setContentsMargins(px(28), px(28), px(28), px(28))
        lay.setSpacing(px(16))
        self.heading = Heading(title, sub, 26, 1.05, -0.02)
        lay.addWidget(self.heading)
        lay.addWidget(_label(intro, 14, 500))
        self.body = QWidget()
        self.bl = QVBoxLayout(self.body)
        self.bl.setContentsMargins(0, 0, px(8), 0)
        self.bl.setSpacing(0)
        self.foot_top = QVBoxLayout()               # options above the buttons
        self.foot_top.setSpacing(px(6))
        foot = QHBoxLayout()
        foot.setSpacing(px(12))
        self.note = _label(note, 12, 500, "MUTE")
        foot.addWidget(self.note, 1)
        self.cancel_btn = PillButton(tr("Cancel"), 44, (20, 20), "RAISED", "INK", hover="WELL", size=14)
        self.action_btn = PillButton(action, 44, (24, 24), "ACC", "ACC_INK", hover="bright", size=14)
        self.action_label = action
        foot.addWidget(self.cancel_btn)
        foot.addWidget(self.action_btn)
        self._foot = foot
        self.cancel_btn.clicked.connect(self.closed)
        if read_only_reason:
            self.action_btn.setToolTip(read_only_reason)

    def _finish(self, rows: int, row_h: int = 64) -> None:
        self.bl.addStretch(1)
        self.scroll = _scroll(self.body, rows, row_h)
        self.lay.addWidget(self.scroll, 1)
        self.lay.addLayout(self.foot_top)
        self.lay.addLayout(self._foot)

    def _set_count(self, n: int) -> None:
        self.action_btn.setText(f"{self.action_label} {n:,}" if n else self.action_label)
        self.action_btn.updateGeometry()
        self.action_btn.setEnabled(n > 0 and not self.read_only_reason)

    def sizeHint(self):
        return QSize(self.width(), min(super().sizeHint().height(), px(740)))


# ---- duplicates -------------------------------------------------------------------------------------------------------
class _DupRow(QWidget):
    def __init__(self, track, keep: bool, size: int | None):
        super().__init__()
        self.track = track
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, px(4), 0, px(4))
        lay.setSpacing(px(12))
        self.check = CheckBox("")
        self.check.setChecked(not keep)
        self.check.setFixedWidth(px(22))
        self.check.setAccessibleName(tr("Hide {name}", name=track.display_title))
        self.check.setToolTip(tr("Ticked: hidden from the library. Unticked: kept."))
        lay.addWidget(self.check, 0, Qt.AlignmentFlag.AlignTop)
        col = QVBoxLayout()
        col.setSpacing(px(1))
        fmt = (track.file_format or os.path.splitext(track.path)[1].lstrip(".")).upper()
        meta = " · ".join(x for x in (fmt, fmt_time(track.duration), f"{size / 1e6:.1f} MB" if size else "",
                                      "moum deck" if not track.own else "moum player",
                                      (track.added_at or "")[:10]) if x)
        col.addWidget(_label(f"{track.display_title} — {track.artist}" if track.artist else track.display_title, 14, 600))
        col.addWidget(Text(meta, 11, 700, "MUTE", spacing_em=0.03))
        p = _label(_short(track.path, 4), 12, 500, "MUTE")
        p.setToolTip(plain_tip(track.path))
        col.addWidget(p)
        lay.addLayout(col, 1)


class DuplicatesPanel(_CleanPanel):
    """groups: [DupGroup]. apply_requested(hide: [Track], recycle: bool)."""

    apply_requested = Signal(list, bool)

    def __init__(self, groups: list, read_only_reason: str = ""):
        from ..library.duplicates import SAME_FILE

        n = len(groups)
        super().__init__(tr("Find duplicates"), trn("{n:,} group", "{n:,} groups", n),
                         tr("Songs that are in the library more than once: the same file in two places, or the "
                            "same song (artist, title and length) as another file. In each group the ticked songs "
                            "are hidden; the one suggested to keep is unticked (one moum deck knows, the better "
                            "format, the bigger file)."),
                         tr("Hiding only changes the moum player library (Undo in the message). The files and "
                            "moum deck are not changed."),
                         tr("Hide"), read_only_reason)
        self.groups = groups[:MAX_GROUPS]
        self.rows: list[_DupRow] = []
        for g in self.groups:
            kind = tr("Same file") if g.kind == SAME_FILE else tr("Same song, different file")
            head = Text(f"{kind} · {len(g.tracks)}", 11, 700, "ACC", spacing_em=0.06, upper=True)
            self.bl.addSpacing(px(10))
            self.bl.addWidget(head)
            for t in g.tracks:
                try:
                    size = os.path.getsize(t.path)
                except OSError:
                    size = None
                r = _DupRow(t, t is g.keep, size)
                r.check.toggled.connect(self._sync)
                self.rows.append(r)
                self.bl.addWidget(r)
        self.recycle = CheckBox(tr("Also move the hidden songs' files to the Recycle Bin"))
        self.recycle.setToolTip(tr("Only files of songs added to moum player. Files moum deck knows are never "
                                   "deleted.") + "\n" +
                                tr("Files on a drive without a Recycle Bin (network drives, many USB drives) and "
                                   "files a kept song also uses are only hidden, never deleted."))
        self.foot_top.addWidget(self.recycle)
        self._finish(len(self.rows) + len(self.groups), 60)
        self.action_btn.clicked.connect(self.request_apply)
        self._sync()

    def picks(self) -> list:
        out, seen = [], set()
        for r in self.rows:
            if r.check.isChecked() and r.track.id not in seen:
                seen.add(r.track.id)
                out.append(r.track)
        return out

    def _sync(self, *_a) -> None:
        self._set_count(len(self.picks()))

    def request_apply(self) -> None:
        if self.action_btn.isEnabled():
            self.apply_requested.emit(self.picks(), self.recycle.isChecked())


# ---- missing files ----------------------------------------------------------------------------------------------------
class _MissRow(QWidget):
    locate = Signal(object)

    def __init__(self, prop):
        super().__init__()
        self.prop = prop
        r = prop.row
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, px(6), 0, px(6))
        lay.setSpacing(px(12))
        self.check = CheckBox("")
        self.check.setFixedWidth(px(22))
        lay.addWidget(self.check, 0, Qt.AlignmentFlag.AlignTop)
        col = QVBoxLayout()
        col.setSpacing(px(2))
        name = r.title or os.path.basename(r.path)
        col.addWidget(_label(f"{name} — {r.artist}" if r.artist else name, 14, 600))
        old = _label(tr("Was: {path}", path=_short(r.path, 4)), 12, 500, "MUTE")
        old.setToolTip(plain_tip(r.path))
        col.addWidget(old)
        self.new = _label("", 12, 600)
        col.addWidget(self.new)
        lay.addLayout(col, 1)
        self.locate_btn = PillButton(tr("Locate…"), 32, (12, 12), "RAISED", "INK", hover="WELL", size=12)
        self.locate_btn.setAccessibleName(tr("Locate {name}", name=name))
        self.locate_btn.clicked.connect(lambda: self.locate.emit(self))
        lay.addWidget(self.locate_btn, 0, Qt.AlignmentFlag.AlignTop)
        self.set_new(prop.new_path, prop.how)

    def set_new(self, path: str | None, how: str = "") -> None:
        self.prop.new_path, self.prop.how = path, how
        if path:
            self.new.setText(tr("Found: {path}", path=_short(path, 4)))
            self.new.setStyleSheet(f"color: {theme.ACC}; background: transparent;")
            self.new.setToolTip(plain_tip(path))
        else:
            self.new.setText(tr("Not found yet."))
            self.new.setStyleSheet(f"color: {theme.WARN}; background: transparent;")
            self.new.setToolTip("")
        self.check.setEnabled(bool(path))
        self.check.setChecked(bool(path))


class RelinkPanel(_CleanPanel):
    """props: [relink.Proposal] (new_path None = not found). search_requested() asks for a folder;
    locate_requested(row) for one file; apply_requested([(old, new)])."""

    search_requested = Signal()
    locate_requested = Signal(object)
    apply_requested = Signal(list)

    def __init__(self, props: list, read_only_reason: str = ""):
        n = len(props)
        super().__init__(tr("Find missing files"), trn("{n:,} song", "{n:,} songs", n),
                         tr("These songs' files are not where moum player has them. Search a folder (a moved "
                            "music folder, another drive) or locate a file yourself: a file with the same name "
                            "(or the same size) is suggested. Relink keeps the song's edits, added date and play "
                            "count."),
                         tr("Only the moum player library is changed. Files are not moved, and moum deck is "
                            "not changed."),
                         tr("Relink"), read_only_reason)
        self.search_btn = PillButton(tr("Search folder…"), 44, (20, 20), "RAISED", "INK", hover="WELL", size=14)
        self._foot.insertWidget(1, self.search_btn)
        self.search_btn.clicked.connect(self.search_requested)
        self.rows: list[_MissRow] = []
        for p in props[:MAX_ROWS]:
            r = _MissRow(p)
            r.check.toggled.connect(self._sync)
            r.locate.connect(self.locate_requested)
            self.rows.append(r)
            self.bl.addWidget(r)
        self._finish(len(self.rows), 76)
        self.action_btn.clicked.connect(self.request_apply)
        self._sync()

    def set_proposals(self, props: list) -> None:
        by_key = {p.row.key: p for p in props}
        for r in self.rows:
            p = by_key.get(r.prop.row.key)
            if p is not None and p.new_path and not r.prop.new_path:
                r.set_new(p.new_path, p.how)
        self._sync()

    def moves(self) -> list[tuple[str, str]]:
        return [(r.prop.row.path, r.prop.new_path) for r in self.rows if r.check.isChecked() and r.prop.new_path]

    def found(self) -> int:
        return sum(1 for r in self.rows if r.prop.new_path)

    def _sync(self, *_a) -> None:
        self._set_count(len(self.moves()))

    def request_apply(self) -> None:
        if self.action_btn.isEnabled():
            self.apply_requested.emit(self.moves())
