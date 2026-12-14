"""The panel of "Look up album info online…": the MusicBrainz releases that may be the album (up to five, the best one
chosen), and for the chosen one a comparison - per field the current value and the proposed one, each with a tick.

  * Album fields: album, album artist, year, genre, label, catalog no. (one tick each; they go to every song).
  * Each song's own fields that would change: title, artist, track number, disc number (a tick each, and one for the
    whole song).
  * Default ticks (library/album_lookup.build_diff): only values that change; an empty current value is ticked; a value
    you edited by hand in moum player is shown (marked) but not ticked. Song titles: kept unless the setting "Tick song
    titles by default" is on (the box under "Songs" changes it, and ticks the open comparison at once).

Several albums (a selection, or all): one album at a time, "Skip" / "Apply and next". The panel only shows and collects;
ui/online_tools.py does the work (threads, network, saving, undo).
"""
from __future__ import annotations

from PySide6.QtCore import QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QPainterPath, QPen
from PySide6.QtWidgets import QAbstractButton, QButtonGroup, QGridLayout, QHBoxLayout, QVBoxLayout, QWidget

from ..library import album_lookup as al
from ..library import store_tracks
from . import theme
from .edit_dialog import _Panel
from .i18n import tr, trn
from .online_panels import _Foot, _label, _LookupBar, _scroll
from .theme import px, pxf, qc
from .widgets import CheckBox, Heading, PillButton, Segmented, painter, text_width, plain_tip

WIDTH = 840
SHOW_TRACKS = 60                      # a huge album is shown in part (every song is still applied when ticked)


def _elide(text: str, font, width: float) -> str:
    from PySide6.QtGui import QFontMetricsF

    return QFontMetricsF(font).elidedText(text, Qt.TextElideMode.ElideRight, max(10.0, width))


def _status_names() -> dict:
    return {"promotion": tr("Promotion"), "bootleg": tr("Bootleg"), "pseudo-release": tr("Pseudo-release"),
            "withdrawn": tr("Withdrawn"), "cancelled": tr("Cancelled release")}


def disc_layout_text(r) -> str:
    """"2 discs · 16+18 tracks" for a release of 2 or more discs, "34 tracks" for one disc."""
    counts = [n for n in r.disc_tracks if n]
    total = sum(counts) or r.track_count
    if len(counts) < 2:
        return trn("{n} track", "{n} tracks", total)
    shown = "+".join(str(n) for n in counts) if len(counts) <= 4 else str(total)
    return trn("{n} disc", "{n} discs", len(counts)) + " · " + trn("{counts} track", "{counts} tracks", total,
                                                                   counts=shown)


def confidence_text(level: str) -> str:
    """The card's confidence label (library/album_lookup.confidence): how sure the match is."""
    return {"high": tr("High confidence"), "medium": tr("Medium confidence"), "low": tr("Low confidence")}.get(level, "")


def candidate_lines(cand: al.Candidate) -> tuple[str, str, str]:
    """(title, the facts that tell editions apart, the layout / status / identical-editions line)."""
    r = cand.release
    date = r.date or (str(r.year) if r.year else "")
    cat = al.cd_meta.sane_catalog(r.catalog_no, r.barcode)
    facts = " · ".join(b for b in (date, r.country, r.label, cat, r.barcode, r.format) if b)
    status = _status_names().get(r.status.casefold(), r.status) if r.status and r.status.casefold() != "official" else ""
    origin = tr("Data from {store}, not MusicBrainz", store=store_tracks.SOURCE_NAMES.get(cand.source, cand.source))         if cand.source != "musicbrainz" else (tr("Found by the song titles") if cand.via == "tracks" else "")
    extra = " · ".join(b for b in (disc_layout_text(r), status, origin,
                                   trn("+{n} identical edition", "+{n} identical editions", cand.same_editions)
                                   if cand.same_editions else "") if b)
    title = " - ".join(x for x in (r.title, r.artist) if x) or r.title
    return title, facts, extra


class _CandRow(QAbstractButton):
    """One candidate release: a card with its title / artist, then the facts that tell editions apart (release date,
    country, label, catalog no., barcode, format), then the disc layout, the status when it is not official and a small
    release-id hint; the chosen one has a ring."""

    def __init__(self, cand: al.Candidate, best: bool):
        super().__init__()
        self.cand = cand
        self.best = best
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(px(70))
        self.title, self.facts, self.extra = candidate_lines(cand)
        self.meta = " · ".join(x for x in (self.facts, self.extra) if x)
        self.hint = (cand.release.mbid or "")[-6:]              # the last tiebreaker: two editions the card cannot tell apart
        self.conf = cand.confidence or ""
        conf = confidence_text(self.conf)
        self.tag = tr("Found by the release id in the files") if cand.exact else \
            " · ".join(x for x in ((tr("Best match") if best and self.conf != "low" else ""), conf) if x)
        self.setAccessibleName(f"{self.title}. {self.meta}. {conf}".rstrip(". "))
        self.setToolTip(plain_tip(chr(10).join(x for x in (self.title, self.facts, self.extra, cand.release.mbid,
                                                 f"{conf} ({cand.score:.1f})" if conf else "") if x)))

    def paintEvent(self, e):
        p = painter(self)
        r = QRectF(self.rect()).adjusted(pxf(2), pxf(2), -pxf(2), -pxf(2))
        path = QPainterPath()
        path.addRoundedRect(r, pxf(12), pxf(12))
        p.fillPath(path, qc("WELL" if not self.isChecked() else "RAISED"))
        if self.isChecked():
            p.setPen(QPen(qc("ACC"), pxf(2.5)))
            p.drawPath(path)
        inner = r.adjusted(pxf(14), pxf(6), -pxf(14), -pxf(6))
        tagw = 0.0
        if self.tag:
            f = theme.font(11, 700)
            tagw = text_width(self.tag, f) + pxf(8)
            p.setFont(f)
            p.setPen(qc("WARN" if self.conf == "low" and not self.cand.exact else "ACC"))
            p.drawText(QRectF(inner.right() - tagw, inner.top(), tagw, pxf(20)),
                       int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter), self.tag)
        f1, f2 = theme.font(14, 700), theme.font(12, 600)
        p.setFont(f1)
        p.setPen(qc("INK"))
        p.drawText(QRectF(inner.left(), inner.top(), inner.width() - tagw, pxf(22)),
                   int(Qt.AlignmentFlag.AlignVCenter), _elide(self.title, f1, inner.width() - tagw))
        p.setFont(f2)
        p.setPen(qc("MUTE"))
        p.drawText(QRectF(inner.left(), inner.top() + pxf(21), inner.width(), pxf(18)),
                   int(Qt.AlignmentFlag.AlignVCenter), _elide(self.facts, f2, inner.width()))
        f3 = theme.font(11, 600)
        hintw = text_width(self.hint, f3) + pxf(8) if self.hint else 0.0
        p.setFont(f3)
        p.drawText(QRectF(inner.left(), inner.top() + pxf(38), inner.width() - hintw, pxf(18)),
                   int(Qt.AlignmentFlag.AlignVCenter), _elide(self.extra, f3, inner.width() - hintw))
        if self.hint:
            p.setPen(qc("SOFT"))
            p.drawText(QRectF(inner.right() - hintw, inner.top() + pxf(38), hintw, pxf(18)),
                       int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter), self.hint)


class _DiffBox(QWidget):
    """The comparison of one candidate. Builds a row per field; the ticks live in the FieldDiff objects."""

    changed = Signal()

    def __init__(self):
        super().__init__()
        self.setObjectName("diffBody")
        self.setStyleSheet("#diffBody { background: transparent; }")
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(0, 0, px(8), 0)
        self.lay.setSpacing(px(2))
        self.boxes: list[tuple[CheckBox, al.FieldDiff]] = []
        self.masters: list[tuple[CheckBox, list[tuple[CheckBox, al.FieldDiff]]]] = []
        self._busy = False

    def clear(self) -> None:
        while self.lay.count():
            it = self.lay.takeAt(0)
            w = it.widget()
            if w is not None:
                w.hide()
                w.deleteLater()
        self.boxes, self.masters = [], []

    def _row(self, fd: al.FieldDiff, mark: bool = True) -> tuple[QWidget, CheckBox]:
        row = QWidget()
        g = QGridLayout(row)
        g.setContentsMargins(px(26), px(2), 0, px(2))
        g.setHorizontalSpacing(px(10))
        cb = CheckBox(tr(fd.name))
        cb.setChecked(fd.ticked)
        cb.setFixedWidth(px(150))
        cur, new = al.show(fd.current), al.show(fd.proposed)
        cb.setAccessibleName(f"{tr(fd.name)}: {cur or tr('(empty)')} → {new}")
        g.addWidget(cb, 0, 0)
        cl = _label(cur or tr("(empty)"), 13, 600, "MUTE")
        cl.setWordWrap(False)
        g.addWidget(cl, 0, 1)
        g.addWidget(_label("→", 13, 700, "MUTE"), 0, 2)
        nl = _label(new, 13, 700)
        nl.setWordWrap(False)
        g.addWidget(nl, 0, 3)
        if fd.hand:
            g.addWidget(_label(tr("edited by you"), 11, 700, "MUTE"), 0, 4)
        g.setColumnStretch(1, 1)
        g.setColumnStretch(3, 1)
        g.setColumnMinimumWidth(1, px(150))
        g.setColumnMinimumWidth(3, px(150))
        return row, cb

    def _bind(self, cb: CheckBox, fd: al.FieldDiff) -> None:
        def toggled(on: bool, fd=fd) -> None:
            if not self._busy:
                fd.ticked = bool(on)
                self._sync_masters()
                self.changed.emit()
        cb.toggled.connect(toggled)
        self.boxes.append((cb, fd))

    def _section(self, title: str, sub: str, group: list[tuple[CheckBox, al.FieldDiff]]) -> None:
        head = CheckBox(title)
        head.setFixedWidth(px(640))
        head.setAccessibleName(title)
        if sub:
            head.setToolTip(plain_tip(sub))

        def master(on: bool, group=group) -> None:
            if self._busy:
                return
            self._busy = True
            try:
                for cb, fd in group:
                    if fd.changed:                      # a value that is the same already has nothing to take over
                        cb.setChecked(on)
                        fd.ticked = bool(on)
            finally:
                self._busy = False
            self._sync_masters()
            self.changed.emit()
        self.masters.append((head, group))
        self.lay.addWidget(head)
        head.toggled.connect(master)

    def _sync_masters(self) -> None:
        was, self._busy = self._busy, True
        try:
            for head, group in self.masters:
                head.setChecked(any(fd.ticked for _cb, fd in group))
        finally:
            self._busy = was

    def show_diff(self, d: al.AlbumDiff) -> None:
        self.clear()
        self._busy = True
        try:
            grp: list[tuple[CheckBox, al.FieldDiff]] = []
            self._section(tr("Album"), "", grp)
            for fd in d.album:
                row, cb = self._row(fd)
                self.lay.addWidget(row)
                self._bind(cb, fd)
                grp.append((cb, fd))
                if not fd.changed:
                    row.setEnabled(False)               # the same already: shown dimmed, nothing to tick
            if not d.album:
                self.lay.addWidget(_label(tr("MusicBrainz has no album details for this release."), 12, 600, "MUTE"))
            changed_tracks = [t for t in d.tracks if t.fields]
            n_same = sum(1 for t in d.tracks if t.mb is not None and not t.fields)
            n_none = sum(1 for t in d.tracks if t.mb is None)
            self.lay.addSpacing(px(10))
            self.lay.addWidget(_label(tr("Songs"), 13, 800, "MUTE"))
            for td in changed_tracks[:SHOW_TRACKS]:
                tg: list[tuple[CheckBox, al.FieldDiff]] = []
                lt = td.local
                num = f"{lt.track_no}. " if lt.track_no else ""
                self._section(f"{num}{lt.title or tr('(No title)')}", lt.path, tg)
                for fd in td.fields:
                    row, cb = self._row(fd)
                    self.lay.addWidget(row)
                    self._bind(cb, fd)
                    tg.append((cb, fd))
            if len(changed_tracks) > SHOW_TRACKS:
                self.lay.addWidget(_label(tr("…and {n} more.", n=len(changed_tracks) - SHOW_TRACKS), 12, 600, "MUTE"))
            notes = []
            if n_same:
                notes.append(trn("{n} song already matches.", "{n} songs already match.", n_same))
            if n_none:
                notes.append(trn("{n} song has no matching track in this release and keeps its details.",
                                 "{n} songs have no matching track in this release and keep their details.", n_none))
            if notes:
                self.lay.addWidget(_label(" ".join(notes), 12, 600, "MUTE"))
            self.lay.addStretch(1)
        finally:
            self._busy = False
        self._sync_masters()
        self.changed.emit()


class AlbumLookupPanel(_Panel):
    """albums: [(name, artist)] to go through, one at a time. Signals: search_requested(i) (look this album up),
    stop_requested(), skip_requested(), apply_requested(diff, write_files), closed()."""

    closed = Signal()
    search_requested = Signal(int)
    stop_requested = Signal()
    skip_requested = Signal()
    apply_requested = Signal(object, bool)
    tick_album_changed = Signal(bool)
    tick_titles_changed = Signal(bool)         # the box in the comparison: the caller saves the setting

    def __init__(self, albums, online: bool = True, own_songs: int = 0, read_only_reason: str = "", parent=None,
                 tick_titles: bool = False, tick_album: bool = False):
        super().__init__(WIDTH, parent)
        self.tick_titles = tick_titles
        self.tick_album = tick_album
        self.setAccessibleName(tr("Look up album info"))
        self.albums = list(albums)
        self.index = 0
        self.diff: al.AlbumDiff | None = None
        self.cands: list[al.Candidate] = []
        self.rows: list[_CandRow] = []
        self._busy = False
        self.online = online
        self.read_only_reason = read_only_reason
        lay = QVBoxLayout(self)
        lay.setContentsMargins(px(28), px(28), px(28), px(28))
        lay.setSpacing(px(14))
        self.heading = Heading(tr("Look up album info"), "", 26, 1.05, -0.02)
        lay.addWidget(self.heading)
        lay.addWidget(_label(tr("Finds this album on MusicBrainz and shows what would change. Tick what you want to "
                                "take over. Only the album and artist names (and the barcode or release id, if the "
                                "files have one) are sent to MusicBrainz, and only the release's barcode to iTunes "
                                "and Deezer for the song titles. When MusicBrainz has nothing that fits, a few song "
                                "titles are asked there too, and iTunes and Deezer are searched by album and artist name.")))
        self.bar = _LookupBar(tr("Look up"), online)
        lay.addLayout(self.bar)
        self.source_row = QHBoxLayout()                  # "Song title source": filled when more than one source answered
        self.source_row.setSpacing(px(10))
        lay.addLayout(self.source_row)
        self.source_seg: Segmented | None = None
        self.source_pick: str | None = None              # the source you chose (kept when you look at another release)
        self.cand_box = QVBoxLayout()
        self.cand_box.setSpacing(px(6))
        lay.addLayout(self.cand_box)
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self.group.idToggled.connect(self._picked)
        self.diff_box = _DiffBox()
        self.diff_box.changed.connect(self._sync)
        self.tick_box = CheckBox(tr("Tick song titles by default"))     # outside the scrolling list: always visible
        self.tick_box.setChecked(tick_titles)
        self.tick_box.setAccessibleName(tr("Tick song titles by default"))
        self.tick_box.toggled.connect(self._tick_titles_toggled)
        self.title_hint = _label("", 12, 600, "MUTE")
        self.album_box = CheckBox(tr("Tick the album name by default"))
        self.album_box.setChecked(tick_album)
        self.album_box.setAccessibleName(tr("Tick the album name by default"))
        self.album_box.toggled.connect(self._tick_album_toggled)
        self.album_hint = _label("", 12, 600, "MUTE")
        song_row = QVBoxLayout()
        song_row.setSpacing(px(4))
        song_row.addWidget(self.album_box)
        song_row.addWidget(self.album_hint)
        song_row.addWidget(self.tick_box)
        song_row.addWidget(self.title_hint)
        lay.addLayout(song_row)
        self.scroll = _scroll(self.diff_box, 260)
        lay.addWidget(self.scroll, 1)
        self.write_tags = CheckBox(tr("Also write the tags into the music files"))
        self.write_tags.setToolTip(tr("The tags inside the files are rewritten, and the MusicBrainz release id is "
                                      "stored in them, so a later lookup is exact. The moum deck database is not changed."))
        self.write_tags.setEnabled(own_songs > 0)
        lay.addWidget(self.write_tags)
        self.foot = _Foot(tr("Saved to the moum player library. moum deck is not changed. Undo is offered "
                             "afterwards."), tr("Apply"))
        self.skip_btn = PillButton(tr("Skip"), 44, (20, 20), "RAISED", "INK", hover="WELL", size=14)
        self.skip_btn.setAccessibleName(tr("Skip"))
        self.foot.insertWidget(2, self.skip_btn)
        lay.addLayout(self.foot)
        self.cancel_btn, self.apply_btn = self.foot.cancel_btn, self.foot.ok_btn
        if read_only_reason:
            self.apply_btn.setToolTip(read_only_reason)
        self.cancel_btn.clicked.connect(self._cancel)
        self.apply_btn.clicked.connect(self.request_apply)
        self.skip_btn.clicked.connect(self._skip)
        self.bar.btn.clicked.connect(self._lookup_clicked)
        self.skip_btn.setVisible(len(self.albums) > 1)
        self.show_album(0)

    # ---- which album --------------------------------------------------------------------------------------------
    def show_album(self, i: int) -> None:
        """Start on album `i`: no candidates yet (the caller looks them up)."""
        self.index = i
        name, artist = self.albums[i]
        n = len(self.albums)
        sub = " · ".join(x for x in (name or tr("(No album)"), artist) if x)
        self.heading.set_lines(tr("Look up album info"),
                               (tr("Album {i} of {n}", i=i + 1, n=n) + " · " if n > 1 else "") + sub)
        self.source_pick = None
        self.set_candidates([], None)
        self.bar.set_busy(False)
        self.bar.status.setText("" if self.online else self.bar.status.text())
        self.apply_btn.setText(tr("Apply and next") if i < n - 1 else tr("Apply"))
        self.apply_btn.updateGeometry()
        self._sync()

    def set_busy(self, on: bool, text: str = "", retry: bool = False) -> None:
        """`retry`: the lookup failed with a network / rate-limit error; the button then reads "Try again"."""
        self._busy = on
        self.bar.set_busy(on, retry)
        self.bar.status.setText(text)
        self.skip_btn.setEnabled(not on)
        self._sync()

    def busy(self) -> bool:
        return self._busy

    def cancel(self) -> None:
        """Esc / click outside while working: stop first (the overlay stays)."""
        if self._busy:
            self.stop_requested.emit()
        else:
            self.closed.emit()

    def set_progress(self, text: str) -> None:
        self.bar.status.setText(text)

    def _lookup_clicked(self) -> None:
        if self._busy:
            self.stop_requested.emit()
        else:
            self.search_requested.emit(self.index)

    # ---- candidates ----------------------------------------------------------------------------------------------
    def set_candidates(self, cands: list[al.Candidate], ctx: al.AlbumContext | None, note: str = "") -> None:
        """Show the candidates (best first, the best chosen) and the comparison of the chosen one."""
        for r in self.rows:
            self.group.removeButton(r)
            r.hide()
            r.deleteLater()
        self.rows = []
        self.cands, self.ctx, self.diff = al.collapse_identical(list(cands)), ctx, None
        self.diff_box.clear()
        self._title_hint()
        self._fill_sources(None)
        for i, c in enumerate(self.cands):
            row = _CandRow(c, best=i == 0)
            self.group.addButton(row, i)
            self.cand_box.addWidget(row)
            self.rows.append(row)
        if note:
            self.bar.status.setText(note)
        if self.rows and self.cands[0].confidence != "low":
            self.rows[0].setChecked(True)             # -> _picked -> the comparison
        else:
            if self.rows and not note:
                self.bar.status.setText(tr("No close match. Check the possible matches below before choosing one."))
            self._sync()
        QTimer.singleShot(0, self._replace_in_overlay)

    def _picked(self, i: int, on: bool) -> None:
        if on and 0 <= i < len(self.cands) and self.ctx is not None:
            self.select(i)

    def select(self, i: int) -> None:
        """Compare with candidate `i`."""
        c = self.cands[i]
        self.diff = al.build_diff(self.ctx, c.release, c.stores, self.source_pick, self.tick_titles, self.tick_album)
        self._fill_sources(self.diff)
        self.diff_box.show_diff(self.diff)
        self._title_hint()
        self._fit_scroll()
        QTimer.singleShot(0, self._replace_in_overlay)

    def _tick_album_toggled(self, on: bool) -> None:
        """Re-tick the album name of the open comparison, and tell the caller to save the setting."""
        self.tick_album = on
        if self.diff is not None:
            al.retick_album(self.diff, on)
            bar = self.scroll.verticalScrollBar()
            pos = bar.value()
            self.diff_box.show_diff(self.diff)
            bar.setValue(pos)
        self._title_hint()
        self.tick_album_changed.emit(on)

    def _tick_titles_toggled(self, on: bool) -> None:
        """Re-tick the song titles of the open comparison, and tell the caller to save the setting."""
        self.tick_titles = on
        if self.diff is not None:
            al.retick_titles(self.diff, on)
            bar = self.scroll.verticalScrollBar()
            pos = bar.value()
            self.diff_box.show_diff(self.diff)
            bar.setValue(pos)
        self._title_hint()
        self.tick_titles_changed.emit(on)

    def _title_hint(self) -> None:
        """The hint under the box follows the setting; shown only while a comparison has a changed song title."""
        titles = [f for td in (self.diff.tracks if self.diff else []) for f in td.fields
                  if f.key == "title" and f.changed]
        if self.tick_titles and any(f.ticked for f in titles):
            text = tr("Changed song titles are ticked from the start. Untick the ones you want to keep.")
        elif any(not f.ticked for f in titles):
            text = tr("Song titles already in the files are kept. Tick to replace.")
        else:
            text = ""
        self.title_hint.setText(text)
        self.title_hint.setVisible(bool(text))
        self.tick_box.setVisible(self.diff is not None)
        album = [f for f in (self.diff.album if self.diff else []) if f.key == "album" and f.changed]
        if self.tick_album and any(f.ticked for f in album):
            atext = tr("Changed album names are ticked from the start.")
        elif any(not f.ticked for f in album):
            atext = tr("Album names already in the files are kept. Tick to replace.")
        else:
            atext = ""
        self.album_hint.setText(atext)
        self.album_hint.setVisible(bool(atext))
        self.album_box.setVisible(self.diff is not None)

    def _fill_sources(self, d: al.AlbumDiff | None) -> None:
        """The "Song title source" choice: only the sources that answered (MusicBrainz always)."""
        while self.source_row.count():
            it = self.source_row.takeAt(0)
            if it.widget() is not None:
                it.widget().hide()
                it.widget().deleteLater()
        self.source_seg = None
        if d is None or len(d.sources) < 2:
            return
        self.source_row.addWidget(_label(tr("Song title source"), 13, 700, "MUTE"))
        seg = Segmented([(k, store_tracks.SOURCE_NAMES[k]) for k in d.sources], d.source, track="WELL", vpad=7)
        seg.setAccessibleName(tr("Song title source"))
        seg.changed.connect(self._source_changed)
        self.source_row.addWidget(seg)
        self.source_row.addStretch(1)
        self.source_seg = seg

    def _source_changed(self, key: str) -> None:
        self.source_pick = key
        i = self.chosen()
        if i >= 0:
            self.select(i)

    def _fit_scroll(self) -> None:
        self.scroll.setMinimumHeight(px(260))

    def chosen(self) -> int:
        return next((i for i, r in enumerate(self.rows) if r.isChecked()), -1)

    def _replace_in_overlay(self) -> None:
        """The overlay sized this panel for what it showed before; size it again."""
        try:
            w = self.parentWidget()
            while w is not None and not hasattr(w, "_place"):
                w = w.parentWidget()
            if w is not None:
                self.layout().activate()
                w._place()
        except RuntimeError:                       # the panel was closed meanwhile
            pass

    # ---- applying ------------------------------------------------------------------------------------------------
    def _sync(self, *_a) -> None:
        n = self.diff.ticked_count() if self.diff is not None else 0
        self._title_hint()
        self.apply_btn.setEnabled(n > 0 and not self.read_only_reason and not self._busy)
        self.apply_btn.updateGeometry()

    def _skip(self) -> None:
        if not self._busy:
            self.skip_requested.emit()

    def _cancel(self) -> None:
        if self._busy:
            self.stop_requested.emit()
        self.closed.emit()

    def request_apply(self) -> None:
        if self.apply_btn.isEnabled() and self.diff is not None:
            self.apply_requested.emit(self.diff, self.write_tags.isChecked())

    def sizeHint(self):
        return QSize(self.width(), min(super().sizeHint().height(), px(800)))
