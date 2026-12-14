"""A long job with a progress panel and a Cancel button, on top of MainWindow.run_job (worker thread).

`run_in_overlay(win, title, label, work, done)` replaces the open panel by a ProgressPanel, runs
`work(step, cancelled)` on the worker thread and hands the result to `done(result, cancelled)` on the
UI thread. `step(i, n)` reports "i of n"; `cancelled()` is polled between items, so a cancel stops
cleanly and whatever `work` finished is still returned. Nothing UI (and no player.db) is touched by
`work`: apply the result in `done`.
"""
from __future__ import annotations

import re

from PySide6.QtCore import QSize, Signal
from PySide6.QtWidgets import QHBoxLayout, QVBoxLayout

from .edit_dialog import Panel
from .i18n import tr
from .theme import px
from .widgets import Heading, PillButton, ProgressBar, wrap_label
from .worker import Worker  # noqa: F401 - re-exported: the shared background job (review A22)

_STEP = re.compile(r"^(\d+)/(\d+)$")


class ProgressPanel(Panel):
    """Heading, a line "label i of n", a bar and Cancel (-> "Stopping…"). Esc / click outside = Cancel."""

    cancel_requested = Signal()

    def __init__(self, title: str, label: str = "", parent=None):
        super().__init__(520, parent)
        self.setAccessibleName(title)
        self.label = label
        self.job = None
        self.cancelled = False
        self._busy = True
        lay = QVBoxLayout(self)
        lay.setContentsMargins(px(28), px(28), px(28), px(28))
        lay.setSpacing(px(16))
        self.heading = Heading(title, label, 26, 1.05, -0.02)
        lay.addWidget(self.heading)
        self.bar = ProgressBar(8, "ACC")
        lay.addWidget(self.bar)
        self.status = wrap_label("", 13, 600, "MUTE")
        lay.addWidget(self.status)
        foot = QHBoxLayout()
        foot.addStretch(1)
        self.cancel_btn = PillButton(tr("Cancel"), 44, (20, 20), "RAISED", "INK", hover="WELL", size=14)
        self.cancel_btn.setAccessibleName(tr("Cancel"))
        self.cancel_btn.clicked.connect(self.cancel)
        foot.addWidget(self.cancel_btn)
        lay.addLayout(foot)

    def set_progress(self, text: str) -> None:
        m = _STEP.match(text)
        if m:
            i, n = int(m.group(1)), int(m.group(2))
            self.bar.set_frac(i / n if n else 0.0)
            self.status.setText(tr("{i} of {n}", i=f"{i:,}", n=f"{n:,}"))
        else:
            self.status.setText(text)

    def busy(self) -> bool:
        return self._busy

    def cancel(self) -> None:
        if self.cancelled or not self._busy:
            return
        self.cancelled = True
        self.cancel_btn.setEnabled(False)
        self.status.setText(tr("Stopping…"))
        self.cancel_requested.emit()

    def wait(self, timeout: float = 5.0) -> None:       # MainWindow.closeEvent
        if self.job is not None:
            self.job.thread.join(timeout)

    def finish(self) -> None:
        self._busy = False

    def sizeHint(self):
        return QSize(self.width(), super().sizeHint().height())


def write_tags_in_overlay(win, changes: list[tuple], log, title: str, label: str, done, back_to=None):
    """Write `changes` [(path, values)] into the files on a worker thread behind a progress panel with
    Cancel. done(res, cancelled) on the UI thread: res is a tag_writer.WriteResult (the files done
    before a cancel are in res.written, the rest untouched), or an Exception."""
    from ..library.tag_writer import can_write, write_files

    items = [(p, v, None) for p, v in changes if can_write(p)]

    def work(step, cancelled):
        res = write_files(items, log, cancelled, step)
        win.request_deck_rescan(res.written)            # worker thread: deck_rescan has its own connection
        return res

    return run_in_overlay(win, title, label, work, done, back_to)


def undo_done(win, r, total: int) -> None:
    """After an Undo's file part: say so when it failed or was cancelled before every file was done."""
    if isinstance(r, Exception):
        win.show_toast(tr("The files could not be put back: {detail}", detail=str(r)), 6000, dot="WARN")
        return
    done = len(r.written) + len(r.unchanged) if hasattr(r, "written") else int(r)
    if done < total:
        win.show_toast(tr("Stopped: {i} of {n} files were put back. The rest keep the new tags / cover.",
                          i=done, n=total), 6000, dot="WARN")


def busy(win) -> bool:
    """A progress panel (or any busy panel) is open: a job is running."""
    ov = getattr(win, "overlay", None)
    return ov is not None and getattr(ov.panel, "busy", lambda: False)()


def refuse_if_busy(win) -> bool:
    """True (after a toast) when a job is running: an entry point that would replace the open panel
    must not start, since closing a busy panel cancels its job."""
    if busy(win):
        win.show_toast(tr("Another task is still running. Wait for it or cancel it first."), 4000, dot="WARN")
        return True
    return False


def leave(win, back_to) -> None:
    """Close the open panel and go back to the Settings section it was opened from (not while a panel that
    could not close is still there)."""
    win.close_overlay()
    if back_to and getattr(win, "overlay", None) is None:
        win.open_settings(back_to)


def make_room(win) -> tuple[bool, str | None]:
    """Before a panel opens: refuse while a job runs, remember the Settings section it is opened from and
    close what is open. -> (may open, that section). The one way panels are opened (review A24)."""
    if refuse_if_busy(win):
        return False, None
    back_to = getattr(win, "_settings_sec", None)
    win.close_overlay()
    return win.overlay is None, back_to


def show_panel(win, panel, name: str, back_to, on_close=None, bg: str = "PAPER"):
    """Open `panel` (after `make_room`); closing it goes back to `back_to`. `on_close` runs first.
    Returns the close function."""
    def closed():
        if on_close is not None:
            on_close()
        leave(win, back_to)

    panel.closed.connect(closed)
    win._open_overlay(panel, name, bg=bg)
    return closed


def open_panel(win, panel, name: str, on_close=None, bg: str = "PAPER"):
    """`make_room` and `show_panel` in one. None when the panel did not open."""
    ok, back_to = make_room(win)
    if not ok:
        return None
    return show_panel(win, panel, name, back_to, on_close, bg)


def run_in_overlay(win, title: str, label: str, work, done, back_to=None):
    """See the module docstring. `back_to`: the Settings section to return to (default: the one the
    panel being replaced was opened from). `done(result, cancelled)` may open a new panel (it then
    replaces the progress one); otherwise the overlay is closed and Settings reopened. `result` is an
    Exception when `work` raised. Returns the job (None when another busy panel is in the way, or moum player is closing)."""
    if getattr(win, "_shutdown_done", False):        # closing: nothing new starts (it would be cut short: review W4)
        return None
    if busy(win):                                    # never cancel a running job by starting another
        win.show_toast(tr("Another task is still running. Wait for it or cancel it first."), 4000, dot="WARN")
        return None
    if back_to is None:
        back_to = getattr(win, "_settings_sec", None)
    win.close_overlay()
    if win.overlay is not None:
        return None
    panel = ProgressPanel(title, label)
    win._open_overlay(panel, title)

    def run(rep, cancelled):
        return work(lambda i, n: rep(f"{i}/{n}"), cancelled)

    def fin(r):
        panel.finish()
        win._settings_sec = back_to                  # a panel opened by `done` returns there when closed
        try:
            done(r, panel.cancelled)
        finally:
            if win.overlay is not None and win.overlay.panel is panel:
                leave(win, back_to)

    job = win.run_job(run, fin, panel.set_progress)
    panel.job = job
    panel.cancel_requested.connect(job.cancel.set)
    return job
