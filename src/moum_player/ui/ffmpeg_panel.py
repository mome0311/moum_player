"""Install ffmpeg - in-app, on the window's overlay layer (same look as Edit properties: 640 wide, --paper,
radius 28). Four steps:

  confirm   where it comes from, about how big, its licence (GPL - the user downloads it, moum player does
            not bundle it) and where it is saved; Cancel / Install
  running   bytes downloaded (a worker thread - the UI keeps running), Cancel
  done      "ffmpeg is ready"; Play "<song>" again (when a song failed for lack of it) / Done
  failed    the reason (checksum mismatch, size, network, ...); Close / Try again

The download itself is moum_player.ffmpeg_setup.install (HTTPS only, size limit, SHA-256 from gyan.dev and the same
SHA-256 from its GitHub mirror, only bin/ffmpeg.exe unpacked, checked to run before it is moved into place)."""
from __future__ import annotations

import threading

from PySide6.QtCore import QObject, QRectF, Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout, QWidget

from .. import ffmpeg_setup
from . import theme
from .edit_dialog import _Panel
from .i18n import tr
from .theme import px, pxf, qc
from .widgets import Heading, PillButton, ProgressBar, Text, painter


def _mb(n: int) -> str:
    return f"{n / (1024 * 1024):,.1f} MB"


def _wrap(text: str, size: float = 13, weight: int = 500, color: str = "MUTE") -> QLabel:
    lab = QLabel(text)
    lab.setTextFormat(Qt.TextFormat.PlainText)     # never HTML (review S8)
    lab.setWordWrap(True)
    lab.setFont(theme.font(size, weight))
    lab.setStyleSheet(f"color: {theme.PALETTES[theme.current_name()][color]}; background: transparent;")
    return lab


class _InfoBox(QWidget):
    """--ground box (radius 16) of LABEL / value lines."""

    def __init__(self, items: list[tuple[str, str]]):
        super().__init__()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(px(16), px(14), px(16), px(14))
        lay.setSpacing(px(10))
        for k, v in items:
            col = QVBoxLayout()
            col.setSpacing(px(3))
            col.addWidget(Text(tr(k), 11, 700, "MUTE", spacing_em=0.06))
            col.addWidget(_wrap(v, 13, 600, "INK"))
            lay.addLayout(col)

    def paintEvent(self, e):
        p = painter(self)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(qc("GROUND"))
        p.drawRoundedRect(QRectF(self.rect()), pxf(16), pxf(16))


class _Bridge(QObject):
    progress = Signal(int, int)
    finished = Signal(str)
    failed = Signal(str, bool)


class FfmpegPanel(_Panel):
    """`retry_title`: the song that could not be played (offers to play it again when done)."""

    closed = Signal()
    installed = Signal(str)
    retry = Signal()

    def __init__(self, retry_title: str = "", installer=None, parent=None):
        super().__init__(640, parent)
        self.retry_title = retry_title
        self.installer = installer or ffmpeg_setup.install
        self.step = "confirm"
        self.error = ""
        self.done_bytes = self.total_bytes = 0
        self._cancel = threading.Event()
        self._thread: threading.Thread | None = None
        self.bridge = _Bridge()
        self.bridge.progress.connect(self._on_progress)
        self.bridge.finished.connect(self._on_finished)
        self.bridge.failed.connect(self._on_failed)
        self.setAccessibleName(tr("Install ffmpeg"))
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(px(28), px(28), px(28), px(28))
        self.lay.setSpacing(px(18))
        self.buttons: dict[str, PillButton] = {}
        self.bar: ProgressBar | None = None
        self.count: Text | None = None
        self.rebuild()

    # ---- steps -----------------------------------------------------------------------------------------------
    def rebuild(self) -> None:
        from .export_panel import _clear

        _clear(self.lay)
        self.buttons = {}
        self.bar = self.count = None
        getattr(self, "_" + self.step)()
        # widgets added to a visible panel are shown by a queued call: run it now, so the size is right
        from PySide6.QtCore import QCoreApplication, QEvent

        QCoreApplication.sendPostedEvents(None, QEvent.Type.MetaCall)
        self.layout().activate()
        self.updateGeometry()
        from .widgets import relayout_overlay

        relayout_overlay(self)

    def _foot(self, buttons: list[tuple[str, str, object]], text: str = "") -> None:
        row = QHBoxLayout()
        row.setSpacing(px(10))
        if text:
            row.addWidget(_wrap(text, 12), 1)
        else:
            row.addStretch(1)
        for name, kind, slot in buttons:
            if kind == "acc":
                b = PillButton(tr(name), 44, (26, 26), "ACC", "ACC_INK", hover="bright", size=14, weight=700)
            elif kind == "ink":
                b = PillButton(tr(name), 44, (26, 26), "INK", "PAPER", hover="bright", size=14, weight=700)
            else:
                b = PillButton(tr(name), 44, (20, 20), "RAISED", "INK", hover="WELL", size=14, weight=700)
            b.setAccessibleName(tr(name))
            b.clicked.connect(slot)
            row.addWidget(b)
            self.buttons[name] = b
        self.lay.addLayout(row)

    def _confirm(self) -> None:
        self.lay.addWidget(Heading(tr("Install ffmpeg"), tr("for M4A and ALAC files"), 26, 1.05, -0.02))
        self.lay.addWidget(_wrap(tr("moum player needs ffmpeg to play M4A and ALAC files. It is downloaded once and "
                                    "kept for moum player."), 14, 500, "INK"))
        can = ffmpeg_setup.can_install()
        items = [
            ("FROM", f"{ffmpeg_setup.SOURCE_NAME}\n{ffmpeg_setup.WIN_ZIP_URL}"),
            ("SIZE", tr("About {mb} MB to download. Only ffmpeg.exe is kept.", mb=ffmpeg_setup.SIZE_HINT_MB)),
            ("LICENCE", tr("ffmpeg is free software under the GNU GPL. You download it from its publisher; moum player "
                           "does not include it.")),
            ("SAVED TO", str(ffmpeg_setup.managed_dir())),
        ]
        self.lay.addWidget(_InfoBox(items))
        self.lay.addWidget(_wrap(tr("The download is checked against the checksum its publisher posts and the one on "
                                    "its GitHub mirror, and tried once, before it is used.")))
        if not can:
            self.lay.addWidget(_wrap(tr("Automatic installation is only available on Windows. Install ffmpeg from "
                                        "ffmpeg.org, then choose Locate… in Settings › Library."), 13, 600, "INK"))
        self._foot([("Cancel", "", self.closed), ("Install", "acc", self.start)])
        self.buttons["Install"].setEnabled(can)

    def _running(self) -> None:
        self.lay.addWidget(Heading(tr("Installing ffmpeg"), tr("Downloading…"), 26, 1.05, -0.02))
        self.bar = ProgressBar(10, "ACC")
        self.lay.addWidget(self.bar)
        self.count = Text("", 14, 700, "INK", tnum=True)
        self.lay.addWidget(self.count)
        self._on_progress(self.done_bytes, self.total_bytes)
        self._foot([("Cancel", "", self.cancel)], tr("You can keep listening while ffmpeg downloads."))

    def _done(self) -> None:
        self.lay.addWidget(Heading(tr("ffmpeg is ready"), tr("M4A and ALAC files can be played"), 26, 1.05, -0.02))
        self.lay.addWidget(_wrap(tr("Saved to {path}.", path=str(ffmpeg_setup.managed_dir())), 13))
        btns = [("Done", "ink" if not self.retry_title else "", self.closed)]
        if self.retry_title:
            btns.append((tr("Play “{title}”", title=self.retry_title), "acc", self._retry))
        self._foot(btns)

    def _failed(self) -> None:
        cancelled = self.error == "cancelled"
        self.lay.addWidget(Heading(tr("ffmpeg was not installed"), tr("Cancelled") if cancelled else tr("Something went wrong"),
                                   26, 1.05, -0.02, color2="WARN" if not cancelled else "SOFT"))
        if cancelled:
            self.lay.addWidget(_wrap(tr("The download was cancelled. Nothing was installed."), 14, 500, "INK"))
        else:
            self.lay.addWidget(_wrap(tr("ffmpeg could not be installed: {why}", why=tr(self.error)), 14, 500, "INK"))
            self.lay.addWidget(_wrap(tr("Nothing was installed. You can try again, or install ffmpeg yourself and "
                                        "choose Locate… in Settings › Library.")))
        self._foot([("Close", "", self.closed), ("Try again", "acc", self.start)])

    # ---- the work ---------------------------------------------------------------------------------------------
    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._cancel.clear()
        self.done_bytes = self.total_bytes = 0
        self.step = "running"
        self.rebuild()
        b = self.bridge

        def work():
            try:
                path = self.installer(progress=lambda d, t: b.progress.emit(int(d), int(t)),
                                      cancel=self._cancel.is_set)
            except ffmpeg_setup.Cancelled:
                b.failed.emit("cancelled", True)
            except ffmpeg_setup.InstallError as exc:
                b.failed.emit(str(exc), False)
            except Exception as exc:  # noqa: BLE001 - any surprise ends in the failed step, not a crash
                b.failed.emit(f"unexpected error: {exc}", False)
            else:
                b.finished.emit(path)

        self._thread = threading.Thread(target=work, name="ffmpeg-install", daemon=True)
        self._thread.start()

    def cancel(self) -> None:
        self._cancel.set()
        if self.count is not None:
            self.count.setText(tr("Cancelling…"))

    def busy(self) -> bool:
        return self.step == "running"

    def wait(self, timeout: float = 10.0) -> None:
        """Tests: wait for the worker (its result still arrives through the event loop)."""
        if self._thread is not None:
            self._thread.join(timeout)

    def _on_progress(self, done: int, total: int) -> None:
        self.done_bytes, self.total_bytes = done, total
        if self.bar is not None:
            self.bar.set_frac(done / total if total else 0.0)
        if self.count is not None and not self._cancel.is_set():
            self.count.setText(tr("{done} of {total}", done=_mb(done), total=_mb(total)) if total else _mb(done))

    def _on_finished(self, path: str) -> None:
        self.step = "done"
        self.rebuild()
        self.installed.emit(path)
        if "Done" in self.buttons:
            self.buttons[next(iter(self.buttons))].setFocus()

    def _on_failed(self, why: str, cancelled: bool) -> None:
        self.error = "cancelled" if cancelled else why
        self.step = "failed"
        self.rebuild()

    def _retry(self) -> None:
        self.retry.emit()
        self.closed.emit()
