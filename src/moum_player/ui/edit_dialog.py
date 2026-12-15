"""Edit properties (one song) / Edit album (all its songs) - the mock-up's dialog, shown on the
window's overlay layer (widgets.Overlay): 640 wide, --paper, radius 28, padding 28, gap 20.

Header 88 px cover + two-line 26 px heading (album: Change artwork… / Remove), fields in a 2-column
grid (labels 11/700, inputs 40 px --raised radius 12), Source chips, the --ground info box (FILE,
and for a song BPM · KEY from moum deck - not editable), "Also write tags to file" + Cancel / Save,
and the note "Saved to moum player and, when ticked, to the files. moum deck's tags are not changed." (U-9: the
stars and the plays do go to moum deck, so "moum deck is not changed" read as if they did not). A song (and several
songs) also has the stars under the heading, and Composer / Comment (U-9).

Only the form lives here. MainWindow fills it, and on `save_requested(values, write_tags)` stores
the values in player.db (and, if ticked and confirmed, writes the file tags). Ticking "Also write
tags to file" makes Save show a confirmation first (ConfirmPanel), since that changes the files."""
from __future__ import annotations

from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QFontMetricsF
from PySide6.QtWidgets import QGridLayout, QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget

from ..library import purchase_sources as psrc
from ..library.player_db import PlayerDBError
from . import theme
from .i18n import tr, trn
from .shell import ArtView
from .theme import px, pxf, qc
from .widgets import (CheckBox, ChoiceChip, FitScroll, Heading, NoteField, PillButton, Text, Tile, field, painter,
                      plain_tip, wrap_label)

TRACK_FIELDS = (("title", "Title", 2), ("artist", "Artist", 1), ("album_artist", "Album artist", 1),
                ("album", "Album", 1), ("genre", "Genre", 1), ("track_no", "Track #", 1), ("disc_no", "Disc", 1),
                ("year", "Year", 1), ("composer", "Composer", 1), ("comment", "Comment", 2))
ALBUM_FIELDS = (("album", "Album", 2), ("album_artist", "Album artist", 2), ("year", "Year", 1), ("genre", "Genre", 1))
# several songs at once (P2): only what is usually shared; a field left as it is stays as it is on every song
MULTI_FIELDS = (("artist", "Artist", 1), ("album_artist", "Album artist", 1), ("album", "Album", 2),
                ("genre", "Genre", 1), ("year", "Year", 1), ("disc_no", "Disc", 1), ("composer", "Composer", 1),
                ("comment", "Comment", 2))
# purchase details + label / catalog number (player.db only, never in the files or deck); every kind has them
PURCHASE_FIELDS = (("label", "Label", 1), ("catalog_no", "Catalog #", 1), ("purchase_date", "Purchased", 1),
                   ("price", "Price", 1))
PURCHASE_KEYS = ("label", "catalog_no", "purchase_date", "price", "currency")
MIXED = "Mixed"
INT_LIMITS = {"track_no": 999, "year": 9999, "disc_no": 99, "disc_total": 99}
NOTE_MAX = 1000          # composer / comment: library/tags.MAX_TAG_TEXT


def _label(text: str) -> Text:
    return Text(tr(text), 11, 700, "MUTE", spacing_em=0.06)


def _note(text: str, size: float = 12) -> QLabel:
    return wrap_label(text, size, 500, "MUTE")


class StarField(QWidget):
    """The song's stars in Edit properties (U-9): five stars, a click on the n-th gives n (on the star it already has:
    none, like the RATING column and the song menu). Keys: Left / Right one star less / more, 0-5 that many, Delete
    none. `stars` None = the selected songs differ (all hollow, left alone unless a star is picked)."""

    STAR_W = 22

    def __init__(self, stars: int | None, parent=None):
        super().__init__(parent)
        self.initial = stars
        self.stars = stars
        self._hover: int | None = None
        self._focus_kbd = False
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMouseTracking(True)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName(tr("Rating"))
        self.setToolTip(tr("Click a star to rate. Click the same star again to take the stars away."))
        self._describe()

    def sizeHint(self) -> QSize:
        return QSize(px(self.STAR_W * 5 + 12), px(30))

    def minimumSizeHint(self) -> QSize:
        return self.sizeHint()

    def changed(self) -> bool:
        return self.stars is not None and self.stars != self.initial

    def set_stars(self, n: int | None) -> None:
        self.stars = None if n is None else max(0, min(5, int(n)))
        self._describe()
        self.update()

    def _describe(self) -> None:
        self.setAccessibleDescription(tr(MIXED) if self.stars is None else
                                      (trn("{n} star", "{n} stars", self.stars) if self.stars else tr("No stars")))

    def _star_rect(self, i: int) -> QRectF:
        w = pxf(self.STAR_W)
        return QRectF(pxf(6) + i * w, 0, w, self.height())

    def star_at(self, x: float) -> int | None:
        for i in range(5):
            r = self._star_rect(i)
            if r.left() <= x < r.right():
                return i + 1
        return None

    def pick(self, n: int) -> None:
        self.set_stars(0 if self.stars == n else n)

    def mouseMoveEvent(self, e):
        n = self.star_at(e.position().x())
        if n != self._hover:
            self._hover = n
            self.update()

    def leaveEvent(self, e):
        self._hover = None
        self.update()

    def mouseReleaseEvent(self, e):
        n = self.star_at(e.position().x()) if e.button() == Qt.MouseButton.LeftButton else None
        if n is not None and self.isEnabled():
            self.pick(n)

    def keyPressEvent(self, e):
        k, cur = e.key(), self.stars or 0
        if k in (Qt.Key.Key_Right, Qt.Key.Key_Up):
            self.set_stars(min(5, cur + 1))
        elif k in (Qt.Key.Key_Left, Qt.Key.Key_Down):
            self.set_stars(max(0, cur - 1))
        elif Qt.Key.Key_0 <= k <= Qt.Key.Key_5:
            self.set_stars(k - Qt.Key.Key_0)
        elif k in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            self.set_stars(0)
        else:
            super().keyPressEvent(e)
            return
        e.accept()

    def focusInEvent(self, e):
        self._focus_kbd = e.reason() in (Qt.FocusReason.TabFocusReason, Qt.FocusReason.BacktabFocusReason)
        self.update()
        super().focusInEvent(e)

    def focusOutEvent(self, e):
        self._focus_kbd = False
        self.update()
        super().focusOutEvent(e)

    def paintEvent(self, e):
        p = painter(self)
        if self.hasFocus() and self._focus_kbd:
            from PySide6.QtGui import QPen
            p.setPen(QPen(qc("ACC"), pxf(2)))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(QRectF(self.rect()).adjusted(pxf(1), pxf(1), -pxf(1), -pxf(1)), pxf(10), pxf(10))
        p.setFont(theme.font(18, 600))
        lit = self._hover if self._hover is not None and self.isEnabled() else (self.stars or 0)
        for i in range(5):
            on = i < lit
            p.setPen(qc("ACC" if on and self.isEnabled() else "SOFT"))
            p.drawText(self._star_rect(i), int(Qt.AlignmentFlag.AlignCenter), "★" if on else "☆")
        p.end()


class Panel(QWidget):
    """Fixed-width panel whose height follows its layout."""

    def __init__(self, width: float, parent=None):
        super().__init__(parent)
        self.setFixedWidth(px(width))
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)

    def sizeHint(self):
        lay = self.layout()
        h = lay.heightForWidth(self.width()) if lay.hasHeightForWidth() else lay.sizeHint().height()
        return QSize(self.width(), max(h, lay.minimumSize().height()))


class EditPanel(Panel):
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
        self.setAccessibleName(tr("Edit album") if kind == "album" else tr("Edit properties"))
        lay = QVBoxLayout(self)                    # the form scrolls (FitScroll); the buttons below stay in view
        lay.setContentsMargins(px(28), px(28), px(28), px(28))
        lay.setSpacing(px(20))
        body = QWidget()
        blay = QVBoxLayout(body)
        blay.setContentsMargins(0, 0, 0, 0)
        blay.setSpacing(px(16))

        head = QHBoxLayout()
        head.setSpacing(px(18))
        self.art = ArtView(88, 16, 20, corner=True, pad=10)
        self.art.set_art(art_name or sub, art_path)
        head.addWidget(self.art, 0, Qt.AlignmentFlag.AlignVCenter)
        hcol = QVBoxLayout()
        hcol.setSpacing(px(10))
        hcol.addStretch(1)
        self.heading = Heading(tr("Edit album") if kind == "album" else tr("Edit properties"), sub, 26, 1.05, -0.02)
        hcol.addWidget(self.heading)
        self.stars = None                       # the song's stars go under the heading (made below, after the fields)
        self.art_btn = self.art_remove = None
        if kind in ("album", "multi"):
            row = QHBoxLayout()
            row.setSpacing(px(6))
            self.art_btn = PillButton(tr("Change artwork…"), 30, (14, 14), "RAISED", "INK", hover="WELL", size=12)
            self.art_remove = PillButton(tr("Remove"), 30, (14, 14), "", "MUTE", hover="RAISED", size=12)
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
        blay.addLayout(head)

        grid = QGridLayout()
        grid.setHorizontalSpacing(px(14))
        grid.setVerticalSpacing(px(10))
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        self.fields = {}
        r = c = 0
        spec = {"track": TRACK_FIELDS, "album": ALBUM_FIELDS, "multi": MULTI_FIELDS}[kind] + PURCHASE_FIELDS
        for key, label, span in spec:
            box = QVBoxLayout()
            box.setSpacing(px(6))
            box.addWidget(_label(label))
            e = self._make_field(key, label, values)
            if key == "disc_no":                       # "n / total": two small fields in one cell
                drow = QHBoxLayout()
                drow.setSpacing(px(8))
                e.setPlaceholderText(tr(MIXED) if key in self.mixed else tr("Disc #"))
                e2 = self._make_field("disc_total", "Total discs", values)
                e2.setPlaceholderText(tr(MIXED) if "disc_total" in self.mixed else tr("Total"))
                self.fields["disc_total"] = e2
                drow.addWidget(e, 1)
                drow.addWidget(Text("/", 14, 600, "MUTE"))
                drow.addWidget(e2, 1)
                self.fields[key] = e
                box.addLayout(drow)
                if c + span > 2:
                    r, c = r + 1, 0
                grid.addLayout(box, r, c, 1, span)
                c += span
                if c >= 2:
                    r, c = r + 1, 0
                continue
            if key in ("purchase_date", "price"):
                if key not in self.mixed:
                    e.setPlaceholderText("2024-03-05" if key == "purchase_date" else "¥1,500 / $9.99")
                e.setToolTip(tr("Kept in the moum player library only (not written to the files)."))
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
        self.add_source_cb = None             # MainWindow: name -> new source key (raises PlayerDBError)
        self.chips: dict[str, ChoiceChip] = {}
        self.chip_box = QVBoxLayout()
        self.chip_box.setSpacing(px(6))
        src.addLayout(self.chip_box)
        self._build_chips(values.get("source"))
        self.add_row = QWidget()
        ar = QHBoxLayout(self.add_row)
        ar.setContentsMargins(0, 0, 0, 0)
        ar.setSpacing(px(8))
        self.add_edit = field("")
        self.add_edit.setPlaceholderText(tr("New source name"))
        self.add_edit.setAccessibleName(tr("New source name"))
        self.add_edit.setMaxLength(psrc.MAX_NAME)
        self.add_edit.returnPressed.connect(self.add_source_now)
        self.add_ok = PillButton(tr("Add"), 40, (18, 18), "INK", "PAPER", hover="bright", size=13)
        self.add_cancel = PillButton(tr("Cancel"), 40, (16, 16), "RAISED", "INK", hover="WELL", size=13)
        self.add_ok.clicked.connect(self.add_source_now)
        self.add_cancel.clicked.connect(lambda: self._show_add(False))
        ar.addWidget(self.add_edit, 1)
        ar.addWidget(self.add_ok)
        ar.addWidget(self.add_cancel)
        self.add_row.hide()
        src.addWidget(self.add_row)
        self.add_error = _note("", 12)
        self.add_error.hide()
        src.addWidget(self.add_error)
        grid.addLayout(src, r + (1 if c else 0), 0, 1, 2)
        blay.addLayout(grid)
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
            self.use_fix_btn = PillButton(tr("Use suggestions"), 32, (14, 14), "INK", "PAPER", hover="bright", size=12)
            self.use_fix_btn.setAccessibleName(tr("Use suggestions"))
            self.use_fix_btn.clicked.connect(self.use_suggestions)
            gl.addWidget(self.use_fix_btn, 0, Qt.AlignmentFlag.AlignVCenter)
            blay.addWidget(gb)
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
        self.file_text.setToolTip(plain_tip(file_text))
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
        blay.addWidget(info)
        self.scroll = FitScroll(body, px(640) - 2 * px(28))
        lay.addWidget(self.scroll)

        foot = QHBoxLayout()
        foot.setSpacing(px(12))
        self.tags = CheckBox(tr("Also write tags to file"))
        self.tags.setToolTip(tr("Off: only the moum player library changes. On: the tags inside the music "
                                "files are rewritten too (remembered in Settings)."))
        foot.addWidget(self.tags)
        foot.addStretch(1)
        self.cancel_btn = PillButton(tr("Cancel"), 44, (20, 20), "RAISED", "INK", hover="WELL", size=14)
        self.save_btn = PillButton(tr("Save"), 44, (24, 24), "ACC", "ACC_INK", hover="bright", size=14)
        foot.addWidget(self.cancel_btn)
        foot.addWidget(self.save_btn)
        lay.addLayout(foot)
        self.note = _note(tr("Tags are saved to moum player (and to the files when ticked). moum deck's tags are not "
                             "changed."))
        lay.addWidget(self.note)
        if read_only_reason:
            self.save_btn.setEnabled(False)
            self.save_btn.setToolTip(read_only_reason)
        self.cancel_btn.clicked.connect(self.cancel_requested)
        self.save_btn.clicked.connect(self.request_save)
        for e in self.fields.values():
            e.returnPressed.connect(self.request_save)          # the comment: Ctrl+Enter (Enter is a new line)
        self._initial_text = {k: e.text().strip() for k, e in self.fields.items()}
        if kind in ("track", "multi"):
            # made after the fields, so Tab (the overlay's focus chain goes by the order the widgets were made) goes
            # through the text fields first - Title is where the dialog starts - and then to the stars
            self.stars = StarField(None if "rating" in self.mixed else int(values.get("rating") or 0))
            if read_only_reason:
                self.stars.setEnabled(False)
            hcol.insertWidget(2, self.stars, 0, Qt.AlignmentFlag.AlignLeft)

    # ---- values -----------------------------------------------------------------------------------------
    def _make_field(self, key: str, label: str, values: dict):
        v = values.get(key)
        e = NoteField("" if v is None else str(v), lines=2) if key == "comment" else field("" if v is None else str(v))
        if key == "composer":
            e.setMaxLength(NOTE_MAX)
        elif key == "comment":
            e.setToolTip(tr("Enter makes a new line. Ctrl+Enter saves."))
        e.setAccessibleName(tr(label))
        if key in self.mixed:
            e.setPlaceholderText(tr(MIXED))
            e.setToolTip(tr("The selected songs differ here. Leave it empty to keep each song's own value."))
        if key in INT_LIMITS:
            e.setMaxLength(4 if key == "year" else (2 if key.startswith("disc") else 3))
            e.textChanged.connect(lambda _t, e=e: self._mark(e, False))
        return e

    def use_suggestions(self) -> None:
        """Put the suggested repairs of garbled tags into the fields (saved with Save, like any edit)."""
        for k, v in self.garbled.items():
            e = self.fields.get(k)
            if e is not None:
                e.setText(v)
        if self.use_fix_btn is not None:
            self.use_fix_btn.setEnabled(False)

    def _build_chips(self, selected: str | None) -> None:
        """One chip per visible source (in the user's order; a hidden source the songs already have stays so it
        can be seen and changed) + "+ Add…", wrapped over rows to fit the dialog."""
        while self.chip_box.count():
            it = self.chip_box.takeAt(0)
            lay = it.layout()
            if lay is not None:
                while lay.count():
                    w = lay.takeAt(0).widget()
                    if w is not None:
                        w.hide()
                        w.deleteLater()
        self.chips = {}
        srcs = [s for s in psrc.all_sources() if not s.hidden or s.key == selected]
        widgets: list[tuple[str, PillButton]] = []
        for s in srcs:
            ch = ChoiceChip(psrc.source_label(s.key))
            ch.setChecked(selected == s.key)
            ch.clicked.connect(lambda _c=False, k=s.key: self._pick_source(k))
            self.chips[s.key] = ch
            widgets.append((s.key, ch))
        self.add_chip = PillButton(tr("+ Add…"), 32, (14, 14), "", "MUTE", hover="RAISED", size=13, weight=700)
        self.add_chip.setAccessibleName(tr("Add a source"))
        self.add_chip.setToolTip(tr("Add a purchase source of your own and use it for these songs."))
        self.add_chip.clicked.connect(lambda: self._show_add(True))
        widgets.append(("", self.add_chip))
        avail = px(640) - 2 * px(28)
        row, used, rows = [], 0, []
        for _k, w in widgets:
            wid = w.sizeHint().width() + px(6)
            if row and used + wid > avail:
                rows.append(row)
                row, used = [], 0
            row.append(w)
            used += wid
        if row:
            rows.append(row)
        for r in rows:
            h = QHBoxLayout()
            h.setSpacing(px(6))
            for w in r:
                h.addWidget(w)
            h.addStretch(1)
            self.chip_box.addLayout(h)

    def _show_add(self, on: bool) -> None:
        self.add_row.setVisible(on)
        self.add_error.hide()
        if on:
            self.add_edit.setFocus()
        else:
            self.add_edit.clear()
        self.updateGeometry()

    def add_source_now(self) -> str | None:
        """The "+ Add…" row: create the source (or pick the existing one of that name) and select it."""
        name = " ".join(self.add_edit.text().split())
        if not name:
            return None
        low = name.casefold()
        for s in psrc.all_sources():
            if low in psrc.name_variants(s.key, s.name, s.builtin):
                self._select_new(s.key)
                return s.key
        if self.add_source_cb is None:
            return None
        try:
            key = self.add_source_cb(name)
        except PlayerDBError as exc:
            self.add_error.setText(psrc.error_text(exc))
            self.add_error.show()
            return None
        self._select_new(key)
        return key

    def _select_new(self, key: str) -> None:
        self._build_chips(key)
        self._show_add(False)
        self.updateGeometry()
        self.adjustSize()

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
        from ..library.overrides import parse_date, parse_price

        out, ok = {}, True
        for k, e in self.fields.items():
            t = e.text().strip()
            if k == "purchase_date":
                try:
                    out[k] = parse_date(t)
                except ValueError:
                    self._mark(e, True)
                    ok = False
            elif k == "price":
                try:
                    price, cur = parse_price(t)
                except ValueError:
                    self._mark(e, True)
                    ok = False
                else:
                    out["price"] = price
                    # no currency typed: keep the one the song had (¥ when none)
                    out["currency"] = cur or (self.initial.get("currency") or "JPY")
            elif k in INT_LIMITS:
                if not t:
                    out[k] = None
                elif t.isdecimal() and 0 < int(t) <= INT_LIMITS[k]:
                    out[k] = int(t)
                else:
                    self._mark(e, True)
                    ok = False
            elif k == "comment":
                out[k] = t[:NOTE_MAX]
            else:
                out[k] = t
        out["source"] = self.source()
        return out if ok else None

    def changed_fields(self, vals: dict) -> set[str]:
        out = {k for k, v in vals.items() if k not in ("price", "currency", "purchase_date")
               and (v if v not in ("",) else None) != (self.initial.get(k) or None)}
        for k in ("purchase_date", "price"):         # compared as typed (the price is shown formatted)
            e = self.fields.get(k)
            if e is not None and e.text().strip() != self._initial_text.get(k, ""):
                out.add(k)
                if k == "price":
                    out.add("currency")
        return out

    def rating_change(self) -> int | None:
        """The stars picked here (0-5), or None when they were left as they were."""
        return self.stars.stars if self.stars is not None and self.stars.changed() else None

    def request_save(self) -> None:
        if not self.save_btn.isEnabled():
            return
        vals = self.values()
        if vals is None:
            return
        self.save_requested.emit(vals, self.tags.isChecked())

    def first_field(self):
        return next(iter(self.fields.values()))


class ConfirmPanel(Panel):
    """"Write tags to files?" - shown before anything is written into the music files."""

    confirmed = Signal()
    back = Signal()

    def __init__(self, n_files: int, formats: str, unsupported: int = 0, parent=None):
        super().__init__(520, parent)
        self.setAccessibleName(tr("Write tags to files"))
        lay = QVBoxLayout(self)
        lay.setContentsMargins(px(28), px(28), px(28), px(28))
        lay.setSpacing(px(16))
        self.heading = Heading(tr("Write tags to files?"), trn("{n:,} file", "{n:,} files", n_files)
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
        self.back_btn = PillButton(tr("Cancel"), 44, (20, 20), "RAISED", "INK", hover="WELL", size=14)
        self.ok_btn = PillButton(tr("Write tags"), 44, (24, 24), "ACC", "ACC_INK", hover="bright", size=14)
        row.addWidget(self.back_btn)
        row.addWidget(self.ok_btn)
        lay.addLayout(row)
        self.back_btn.clicked.connect(self.back)
        self.ok_btn.clicked.connect(self.confirmed)


def line_height(size: float, weight: int = 500) -> int:
    return int(round(QFontMetricsF(theme.font(size, weight)).height()))
