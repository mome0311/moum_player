"""Edit > Convert...: a separate, non-modal top-level window (styled like the Settings window, one instance,
reused when open) that converts the selected songs to another format.

It shows how many songs are selected, the target format and quality, where the new files go (same folder, the
extension changes), whether the originals are backed up outside the library (and where), a preview of what
happens to each song (skipped ones with the reason), Start / Cancel, the progress and a per-file result list.
The work (library/convert.py: encode, then move the original to the backup folder or the Recycle Bin) runs
on a worker thread (MainWindow.run_job: progress, cancel between files); player.db is updated on the UI thread
when it is done. See library/convert.py for what happens to a song's row, edits and play count."""
from __future__ import annotations

import logging
import os

from PySide6.QtCore import QPoint, QSize, Qt, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication, QFileDialog, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QVBoxLayout, QWidget

from ..library import convert as C
from ..library import transcode as T
from ..library.player_db import PlayerDBError, path_key
from . import icons, theme
from .i18n import tr, trn
from .settings_panel import choice_pill, pill
from .theme import px, qc
from .widgets import PillButton, ProgressBar, Segmented, Text, Toggle, painter, plain_tip

logger = logging.getLogger(__name__)


def _wrap(text: str = "", size: float = 13, weight: int = 500, color: str = "MUTE") -> QLabel:
    lab = QLabel(text)
    lab.setTextFormat(Qt.TextFormat.PlainText)     # never HTML (review S8)
    lab.setWordWrap(True)
    lab.setFont(theme.font(size, weight))
    lab.setStyleSheet(f"color: {theme.PALETTES[theme.current_name()][color]}; background: transparent;")
    lab.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)
    return lab


def quality_options(fmt: str) -> list[tuple[str, str]]:
    info = T.FORMATS[fmt]
    if info.bit_depths:
        return [("auto", tr("Same as source"))] + [(str(d), tr("{d}-bit", d=d)) for d in info.bit_depths]
    return [(str(b), "V0" if b == T.BITRATE_V0 else str(b)) for b in info.bitrates]


def quality_from_choice(fmt: str, choice: str) -> dict:
    info = T.FORMATS[fmt]
    if info.bit_depths:
        return {} if choice == "auto" else {"bit_depth": int(choice)}
    return {"bitrate": int(choice)}


def choice_for(fmt: str, quality: dict | None) -> str:
    info = T.FORMATS[fmt]
    q = quality or {}
    if info.bit_depths:
        return str(q["bit_depth"]) if q.get("bit_depth") in info.bit_depths else "auto"
    b = q.get("bitrate")
    return str(b if b in info.bitrates else info.default_quality.get("bitrate", 256))


class ConvertWindow(QWidget):
    closed = Signal()

    def __init__(self, win, tracks):
        super().__init__(None, Qt.WindowType.Window)
        self.win = win
        self.setWindowTitle(tr("Convert"))
        self.setWindowIcon(icons.app_icon())
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setAccessibleName(tr("Convert"))
        self.setMinimumSize(px(680), px(560))
        s = win.settings
        fmts = T.available_formats()
        self.fmt = s.get("convert_format") if s.get("convert_format") in fmts else fmts[0]
        self.quality_choice = choice_for(self.fmt, (s.get("convert_quality") or {}).get(self.fmt))
        self.backup_on = bool(s.get("convert_backup"))
        self.backup_dir = s.get("convert_backup_dir") or win.default_backup_dir()
        self.tracks = list(tracks)
        self.items: list[C.Item] = []
        self.state = "setup"            # setup | running | done
        self.outcome = None
        self.job = None
        self._dead = False
        self._close_when_done = False
        self._build()
        self._place()
        self._replan()

    # ---- layout --------------------------------------------------------------------------------------------------
    def _build(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(px(24), px(20), px(24), px(18))
        root.setSpacing(px(12))
        root.addWidget(Text(tr("Convert"), 22, 800, "INK"))
        self.summary = _wrap("", 13, 600)
        root.addWidget(self.summary)

        self.form = QWidget()
        self.form_lay = QVBoxLayout(self.form)
        self.form_lay.setContentsMargins(0, 0, 0, 0)
        self.form_lay.setSpacing(px(10))
        root.addWidget(self.form)
        self._fill_form()

        self.warn = _wrap("", 13, 700, "WARN")
        root.addWidget(self.warn)
        self.warn.hide()

        self.list = QListWidget()
        self.list.setObjectName("convertList")
        self.list.setFrameShape(QListWidget.Shape.NoFrame)
        self.list.setFont(theme.font(13, 600))
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.setSelectionMode(QListWidget.SelectionMode.NoSelection)
        self.list.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        pal = theme.PALETTES[theme.current_name()]
        self.list.setStyleSheet(f"QListWidget#convertList {{ background: {pal['RAISED']}; border-radius: 12px; "
                                f"padding: 6px; outline: 0; }} QListWidget#convertList::item {{ padding: 4px 8px; }}")
        self.list.setAccessibleName(tr("Songs to convert"))
        root.addWidget(self.list, 1)

        self.bar = ProgressBar(8, "ACC")
        root.addWidget(self.bar)
        self.status = _wrap("", 13, 600)
        root.addWidget(self.status)
        self.note = _wrap("", 12, 500)
        root.addWidget(self.note)
        self.note.hide()

        foot = QHBoxLayout()
        foot.setSpacing(px(12))
        self.open_btn = pill(tr("Open backup folder"))
        self.open_btn.clicked.connect(self._open_backup)
        self.open_btn.hide()
        foot.addWidget(self.open_btn)
        foot.addStretch(1)
        self.cancel_btn = pill(tr("Close"))
        self.cancel_btn.clicked.connect(self.cancel)
        foot.addWidget(self.cancel_btn)
        self.start_btn = PillButton(tr("Start"), 38, (22, 22), "INK", "PAPER", hover="bright", size=14, weight=700)
        self.start_btn.setAccessibleName("Start")
        self.start_btn.clicked.connect(self.start)
        foot.addWidget(self.start_btn)
        root.addLayout(foot)

    def _label(self, text: str) -> Text:
        t = Text(tr(text), 13, 700, "MUTE")
        t.setFixedWidth(px(150))
        return t

    def _fill_form(self) -> None:
        while self.form_lay.count():
            it = self.form_lay.takeAt(0)
            w = it.widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()
            elif it.layout() is not None:
                _drop(it.layout())
        fmts = T.available_formats()
        # format
        row = QHBoxLayout()
        row.setSpacing(px(10))
        row.addWidget(self._label("Format"))
        self.format_pill = choice_pill("Format", [(k, T.FORMATS[k].label) for k in fmts], self.fmt, self._set_format,
                                       owner=self)
        row.addWidget(self.format_pill)
        self.quality_seg = Segmented(quality_options(self.fmt), self.quality_choice, track="WELL", vpad=7)
        self.quality_seg.setAccessibleName(tr("Quality"))
        self.quality_seg.changed.connect(self._set_quality)
        row.addWidget(self.quality_seg)
        self.kbps = Text(tr("kbps"), 13, 600, "MUTE")
        self.kbps.setVisible(not T.FORMATS[self.fmt].bit_depths)
        row.addWidget(self.kbps)
        row.addStretch(1)
        self.form_lay.addLayout(row)
        if "alac" not in fmts:
            self.form_lay.addWidget(_wrap(tr("ALAC and AAC need ffmpeg. Install it in Settings › Library."), 12))
        # destination
        row = QHBoxLayout()
        row.setSpacing(px(10))
        row.addWidget(self._label("Destination"))
        self.dest_text = _wrap(tr("Same folder as the original; the extension changes to {ext}.",
                                  ext=T.FORMATS[self.fmt].ext), 13, 600, "INK")
        row.addWidget(self.dest_text, 1)
        self.form_lay.addLayout(row)
        # backup
        row = QHBoxLayout()
        row.setSpacing(px(10))
        row.addWidget(self._label("Back up originals"))
        self.backup_tog = Toggle(self.backup_on, "Back up originals outside the library")
        self.backup_tog.toggled.connect(self._set_backup)
        row.addWidget(self.backup_tog)
        self.backup_hint = _wrap("", 13, 500)
        row.addWidget(self.backup_hint, 1)
        self.form_lay.addLayout(row)
        row = QHBoxLayout()
        row.setSpacing(px(10))
        self.backup_label = self._label("Backup folder")
        row.addWidget(self.backup_label)
        self.backup_path = _wrap(self.backup_dir, 13, 600, "INK")
        row.addWidget(self.backup_path, 1)
        self.backup_btn = pill(tr("Choose…"))
        self.backup_btn.setAccessibleName(tr("Choose backup folder"))
        self.backup_btn.clicked.connect(self._choose_backup)
        row.addWidget(self.backup_btn)
        self.form_lay.addLayout(row)
        self._sync_backup_ui()

    def _sync_backup_ui(self) -> None:
        on = self.backup_on
        self.backup_hint.setText(tr("The old files are moved there, with the same folder structure.") if on else
                                 tr("The old files are sent to the Recycle Bin."))
        for w in (self.backup_label, self.backup_path, self.backup_btn):
            w.setVisible(on)
        self.backup_path.setText(self.backup_dir)

    def paintEvent(self, e) -> None:
        painter(self).fillRect(self.rect(), qc("PAPER"))

    def _place(self) -> None:
        size = QSize(px(760), px(660)).expandedTo(self.minimumSizeHint())
        geom = self.win.settings.get("convert_window_geom")
        pos = None
        if isinstance(geom, list) and len(geom) == 4 and all(isinstance(v, int) for v in geom):
            size = QSize(max(geom[2], 1), max(geom[3], 1)).expandedTo(self.minimumSizeHint())
            from PySide6.QtCore import QRect

            r = QRect(*geom)
            if any(sc.availableGeometry().intersected(r).width() >= 120 for sc in QGuiApplication.screens()):
                pos = QPoint(geom[0], geom[1])
        screen = self.win.screen() or QGuiApplication.primaryScreen()
        if screen is not None:
            av = screen.availableGeometry()
            size = size.boundedTo(QSize(av.width(), av.height())).expandedTo(self.minimumSizeHint())
        self.resize(size)
        if pos is None:
            c = self.win.geometry().center()
            pos = QPoint(c.x() - size.width() // 2, max(0, c.y() - size.height() // 2))
        self.move(pos)

    def bring_to_front(self) -> None:
        if self.isMinimized():
            self.showNormal()
        self.show()
        self.raise_()
        self.activateWindow()

    # ---- the selection -------------------------------------------------------------------------------------------
    def set_tracks(self, tracks) -> None:
        """Opened again from the menu: show the new selection (not while a conversion runs or shows its result)."""
        if self.state == "running":
            return
        self.tracks = list(tracks)
        self.state = "setup"
        self.outcome = None
        self._set_controls_enabled(True)
        self._replan()

    def _replan(self) -> None:
        cur = self.win.engine.queue.current
        taken = {path_key(t.path) for t in self.win.cache.tracks}
        self.items = C.plan(self.tracks, self.fmt, cur.path if cur is not None else "", taken=taken)
        self.list.clear()
        todo = [i for i in self.items if not i.skip]
        to_ext = T.FORMATS[self.fmt].ext.lstrip(".").upper()
        for it in self.items:
            name = getattr(it.track, "display_title", "") or os.path.basename(it.src)
            if it.skip:
                text = f"{name}    {it.from_ext.lstrip('.').upper()}  ·  {tr(C.SKIP_TEXT[it.skip])}"
                self._add(text, "SOFT")
            else:
                self._add(f"{name}    {it.from_ext.lstrip('.').upper()}  →  {to_ext}", "INK")
        skipped = len(self.items) - len(todo)
        self.summary.setText(
            trn("{n} song selected.", "{n} songs selected.", len(self.items)) + "  " +
            (trn("{k} will be converted, {s} skipped.", "{k} will be converted, {s} skipped.", len(todo),
                 k=len(todo), s=skipped) if self.items else ""))
        self.bar.set_frac(0.0)
        self.status.setText("")
        self.note.hide()
        self.open_btn.hide()
        self.cancel_btn.setText(tr("Close"))
        self._sync_start()

    def _add(self, text: str, color: str, bold: bool = False) -> QListWidgetItem:
        it = QListWidgetItem(text)
        it.setForeground(qc(color))
        it.setToolTip(plain_tip(text))
        self.list.addItem(it)
        return it

    # ---- options -------------------------------------------------------------------------------------------------
    def _set_format(self, key: str) -> None:
        if self.state == "running" or key == self.fmt:
            return
        self.fmt = key
        s = self.win.settings
        self.quality_choice = choice_for(key, (s.get("convert_quality") or {}).get(key))
        self.win.set_setting("convert_format", key)
        if self.state == "done":
            self.state = "setup"
        self._fill_form()
        self._replan()

    def _set_quality(self, choice: str) -> None:
        self.quality_choice = choice
        q = dict(self.win.settings.get("convert_quality") or {})
        q[self.fmt] = quality_from_choice(self.fmt, choice)
        self.win.set_setting("convert_quality", q)

    def _set_backup(self, on: bool) -> None:
        self.backup_on = bool(on)
        self.win.set_setting("convert_backup", self.backup_on)
        self._sync_backup_ui()
        self._sync_start()
        self._refresh_settings_panel()

    def _choose_backup(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "Backup folder", self.backup_dir if os.path.isdir(self.backup_dir)
                                             else os.path.dirname(self.backup_dir) or "")
        if d:
            self.backup_dir = os.path.normpath(d)
            self.win.set_setting("convert_backup_dir", "" if self.backup_dir == os.path.normpath(
                self.win.default_backup_dir()) else self.backup_dir)
            self._sync_backup_ui()
            self._sync_start()
            self._refresh_settings_panel()

    def _refresh_settings_panel(self) -> None:
        sp = self.win.settings_panel()
        if sp is not None:
            sp.show_section(sp.section)

    def _roots(self) -> list[str]:
        w = self.win
        try:
            return C.library_roots(w.import_dest(), [f for f, _k in w.music_folders()], w.library_folders())
        except Exception:  # noqa: BLE001 - deck folders unreadable: the player's own folders still count
            return C.library_roots(w.import_dest())

    def _problem(self) -> str:
        if not self.win.pdb.writable:
            return tr("The moum player library was saved by a newer moum player. Changes cannot be saved.")
        if self.backup_on:
            p = C.backup_problem(self.backup_dir, self._roots())
            return tr(p) if p else ""
        return ""

    def _sync_start(self) -> None:
        problem = self._problem()
        self.warn.setText(problem)
        self.warn.setVisible(bool(problem))
        todo = any(not i.skip for i in self.items)
        self.start_btn.setEnabled(self.state == "setup" and todo and not problem)
        self.start_btn.setVisible(self.state != "done")

    def _set_controls_enabled(self, on: bool) -> None:
        for w in (self.format_pill, self.quality_seg, self.backup_tog, self.backup_btn):
            w.setEnabled(on)

    # ---- running -------------------------------------------------------------------------------------------------
    def busy(self) -> bool:
        return self.state == "running"

    def start(self) -> None:
        from .bg_job import refuse_if_busy

        if self.state != "setup" or refuse_if_busy(self.win) or self._problem():
            return
        todo = [i for i in self.items if not i.skip]
        if not todo:
            return
        fmt, quality = self.fmt, quality_from_choice(self.fmt, self.quality_choice)
        backup = self.backup_dir if self.backup_on else None
        roots = self._roots()
        self.state = "running"
        self._set_controls_enabled(False)
        self.start_btn.setEnabled(False)
        self.cancel_btn.setText(tr("Cancel"))
        self.status.setText(tr("{i} of {n}", i="0", n=f"{len(todo):,}"))
        items = list(self.items)

        def work(rep, cancelled):
            return C.run(items, fmt, quality, backup, roots, cancelled, lambda i, n: rep(f"{i}/{n}"))

        self.job = self.win.run_job(work, self._done, self._progress)

    def _progress(self, text: str) -> None:
        if self._dead:
            return
        try:
            i, n = (int(x) for x in text.split("/"))
        except ValueError:
            return
        self.bar.set_frac(i / n if n else 0.0)
        self.status.setText(tr("{i} of {n}", i=f"{i:,}", n=f"{n:,}"))

    def cancel(self) -> None:
        if self.state == "running":
            if self.job is not None:
                self.job.cancel.set()
            self.cancel_btn.setEnabled(False)
            self.status.setText(tr("Stopping…"))
        else:
            self.close()

    def _done(self, r) -> None:
        if self._dead:
            return
        self.state = "done"
        self.cancel_btn.setEnabled(True)
        self.cancel_btn.setText(tr("Close"))
        self.start_btn.hide()
        if isinstance(r, Exception):
            self.status.setText(tr("The songs could not be converted: {detail}", detail=str(r)))
            self.state = "setup"
            self._set_controls_enabled(True)
            self.start_btn.show()
            self._sync_start()
            return
        self.outcome = r
        applied, err = 0, ""
        try:
            applied = C.apply(self.win.pdb, r.results)
        except PlayerDBError as exc:
            err = str(exc)
            stuck = C.rollback(r.results)
            for res in r.results:
                if res.ok:
                    res.ok = False
                    res.error = tr("The library could not be updated: {detail}", detail=err)
            if stuck:
                logger.warning("convert: %d originals could not be put back", len(stuck))
        moves = [(x.item.src, x.item.dst) for x in r.results if x.ok]
        if moves:
            from .tidy import _relocated

            _relocated(self.win, moves)
            self.win.deck_relink.after_move(moves)
            self.win._refresh_sidebar()
            self.win.refresh()
        self._show_result(r, applied, err)
        self._set_controls_enabled(True)
        if self._close_when_done:
            self.close()

    def _show_result(self, r: C.Outcome, applied: int, err: str) -> None:
        self.list.clear()
        by_src = {id(x.item): x for x in r.results}
        to_ext = T.FORMATS[self.fmt].ext.lstrip(".").upper()
        for it in self.items:
            name = getattr(it.track, "display_title", "") or os.path.basename(it.src)
            res = by_src.get(id(it))
            if it.skip:
                self._add(f"{name}    {tr(C.SKIP_TEXT[it.skip])}", "SOFT")
            elif res is None:
                self._add(f"{name}    {tr('Not converted (stopped)')}", "SOFT")
            elif res.ok:
                self._add(f"✓  {name}    {it.from_ext.lstrip('.').upper()}  →  {to_ext}", "ACC")
            else:
                self._add(f"✗  {name}    {res.error}", "WARN")
        done, failed = len(r.done), len(r.failed)
        skipped = sum(1 for i in self.items if i.skip)
        text = trn("Converted {n} song.", "Converted {n} songs.", done)
        if failed:
            text += "  " + trn("{n} failed.", "{n} failed.", failed)
        if skipped:
            text += "  " + trn("{n} skipped.", "{n} skipped.", skipped)
        if r.cancelled:
            text += "  " + tr("Stopped before the end.")
        self.status.setText(text)
        self.bar.set_frac(1.0 if not r.cancelled else self.bar.frac)
        lines = []
        backups = [x.backup for x in r.done if x.backup]
        if backups:
            lines.append(tr("The original files were moved to {path}", path=self.backup_dir))
            self.open_btn.show()
        elif r.done:
            lines.append(tr("The original files were sent to the Recycle Bin."))
        if any(not x.item.track.own for x in r.done):
            lines.append(tr(C.DECK_NOTE))
        if err:
            lines.append(tr("The library could not be updated: {detail}", detail=err))
        self.note.setText("\n".join(lines))
        self.note.setVisible(bool(lines))

    def _open_backup(self) -> None:
        from ..platform.reveal import reveal

        if os.path.isdir(self.backup_dir):
            reveal(self.backup_dir)

    # ---- window --------------------------------------------------------------------------------------------------
    def keyPressEvent(self, e) -> None:
        if e.key() == Qt.Key.Key_Escape:
            self.cancel()
            return
        super().keyPressEvent(e)

    def finish_for_quit(self) -> None:
        """The app is closing: wait for the job (it stops between files), then store its result even when the
        queued signal has not been delivered."""
        job = self.job
        if job is None:
            return
        wait = getattr(self.win, "wait_threads", None)
        if wait is not None:                          # one long file can take minutes: wait, with a note (review A10)
            wait([job.thread])
        else:
            job.thread.join(120)
        QApplication.processEvents()
        if self.state == "running" and not job.thread.is_alive() and job.result is not None:
            self._done(job.result)

    def force_close(self) -> None:
        self._dead = True
        if self.job is not None:
            self.job.cancel.set()
        self.close()

    def closeEvent(self, e) -> None:
        if self.state == "running" and not self._dead:        # finish (or cancel) first: the files must stay consistent
            self._close_when_done = True
            self.cancel()
            e.ignore()
            return
        g = self.geometry()
        self.win.settings.set("convert_window_geom", [g.x(), g.y(), g.width(), g.height()])
        self.win.settings.save()
        super().closeEvent(e)
        self.closed.emit()


def _drop(lay) -> None:
    while lay.count():
        it = lay.takeAt(0)
        w = it.widget()
        if w is not None:
            w.setParent(None)
            w.deleteLater()
        elif it.layout() is not None:
            _drop(it.layout())
