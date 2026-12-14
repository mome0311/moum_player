"""Import CD: a separate, non-modal top-level window (styled like the Settings window, one instance, reused when
open) to rip your own audio CD into the library.

It shows the drive and the disc, the release found on MusicBrainz (a picker when there are several; blank fields to
fill in when there is none, offline, or "Look up covers and tags online" is off), the editable track list (include,
title, artist), the format (Settings: default AIFF) and Start / Cancel. The reading and encoding run on a worker
thread (MainWindow.run_job: progress, cancel); the files go into the library folder in the library's folder layout
(library/cd_rip.py) and are registered as the player's own songs on the UI thread when the job is done.

The drive layer is injectable (`backend`, default cdrom.SystemBackend) and so is the online lookup (`FETCHER`),
so the tests use a fake drive and never touch hardware or the network."""
from __future__ import annotations

import copy
import logging
import os

from PySide6.QtCore import QPoint, QSize, Qt, Signal
from PySide6.QtGui import QGuiApplication, QIcon, QPixmap
from PySide6.QtWidgets import (QFileDialog, QGridLayout, QHBoxLayout, QLabel, QPushButton, QScrollArea, QVBoxLayout,
                               QWidget)

from ..library import accuraterip, cd_meta, cd_rip, cdrom, deck_link
from ..library import tag_writer as tagw
from ..library.online_lookup import default_fetcher
from . import icons, theme
from .i18n import tr, trn
from .settings_panel import choice_pill, pill
from .theme import px, qc
from .widgets import CheckBox, PillButton, ProgressBar, Segmented, Text, Toggle, field, painter, plain_tip

logger = logging.getLogger(__name__)

FETCHER = default_fetcher          # tests: cd_import_window.FETCHER = lambda: FakeFetcher()
MAX_COVER_BYTES = 30 * 1024 * 1024   # a chosen cover image over this is refused
FORMAT_LABELS = {"aiff": "AIFF", "wav": "WAV", "flac": "FLAC", "alac": "ALAC (Apple Lossless)", "mp3": "MP3",
                 "aac": "AAC"}


def _wrap(text: str, size: float = 13, weight: int = 500, color: str = "MUTE") -> QLabel:
    lab = QLabel(text)
    lab.setTextFormat(Qt.TextFormat.PlainText)     # never HTML (review S8)
    lab.setWordWrap(True)
    lab.setFont(theme.font(size, weight))
    lab.setStyleSheet(f"color: {theme.PALETTES[theme.current_name()][color]}; background: transparent;")
    lab.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)
    return lab


def available_formats() -> list[str]:
    try:
        from ..library import transcode

        fmts = [f for f in transcode.available_formats() if f in cd_rip.EXT]
        if fmts:
            return fmts
    except Exception:  # noqa: BLE001 - the converter is optional here
        logger.info("transcode formats unavailable", exc_info=True)
    return list(cd_rip.EXT)


def ar_text(v: accuraterip.TrackVerdict) -> tuple[str, str]:
    """The track row's words for AccurateRip's verdict, and the colour token."""
    if v.status == accuraterip.ACCURATE:
        return tr("Accurately ripped (confidence {n})", n=v.confidence), "ACC"
    if v.status == accuraterip.NOT_IN_DB:
        return tr("Not in AccurateRip database"), "MUTE"
    if v.status == accuraterip.MISMATCH:
        return tr("Mismatch"), "WARN"
    if v.status == accuraterip.NO_OFFSET:
        return tr("Offset not set"), "WARN"
    return tr("Couldn't verify"), "MUTE"


def parse_offset(text: str) -> int | None:
    """The offset field's text ("6", "+6", "-30") -> samples, None when it is not a whole number within +-5000."""
    t = text.strip().replace("\u2212", "-")
    if t and t[0] in "+-":
        digits, sign = t[1:], -1 if t[0] == "-" else 1
    else:
        digits, sign = t, 1
    if not (digits.isascii() and digits.isdigit()):
        return None
    v = sign * int(digits)
    return v if abs(v) <= 5000 else None


def _drive_model(dev) -> str:
    """The drive's "VENDOR PRODUCT" name, "" when the device cannot say (a fake, an old drive, any error)."""
    getter = getattr(dev, "drive_model", None)
    try:
        return str(getter() or "") if getter is not None else ""
    except Exception:  # noqa: BLE001 - only a convenience
        return ""


def _read_cdtext(dev) -> cdrom.CdText | None:
    """The disc's CD-Text, or None (no text, a drive / fake that cannot say, any error): never a failure."""
    reader = getattr(dev, "read_cdtext", None)
    if reader is None:
        return None
    try:
        return reader()
    except Exception:  # noqa: BLE001 - CD-Text is a bonus; a drive that errors just has none
        logger.info("CD-Text could not be read", exc_info=True)
        return None


class _TrackRow(QWidget):
    """One audio track: include, number, title, artist, length, status."""

    def __init__(self, number: int, seconds: float, title: str, artist: str, audio: bool = True):
        super().__init__()
        self.number = number
        self.audio_ok = audio
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, px(3), 0, px(3))
        lay.setSpacing(px(10))
        self.include = CheckBox(f"{number:02d}")
        self.include.setChecked(audio)
        self.include.setEnabled(audio)
        self.include.setFixedWidth(px(64))
        self.include.setAccessibleName(f"Include track {number}")
        lay.addWidget(self.include)
        self.title = field(title)
        self.title.setPlaceholderText(tr("Track {n}", n=f"{number:02d}"))
        self.title.setAccessibleName(f"Title of track {number}")
        self.artist = field(artist)
        self.artist.setPlaceholderText(tr("Artist"))
        self.artist.setAccessibleName(f"Artist of track {number}")
        lay.addWidget(self.title, 3)
        lay.addWidget(self.artist, 2)
        self.length = Text(f"{int(seconds) // 60}:{int(seconds) % 60:02d}", 13, 600, "MUTE", Qt.AlignmentFlag.AlignRight,
                           tnum=True)
        self.length.setFixedWidth(px(46))
        lay.addWidget(self.length)
        self.status = Text("", 13, 700, "MUTE", min_chars=18)
        self.status.setFixedWidth(px(232))                # "Accurately ripped (confidence 7)" in Japanese is the longest
        lay.addWidget(self.status)
        if not audio:
            self.title.setText("")
            self.title.setPlaceholderText(tr("Data track (not imported)"))
            self.title.setEnabled(False)
            self.artist.setEnabled(False)

    def set_busy(self, busy: bool) -> None:
        for w in (self.include, self.title, self.artist):
            w.setEnabled(self.audio_ok and not busy)

    def set_status(self, text: str, tone: str = "MUTE") -> None:
        self.status.color = tone
        self.status.setText(text)
        self.status.update()


class CdImportWindow(QWidget):
    closed = Signal()

    def __init__(self, win, backend=None):
        super().__init__(None, Qt.WindowType.Window)
        self.win = win
        self.backend = backend or cdrom.SystemBackend()
        self.setWindowTitle(tr("Import CD"))
        self.setWindowIcon(icons.app_icon())
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setAccessibleName(tr("Import CD"))
        self.setMinimumSize(px(760), px(560))
        s = win.settings
        self.fmt = s.get("cd_import_format")
        self.bitrate = s.get("cd_import_bitrate")
        self.secure = bool(s.get("cd_import_secure"))
        self.eject = bool(s.get("cd_import_eject"))
        self.verify = bool(s.get("cd_import_accuraterip"))
        self.drive_model = ""
        self.offset, self.offset_known = cd_rip.drive_offset(s, "")
        self.drives: list[cdrom.DriveInfo] = []
        self.drive_id = ""
        self.toc: cdrom.Toc | None = None
        self.lookup: cd_meta.LookupResult | None = None
        self.cdtext: cdrom.CdText | None = None
        self.releases: list[cd_meta.ReleaseMeta] = []
        self.rel_index = 0
        self.cover: bytes | None = None
        self.rows: list[_TrackRow] = []
        self.state = "idle"            # idle | scanning | ready | ripping | done
        self.result = None
        self.job = None
        self._scan_gen = 0
        self._detect_gen = 0
        self._detecting = False
        self.detect_job = None
        self._ripped_offset = 0
        self._cover_gen = 0
        self._late_cands: tuple | None = None       # (release, result) that arrived mid-rip; applied when it ends
        self._dead = False
        self._close_when_done = False
        self._build()
        self._place()
        self.refresh_drives()

    # ---- layout --------------------------------------------------------------------------------------------------
    def _build(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(px(24), px(20), px(24), px(18))
        root.setSpacing(px(12))
        # drive + status
        top = QHBoxLayout()
        top.setSpacing(px(10))
        top.addWidget(Text(tr("Import CD"), 22, 800, "INK"), 0, Qt.AlignmentFlag.AlignVCenter)
        top.addStretch(1)
        self.drive_slot = QHBoxLayout()
        self.drive_slot.setSpacing(px(8))
        top.addLayout(self.drive_slot)
        self.refresh_btn = pill(tr("Refresh"))
        self.refresh_btn.setAccessibleName("Refresh")
        self.refresh_btn.clicked.connect(self.refresh_drives)
        top.addWidget(self.refresh_btn)
        root.addLayout(top)
        self.disc_status = _wrap("", 13, 600)
        root.addWidget(self.disc_status)
        # release picker
        self.release_row = QWidget()
        rl = QHBoxLayout(self.release_row)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(px(10))
        rl.addWidget(Text(tr("Release"), 13, 700, "MUTE"))
        self.release_slot = QHBoxLayout()
        rl.addLayout(self.release_slot, 1)
        root.addWidget(self.release_row)
        self.release_row.hide()
        # metadata
        meta = QHBoxLayout()
        meta.setSpacing(px(14))
        self.cover_label = QLabel()
        self.cover_label.setFixedSize(px(116), px(116))
        self.cover_label.setStyleSheet(f"background: {theme.PALETTES[theme.current_name()]['WELL']}; border-radius: 10px;")
        self.cover_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        meta.addWidget(self.cover_label, 0, Qt.AlignmentFlag.AlignTop)
        grid = QGridLayout()
        grid.setHorizontalSpacing(px(10))
        grid.setVerticalSpacing(px(8))
        self.f_album = field()
        self.f_artist = field()
        self.f_year = field()
        self.f_genre = field()
        self.f_disc = field()
        self.f_discs = field()
        for e, name, ph in ((self.f_album, "Album", tr("Album")), (self.f_artist, "Album artist", tr("Album artist")),
                            (self.f_year, "Year", tr("Year")), (self.f_genre, "Genre", tr("Genre")),
                            (self.f_disc, "Disc", "1"), (self.f_discs, "Discs", "1")):
            e.setAccessibleName(name)
            e.setPlaceholderText(ph)
        self.f_year.setFixedWidth(px(90))
        self.f_disc.setFixedWidth(px(56))
        self.f_discs.setFixedWidth(px(56))
        for r, (lab, w) in enumerate(((tr("Album"), self.f_album), (tr("Album artist"), self.f_artist))):
            grid.addWidget(Text(lab, 13, 700, "MUTE"), r, 0)
            grid.addWidget(w, r, 1, 1, 5)
        grid.addWidget(Text(tr("Year"), 13, 700, "MUTE"), 2, 0)
        grid.addWidget(self.f_year, 2, 1)
        grid.addWidget(Text(tr("Genre"), 13, 700, "MUTE"), 2, 2)
        grid.addWidget(self.f_genre, 2, 3)
        disc = QHBoxLayout()
        disc.setSpacing(px(6))
        disc.addWidget(Text(tr("Disc"), 13, 700, "MUTE"))
        disc.addWidget(self.f_disc)
        disc.addWidget(Text(tr("of"), 13, 600, "MUTE"))
        disc.addWidget(self.f_discs)
        grid.addLayout(disc, 2, 4, 1, 2)
        grid.setColumnStretch(3, 1)
        meta.addLayout(grid, 1)
        root.addLayout(meta)
        # the cover note: "couldn't fetch" + Retry, or "no cover art found"
        self.cover_note = QWidget()
        cn = QHBoxLayout(self.cover_note)
        cn.setContentsMargins(0, 0, 0, 0)
        cn.setSpacing(px(10))
        self.cover_msg = _wrap("", 13, 600, "WARN")
        cn.addWidget(self.cover_msg, 1)
        self.cover_retry_btn = pill(tr("Retry"), h=32, pad=14)
        self.cover_retry_btn.setAccessibleName("Retry")
        self.cover_retry_btn.clicked.connect(self.retry_cover)
        cn.addWidget(self.cover_retry_btn, 0, Qt.AlignmentFlag.AlignVCenter)
        root.addWidget(self.cover_note)
        self.cover_note.hide()
        self.cover_state = ""          # "" | loading | ok | failed | absent
        # the candidates: small clickable pictures (the selected one is the cover) + "Choose image..."
        self.cover_picks = QWidget()
        cp = QHBoxLayout(self.cover_picks)
        cp.setContentsMargins(0, 0, 0, 0)
        cp.setSpacing(px(8))
        self.thumb_row = QHBoxLayout()
        self.thumb_row.setSpacing(px(8))
        cp.addLayout(self.thumb_row)
        cp.addStretch(1)
        self.choose_btn = pill(tr("Choose image…"), h=32, pad=14)
        self.choose_btn.setAccessibleName("Choose image")
        self.choose_btn.clicked.connect(self.choose_image)
        cp.addWidget(self.choose_btn, 0, Qt.AlignmentFlag.AlignVCenter)
        root.addWidget(self.cover_picks)
        self.cover_picks.hide()
        self.cands: list = []
        self.cand_index = -1
        self.thumb_btns: list[QPushButton] = []
        # tracks
        self.scroll = QScrollArea()
        self.scroll.setObjectName("bare")
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.viewport().setAutoFillBackground(False)
        self.tracks_box = QWidget()
        self.tracks_box.setObjectName("cdTracks")
        self.tracks_box.setStyleSheet("#cdTracks { background: transparent; }")
        self.tracks_lay = QVBoxLayout(self.tracks_box)
        self.tracks_lay.setContentsMargins(0, 0, px(8), 0)
        self.tracks_lay.setSpacing(0)
        self.tracks_lay.addStretch(1)
        self.scroll.setWidget(self.tracks_box)
        root.addWidget(self.scroll, 1)
        self.title_note = Text("", 12, 600, "MUTE")             # "Song titles are as written on iTunes."
        root.addWidget(self.title_note)
        self.title_note.hide()
        # options
        opt = QHBoxLayout()
        opt.setSpacing(px(10))
        opt.addWidget(Text(tr("Format"), 13, 700, "MUTE"))
        self.format_slot = QHBoxLayout()
        opt.addLayout(self.format_slot)
        self.bitrate_seg = Segmented([(str(b), f"{b}") for b in cd_rip.BITRATES], str(self.bitrate), track="WELL", vpad=7)
        self.bitrate_seg.setAccessibleName("Bitrate")
        self.bitrate_seg.changed.connect(self._set_bitrate)
        opt.addWidget(self.bitrate_seg)
        self.bitrate_unit = Text("kbps", 13, 600, "MUTE")
        opt.addWidget(self.bitrate_unit)
        opt.addStretch(1)
        self.secure_tog = Toggle(self.secure, "Secure mode")
        self.secure_tog.toggled.connect(self._set_secure)
        self.secure_tog.setToolTip(tr("Reads every part of a track twice and reads again when the two reads differ. "
                                      "Slower; helps to catch read errors."))
        opt.addWidget(self.secure_tog)
        opt.addWidget(Text(tr("Secure mode"), 13, 700, "INK"))
        opt.addSpacing(px(8))
        self.eject_tog = Toggle(self.eject, "Eject when done")
        self.eject_tog.toggled.connect(self._set_eject)
        opt.addWidget(self.eject_tog)
        opt.addWidget(Text(tr("Eject when done"), 13, 700, "INK"))
        root.addLayout(opt)
        # AccurateRip: verify the rip, and the drive's read offset it needs (Detect finds it with a disc that is known)
        opt2 = QHBoxLayout()
        opt2.setSpacing(px(10))
        self.ar_tog = Toggle(self.verify, "Verify with AccurateRip")
        self.ar_tog.toggled.connect(self._set_verify)
        self.ar_tog.setToolTip(tr("Checks every ripped track against the checksums other people got from the same "
                                  "disc (AccurateRip). Needs the internet; the rip works without it."))
        opt2.addWidget(self.ar_tog)
        opt2.addWidget(Text(tr("Verify with AccurateRip"), 13, 700, "INK"))
        opt2.addSpacing(px(8))
        opt2.addWidget(Text(tr("Drive read offset (samples)"), 13, 700, "MUTE"))
        self.f_offset = field(str(self.offset))
        self.f_offset.setFixedWidth(px(80))
        self.f_offset.setAccessibleName(tr("Drive read offset (samples)"))
        self.f_offset.setToolTip(tr("How many samples your drive's audio is shifted (AccurateRip's list of drives has it). "
                                    "Detect finds it with a disc that AccurateRip knows."))
        self.f_offset.editingFinished.connect(self._offset_edited)
        opt2.addWidget(self.f_offset)
        self.detect_btn = pill(tr("Detect"), h=32, pad=14)
        self.detect_btn.setAccessibleName(tr("Detect"))
        self.detect_btn.setToolTip(self.f_offset.toolTip())
        self.detect_btn.clicked.connect(self.detect_offset)
        opt2.addWidget(self.detect_btn)
        self.model_label = _wrap("", 12, 600)
        opt2.addWidget(self.model_label, 1)
        root.addLayout(opt2)
        self._fill_format_pill()
        # progress
        self.bar = ProgressBar(8, "ACC")
        root.addWidget(self.bar)
        self.status = _wrap("", 13, 600)
        root.addWidget(self.status)
        foot = QHBoxLayout()
        foot.setSpacing(px(12))
        foot.addStretch(1)
        self.cancel_btn = pill(tr("Cancel"))
        self.cancel_btn.setAccessibleName("Cancel")
        self.cancel_btn.clicked.connect(self.cancel)
        foot.addWidget(self.cancel_btn)
        self.start_btn = PillButton(tr("Start"), 38, (22, 22), "INK", "PAPER", hover="bright", size=14, weight=700)
        self.start_btn.setAccessibleName("Start")
        self.start_btn.clicked.connect(self.start)
        foot.addWidget(self.start_btn)
        root.addLayout(foot)

    def paintEvent(self, e) -> None:
        painter(self).fillRect(self.rect(), qc("PAPER"))

    def _place(self) -> None:
        size = QSize(px(880), px(700)).expandedTo(self.minimumSizeHint())
        screen = self.win.screen() or QGuiApplication.primaryScreen()
        if screen is not None:
            av = screen.availableGeometry()
            size = size.boundedTo(QSize(av.width(), av.height())).expandedTo(self.minimumSizeHint())
        self.resize(size)
        c = self.win.geometry().center()
        self.move(QPoint(c.x() - size.width() // 2, max(0, c.y() - size.height() // 2)))

    def bring_to_front(self) -> None:
        if self.isMinimized():
            self.showNormal()
        self.show()
        self.raise_()
        self.activateWindow()

    # ---- options -------------------------------------------------------------------------------------------------
    def _fill_format_pill(self) -> None:
        while self.format_slot.count():
            it = self.format_slot.takeAt(0)
            if it.widget() is not None:
                it.widget().hide()
                it.widget().deleteLater()
        fmts = available_formats()
        if self.fmt not in fmts:
            self.fmt = fmts[0]
        self.format_pill = choice_pill("Format", [(k, FORMAT_LABELS.get(k, k.upper())) for k in fmts], self.fmt,
                                       self._set_format, owner=self)
        self.format_slot.addWidget(self.format_pill)
        self._sync_quality()

    def _set_format(self, key: str) -> None:
        self.fmt = key
        self.win.set_setting("cd_import_format", key)         # MainWindow.set_setting shows it again (sync_from_settings)

    def _set_bitrate(self, v: str) -> None:
        self.bitrate = int(v)
        self.win.set_setting("cd_import_bitrate", self.bitrate)

    def _set_secure(self, on: bool) -> None:
        self.secure = bool(on)
        self.win.set_setting("cd_import_secure", self.secure)

    def _set_verify(self, on: bool) -> None:
        self.verify = bool(on)
        self.win.set_setting("cd_import_accuraterip", self.verify)

    @staticmethod
    def _releases_for(lk: cd_meta.LookupResult, toc: cdrom.Toc, cdtext) -> list:
        # the disc's own CD-Text fills what MusicBrainz leaves empty (all of it when MusicBrainz has no match);
        # copies: the looked-up releases are cached for the session
        return ([cd_meta.apply_cdtext(copy.deepcopy(r), cdtext) for r in lk.releases]
                or [cd_meta.apply_cdtext(cd_meta.blank_release(toc), cdtext)])

    def _refresh_offset(self) -> None:
        """The offset of the drive that is open (its own value, else the Settings one) into the field."""
        self.offset, self.offset_known = cd_rip.drive_offset(self.win.settings, self.drive_model)
        self.f_offset.blockSignals(True)
        self.f_offset.setText(str(self.offset))
        self.f_offset.setModified(False)
        self.f_offset.blockSignals(False)
        self.model_label.setText(self.drive_model)

    def _store_offset(self, v: int) -> None:
        """Remember the offset: for this drive model and as the Settings value."""
        if self.drive_model:
            offs = dict(self.win.settings.get("cd_import_offsets") or {})
            offs[self.drive_model] = v
            self.win.set_setting("cd_import_offsets", offs)
        self.win.set_setting("cd_import_offset", v)
        self.win.set_setting("cd_import_offset_set", True)
        self._refresh_offset()

    def _offset_edited(self) -> None:
        v = parse_offset(self.f_offset.text())
        if v is None:
            self._refresh_offset()                     # not a number: the old one stays
            return
        if self.f_offset.isModified() and (v != self.offset or not self.offset_known):
            self._store_offset(v)                      # passing through the field without typing changes nothing
        self.f_offset.setModified(False)

    def detect_offset(self) -> None:
        """"Detect": find the drive's read offset with this disc (it must be in the AccurateRip database)."""
        if self.state not in ("ready", "done", "idle") or self.toc is None or not self.drive_id or not self.toc.audio_tracks:
            return
        self._detect_gen += 1
        gen, back = self._detect_gen, self.state
        self._detecting = True
        self._set_state("scanning")
        self.status.setText(tr("Detecting the read offset…"))
        backend, drive, toc = self.backend, self.drive_id, self.toc

        online = bool(self.win.settings.get("online_lookup"))

        def work(_rep, cancelled):
            if not online:
                return "offline_setting", None
            entries = cd_rip.load_accuraterip(toc, FETCHER())
            if entries is None:
                return "unreachable", None
            if not entries:
                return "not_in_db", None
            dev = backend.open(drive)
            try:
                return "ok", cd_rip.detect_read_offset(dev, toc, entries, cancelled)
            finally:
                dev.close()

        def done(r):
            if self._dead or gen != self._detect_gen:
                return
            self._detecting = False
            self.detect_job = None
            self._set_state(back)
            if back == "done":                             # a finished import stays finished (Start is hidden then)
                self.start_btn.setEnabled(False)
                self.start_btn.setVisible(False)
            if isinstance(r, Exception):
                self.status.setText(tr("The offset could not be detected: {detail}",
                                       detail=tr(str(r)) if isinstance(r, cdrom.CdError) else tr("The disc could not be read.")))
                return
            kind, res = r
            if kind == "offline_setting":
                self.status.setText(tr("Online lookup is off in Settings, so the offset cannot be detected."))
            elif kind == "unreachable":
                self.status.setText(tr("AccurateRip could not be reached, so the offset cannot be detected."))
            elif kind == "not_in_db":
                self.status.setText(tr("This disc is not in the AccurateRip database, so the offset cannot be detected. "
                                       "Try a popular disc."))
            elif res is None:
                self.status.setText(tr("The offset could not be found. Clean the disc, or try another one that "
                                       "AccurateRip knows."))
            else:
                self._store_offset(res.offset)
                self.status.setText(tr("Read offset detected: {n} samples (confidence {c}).", n=f"{res.offset:+d}",
                                       c=res.confidence))

        self.detect_job = self.win.run_job(work, done)

    def _set_eject(self, on: bool) -> None:
        self.eject = bool(on)
        self.win.set_setting("cd_import_eject", self.eject)

    def _sync_quality(self) -> None:
        lossy = self.fmt in cd_rip.LOSSY
        self.bitrate_seg.setVisible(lossy)
        self.bitrate_unit.setVisible(lossy)

    def sync_from_settings(self) -> None:
        """The Settings window changed an option: show it."""
        s = self.win.settings
        self.fmt, self.bitrate = s.get("cd_import_format"), s.get("cd_import_bitrate")
        self.secure, self.eject = bool(s.get("cd_import_secure")), bool(s.get("cd_import_eject"))
        self.verify = bool(s.get("cd_import_accuraterip"))
        self._refresh_offset()
        for t, v in ((self.secure_tog, self.secure), (self.eject_tog, self.eject), (self.ar_tog, self.verify)):
            t.blockSignals(True)
            t.setChecked(v)
            t.blockSignals(False)
        self.bitrate_seg.current = str(self.bitrate)
        self.bitrate_seg._sync_a11y()
        self.bitrate_seg.update()
        self._fill_format_pill()

    # ---- drives and the disc --------------------------------------------------------------------------------------
    def refresh_drives(self) -> None:
        if self.state in ("ripping",) or self._detecting:
            return
        if not self.backend.supported():
            self.drives = []
            self._fill_drive_pill()
            self.set_disc_status(tr(cdrom.UNSUPPORTED), "WARN")
            self._set_state("idle")
            return
        self.drives = self.backend.drives()
        if not any(d.id == self.drive_id for d in self.drives):
            self.drive_id = self.drives[0].id if self.drives else ""
        self._fill_drive_pill()
        if not self.drives:
            self.toc = None
            self._clear_tracks()
            self._cover_gen += 1
            self.releases = []
            self._set_candidates([])
            self._set_cover_note("")
            self.set_disc_status(tr("No CD drive was found."), "WARN")
            self._set_state("idle")
            return
        self.scan_disc()

    def _fill_drive_pill(self) -> None:
        while self.drive_slot.count():
            it = self.drive_slot.takeAt(0)
            if it.widget() is not None:
                it.widget().hide()
                it.widget().deleteLater()
        if not self.drives:
            return
        self.drive_pill = choice_pill("Drive", [(d.id, d.label) for d in self.drives], self.drive_id, self._pick_drive,
                                      owner=self)
        self.drive_slot.addWidget(self.drive_pill)

    def _pick_drive(self, key: str) -> None:
        if self.state == "ripping" or self._detecting:
            return
        self.drive_id = key
        self._fill_drive_pill()
        self.scan_disc()

    def set_disc_status(self, text: str, tone: str = "MUTE") -> None:
        self.disc_status.setText(text)
        self.disc_status.setStyleSheet(f"color: {theme.PALETTES[theme.current_name()][tone]}; background: transparent;")

    def scan_disc(self) -> None:
        """Read the table of contents and look the disc up (worker thread)."""
        if not self.drive_id or self.state == "ripping" or self._detecting:
            return
        self._scan_gen += 1
        gen = self._scan_gen
        self._set_state("scanning")
        self._cover_gen += 1
        self._late_cands = None
        self._set_candidates([])
        self._set_cover_note("")
        self.set_disc_status(tr("Reading the disc…"))
        self.status.setText("")
        backend, drive = self.backend, self.drive_id
        online = bool(self.win.settings.get("online_lookup"))

        def work(_rep, _cancelled):
            dev = backend.open(drive)
            try:
                toc = dev.read_toc()
                text = _read_cdtext(dev)
                model = _drive_model(dev)
            finally:
                dev.close()
            lk = cd_meta.lookup(toc, FETCHER(), online) if toc.audio_tracks else cd_meta.LookupResult(cd_meta.NONE)
            return toc, lk, text, model

        def done(r):
            if self._dead or gen != self._scan_gen:
                return
            if isinstance(r, Exception):
                self.toc = None
                self._clear_tracks()
                msg = tr(str(r)) if isinstance(r, cdrom.CdError) else tr("The disc could not be read.")
                self.set_disc_status(msg, "WARN")
                self._set_state("idle")
                return
            self.set_disc(*r)

        self.win.run_job(work, done)

    def set_disc(self, toc: cdrom.Toc, lk: cd_meta.LookupResult, cdtext: cdrom.CdText | None = None,
                 model: str = "") -> None:
        self.toc, self.lookup, self.cdtext = toc, lk, cdtext
        self.drive_model = model
        self._refresh_offset()
        self.releases = self._releases_for(lk, toc, cdtext)
        self.rel_index = 0
        self.result = None
        n_audio, n_data = len(toc.audio_tracks), len(toc.data_tracks)
        mins = sum(t.seconds for t in toc.audio_tracks) / 60
        head = trn("{n} audio track, {m:.0f} min", "{n} audio tracks, {m:.0f} min", n_audio, m=mins)
        if n_data:
            head += " · " + trn("{n} data track is skipped", "{n} data tracks are skipped", n_data)
        if cdtext is not None and lk.status != cd_meta.OK:
            note = {cd_meta.NONE: tr("This disc is not on MusicBrainz. The details come from the disc's CD-Text; "
                                     "check them."),
                    cd_meta.OFFLINE: tr("MusicBrainz could not be reached. The details come from the disc's "
                                        "CD-Text; check them."),
                    cd_meta.DISABLED: tr("Online lookup is off in Settings. The details come from the disc's "
                                         "CD-Text; check them.")}[lk.status]
        else:
            note = {cd_meta.OK: tr("Found on MusicBrainz. Check the details before you start."),
                    cd_meta.NONE: tr("This disc is not on MusicBrainz. Fill in the details yourself."),
                    cd_meta.OFFLINE: tr("MusicBrainz could not be reached. Fill in the details yourself."),
                    cd_meta.DISABLED: tr("Online lookup is off in Settings. Fill in the details yourself.")}[lk.status]
        self.set_disc_status(head + "\n" + note, "MUTE" if lk.status == cd_meta.OK else "WARN")
        self._fill_release_pill()
        self.apply_release(0)
        self._set_state("ready" if n_audio else "idle")
        if not n_audio:
            self.set_disc_status(tr("This disc has no audio tracks."), "WARN")

    def _fill_release_pill(self) -> None:
        while self.release_slot.count():
            it = self.release_slot.takeAt(0)
            if it.widget() is not None:
                it.widget().hide()
                it.widget().deleteLater()
        many = len(self.releases) > 1
        self.release_row.setVisible(many)
        if many:
            opts = [(str(i), r.summary()) for i, r in enumerate(self.releases)]
            self.release_pill = choice_pill("Release", opts, str(self.rel_index), self._pick_release, owner=self)
            self.release_slot.addWidget(self.release_pill)
            self.release_slot.addStretch(1)

    def _pick_release(self, key: str) -> None:
        if self.state != "ready" and self.state != "done":
            return
        self.apply_release(int(key))
        self._fill_release_pill()

    def apply_release(self, i: int) -> None:
        self.rel_index = i
        rel = self.releases[i]
        self.f_album.setText(rel.title)
        self.f_artist.setText(rel.artist)
        self.f_year.setText(str(rel.year or ""))
        self.f_genre.setText(rel.genre)
        self.f_disc.setText(str(rel.disc_number))
        self.f_discs.setText(str(rel.disc_total))
        self._clear_tracks()
        self.title_note.setText(tr("Song titles are as written on {source}.", source=rel.title_source)
                                if rel.title_source else "")
        self.title_note.setVisible(bool(rel.title_source))
        by_num = {t.number: t for t in rel.tracks}
        for t in self.toc.tracks if self.toc else []:
            tm = by_num.get(t.number)
            row = _TrackRow(t.number, t.seconds, tm.title if tm else "", tm.artist if tm else "", t.audio)
            self.rows.append(row)
            self.tracks_lay.insertWidget(self.tracks_lay.count() - 1, row)
        self._set_candidates([])
        self._late_cands = None
        self._load_cover(rel)

    def _clear_tracks(self) -> None:
        for r in self.rows:
            r.hide()
            r.setParent(None)
            r.deleteLater()
        self.rows = []

    def _set_cover_note(self, state: str) -> None:
        """"failed" = the fetch broke (message + Retry); "absent" = the archive has none (message only)."""
        self.cover_state = state
        self._resync_start()
        self.cover_msg.setText({"failed": tr("Couldn't fetch the cover art."),
                                "absent": tr("No cover art found.")}.get(state, ""))
        self.cover_note.setVisible(state in ("failed", "absent"))
        self.cover_retry_btn.setVisible(state == "failed")
        self.cover_retry_btn.setEnabled(self.state not in ("ripping", "scanning"))

    def _set_cover_msg(self, text: str) -> None:
        """A one-off message in the cover note row (no Retry)."""
        self.cover_msg.setText(text)
        self.cover_note.setVisible(bool(text) or self.cover_state in ("failed", "absent"))
        self.cover_retry_btn.setVisible(self.cover_state == "failed")

    def _resync_start(self) -> None:
        """Start waits while the cover candidates are loading (so the rip never starts without the cover shown)."""
        if self.state in ("ready", "done"):
            self.start_btn.setEnabled(self.toc is not None and bool(self.toc.audio_tracks)
                                      and self.cover_state != "loading")

    def retry_cover(self) -> None:
        if self.state in ("ripping", "scanning") or self.cover_state != "failed" or not self.releases:
            return
        self._load_cover(self.releases[self.rel_index])

    def _load_cover(self, rel: cd_meta.ReleaseMeta) -> None:
        """Gather the cover candidates (iTunes, release-group front, release front) in the background."""
        by_text = rel.source == "blank" and bool(rel.title.strip())          # CD-Text only: the stores by name
        if (rel.source != "musicbrainz" and not by_text) or not self.win.settings.get("online_lookup"):
            self._set_cover_note("")
            return
        self._set_cover_note("")
        self.cover_state = "loading"
        self._resync_start()
        gen = self._scan_gen
        self._cover_gen += 1
        cgen = self._cover_gen

        def work(_r, _c):
            try:
                return cd_meta.gather_covers(rel, FETCHER())
            except cd_meta.CoverFetchError as exc:         # an expected outcome, not a crashed job
                return exc

        def done(r):
            if (self._dead or gen != self._scan_gen or cgen != self._cover_gen or not self.releases
                    or self.releases[self.rel_index] is not rel):
                return
            if self.state == "ripping":                    # the rip has its cover already: do not swap it under it
                self.cover_state = ""
                self._late_cands = (rel, r)                # shown (or Retry offered) once the rip has ended
                return
            self._apply_candidates(r)

        self.win.run_job(work, done)

    def _apply_candidates(self, r) -> None:
        if isinstance(r, Exception):
            self._set_cover_note("failed")
        elif not r:
            self._set_cover_note("absent")
        else:
            keep = [c for c in self.cands if c.kind == "file"]     # a picture the user chose meanwhile stays
            self._set_candidates(list(r) + keep, select=len(r) + len(keep) - 1 if keep else 0)
            self._set_cover_note("ok")

    def _apply_late_candidates(self) -> None:
        """Candidates that arrived while ripping: now that the rip is over they may show (or Retry appears)."""
        late, self._late_cands = self._late_cands, None
        if late is None or self._dead or not self.releases or self.releases[self.rel_index] is not late[0]:
            return
        self._apply_candidates(late[1])

    def _source_label(self, cand) -> str:
        if cand.kind == "file":
            return tr("Your file")
        if cand.kind == "group":
            return "MusicBrainz · " + tr("release group")
        if cand.kind == "release":
            return "MusicBrainz · " + tr("release")
        store = "Deezer" if cand.source == "deezer" else "iTunes"
        if cand.other_edition:
            return store + " · " + tr("another edition")
        return store + (" · " + tr("barcode match") if cand.kind.endswith("_upc") else "")

    def _set_candidates(self, cands: list, select: int = 0) -> None:
        """Show these candidates as thumbnails; `select` becomes the big cover (and the embedded one)."""
        self.cands = list(cands)
        while self.thumb_row.count():
            it = self.thumb_row.takeAt(0)
            if it.widget() is not None:
                it.widget().hide()
                it.widget().deleteLater()
        self.thumb_btns = []
        for i, cand in enumerate(self.cands):
            b = QPushButton()
            b.setFixedSize(px(52), px(52))
            b.setIconSize(QSize(px(46), px(46)))
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setFlat(True)
            pm = QPixmap()
            if pm.loadFromData(cand.thumb or cand.full or b""):
                b.setIcon(QIcon(pm))
            if cand.kind == "file" and cand.size is None:
                from ..library import cover_fetch

                cand.size = cover_fetch.image_size(cand.full or cand.thumb)
            from .online_panels import size_caption

            cap = size_caption(cand.size, cand.size_approx)
            label = self._source_label(cand)
            b.setToolTip(label)
            b.setAccessibleName(label + (" " + cap if cap else ""))
            b.clicked.connect(lambda _=False, k=i: self.select_candidate(k))
            col = QWidget()                                  # the picture with its pixel size under it
            cl = QVBoxLayout(col)
            cl.setContentsMargins(0, 0, 0, 0)
            cl.setSpacing(px(2))
            cl.addWidget(b, 0, Qt.AlignmentFlag.AlignHCenter)
            cap_label = _wrap(cap, 10.5, 600, "MUTE")
            cap_label.setWordWrap(False)
            cap_label.setAlignment(Qt.AlignmentFlag.AlignHCenter)
            cl.addWidget(cap_label)
            self.thumb_row.addWidget(col)
            self.thumb_btns.append(b)
        self.cand_index = -1
        if self.cands:
            self.select_candidate(min(max(select, 0), len(self.cands) - 1), force=True)
        else:
            self.cover = None
            self._show_cover(None)
        self._sync_picks()

    def select_candidate(self, i: int, force: bool = False) -> None:
        if not 0 <= i < len(self.cands) or (self.state == "ripping" and not force):
            return
        self.cand_index = i
        cand = self.cands[i]
        self.cover = cand.full or cand.thumb
        self._show_cover(self.cover)
        pal = theme.PALETTES[theme.current_name()]
        for k, b in enumerate(self.thumb_btns):
            b.setStyleSheet(f"QPushButton {{ background: {pal['WELL']}; border-radius: 8px; "
                            f"border: 3px solid {pal['ACC'] if k == i else 'transparent'}; }}")

    def choose_image(self) -> None:
        """"Choose image...": a local JPEG / PNG becomes the selected cover."""
        if self.state in ("ripping", "scanning"):
            return
        path, _ = QFileDialog.getOpenFileName(self, tr("Choose image…"), "",
                                              tr("Images") + " (*.jpg *.jpeg *.png);;" + tr("All files") + " (*)")
        if not path:
            return
        try:
            if os.path.getsize(path) > MAX_COVER_BYTES:
                self._set_cover_msg(tr("The image is too large (over 30 MB)."))
                return
            with open(path, "rb") as fh:
                data = fh.read()
        except OSError:
            logger.warning("cover file could not be read", exc_info=True)
            self._set_cover_msg(tr("That file is not a JPEG or PNG image."))
            return
        pm = QPixmap()
        if not (data[:3] == b"\xff\xd8\xff" or data[:8] == b"\x89PNG\r\n\x1a\n") or not pm.loadFromData(data):
            self._set_cover_msg(tr("That file is not a JPEG or PNG image."))
            return
        self._set_cover_msg("")
        from ..library.cover_fetch import CoverCandidate

        cand = CoverCandidate("file", "", "", kind="file", thumb=data, full=data)
        self._set_candidates(self.cands + [cand], select=len(self.cands))

    def _sync_picks(self) -> None:
        """The picture row is there while a disc is open; Choose image... is off while busy."""
        show = self.toc is not None and self.state in ("ready", "done", "scanning", "ripping")
        self.cover_picks.setVisible(show)
        self.choose_btn.setEnabled(self.state in ("ready", "done"))
        for b in self.thumb_btns:
            b.setEnabled(self.state in ("ready", "done"))

    def _show_cover(self, data: bytes | None) -> None:
        pm = QPixmap()
        if data and pm.loadFromData(data):
            self.cover_label.setPixmap(pm.scaled(self.cover_label.size(), Qt.AspectRatioMode.KeepAspectRatio,
                                                 Qt.TransformationMode.SmoothTransformation))
        else:
            self.cover_label.clear()

    # ---- state ---------------------------------------------------------------------------------------------------
    def _set_state(self, state: str) -> None:
        self.state = state
        busy = state in ("ripping", "scanning")
        editing = state in ("ready", "done")
        self.refresh_btn.setEnabled(not busy)
        self.cover_retry_btn.setEnabled(state not in ("ripping", "scanning"))
        self._sync_picks()
        self.start_btn.setVisible(state != "ripping")
        self.start_btn.setEnabled(editing and self.toc is not None and bool(self.toc.audio_tracks)
                                  and self.cover_state != "loading")        # wait for the cover candidates
        self.start_btn.setText(tr("Start") if state != "done" else tr("Import again"))
        self.cancel_btn.setText(tr("Cancel") if state == "ripping" else tr("Close"))
        self.cancel_btn.setEnabled(True)
        for w in (self.f_album, self.f_artist, self.f_year, self.f_genre, self.f_disc, self.f_discs, self.format_pill,
                  self.bitrate_seg, self.secure_tog, self.eject_tog, self.ar_tog, self.f_offset):
            w.setEnabled(editing or state == "idle")
        self.detect_btn.setEnabled(editing and self.toc is not None and bool(self.toc.audio_tracks))
        for r in self.rows:
            r.set_busy(state == "ripping")

    # ---- ripping -------------------------------------------------------------------------------------------------
    def release_from_fields(self) -> cd_meta.ReleaseMeta:
        base = self.releases[self.rel_index] if self.releases else cd_meta.ReleaseMeta()

        def num(e, default):
            t = e.text().strip()
            return int(t) if t.isdigit() and int(t) > 0 else default

        return cd_meta.ReleaseMeta(
            title=self.f_album.text().strip(), artist=self.f_artist.text().strip(),
            year=num(self.f_year, None), genre=self.f_genre.text().strip(), label=base.label,
            catalog_no=base.catalog_no, disc_number=num(self.f_disc, 1), disc_total=max(num(self.f_discs, 1),
                                                                                       num(self.f_disc, 1)),
            mbid=base.mbid, group_mbid=base.group_mbid, source=base.source, barcode=base.barcode,
            compilation=tagw.is_various(self.f_artist.text().strip()) or (base.compilation and self.f_artist.text().strip() == base.artist.strip()), country=base.country)

    def jobs(self) -> list[cd_rip.TrackJob]:
        return [cd_rip.TrackJob(r.number, r.title.text().strip(), r.artist.text().strip())
                for r in self.rows if r.include.isChecked() and r.audio_ok]

    def start(self) -> None:
        from .bg_job import refuse_if_busy

        if self.state not in ("ready", "done") or self.toc is None or self.cover_state == "loading":
            return
        if refuse_if_busy(self.win):
            return
        jobs = self.jobs()
        if not jobs:
            self.status.setText(tr("Tick at least one track to import."))
            return
        if not self.win.pdb.writable:
            self.status.setText(tr("The moum player library cannot be changed right now, so nothing can be imported."))
            return
        dest = self.win.import_dest()
        try:
            os.makedirs(dest, exist_ok=True)
        except OSError as exc:
            self.status.setText(tr("The music folder cannot be used: {detail}", detail=exc.strerror or str(exc)))
            return
        rel, toc, backend, drive = self.release_from_fields(), self.toc, self.backend, self.drive_id
        s = self.win.settings
        fmt, secure, eject = self.fmt, self.secure, self.eject
        verify, offset, offset_known = self.verify, self.offset, self.offset_known
        online = bool(s.get("online_lookup"))             # off = no request at all, AccurateRip included
        self._ripped_offset = offset
        self._ripped_online = online
        quality = cd_rip.quality_for(fmt, self.bitrate)
        layout, cover = s.get("import_layout"), self.cover
        deck_db = self.win.deck_db_path()
        deck_on = bool(s.get("deck_register")) and os.path.isfile(str(deck_db))
        self.result = None
        for r in self.rows:
            r.set_status("")
        self.bar.set_frac(0)
        self.status.setText(tr("Reading the disc…"))
        self._set_state("ripping")
        encoder = getattr(self, "encoder", None)
        n_jobs = len(jobs)
        self._queued = [j.number for j in jobs]

        def work(rep, cancelled):
            dev = backend.open(drive)
            rows: list = []
            try:
                now = dev.read_toc()                       # the disc must still be the one that was read
                if [(t.start, t.end, t.audio) for t in now.tracks] != [(t.start, t.end, t.audio) for t in toc.tracks]:
                    raise cdrom.CdError("The disc was changed. Press Refresh and try again.")
                entries = cd_rip.load_accuraterip(toc, FETCHER()) if verify and online else None   # never fails the rip
                res = cd_rip.rip_disc(
                    dev, toc, rel, jobs, dest, fmt, quality, secure, layout, cover,
                    on_rows=lambda r, _fx: rows.extend(r),
                    progress=lambda i, n, f: rep(f"{i}|{n}|{f:.4f}"), cancel=cancelled, encoder=encoder,
                    offset=offset, verify=verify, ar_entries=entries, offset_known=offset_known)
                link = None
                if deck_on and res.folders:
                    link = deck_link.register_folders(deck_db, res.folders)
                ejected = ""
                if eject and not res.cancelled and not res.aborted and not res.failed:
                    try:
                        dev.eject()
                    except cdrom.CdError as exc:
                        ejected = tr(str(exc))
                return res, rows, link, ejected
            finally:
                dev.close()

        def progress(text: str) -> None:
            try:
                i, n, f = text.split("|")
                i, n, f = int(i), int(n), float(f)
            except ValueError:
                return
            self.bar.set_frac((i + f) / max(1, n))
            for k, r in enumerate(x for x in self.rows if x.number in self._queued):
                if k < i:
                    r.set_status(tr("Done"), "ACC")
                elif k == i:
                    r.set_status(tr("Reading {p}%", p=int(f / cd_rip.READ_SHARE * 100)) if f < cd_rip.READ_SHARE
                                 else tr("Encoding…"), "INK")
            self.status.setText(tr("Track {i} of {n}", i=i + 1, n=n_jobs))

        self.job = self.win.run_job(work, self._finished, progress)

    def cancel(self) -> None:
        """Cancel while ripping; otherwise Close."""
        if self.state == "ripping" and self.job is not None:
            self.job.cancel.set()
            self.cancel_btn.setEnabled(False)
            self.status.setText(tr("Stopping…"))
            return
        self.close()

    def _finished(self, r) -> None:
        self.job = None
        if self._dead:
            return
        if isinstance(r, Exception):
            self.status.setText(tr("The import stopped: {detail}", detail=str(r)))
            self._set_state("ready")
            self._apply_late_candidates()
            if self._close_when_done:
                self.close()
            return
        res, rows, link, eject_err = r
        self.result = res
        if res.run is not None and rows:
            try:
                rel = self.release_from_fields()
                self.win.store_import_rows(rows, {}, {r.path: (rel.disc_number, rel.disc_total) for r in rows})
            except Exception:  # noqa: BLE001 - the window is closing / the library is read-only
                logger.warning("CD import rows could not be stored", exc_info=True)
            else:
                self.win.import_finished(_Shim(link is not None), res.run, link)
        for row in self.rows:
            tr_ = next((t for t in res.tracks if t.number == row.number), None)
            if tr_ is None:
                continue
            if tr_.status == "done":
                if tr_.report.clean and tr_.verdict is not None:
                    text, tone = ar_text(tr_.verdict)
                    row.set_status(text, tone)
                    row.status.setToolTip(plain_tip(text))
                elif tr_.report.clean:
                    row.set_status(tr("Done") + (f" ({tr_.report.rereads}×)" if tr_.report.rereads else ""), "ACC")
                else:
                    bad = len(tr_.report.unreadable) or tr_.report.unverified
                    row.set_status(trn("{n} read error", "{n} read errors", bad), "WARN")
            elif tr_.status == "failed":
                row.set_status(tr("Failed"), "WARN")
                row.status.setToolTip(tr(tr_.error))
            elif tr_.status == "cancelled":
                row.set_status(tr("Cancelled"), "MUTE")
        self.bar.set_frac(1.0 if not res.cancelled and not res.aborted else self.bar.frac)
        if res.ar_checked:
            logger.info("AccurateRip (%s, offset %+d): %s", res.ar_state, self._ripped_offset,
                        ", ".join(f"{t.number}={t.verdict.status}:{t.verdict.confidence}" for t in res.done
                                  if t.verdict is not None))
        self.status.setText(self.summary(res, link, eject_err))
        if self.win.isVisible():
            self.win.show_toast(self.status.text(), 6000, dot="ACC")
        self._set_state("done")
        self.start_btn.setEnabled(False)
        self.start_btn.setVisible(False)
        self._apply_late_candidates()
        if self._close_when_done:
            self.close()

    def summary(self, res, link, eject_err: str = "") -> str:
        n, total = len(res.done), len(res.tracks)
        parts = [trn("Imported {n} of {t} track into the library.", "Imported {n} of {t} tracks into the library.", n,
                     t=total)]
        if res.cancelled:
            parts.append(tr("Stopped: the tracks already finished were kept, nothing half-written was left."))
        if res.aborted:
            parts.append(tr("The disc could not be read any more: {detail}", detail=tr(res.aborted)))
        if res.failed and not res.aborted:
            parts.append(trn("{n} track failed.", "{n} tracks failed.", len(res.failed)))
        if res.problems:
            parts.append(trn("{n} track had read errors: unreadable parts were filled with silence.",
                             "{n} tracks had read errors: unreadable parts were filled with silence.", res.problems))
        if res.ar_checked and res.done:
            parts.append(self.ar_summary(res, getattr(self, "_ripped_online", True)))
        if link is not None and link.status == deck_link.ADDED:
            parts.append(tr("Added to moum deck."))
        if eject_err:
            parts.append(eject_err)
        return " ".join(parts)

    @staticmethod
    def ar_summary(res, online: bool = True) -> str:
        """The AccurateRip line of the summary. `online`: the "Look up covers and tags online" setting was on (off = no
        request was made, which is not the same as "could not be reached")."""
        if res.ar_state == "unreachable" and not online:
            return tr("AccurateRip check skipped: online lookup is off.")
        if res.ar_state == "unreachable":
            return tr("AccurateRip could not be reached, so the tracks were not verified.")
        if res.ar_state == "not_in_db":
            return tr("This disc is not in the AccurateRip database, so the tracks could not be verified.")
        n_ok, n_all = res.ar_count(accuraterip.ACCURATE), len(res.done)
        text = tr("Accurately ripped (AccurateRip): {n} of {t}.", n=n_ok, t=n_all)
        if res.ar_count(accuraterip.NO_OFFSET):
            text += " " + tr("The drive's read offset is not set, so tracks that did not match cannot be judged. "
                             "Set it (Detect) and import again.")
        elif res.ar_count(accuraterip.MISMATCH):
            text += " " + trn("{n} track did not match.", "{n} tracks did not match.", res.ar_count(accuraterip.MISMATCH))
        return text

    # ---- closing -------------------------------------------------------------------------------------------------
    def busy(self) -> bool:
        return self.state == "ripping"

    def force_close(self) -> None:
        """MainWindow is closing: stop the job, wait for it, close."""
        if self.job is not None:
            self.job.cancel.set()
            wait = getattr(self.win, "wait_threads", None)
            if wait is not None:                      # a track being ripped finishes first (review A10)
                wait([self.job.thread])
            else:
                self.job.thread.join(10)
            from PySide6.QtWidgets import QApplication

            QApplication.processEvents()                  # delivers the result: finished tracks are registered
        self._dead = True
        self.close()

    def closeEvent(self, e) -> None:
        if self.detect_job is not None:
            self.detect_job.cancel.set()               # the detection stops reading the drive
        if self.state == "ripping" and not self._dead:
            self._close_when_done = True              # stop, finish cleaning up, then close
            self.cancel()
            e.ignore()
            return
        self._dead = True
        super().closeEvent(e)
        self.closed.emit()

    def keyPressEvent(self, e) -> None:
        if e.key() == Qt.Key.Key_Escape:
            self.close()
            return
        super().keyPressEvent(e)


class _Shim:
    """What MainWindow.import_finished reads from the import panel."""

    def __init__(self, deck: bool):
        self.opts = {"mode": "copy", "deck": deck}

