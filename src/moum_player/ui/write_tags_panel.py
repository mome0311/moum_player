"""Edit > Write tags to files...: put what the library shows (overrides applied) into the music files.

The panel goes scanning (worker thread: which files differ) -> preview (per song the changed fields, tick
what to write) -> writing (progress, Cancel) -> result (written / unchanged / failed with the reason).
The writing itself is library/tag_writer.write_files; the old tag values go to tag_write_log.json next
to player.db. moum deck's database is never touched.
"""
from __future__ import annotations

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QVBoxLayout, QWidget

from ..library import tag_writer as tw
from ..library.player_db import path_key
from . import tidy
from .edit_dialog import Panel
from .i18n import tr, trn
from .theme import px
from .tidy_panels import label, scroll
from .widgets import CheckBox, Heading, PillButton

MAX_ROWS = 300
FIELD_NAMES = {"title": "Title", "artist": "Artist", "album_artist": "Album artist", "album": "Album",
               "genre": "Genre", "year": "Year", "track_no": "Track #", "disc_no": "Disc #", "bpm": "BPM",
               "key": "Key", "label": "Label", "catalog_no": "Catalog #", "compilation": "Compilation",
               "cover": "Cover"}


def diff_text(diff: dict) -> str:
    def show(v):
        if v is True:
            return "yes"
        return "—" if v in ("", 0, 0.0, None, False) else (f"{v:g}" if isinstance(v, float) else str(v))
    return "  ·  ".join(f"{tr(FIELD_NAMES.get(k, k))}: {show(a)} → {show(b)}" for k, (a, b) in diff.items())


def lib_text(p) -> str:
    """The "Library: ..." line of an undo row (p: library.tag_undo.LibraryUndo or None)."""
    def names(ks):
        return ", ".join(tr(FIELD_NAMES.get(k, k)) for k in ks)
    parts = []
    if p is not None and p.reverted:
        parts.append(tr("{f} set back", f=names(p.reverted)))
    if p is not None and p.kept:
        parts.append(tr("{f} kept (changed in moum player since)", f=names(p.kept)))
    return tr("Library: {x}", x="  ·  ".join(parts) if parts else tr("nothing to change"))


class _Row(QWidget):
    def __init__(self, track, diff: dict, on_toggle):
        super().__init__()
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, px(6), 0, px(6))
        lay.setSpacing(px(10))
        self.check = CheckBox("")
        self.check.setChecked(True)
        self.check.setFixedWidth(px(22))
        self.check.setAccessibleName(track.display_title)
        self.check.toggled.connect(on_toggle)
        lay.addWidget(self.check, 0, Qt.AlignmentFlag.AlignTop)
        col = QVBoxLayout()
        col.setSpacing(px(2))
        col.addWidget(label(f"{track.display_title}  —  {track.artist}".rstrip(" —"), 14, 600))
        col.addWidget(label(diff_text(diff), 12, 500, "MUTE"))
        lay.addLayout(col, 1)


class WriteTagsPanel(Panel):
    """Signals: closed, write_requested(list of selected indexes into `items`), cancel_requested."""

    closed = Signal()
    write_requested = Signal(list)
    cancel_requested = Signal()

    def __init__(self, read_only_reason: str = "", parent=None):
        super().__init__(640, parent)
        self.setAccessibleName(tr("Write tags to files"))
        self.read_only_reason = read_only_reason
        self.items: list = []
        self.selected: set[int] = set()
        self.rows: list[_Row] = []
        self.state = "scanning"
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(px(28), px(28), px(28), px(28))
        self.lay.setSpacing(px(16))
        self.heading = Heading(tr("Write tags to files"), tr("Looking at the files one by one…"), 26, 1.05, -0.02)
        self.lay.addWidget(self.heading)
        self.info = label(tr("Puts what moum player shows (your edits included) into the tags of the music files: "
                              "title, artist, album artist, album, genre, year, track and disc number, BPM, key, "
                              "label, catalog number and the cover. Purchase details stay in moum player. "
                              "The moum deck database is not changed."))
        self.lay.addWidget(self.info)
        self.body = QWidget()
        self.body_lay = QVBoxLayout(self.body)
        self.body_lay.setContentsMargins(0, 0, px(8), 0)
        self.body_lay.setSpacing(0)
        self.scroll = scroll(self.body, 8, 52)
        self.lay.addWidget(self.scroll, 1)
        self.status = label("", 13, 600, "MUTE")
        self.lay.addWidget(self.status)
        foot = QHBoxLayout()
        foot.setSpacing(px(8))
        self.all_btn = PillButton(tr("Select all"), 36, (16, 16), "RAISED", "INK", hover="WELL", size=13)
        self.none_btn = PillButton(tr("Select none"), 36, (16, 16), "RAISED", "INK", hover="WELL", size=13)
        self.cancel_btn = PillButton(tr("Cancel"), 44, (20, 20), "RAISED", "INK", hover="WELL", size=14)
        self.write_btn = PillButton(tr("Write"), 44, (24, 24), "ACC", "ACC_INK", hover="bright", size=14)
        for b in (self.all_btn, self.none_btn):
            foot.addWidget(b)
        foot.addStretch(1)
        foot.addWidget(self.cancel_btn)
        foot.addWidget(self.write_btn)
        self.lay.addLayout(foot)
        self.all_btn.clicked.connect(lambda: self._select(True))
        self.none_btn.clicked.connect(lambda: self._select(False))
        self.cancel_btn.clicked.connect(self._cancel)
        self.write_btn.clicked.connect(self._write)
        self.set_scanning()

    # ---- states -------------------------------------------------------------------------------------------
    def _clear(self) -> None:
        while self.body_lay.count():
            w = self.body_lay.takeAt(0).widget()
            if w is not None:
                w.hide()
                w.deleteLater()
        self.rows = []

    def _buttons(self, preview: bool, write_text: str = "", write_on: bool = True) -> None:
        for b in (self.all_btn, self.none_btn):
            b.setVisible(preview)
        self.write_btn.setVisible(preview)
        self.write_btn.setText(write_text)
        self.write_btn.setEnabled(write_on and not self.read_only_reason)
        if self.read_only_reason:
            self.write_btn.setToolTip(self.read_only_reason)

    def set_scanning(self, text: str = "") -> None:
        self.state = "scanning"
        self.info.setVisible(True)
        self._clear()
        self._sub(tr("Looking at the files one by one…"))
        self.status.setText(text)
        self._buttons(False)
        self.cancel_btn.setText(tr("Cancel"))

    def set_preview(self, items: list, unreadable: int = 0, pending: set | None = None) -> None:
        """items: [(track, diff)] - the songs whose file differs from the library. pending: path keys of songs
        whose tags were not written to the file then (edited while another task was running, or a downloaded cover
        while moum player was closing): listed first (review E4, W5)."""
        self.state = "preview"
        first, rest = [], []
        for it in items:
            (first if pending and path_key(it[0].path) in pending else rest).append(it)
        self.items = first + rest
        self.selected = set(range(len(self.items)))
        self._clear()
        for i, (t, d) in enumerate(self.items[:MAX_ROWS]):
            r = _Row(t, d, lambda on, i=i: self._toggled(i, on))
            self.rows.append(r)
            self.body_lay.addWidget(r)
        if len(self.items) > MAX_ROWS:
            self.body_lay.addWidget(label(tr("…and {n} more.", n=f"{len(self.items) - MAX_ROWS:,}"), 12, 600, "MUTE"))
        if not self.items:
            self.body_lay.addWidget(label(tr("Every file already has the tags moum player shows."), 14, 600))
        self.body_lay.addStretch(1)
        n = len(self.items)
        self._sub(trn("{n} song differs from its file.", "{n} songs differ from their files.", n))
        notes = []
        if first:
            notes.append(trn("{n} song whose tags could not be written to its file earlier (another task was running, "
                             "or moum player was closing) is listed first.",
                             "{n} songs whose tags could not be written to their files earlier (another task was "
                             "running, or moum player was closing) are listed first.", len(first)))
        if unreadable:
            notes.append(tr("{n} file(s) could not be read.", n=unreadable))
        self.status.setText(" ".join(notes))
        self.cancel_btn.setText(tr("Cancel") if n else tr("Close"))
        self._buttons(True, tr("Write {n}", n=f"{n:,}") if n else tr("Write"), n > 0)

    def _sub(self, text: str) -> None:
        self.heading.set_lines(tr("Write tags to files"), text)

    def set_writing(self) -> None:
        self.state = "writing"
        self._buttons(False)
        self.cancel_btn.setText(tr("Stop"))
        self.status.setText(tr("Writing the tags into the files…"))

    def set_progress(self, text: str) -> None:
        self.status.setText(text)

    def set_result(self, res) -> None:
        self.state = "result"
        self.info.setVisible(False)
        self._clear()
        lines = [trn("{n} file was written.", "{n} files were written.", len(res.written)),
                 tr("Already up to date: {n}", n=len(res.unchanged))]
        if res.failed:
            lines.append(tr("{n} file(s) failed.", n=len(res.failed)))
        if res.cancelled:
            lines.append(tr("Stopped."))
        for l in lines:
            self.body_lay.addWidget(label(l, 15, 700))
        for path, why in res.failed[:30]:
            self.body_lay.addWidget(label(f"{path}\n{why}", 12, 500, "MUTE"))
        if len(res.failed) > 30:
            self.body_lay.addWidget(label(tr("…and {n} more.", n=f"{len(res.failed) - 30:,}"), 12, 600, "MUTE"))
        self.body_lay.addStretch(1)
        self.status.setText(tr("The old tag values were saved in {name} next to the moum player library.",
                               name=tw.LOG_NAME) if res.written else "")
        self._sub(tr("Finished."))
        self._buttons(False)
        self.cancel_btn.setText(tr("Close"))

    # ---- actions ------------------------------------------------------------------------------------------
    def _toggled(self, i: int, on: bool) -> None:
        (self.selected.add if on else self.selected.discard)(i)
        self._count()

    def _select(self, on: bool) -> None:
        self.selected = set(range(len(self.items))) if on else set()
        for r in self.rows:
            r.check.blockSignals(True)
            r.check.setChecked(on)
            r.check.blockSignals(False)
        self._count()

    def _count(self) -> None:
        n = len(self.selected)
        self.write_btn.setText(tr("Write {n}", n=f"{n:,}") if n else tr("Write"))
        self.write_btn.updateGeometry()
        self.write_btn.setEnabled(n > 0 and not self.read_only_reason)

    def _write(self) -> None:
        if self.state == "preview" and self.selected and self.write_btn.isEnabled():
            self.write_requested.emit(sorted(self.selected))

    def _cancel(self) -> None:
        if self.state in ("scanning", "writing"):
            self.cancel_requested.emit()
        else:
            self.closed.emit()

    def busy(self) -> bool:
        return self.state in ("scanning", "writing")

    def cancel(self) -> None:                     # Esc / click outside while busy (MainWindow.close_overlay)
        self.cancel_requested.emit()

    def sizeHint(self):
        return QSize(self.width(), min(super().sizeHint().height(), px(740)))


# ---- the action on the main window -----------------------------------------------------------------------------
def open_write_tags(win):
    panel = WriteTagsPanel(read_only_reason=win._read_only_reason())
    closed = tidy._open(win, panel, tr("Write tags to files"))
    if closed is None:
        return None
    state = {"job": None}
    tracks = [t for t in win.cache.tracks if not t.missing and tw.can_write(t.path)]
    listed = set(win.tags_pending)                       # the marks as the scan starts (LL1)
    win._tags_marked_since = marked = set()              # marks made while the scan runs (review LL-a)
    # marks kept whatever the scan finds: songs whose file is away for now (a drive not plugged in) or that this
    # panel cannot write - a song moved or deleted since has no track here, so its mark goes (review LL1)
    keep = {path_key(t.path) for t in win.cache.tracks if t.missing or not tw.can_write(t.path)}

    def scan(report, cancelled):
        out, bad = [], 0
        for i, t in enumerate(tracks):
            if cancelled():
                return out, bad, None
            if i % 40 == 0:
                report(tr("Checking song {i} of {n}…", i=f"{i:,}", n=f"{len(tracks):,}"))
            try:
                d = tw.diff_for_track(t)
            except tw.TagWriteError:
                bad += 1
                keep.add(path_key(t.path))               # unreadable now: the mark stays
                continue
            if d:
                out.append((t, d))
        return out, bad, {path_key(t.path) for t, _d in out}

    def scanned(r):
        if win._tags_marked_since is marked:
            win._tags_marked_since = None
        if isinstance(r, Exception):
            return
        out, bad, differ = r
        if differ is not None:
            # the whole library was checked: a marked song whose file already matches, or that is no longer in
            # the library, needs nothing - drop its mark, so the list does not grow for ever (review LL1).
            # Marks made while the scan ran (new ones, and old ones made again) are not touched.
            done = listed - differ - keep - marked       # marked again meanwhile: an edit the check did not see
            if done & win.tags_pending:
                win.tags_pending -= done
        if win.overlay is None or win.overlay.panel is not panel:
            return
        if state["job"] is not None and state["job"].cancel.is_set():
            closed()
            return
        panel.set_preview(out, bad, pending=set(win.tags_pending))

    def write(idx):
        items = [panel.items[i] for i in idx]
        jobs = [(t.path, tw.values_from_track(t), tw.cover_bytes(t)) for t, _d in items]
        panel.set_writing()

        def work(report, cancelled):
            res = tw.write_files(jobs, tw.log_path_for(win.pdb.path), cancelled,
                                 lambda i, n: report(tr("Writing file {i} of {n}…", i=f"{i:,}", n=f"{n:,}")))
            win.request_deck_rescan(res.written)
            return res

        def done(res):
            if not isinstance(res, Exception):
                win.tags_pending -= {path_key(p) for p in list(res.written) + list(res.unchanged)}
            if win.overlay is None or win.overlay.panel is not panel:
                return
            if isinstance(res, Exception):
                err, res = str(res), tw.WriteResult()
                res.failed.append(("", err))
            panel.set_result(res)

        state["job"] = win.run_job(work, done, panel.set_progress)

    def cancel():
        if state["job"] is not None:
            state["job"].cancel.set()
        if panel.state == "scanning":
            panel.state = "closing"                   # not busy any more: close_overlay must not call cancel() again
            closed()

    panel.write_requested.connect(write)
    panel.cancel_requested.connect(cancel)
    state["job"] = win.run_job(scan, scanned, panel.set_progress)
    return panel


# ---- Edit > Undo tag writes... ---------------------------------------------------------------------------------
STATUS_TEXT = {"changed": "Skipped: the tags changed since moum player wrote them",
               "missing": "Skipped: the file is gone", "unreadable": "Skipped: the file cannot be read"}


class UndoTagsPanel(Panel):
    """Recent write batches (from tag_write_log.jsonl) -> pick one -> preview (what comes back, what is skipped) ->
    Restore -> result. Signals: closed, batch_chosen(index into `batches`), restore_requested, back_requested,
    cancel_requested."""

    closed = Signal()
    batch_chosen = Signal(int)
    restore_requested = Signal()
    back_requested = Signal()
    cancel_requested = Signal()

    def __init__(self, read_only_reason: str = "", parent=None):
        super().__init__(640, parent)
        self.setAccessibleName(tr("Undo tag writes"))
        self.read_only_reason = read_only_reason
        self.batches: list = []
        self.plan: list = []
        self.state = "list"
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(px(28), px(28), px(28), px(28))
        self.lay.setSpacing(px(16))
        self.heading = Heading(tr("Undo tag writes"), "", 26, 1.05, -0.02)
        self.lay.addWidget(self.heading)
        self.info = label(tr("Puts the tags (and covers) back the way they were before moum player wrote them. "
                              "A file is restored only if its tags are still what moum player wrote; files that "
                              "were changed or moved since are skipped. The values moum player holds for a restored "
                              "song (your edits and the replacement cover from that write) go back too, unless you "
                              "changed them since."))
        self.lay.addWidget(self.info)
        self.body = QWidget()
        self.body_lay = QVBoxLayout(self.body)
        self.body_lay.setContentsMargins(0, 0, px(8), 0)
        self.body_lay.setSpacing(px(4))
        self.scroll = scroll(self.body, 8, 52)
        self.lay.addWidget(self.scroll, 1)
        self.status = label("", 13, 600, "MUTE")
        self.lay.addWidget(self.status)
        foot = QHBoxLayout()
        foot.setSpacing(px(8))
        self.back_btn = PillButton(tr("Back"), 44, (20, 20), "RAISED", "INK", hover="WELL", size=14)
        self.cancel_btn = PillButton(tr("Close"), 44, (20, 20), "RAISED", "INK", hover="WELL", size=14)
        self.restore_btn = PillButton(tr("Restore"), 44, (24, 24), "ACC", "ACC_INK", hover="bright", size=14)
        foot.addWidget(self.back_btn)
        foot.addStretch(1)
        foot.addWidget(self.cancel_btn)
        foot.addWidget(self.restore_btn)
        self.lay.addLayout(foot)
        self.back_btn.clicked.connect(lambda: self.back_requested.emit())
        self.cancel_btn.clicked.connect(self._cancel)
        self.restore_btn.clicked.connect(self._restore)
        self.back_btn.setVisible(False)
        self.restore_btn.setVisible(False)

    def _clear(self) -> None:
        while self.body_lay.count():
            w = self.body_lay.takeAt(0).widget()
            if w is not None:
                w.hide()                                  # deleteLater is async: do not leave it drawn
                w.deleteLater()

    def _sub(self, text: str) -> None:
        self.heading.set_lines(tr("Undo tag writes"), text)

    def _foot(self, back: bool, restore: bool, close_text: str = "Close") -> None:
        self.back_btn.setVisible(back)
        self.restore_btn.setVisible(restore)
        self.cancel_btn.setText(tr(close_text))

    def set_list(self, batches: list) -> None:
        self.state = "list"
        self.batches = list(batches)
        self.plan = []
        self.info.setVisible(True)
        self._clear()
        for i, b in enumerate(self.batches):
            btn = PillButton(f"{b.time.replace('T', ' ')[:16]}   ·   "
                             + trn("{n} file", "{n} files", b.files),
                             44, (20, 20), "RAISED", "INK", hover="WELL", size=14)
            btn.setAccessibleName(tr("Undo {t}", t=b.time))
            btn.clicked.connect(lambda _c=False, i=i: self.batch_chosen.emit(i))
            row = QHBoxLayout()
            row.addWidget(btn)
            row.addStretch(1)
            w = QWidget()
            w.setLayout(row)
            self.body_lay.addWidget(w)
        if not self.batches:
            self.body_lay.addWidget(label(tr("Nothing to undo: moum player has not written any tags that can be "
                                              "restored."), 14, 600))
        self.body_lay.addStretch(1)
        self._sub(tr("Choose what to undo.") if self.batches else "")
        self.status.setText(tr("Newest first. The log keeps about {d} days.", d=tw.LOG_MAX_AGE_DAYS)
                            if self.batches else "")
        self._foot(False, False)

    def set_planning(self) -> None:
        self.state = "planning"
        self._clear()
        self._sub(tr("Looking at the files one by one…"))
        self._foot(False, False, "Cancel")

    def set_plan(self, batch, items: list, lib: dict | None = None) -> None:
        """lib: {path: library.tag_undo.LibraryUndo} - what is set back in the player's own values too."""
        self.state = "preview"
        self.plan = list(items)
        self.info.setVisible(False)
        self._clear()
        ok = [it for it in self.plan if it.status == "ok"]
        for it in self.plan[:MAX_ROWS]:
            name = it.path.replace("\\", "/").rsplit("/", 1)[-1]
            self.body_lay.addWidget(label(name, 14, 600))
            if it.status == "ok":
                text = diff_text(it.diff) or tr("Tags are put back.")
                if it.cover_note:
                    text += ("  ·  " if it.diff else "") + tr(it.cover_note)
                if lib is not None:
                    text = tr("File: {x}", x=text) + "\n" + lib_text(lib.get(it.path))
            else:
                text = tr(STATUS_TEXT.get(it.status, it.status))
            self.body_lay.addWidget(label(text, 12, 500, "MUTE"))
        if len(self.plan) > MAX_ROWS:
            self.body_lay.addWidget(label(tr("…and {n} more.", n=f"{len(self.plan) - MAX_ROWS:,}"), 12, 600, "MUTE"))
        self.body_lay.addStretch(1)
        self._sub(tr("Written {t}", t=batch.time.replace("T", " ")[:16]))
        skipped = len(self.plan) - len(ok)
        self.status.setText(tr("{n} file(s) will be skipped.", n=skipped) if skipped else "")
        self.restore_btn.setText(tr("Restore {n}", n=f"{len(ok):,}") if ok else tr("Restore"))
        self.restore_btn.setEnabled(bool(ok) and not self.read_only_reason)
        if self.read_only_reason:
            self.restore_btn.setToolTip(self.read_only_reason)
        self._foot(True, True)

    def set_restoring(self) -> None:
        self.state = "restoring"
        self._foot(False, False, "Stop")
        self.status.setText(tr("Restoring the tags…"))

    def set_progress(self, text: str) -> None:
        self.status.setText(text)

    def set_result(self, res, lib: dict | None = None) -> None:
        self.state = "result"
        self.info.setVisible(False)
        self._clear()
        lines = [trn("{n} file was restored.", "{n} files were restored.", len(res.restored))]
        if lib:
            n = sum(1 for p in lib.values() if p.changed)
            if n:
                lines.append(trn("The moum player values of {n} song were set back too.",
                                 "The moum player values of {n} songs were set back too.", n))
            k = [p for p in lib.values() if p.kept]
            if k:
                lines.append(trn("Kept in moum player (edited since): {n} song",
                                 "Kept in moum player (edited since): {n} songs", len(k)))
        if res.skipped:
            lines.append(tr("Skipped: {n}", n=len(res.skipped)))
        if res.failed:
            lines.append(tr("{n} file(s) failed.", n=len(res.failed)))
        if res.cancelled:
            lines.append(tr("Stopped."))
        for l in lines:
            self.body_lay.addWidget(label(l, 15, 700))
        for group in (res.skipped, res.failed, res.notes):
            for path, why in group[:30]:
                self.body_lay.addWidget(label(f"{path}\n{tr(why)}", 12, 500, "MUTE"))
        self.body_lay.addStretch(1)
        self.status.setText("")
        self._sub(tr("Finished."))
        self._foot(False, False)

    def _restore(self) -> None:
        if self.state == "preview" and self.restore_btn.isEnabled():
            self.restore_requested.emit()

    def _cancel(self) -> None:
        if self.state in ("planning", "restoring"):
            self.cancel_requested.emit()
        else:
            self.closed.emit()

    def busy(self) -> bool:
        return self.state in ("planning", "restoring")

    def cancel(self) -> None:
        self.cancel_requested.emit()

    def sizeHint(self):
        return QSize(self.width(), min(super().sizeHint().height(), px(740)))


def open_undo_tags(win):
    panel = UndoTagsPanel(read_only_reason=win._read_only_reason())
    closed = tidy._open(win, panel, tr("Undo tag writes"))
    if closed is None:
        return None
    log = tw.log_path_for(win.pdb.path)
    state = {"job": None, "batch": None}

    def show_list():
        panel.set_list(tw.list_batches(log))

    def alive() -> bool:
        return win.overlay is not None and win.overlay.panel is panel

    def chosen(i):
        b = state["batch"] = panel.batches[i]
        panel.set_planning()

        def work(report, cancelled):
            return tw.plan_restore(log, b)

        def done(r):
            if not alive() or panel.state != "planning" or state["batch"] is not b:
                return
            if isinstance(r, Exception):
                show_list()
                panel.status.setText(str(r))
                return
            ok = [it for it in r if it.status == "ok"]
            panel.set_plan(b, r, win.tag_undo_plans([it.entry for it in ok],
                                                    {it.path for it in ok if it.cover_note}))

        state["job"] = win.run_job(work, done)

    def restore():
        b = state["batch"]
        only = {it.path for it in panel.plan if it.status == "ok"}
        panel.set_restoring()

        def work(report, cancelled):
            res = tw.restore_batch(log, b, only, cancelled,
                                   lambda i, n: report(tr("Restoring file {i} of {n}…", i=f"{i:,}", n=f"{n:,}")))
            win.request_deck_rescan(res.restored)
            return res

        def done(res):
            if not alive():
                return
            if isinstance(res, Exception):
                err, res = str(res), tw.RestoreResult()
                res.failed.append(("", err))
            # the player's own values follow the files that were really restored (UI thread: player.db is written here)
            done_paths = set(res.restored)
            lib = win.tag_undo_plans([e for e in b.entries if e["path"] in done_paths],
                                     {p for p, why in res.notes if "cover" in why})
            saved = win.apply_tag_undo(lib)
            panel.set_result(res, lib if saved else None)

        state["job"] = win.run_job(work, done, panel.set_progress)

    def cancel():
        if state["job"] is not None:
            state["job"].cancel.set()
        if panel.state == "planning":
            show_list()

    panel.batch_chosen.connect(chosen)
    panel.restore_requested.connect(restore)
    panel.back_requested.connect(show_list)
    panel.cancel_requested.connect(cancel)
    show_list()
    return panel