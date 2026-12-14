"""Panels for the online lookups (same overlay language as Fix garbled tags: 640 wide, --paper, radius 28):

  * CoverPanel - albums without a cover (and, with a tick, those that have one: the current cover is shown next
    to the candidates); "Look up" fetches candidates (iTunes, Deezer, MusicBrainz / Cover Art Archive) shown as
    small pictures per album; pick one (or Skip) and Save. Stored like a replacement cover from Edit album
    (player.db), optionally embedded into the player's own songs.
  * TagSuggestPanel - songs with missing tags and the suggested values (file / folder names, and
    MusicBrainz after "Look up online"), each field with a tick; Save stores the ticked values in the
    moum player library (and, when ticked, the player's own songs' files).

The panels only show and collect; ui/online_tools.py does the work (threads, network, saving).
"""
from __future__ import annotations

import os

from PySide6.QtCore import QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QImage, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QAbstractButton, QButtonGroup, QHBoxLayout, QLabel, QScrollArea, QSizePolicy, QVBoxLayout, QWidget

from ..library import cover_fetch
from . import theme
from .artwork_cache import artwork_cache
from .edit_dialog import _Panel
from .i18n import tr, trn
from .theme import px, pxf, qc
from .widgets import CheckBox, ChoiceChip, Heading, PillButton, Text, text_width, plain_tip

MAX_ALBUMS = 200
MAX_SONGS = 300
THUMB = 84
CAPTION = 20                    # the size line under a candidate picture


def size_caption(size, approx: bool = False) -> str:
    """"1200×1200" (measured) or "~1000×1000" (the source's usual size); "" when unknown."""
    text = cover_fetch.size_text(size)
    return tr("~{size}", size=text) if text and approx else text


def _label(text: str, size: float = 14, weight: int = 500, color: str = "INK") -> QLabel:
    lab = QLabel(text)
    lab.setTextFormat(Qt.TextFormat.PlainText)
    lab.setWordWrap(True)
    lab.setFont(theme.font(size, weight))
    lab.setStyleSheet(f"color: {getattr(theme, color)}; background: transparent;")
    return lab


def _scroll(body: QWidget, min_h: int) -> QScrollArea:
    body.setObjectName("onlineBody")
    body.setStyleSheet("#onlineBody { background: transparent; }")
    sc = QScrollArea()
    sc.setObjectName("bare")
    sc.setWidgetResizable(True)
    sc.setFrameShape(QScrollArea.Shape.NoFrame)
    sc.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    sc.viewport().setAutoFillBackground(False)
    sc.setWidget(body)
    sc.setMinimumHeight(px(min_h))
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


class _LookupBar(QHBoxLayout):
    """"Look up online" (→ "Stop" while running) + a progress / status line."""

    def __init__(self, label: str, enabled: bool):
        super().__init__()
        self.setSpacing(px(12))
        self.btn = PillButton(label, 40, (18, 18), "INK", "PAPER", hover=None, size=13)
        self.btn.setAccessibleName(label)
        self.label = label
        self.status = _label("" if enabled else tr("Online lookups are turned off in Settings › Library."),
                             12, 600, "MUTE")
        self.addWidget(self.btn)
        self.addWidget(self.status, 1)
        self.btn.setEnabled(enabled)
        if not enabled:
            self.btn.setToolTip(tr("Online lookups are turned off in Settings › Library."))

    def set_busy(self, on: bool, retry: bool = False) -> None:
        """`retry`: the last try failed (a network / rate-limit error): the button then says "Try again"."""
        text = tr("Stop") if on else (tr("Try again") if retry else self.label)
        self.btn.setText(text)
        self.btn.setAccessibleName(text)
        self.btn.updateGeometry()


# ---- covers -------------------------------------------------------------------------------------------------------
class _Thumb(QAbstractButton):
    """A candidate picture (radius 10); picked = 3 px --acc ring. Tooltip: source, album, artist, year."""

    def __init__(self, cand, better: bool = False):
        super().__init__()
        self.cand = cand
        self.better = better                    # "Higher quality": pre-picked over the current cover
        self.caption = size_caption(getattr(cand, "size", None), getattr(cand, "size_approx", False))
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedSize(px(THUMB), px(THUMB + CAPTION))
        self.img = QImage.fromData(cand.thumb or b"")
        src = {"itunes": "iTunes", "deezer": "Deezer"}.get(cand.source, "MusicBrainz")
        bits = [b for b in (cand.title, cand.artist, cand.year) if b]
        if getattr(cand, "other_edition", False):
            src += " · " + tr("another edition")
        if self.caption:
            bits.append(self.caption)
        if better:
            bits.append(tr("Higher quality"))
        self.setToolTip(plain_tip(f"{src} · " + " · ".join(bits)))
        self.setAccessibleName(f"{src} {cand.title} {self.caption}".strip())

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        r = QRectF(0, 0, self.width(), pxf(THUMB)).adjusted(pxf(3), pxf(3), -pxf(3), -pxf(3))
        path = QPainterPath()
        path.addRoundedRect(r, pxf(10), pxf(10))
        p.setClipPath(path)
        if not self.img.isNull():
            p.drawImage(r, self.img)
        else:
            p.fillRect(r, qc("WELL"))
        p.setClipping(False)
        if self.isChecked():
            p.setPen(QPen(qc("ACC"), pxf(3)))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(r.adjusted(-pxf(1.5), -pxf(1.5), pxf(1.5), pxf(1.5)), pxf(11), pxf(11))
        if self.better:                          # a small tag on the picture's corner
            f = theme.font(10, 700)
            w = text_width(tr("Higher quality"), f) + pxf(10)
            tag = QRectF(r.left() + pxf(4), r.top() + pxf(4), w, pxf(16))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(qc("ACC"))
            p.drawRoundedRect(tag, pxf(8), pxf(8))
            p.setFont(f)
            p.setPen(qc("ACC_INK"))
            p.drawText(tag, int(Qt.AlignmentFlag.AlignCenter), tr("Higher quality"))
        if self.caption:
            f = theme.font(10.5, 600)
            p.setFont(f)
            p.setPen(qc("MUTE"))
            p.drawText(QRectF(0, pxf(THUMB), self.width(), pxf(CAPTION)),
                       int(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop), self.caption)


class _AlbumRow(QWidget):
    changed = Signal()

    def __init__(self, need):
        super().__init__()
        self.need = need
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, px(10), 0, px(10))
        lay.setSpacing(px(14))
        self.cur_size = None
        self.art_size = THUMB if need.has_cover else 56       # a cover to compare with is as big as a candidate
        self.art = QLabel()
        self.art.setFixedSize(px(self.art_size), px(self.art_size))
        self.show_current()
        left = QVBoxLayout()
        left.setContentsMargins(0, 0, 0, 0)
        left.setSpacing(px(4))
        left.addWidget(self.art, 0, Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        if need.has_cover:
            self.art.setToolTip(tr("Current cover"))
            self.art.setAccessibleName(tr("Current cover"))
            left.addWidget(_label(tr("Current cover"), 11, 700, "MUTE"))
            self.cur_size = _label(size_caption(need.current_size), 11, 600, "MUTE")
            left.addWidget(self.cur_size)
            artwork_cache().ready.connect(self._art_ready)
        left.addStretch(1)
        side = QWidget()                                    # the picture column keeps its own width, left aligned
        side.setLayout(left)
        side.setFixedWidth(px(self.art_size) if not need.has_cover else px(THUMB + 12))
        lay.addWidget(side, 0, Qt.AlignmentFlag.AlignTop)
        col = QVBoxLayout()
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(px(4))
        self.title = Text(need.name, 14, 700, min_chars=10)             # one line each, elided; the tooltip has it all
        col.addWidget(self.title)
        self.artist = Text(need.artist or "", 12, 600, "MUTE", min_chars=10)
        self.artist.setVisible(bool(need.artist))
        col.addWidget(self.artist)
        self.sub = _label("", 12, 600, "MUTE")             # the status line (wraps over the full text column)
        col.addWidget(self.sub)
        self.setToolTip(plain_tip(" · ".join(x for x in (need.name, need.artist) if x)))
        self.pics = QHBoxLayout()
        self.pics.setSpacing(px(6))
        self.pics.setContentsMargins(0, px(6), 0, 0)
        col.addLayout(self.pics)
        text_col = QWidget()
        text_col.setLayout(col)
        text_col.setMinimumWidth(px(220))
        text_col.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        lay.addWidget(text_col, 1)
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self._loading = False
        self.group.idToggled.connect(self._toggled)
        self.skip = ChoiceChip(tr("Skip"))
        self.skip.setToolTip(tr("Keep the current cover.") if need.has_cover
                             else tr("Leave this album without a cover."))
        self.thumbs: list[_Thumb] = []
        self._status(tr("Not looked up yet."))

    def show_current(self) -> None:
        """The album's current cover when it has one (it may still be loading), else the placeholder."""
        size = self.art_size
        dpr = self.devicePixelRatioF() or 1.0
        pm = artwork_cache().pixmap(self.need.art_path, px(size), pxf(10), False, dpr) if self.need.has_cover else None
        self.art.setPixmap(pm or artwork_cache().placeholder(self.need.name, px(size), pxf(10), False, dpr,
                                                            font_px=pxf(12)))

    def _art_ready(self, path: str) -> None:
        if path == self.need.art_path:
            try:
                self.show_current()
            except RuntimeError:               # the row was removed meanwhile
                pass

    def _status(self, text: str) -> None:
        self.sub.setText(text)

    def set_looking(self) -> None:
        self._status(tr("Looking up…"))

    def _toggled(self, *_a) -> None:
        if not self._loading:
            c = self.choice()
            self.need.picked = c.full_url if c is not None else ("skip" if self.skip.isChecked() else "")
        self.changed.emit()

    def set_candidates(self, cands, error: str = "") -> None:
        self._loading = True
        try:
            self._set_candidates(cands, error)
        finally:
            self._loading = False
        self.changed.emit()

    def _set_candidates(self, cands, error: str) -> None:
        for t in self.thumbs:
            self.group.removeButton(t)
            t.hide()
            t.deleteLater()
        self.thumbs = []
        self.group.removeButton(self.skip)
        self.skip.hide()
        while self.pics.count():
            it = self.pics.takeAt(0)
            if it.widget() is not None and it.widget() is not self.skip:
                it.widget().hide()
                it.widget().deleteLater()
        self.need.candidates, self.need.error = list(cands), error     # kept when the list is rebuilt
        if error:
            self._status(tr("Could not reach the online services: {detail}", detail=error))
        elif not cands:
            self._status(tr("No cover found."))
        else:
            self._status(tr("{n} found. Pick one, or Skip.", n=len(cands)))
        if self.cur_size is not None:
            self.cur_size.setText(size_caption(self.need.current_size))
        for i, c in enumerate(cands):
            t = _Thumb(c, better=bool(self.need.has_cover and self.need.better and c.full_url == self.need.better))
            self.group.addButton(t, i)
            self.thumbs.append(t)
            self.pics.addWidget(t)
        if cands:
            self.group.addButton(self.skip, len(cands))
            self.pics.addWidget(self.skip, 0, Qt.AlignmentFlag.AlignVCenter)
            self.skip.show()
            kept = next((t for t in self.thumbs if t.cand.full_url == self.need.picked), None)
            better = next((t for t in self.thumbs if t.better), None)
            if self.need.picked == "skip" or (kept is None and self.need.has_cover and better is None):
                self.skip.setChecked(True)           # an album that has a cover keeps it unless a candidate is picked
                # (or one is clearly better: at least 1.5x as wide, square, a confident match -> pre-picked)
            elif kept is None and better is not None:
                better.setChecked(True)
            else:
                (kept or self.thumbs[0]).setChecked(True)      # the chosen one again, else the best match
        self.pics.addStretch(1)

    def choice(self):
        for t in self.thumbs:
            if t.isChecked():
                return t.cand
        return None


class CoverPanel(_Panel):
    """needs: cover_fetch.AlbumNeed list. lookup_requested() / stop_requested(); apply_requested([(need,
    candidate)], embed)."""

    closed = Signal()
    lookup_requested = Signal()
    stop_requested = Signal()
    apply_requested = Signal(list, bool)

    def __init__(self, needs, online: bool = True, own_songs: int = 0, read_only_reason: str = "", parent=None,
                 allow_toggle: bool = True):
        """needs: every album to offer, with or without a cover (AlbumNeed.has_cover). The albums that have one are
        listed only while "Include albums that already have a cover" is ticked (ticked from the start when no album lacks
        one). allow_toggle=False (one album from its menu): no tick, the album is listed as it is."""
        super().__init__(640, parent)
        self.setAccessibleName(tr("Find missing covers"))
        self.all_needs = list(needs)
        self.needs: list = []                       # the albums listed now (index = row)
        self._busy = False
        lay = QVBoxLayout(self)
        lay.setContentsMargins(px(28), px(28), px(28), px(28))
        lay.setSpacing(px(16))
        self.heading = Heading(tr("Find missing covers"), "", 26, 1.05, -0.02)
        lay.addWidget(self.heading)
        lay.addWidget(_label(tr("Look up covers online (iTunes, Deezer, MusicBrainz / Cover Art Archive) and pick one "
                                "per album. Only the album and artist names (and the barcode, if the files have "
                                "one) are sent.")))
        self.bar = _LookupBar(tr("Look up"), online)
        lay.addLayout(self.bar)
        some_covered = any(n.has_cover for n in self.all_needs)
        some_bare = any(not n.has_cover for n in self.all_needs)
        self.include = CheckBox(tr("Include albums that already have a cover"))
        self.include.setToolTip(tr("Shows the current cover next to the candidates, so you can compare. Choosing "
                                   "one replaces it."))
        self.include.setChecked(some_covered and not some_bare)
        self.include.setVisible(some_covered and allow_toggle)
        if allow_toggle and some_covered and not some_bare:           # nothing is missing: say so, the list is not empty
            self.bar.status.setText(tr("Every album has a cover.") + ("" if online else " " + self.bar.status.text()))
        self.include.toggled.connect(self._rebuild)
        lay.addWidget(self.include)
        self.body = QWidget()
        self.rows_lay = QVBoxLayout(self.body)
        self.rows_lay.setContentsMargins(0, 0, px(8), 0)
        self.rows_lay.setSpacing(0)
        self.rows: list[_AlbumRow] = []
        self.scroll = _scroll(self.body, 150)
        lay.addWidget(self.scroll, 1)
        self._rebuild()
        self.embed = CheckBox(tr("Also put the cover into the music files"))
        self.embed.setToolTip(tr("The tags inside the files are rewritten. The moum deck database is not changed."))
        self.embed.setEnabled(own_songs > 0)
        lay.addWidget(self.embed)
        self.foot = _Foot(tr("Saved to the moum player library. moum deck is not changed. Undo is offered "
                             "afterwards."), tr("Save"))
        lay.addLayout(self.foot)
        self.cancel_btn, self.save_btn = self.foot.cancel_btn, self.foot.ok_btn
        self.read_only_reason = read_only_reason
        if read_only_reason:
            self.save_btn.setToolTip(read_only_reason)
        self.cancel_btn.clicked.connect(self._cancel)
        self.save_btn.clicked.connect(self.request_apply)
        self.bar.btn.clicked.connect(self._lookup_clicked)
        self._sync()

    def _rebuild(self, *_a) -> None:
        """List the albums that the tick allows (rows removed here are hidden before they are deleted); candidates
        that were already looked up stay with their album."""
        while self.rows_lay.count():
            it = self.rows_lay.takeAt(0)
            if it.widget() is not None:
                it.widget().hide()
                it.widget().deleteLater()
        shown = [n for n in self.all_needs if self.include.isChecked() or not n.has_cover]
        self.needs = shown[:MAX_ALBUMS]
        self.rows = []
        for need in self.needs:
            r = _AlbumRow(need)
            r.changed.connect(self._sync)
            self.rows.append(r)
            self.rows_lay.addWidget(r)
            if need.candidates or need.error:
                r.set_candidates(need.candidates, need.error)
        if len(shown) > MAX_ALBUMS:
            self.rows_lay.addWidget(_label(tr("…and {n} more.", n=f"{len(shown) - MAX_ALBUMS:,}"), 12, 600, "MUTE"))
        self.rows_lay.addStretch(1)
        n = len(shown)
        self.heading.set_lines(tr("Find missing covers"),
                               trn("{n:,} album", "{n:,} albums", n) if self.include.isChecked() else
                               trn("{n:,} album without a cover", "{n:,} albums without a cover", n))
        self.scroll.setMinimumHeight(px(min(440, 150 * max(1, len(self.rows)))))
        if hasattr(self, "save_btn"):
            self._sync()
            QTimer.singleShot(0, self._replace_in_overlay)       # the list got longer / shorter: the panel's height too

    def _replace_in_overlay(self) -> None:
        """The overlay sized this panel for the list it had when it opened; size it again."""
        try:
            w = self.parentWidget()
            while w is not None and not hasattr(w, "_place"):
                w = w.parentWidget()
            if w is not None:
                self.layout().activate()
                w._place()
        except RuntimeError:                       # the panel was closed meanwhile
            pass

    # lookups
    def _lookup_clicked(self) -> None:
        if self._busy:
            self.stop_requested.emit()
        else:
            self.lookup_requested.emit()

    def set_busy(self, on: bool, text: str = "") -> None:
        self._busy = on
        self.bar.set_busy(on)
        self.bar.status.setText(text)
        self.include.setEnabled(not on)
        self._sync()

    def busy(self) -> bool:
        return self._busy

    def cancel(self) -> None:
        """Esc / click outside while looking up: stop first (the overlay stays)."""
        self.stop_requested.emit()

    def set_progress(self, text: str) -> None:
        self.bar.status.setText(text)

    def set_looking(self, i: int) -> None:
        if 0 <= i < len(self.rows):
            self.rows[i].set_looking()

    def set_result(self, i: int, cands, error: str = "") -> None:
        if 0 <= i < len(self.rows):
            self.rows[i].set_candidates(cands, error)

    # saving
    def picks(self) -> list:
        return [(r.need, r.choice()) for r in self.rows if r.choice() is not None]

    def _sync(self, *_a) -> None:
        n = len(self.picks())
        self.save_btn.setText(tr("Save {n}", n=f"{n:,}") if n else tr("Save"))
        self.save_btn.updateGeometry()
        self.save_btn.setEnabled(n > 0 and not self.read_only_reason and not self._busy)

    def _cancel(self) -> None:
        if self._busy:
            self.stop_requested.emit()
        self.closed.emit()

    def request_apply(self) -> None:
        if self.save_btn.isEnabled():
            self.apply_requested.emit(self.picks(), self.embed.isChecked())

    def sizeHint(self):
        return QSize(self.width(), min(super().sizeHint().height(), px(760)))


# ---- tags ---------------------------------------------------------------------------------------------------------
def _show(v) -> str:
    return tr("(empty)") if v in (None, "", 0) else str(v)


class _SongRow(QWidget):
    changed = Signal()

    def __init__(self, sugg):
        super().__init__()
        self.track = sugg.track
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, px(10), 0, px(10))
        lay.setSpacing(px(4))
        t = sugg.track
        lay.addWidget(_label(t.display_title, 14, 700))
        lay.addWidget(_label(os.path.basename(t.path), 12, 600, "MUTE"))
        self.box = QVBoxLayout()
        self.box.setContentsMargins(px(4), px(4), 0, 0)
        self.box.setSpacing(px(4))
        lay.addLayout(self.box)
        self.checks: dict[str, tuple] = {}
        self.set_suggestion(sugg)

    def set_suggestion(self, sugg) -> None:
        from ..library.tag_suggest import FIELD_NAMES, FIELDS

        while self.box.count():
            w = self.box.takeAt(0).widget()
            if w is not None:
                w.hide()
                w.deleteLater()
        self.checks = {}
        if not sugg.changes:
            self.box.addWidget(_label(tr("No suggestion yet."), 12, 600, "MUTE"))
            self.changed.emit()
            return
        for f in FIELDS:
            if f not in sugg.changes:
                continue
            old, new, src = sugg.changes[f]
            row = QWidget()
            rl = QHBoxLayout(row)
            rl.setContentsMargins(0, 0, 0, 0)
            rl.setSpacing(px(10))
            cb = CheckBox(tr(FIELD_NAMES[f]))
            cb.setChecked(True)
            cb.setFixedWidth(px(96))
            cb.setAccessibleName(f"{tr(FIELD_NAMES[f])}: {new}")
            rl.addWidget(cb)
            text = _label(f"{_show(old)}  →  {new}", 13, 600)
            rl.addWidget(text, 1)
            rl.addWidget(Text("MusicBrainz" if src == "musicbrainz" else tr("File name"), 11, 700, "MUTE",
                              spacing_em=0.04))
            cb.toggled.connect(self.changed)
            self.box.addWidget(row)
            self.checks[f] = (cb, new)
        self.changed.emit()

    def picked(self) -> dict:
        return {f: v for f, (cb, v) in self.checks.items() if cb.isChecked()}


class TagSuggestPanel(_Panel):
    """suggestions: tag_suggest.Suggestion list. lookup_requested() / stop_requested();
    apply_requested([(track, {field: value})], write_tags)."""

    closed = Signal()
    lookup_requested = Signal()
    stop_requested = Signal()
    apply_requested = Signal(list, bool)

    def __init__(self, suggestions, online: bool = True, own_songs: int = 0, read_only_reason: str = "",
                 parent=None):
        super().__init__(640, parent)
        self.setAccessibleName(tr("Complete missing tags"))
        self.suggestions = suggestions[:MAX_SONGS]
        self._busy = False
        lay = QVBoxLayout(self)
        lay.setContentsMargins(px(28), px(28), px(28), px(28))
        lay.setSpacing(px(16))
        n = len(suggestions)
        lay.addWidget(Heading(tr("Complete missing tags"), trn("{n:,} song", "{n:,} songs", n), 26, 1.05, -0.02))
        lay.addWidget(_label(tr("Suggestions for empty tags, from the file and folder names. Look up online asks "
                                "MusicBrainz too (one song per second). Tags a song already has are not "
                                "changed.")))
        self.bar = _LookupBar(tr("Look up online"), online)
        lay.addLayout(self.bar)
        body = QWidget()
        bl = QVBoxLayout(body)
        bl.setContentsMargins(0, 0, px(8), 0)
        bl.setSpacing(0)
        self.rows: list[_SongRow] = []
        for s in self.suggestions:
            r = _SongRow(s)
            r.changed.connect(self._sync)
            self.rows.append(r)
            bl.addWidget(r)
        if n > MAX_SONGS:
            bl.addWidget(_label(tr("…and {n} more.", n=f"{n - MAX_SONGS:,}"), 12, 600, "MUTE"))
        bl.addStretch(1)
        self.scroll = _scroll(body, min(420, 110 * max(1, len(self.rows))))
        lay.addWidget(self.scroll, 1)
        self.write_tags = CheckBox(tr("Also write the tags into the music files"))
        self.write_tags.setToolTip(tr("The tags inside the files are rewritten. The moum deck database is not changed."))
        self.write_tags.setEnabled(own_songs > 0)
        lay.addWidget(self.write_tags)
        self.foot = _Foot(tr("Saved to the moum player library. moum deck is not changed. Undo is offered "
                             "afterwards."), tr("Save"))
        lay.addLayout(self.foot)
        self.cancel_btn, self.save_btn = self.foot.cancel_btn, self.foot.ok_btn
        self.read_only_reason = read_only_reason
        if read_only_reason:
            self.save_btn.setToolTip(read_only_reason)
        self.cancel_btn.clicked.connect(self._cancel)
        self.save_btn.clicked.connect(self.request_apply)
        self.bar.btn.clicked.connect(lambda: self.stop_requested.emit() if self._busy else self.lookup_requested.emit())
        self._sync()

    def set_busy(self, on: bool, text: str = "") -> None:
        self._busy = on
        self.bar.set_busy(on)
        self.bar.status.setText(text)
        self._sync()

    def busy(self) -> bool:
        return self._busy

    def cancel(self) -> None:
        self.stop_requested.emit()

    def set_progress(self, text: str) -> None:
        self.bar.status.setText(text)

    def set_result(self, i: int, sugg) -> None:
        if 0 <= i < len(self.rows):
            self.suggestions[i] = sugg
            self.rows[i].set_suggestion(sugg)

    def picks(self) -> list:
        return [(r.track, r.picked()) for r in self.rows if r.picked()]

    def _sync(self, *_a) -> None:
        n = len(self.picks())
        self.save_btn.setText(tr("Save {n}", n=f"{n:,}") if n else tr("Save"))
        self.save_btn.updateGeometry()
        self.save_btn.setEnabled(n > 0 and not self.read_only_reason and not self._busy)

    def _cancel(self) -> None:
        if self._busy:
            self.stop_requested.emit()
        self.closed.emit()

    def request_apply(self) -> None:
        if self.save_btn.isEnabled():
            self.apply_requested.emit(self.picks(), self.write_tags.isChecked())

    def sizeHint(self):
        return QSize(self.width(), min(super().sizeHint().height(), px(760)))
