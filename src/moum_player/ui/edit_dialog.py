"""Edit properties (one song) / Edit album (all its songs) - the mock-up's dialog, shown on the
window's overlay layer (widgets.Overlay): 640 wide, --paper, radius 28, padding 28, gap 20.

Header 88 px cover + two-line 26 px heading (album: Change artwork… / Remove), fields in a 2-column
grid (labels 11/700, inputs 40 px --raised radius 12), Source chips, the --ground info box (FILE,
and for a song BPM · KEY from moum deck - not editable), "Also write tags to file" + Cancel / Save,
and the note "Saved to the moum player library. moum deck is not changed."

Only the form lives here. MainWindow fills it, and on `save_requested(values, write_tags)` stores
the values in player.db (and, if ticked and confirmed, writes the file tags). Ticking "Also write
tags to file" makes Save show a confirmation first (ConfirmPanel), since that changes the files."""
from __future__ import annotations

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QFontMetricsF
from PySide6.QtWidgets import QGridLayout, QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget

from ..library.player_db import SOURCE_NAMES, SOURCES
from . import theme
from .i18n import tr
from .shell import ArtView
from .theme import px
from .widgets import CheckBox, ChoiceChip, Heading, PillButton, Text, Tile, field

TRACK_FIELDS = (("title", "Title", 2), ("artist", "Artist", 1), ("album_artist", "Album artist", 1),
                ("album", "Album", 1), ("genre", "Genre", 1), ("track_no", "Track #", 1), ("year", "Year", 1))
ALBUM_FIELDS = (("album", "Album", 2), ("album_artist", "Album artist", 2), ("year", "Year", 1), ("genre", "Genre", 1))
# several songs at once (P2): only what is usually shared; a field left as it is stays as it is on every song
MULTI_FIELDS = (("artist", "Artist", 1), ("album_artist", "Album artist", 1), ("album", "Album", 2),
                ("genre", "Genre", 1), ("year", "Year", 1))
MIXED = "Mixed"
INT_LIMITS = {"track_no": 999, "year": 9999}


def _label(text: str) -> Text:
    return Text(text, 11, 700, "MUTE", spacing_em=0.06)


def _note(text: str, size: float = 12) -> QLabel:
    lab = QLabel(text)
    lab.setWordWrap(True)
    lab.setFont(theme.font(size, 500))
    lab.setStyleSheet(f"color: {theme.MUTE}; background: transparent;")
    return lab


class _Panel(QWidget):
    """Fixed-width panel whose height follows its layout."""

    def __init__(self, width: float, parent=None):
        super().__init__(parent)
        self.setFixedWidth(px(width))
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)

    def sizeHint(self):
        lay = self.layout()
        h = lay.heightForWidth(self.width()) if lay.hasHeightForWidth() else lay.sizeHint().height()
        return QSize(self.width(), max(h, lay.minimumSize().height()))


class EditPanel(_Panel):
    """kind "track" | "album" | "multi" (several selected songs). values: the fields' current (shown)
    values + "source"; for "multi" a field whose songs differ is None and listed in `mixed` (shown
    empty with the placeholder "Mixed"; left empty it is not changed). `garbled`: {field: suggested
    repair} for text that looks garbled (library/mojibake.py) - offered with "Use suggestions"."""

    save_requested = Signal(dict, bool)
    cancel_requested = Signal()
    change_artwork = Signal()
    remove_artwork = Signal()

    def __init__(self, kind: str, sub: str, values: dict, file_text: str, deck_text: str = "",
                 art_name: str = "", art_path: str | None = None, can_remove_art: bool = False,
                 read_only_reason: str = "", mixed=(), garbled: dict | None = None, parent=None):
        super().__init__(640, parent)
        self.kind = kind
        self.initial = dict(values)
        self.mixed = set(mixed)
        self.garbled = dict(garbled or {})
        self.setAccessibleName("Edit album" if kind == "album" else "Edit properties")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(px(28), px(28), px(28), px(28))
        lay.setSpacing(px(20))

        head = QHBoxLayout()
        head.setSpacing(px(18))
        self.art = ArtView(88, 16, 20, corner=True, pad=10)
        self.art.set_art(art_name or sub, art_path)
        head.addWidget(self.art, 0, Qt.AlignmentFlag.AlignVCenter)
        hcol = QVBoxLayout()
        hcol.setSpacing(px(10))
        hcol.addStretch(1)
        self.heading = Heading("Edit album" if kind == "album" else "Edit properties", sub, 26, 1.05, -0.02)
        hcol.addWidget(self.heading)
        self.art_btn = self.art_remove = None
        if kind in ("album", "multi"):
            row = QHBoxLayout()
            row.setSpacing(px(6))
            self.art_btn = PillButton("Change artwork…", 30, (14, 14), "RAISED", "INK", hover="WELL", size=12)
            self.art_remove = PillButton("Remove", 30, (14, 14), "", "MUTE", hover="RAISED", size=12)
            self.art_remove.setToolTip(tr("Use the cover from the files again."))
            self.art_remove.setEnabled(can_remove_art)
            self.art_btn.clicked.connect(self.change_artwork)
            self.art_remove.clicked.connect(self.remove_artwork)
            row.addWidget(self.art_btn)
            row.addWidget(self.art_remove)
            row.addStretch(1)
            hcol.addLayout(row)
        hcol.addStretch(1)
        head.addLayout(hcol, 1)
        lay.addLayout(head)

        grid = QGridLayout()
        grid.setHorizontalSpacing(px(14))
        grid.setVerticalSpacing(px(12))
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        self.fields = {}
        r = c = 0
        spec = {"track": TRACK_FIELDS, "album": ALBUM_FIELDS, "multi": MULTI_FIELDS}[kind]
        for key, label, span in spec:
            box = QVBoxLayout()
            box.setSpacing(px(6))
            box.addWidget(_label(label))
            v = values.get(key)
            e = field("" if v is None else str(v))
            e.setAccessibleName(label)
            if key in self.mixed:
                e.setPlaceholderText(MIXED)
                e.setToolTip(tr("The selected songs differ here. Leave it empty to keep each song's own value."))
            if key in INT_LIMITS:
                e.setMaxLength(4 if key == "year" else 3)
                e.textChanged.connect(lambda _t, e=e: self._mark(e, False))
            self.fields[key] = e
            box.addWidget(e)
            if c + span > 2:
                r, c = r + 1, 0
            grid.addLayout(box, r, c, 1, span)
            c += span
            if c >= 2:
                r, c = r + 1, 0
        src = QVBoxLayout()
        src.setSpacing(px(6))
        src.addWidget(_label("Source"))
        chips = QHBoxLayout()
        chips.setSpacing(px(6))
        self.chips: dict[str, ChoiceChip] = {}
        for k in SOURCES:
            ch = ChoiceChip(SOURCE_NAMES[k])
            ch.setChecked(values.get("source") == k)
            ch.clicked.connect(lambda _c=False, k=k: self._pick_source(k))
            chips.addWidget(ch)
            self.chips[k] = ch
        chips.addStretch(1)
        src.addLayout(chips)
        grid.addLayout(src, r + (1 if c else 0), 0, 1, 2)
        lay.addLayout(grid)
        self.garbled_box = self.use_fix_btn = None
        shown = {k: v for k, v in self.garbled.items() if k in self.fields}
        if shown:
            gb = Tile("ACC_SOFT", 16)
            gl = QHBoxLayout(gb)
            gl.setContentsMargins(px(16), px(10), px(10), px(10))
            gl.setSpacing(px(12))
            k0, v0 = next(iter(shown.items()))
            msg = _note(tr("Some tags look garbled (Japanese text read with the wrong encoding). Suggested: "
                           "“{fixed}”.", fixed=v0), 13)
            msg.setStyleSheet(f"color: {theme.INK}; background: transparent;")
            gl.addWidget(msg, 1)
            self.use_fix_btn = PillButton("Use suggestions", 32, (14, 14), "INK", "PAPER", hover="bright", size=12)
            self.use_fix_btn.setAccessibleName("Use suggestions")
            self.use_fix_btn.clicked.connect(self.use_suggestions)
            gl.addWidget(self.use_fix_btn, 0, Qt.AlignmentFlag.AlignVCenter)
            lay.addWidget(gb)
            self.garbled_box = gb

        info = Tile("GROUND", 16)
        il = QGridLayout(info)
        il.setContentsMargins(px(16), px(14), px(16), px(14))
        il.setHorizontalSpacing(px(12))
        il.setVerticalSpacing(px(8))
        il.setColumnMinimumWidth(0, px(72))
        il.setColumnStretch(1, 1)
        il.addWidget(_label("FILE"), 0, 0)
        self.file_text = Text(file_text, 13, 500, "INK")
        self.file_text.setToolTip(file_text)
        il.addWidget(self.file_text, 0, 1)
        if kind == "track":
            il.addWidget(_label("BPM · KEY"), 1, 0)
            dk = QHBoxLayout()
            dk.setSpacing(px(10))
            self.deck_text = Text(deck_text or "—", 13, 600, "INK")
            self.deck_text.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
            dk.addWidget(self.deck_text)
            self.deck_note = Text(tr("From moum deck analysis. Change it in moum deck."), 13, 500, "MUTE")
            dk.addWidget(self.deck_note, 1)
            il.addLayout(dk, 1, 1)
        lay.addWidget(info)

        foot = QHBoxLayout()
        foot.setSpacing(px(12))
        self.tags = CheckBox("Also write tags to file")
        self.tags.setToolTip(tr("Off: only the moum player library changes. On: the tags inside the music "
                                "files are rewritten too (you are asked first)."))
        foot.addWidget(self.tags)
        foot.addStretch(1)
        self.cancel_btn = PillButton("Cancel", 44, (20, 20), "RAISED", "INK", hover="WELL", size=14)
        self.save_btn = PillButton("Save", 44, (24, 24), "ACC", "ACC_INK", hover="bright", size=14)
        foot.addWidget(self.cancel_btn)
        foot.addWidget(self.save_btn)
        lay.addLayout(foot)
        self.note = _note(tr("Saved to the moum player library. moum deck is not changed."))
        lay.addWidget(self.note)
        if read_only_reason:
            self.save_btn.setEnabled(False)
            self.save_btn.setToolTip(read_only_reason)
        self.cancel_btn.clicked.connect(self.cancel_requested)
        self.save_btn.clicked.connect(self.request_save)
        for e in self.fields.values():
            e.returnPressed.connect(self.request_save)

    # ---- values -----------------------------------------------------------------------------------------
    def use_suggestions(self) -> None:
        """Put the suggested repairs of garbled tags into the fields (saved with Save, like any edit)."""
        for k, v in self.garbled.items():
            e = self.fields.get(k)
            if e is not None:
                e.setText(v)
        if self.use_fix_btn is not None:
            self.use_fix_btn.setEnabled(False)

    def _pick_source(self, key: str) -> None:
        on = self.chips[key].isChecked()
        for k, ch in self.chips.items():
            if k != key and ch.isChecked():
                ch.setChecked(False)
        self.chips[key].setChecked(on)        # clicking the selected chip again clears the source

    def source(self) -> str | None:
        return next((k for k, ch in self.chips.items() if ch.isChecked()), None)

    def set_source(self, key: str | None) -> None:
        for k, ch in self.chips.items():
            ch.setChecked(k == key)

    def _mark(self, e, bad: bool) -> None:
        if (e.property("invalid") is True) != bad:
            e.setProperty("invalid", bad)
            e.style().unpolish(e)
            e.style().polish(e)

    def values(self) -> dict | None:
        """The form's values (str / int / None), or None when a number field is not a number."""
        out, ok = {}, True
        for k, e in self.fields.items():
            t = e.text().strip()
            if k in INT_LIMITS:
                if not t:
                    out[k] = None
                elif t.isdecimal() and 0 < int(t) <= INT_LIMITS[k]:
                    out[k] = int(t)
                else:
                    self._mark(e, True)
                    ok = False
            else:
                out[k] = t
        out["source"] = self.source()
        return out if ok else None

    def changed_fields(self, vals: dict) -> set[str]:
        return {k for k, v in vals.items() if (v if v not in ("",) else None) != (self.initial.get(k) or None)}

    def request_save(self) -> None:
        if not self.save_btn.isEnabled():
            return
        vals = self.values()
        if vals is None:
            return
        self.save_requested.emit(vals, self.tags.isChecked())

    def first_field(self):
        return next(iter(self.fields.values()))


class ConfirmPanel(_Panel):
    """"Write tags to files?" - shown before anything is written into the music files."""

    confirmed = Signal()
    back = Signal()

    def __init__(self, n_files: int, formats: str, unsupported: int = 0, parent=None):
        super().__init__(520, parent)
        self.setAccessibleName("Write tags to files")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(px(28), px(28), px(28), px(28))
        lay.setSpacing(px(16))
        self.heading = Heading("Write tags to files?", f"{n_files:,} file{'s' if n_files != 1 else ''}"
                               + (f" · {formats}" if formats else ""), 26, 1.05, -0.02)
        lay.addWidget(self.heading)
        para = _note(tr("The tags inside the music files are rewritten. This cannot be undone in moum player. "
                        "The moum deck database is not changed."), 14)
        para.setStyleSheet(f"color: {theme.INK}; background: transparent;")
        lay.addWidget(para)
        if unsupported:
            lay.addWidget(_note(tr("{n} file(s) of this selection cannot get tags (format not supported); "
                                   "only the moum player library changes for them.", n=unsupported), 13))
        row = QHBoxLayout()
        row.setSpacing(px(12))
        row.addStretch(1)
        self.back_btn = PillButton("Cancel", 44, (20, 20), "RAISED", "INK", hover="WELL", size=14)
        self.ok_btn = PillButton("Write tags", 44, (24, 24), "ACC", "ACC_INK", hover="bright", size=14)
        row.addWidget(self.back_btn)
        row.addWidget(self.ok_btn)
        lay.addLayout(row)
        self.back_btn.clicked.connect(self.back)
        self.ok_btn.clicked.connect(self.confirmed)


def line_height(size: float, weight: int = 500) -> int:
    return int(round(QFontMetricsF(theme.font(size, weight)).height()))
