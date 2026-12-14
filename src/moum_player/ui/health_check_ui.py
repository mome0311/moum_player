"""The library health check in the window (定期的な健康診断): a quiet pill at the foot of the sidebar
("Library · 3 to check"), a panel listing what was found with a button into each clean-up tool, the
schedule (some time after start-up, then once a day while moum player runs) and "Check now".

Nothing is changed by the check. A toast appears only when a scheduled check finds more than the
last one did; otherwise the pill is all there is. The last result is kept in settings.json
(`health_last`), so the pill shows it right after start-up without checking again.
"""
from __future__ import annotations

import datetime
import logging

from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout, QWidget

from ..library.health_check import ISSUES, HealthReport, run
from . import theme
from .edit_dialog import _Panel
from .i18n import tr
from .theme import px, pxf, qc
from .widgets import DbPill, Heading, PillButton, Text, Tile

logger = logging.getLogger(__name__)

FIRST_DELAY_MS = 30_000           # after start-up: well after the first paint and the BPM analysis start
EVERY_SEC = 24 * 3600             # once a day
POLL_MS = 15 * 60_000             # how often the schedule looks at the clock

# issue -> the window method that opens its tool
TOOLS = {"missing": "open_relink", "duplicates": "open_duplicates", "garbled": "open_fix_garbled",
         "variants": "open_merge_artists", "no_cover": "open_find_covers"}


def _label(text: str, size: float = 14, weight: int = 500, color: str = "INK") -> QLabel:
    lab = QLabel(text)
    lab.setTextFormat(Qt.TextFormat.PlainText)
    lab.setWordWrap(True)
    lab.setFont(theme.font(size, weight))
    lab.setStyleSheet(f"color: {getattr(theme, color)}; background: transparent;")
    return lab


def _when(iso: str) -> str:
    try:
        return datetime.datetime.fromisoformat(iso).strftime("%Y-%m-%d %H:%M")
    except (TypeError, ValueError):
        return iso or ""


def summary(r: HealthReport | None) -> str:
    """'Checked 2026-11-13 12:00 · 3 to look at' (for the pill's tooltip and Settings)."""
    if r is None:
        return tr("Not checked yet.")
    if r.total == 0:
        return tr("Checked {when}. Nothing to look at.", when=_when(r.checked_at))
    parts = [f"{tr(label)} {r.counts()[k]:,}" for k, label, _h in ISSUES if r.counts()[k]]
    return tr("Checked {when}: {what}.", when=_when(r.checked_at), what=" · ".join(parts))


# ---- the sidebar pill ---------------------------------------------------------------------------------------------------
class HealthPill(DbPill):
    clicked = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.set_report(None, busy=False)

    def set_report(self, r: HealthReport | None, busy: bool = False) -> None:
        if busy:
            self.set_state(tr("Library · checking…"), "MUTE", tr("Checking the library. Nothing is changed."))
        elif r is None:
            self.set_state(tr("Library · not checked"), "MUTE", summary(None))
        elif r.total:
            self.set_state(tr("Library · {n} to check", n=f"{r.total:,}"), "WARN", summary(r))
        else:
            self.set_state(tr("Library · OK"), "ACC", summary(r))

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
            e.accept()
        else:
            super().mousePressEvent(e)


# ---- the panel --------------------------------------------------------------------------------------------------------
class HealthPanel(_Panel):
    """Library check: one row per kind of issue (count + Open… into its tool), Check now / Close."""

    closed = Signal()
    check_now = Signal()
    open_tool = Signal(str)

    def __init__(self, r: HealthReport | None, busy: bool = False, parent=None):
        super().__init__(600, parent)
        self.setAccessibleName(tr("Library check"))
        lay = QVBoxLayout(self)
        lay.setContentsMargins(px(28), px(28), px(28), px(28))
        lay.setSpacing(px(16))
        sub = (tr("Checking…") if busy else
               (tr("Not checked yet") if r is None else (tr("Nothing to look at") if not r.total
                                                          else tr("{n} to look at", n=f"{r.total:,}"))))
        self.heading = Heading(tr("Library check"), sub, 26, 1.05, -0.02)
        lay.addWidget(self.heading)
        lay.addWidget(_label(tr("moum player looks through the library regularly for things the clean-up tools can "
                                "fix. Nothing is changed until you open a tool and apply it.")))
        box = Tile("GROUND", 16)
        bl = QVBoxLayout(box)
        bl.setContentsMargins(px(16), px(6), px(12), px(6))
        bl.setSpacing(0)
        self.buttons: dict[str, PillButton] = {}
        counts = r.counts() if r is not None else {}
        skipped = set(r.skipped) if r is not None else set()
        for i, (k, label, hint) in enumerate(ISSUES):
            row = QWidget()
            rl = QHBoxLayout(row)
            rl.setContentsMargins(0, px(10), 0, px(10))
            rl.setSpacing(px(12))
            col = QVBoxLayout()
            col.setSpacing(px(2))
            col.addWidget(_label(tr(label), 14, 600))
            col.addWidget(_label(tr(hint), 12, 500, "MUTE"))
            rl.addLayout(col, 1)
            n = counts.get(k)
            shown = "—" if r is None or k in skipped else f"{n:,}"
            num = Text(shown, 18, 700, "WARN" if n else "MUTE", Qt.AlignmentFlag.AlignRight, tnum=True)
            num.setFixedWidth(px(64))
            rl.addWidget(num, 0, Qt.AlignmentFlag.AlignVCenter)
            b = PillButton(tr("Open…"), 32, (14, 14), "RAISED", "INK", hover="WELL", size=12)
            b.setAccessibleName(tr("Open {name}", name=tr(label)))
            b.setEnabled(bool(n))
            b.clicked.connect(lambda _c=False, k=k: self.open_tool.emit(k))
            rl.addWidget(b, 0, Qt.AlignmentFlag.AlignVCenter)
            self.buttons[k] = b
            bl.addWidget(row)
            if i < len(ISSUES) - 1:
                line = QWidget()
                line.setFixedHeight(1)
                line.setStyleSheet(f"background: {theme.LINE if hasattr(theme, 'LINE') else theme.RAISED};")
                bl.addWidget(line)
        lay.addWidget(box)
        foot = QHBoxLayout()
        foot.setSpacing(px(12))
        self.note = _label(summary(r) if not busy else tr("Checking the library. Nothing is changed."), 12, 500, "MUTE")
        foot.addWidget(self.note, 1)
        self.check_btn = PillButton(tr("Check now"), 44, (20, 20), "RAISED", "INK", hover="WELL", size=14)
        self.check_btn.setEnabled(not busy)
        self.close_btn = PillButton(tr("Close"), 44, (24, 24), "ACC", "ACC_INK", hover="bright", size=14)
        foot.addWidget(self.check_btn)
        foot.addWidget(self.close_btn)
        lay.addLayout(foot)
        self.check_btn.clicked.connect(self.check_now)
        self.close_btn.clicked.connect(self.closed)

    def sizeHint(self):
        return QSize(self.width(), super().sizeHint().height())


# ---- the window side ----------------------------------------------------------------------------------------------------
def last_report(win) -> HealthReport | None:
    return HealthReport.from_dict(win.settings.get("health_last"))


def attach_pill(win) -> None:
    """From MainWindow._build_shell (the shell is rebuilt on zoom / theme changes): the pill under the
    deck DB pill at the foot of the sidebar."""
    pill = win.health_pill = HealthPill()
    win.sidebar.add_pill(pill)
    pill.clicked.connect(lambda: open_panel(win))
    pill.set_report(last_report(win), busy=getattr(win, "_health_job", None) is not None)
    pill.setVisible(bool(win.settings.get("health_check")))


def schedule(win) -> None:
    """From MainWindow.__init__ (once): the first check some time after start-up, then once a day."""
    win._health_job = getattr(win, "_health_job", None)
    t = win._health_timer = QTimer(win)
    t.setInterval(POLL_MS)
    t.timeout.connect(lambda: maybe_run(win))
    t.start()
    QTimer.singleShot(FIRST_DELAY_MS, win, lambda: maybe_run(win))


def due(win) -> bool:
    if not win.settings.get("health_check"):
        return False
    r = last_report(win)
    if r is None:
        return True
    try:
        age = (datetime.datetime.now() - datetime.datetime.fromisoformat(r.checked_at)).total_seconds()
    except ValueError:
        return True
    return age >= EVERY_SEC or age < 0


def maybe_run(win):
    if getattr(win, "_closing", False) or not due(win):
        return None
    return run_check(win)


def run_check(win, manual: bool = False):
    """Start a check on a worker thread (one at a time). Returns the job (None when one is running)."""
    if getattr(win, "_health_job", None) is not None:
        return None
    tracks = list(win.cache.tracks)
    own = list(getattr(win, "_own_rows", []) or [])
    albums = list(win.cache.albums())
    before = last_report(win)
    win.health_pill.set_report(before, busy=True)
    _refresh_open_panel(win, busy=True)

    def work(_report, cancelled):
        return run(tracks, own, albums, cancelled=cancelled)

    def done(r):
        win._health_job = None
        if isinstance(r, Exception) or r is None or r.cancelled:
            win.health_pill.set_report(before)
            _refresh_open_panel(win)
            return
        win.settings.set("health_last", r.to_dict())
        win.settings.save()
        win.health_pill.set_report(r)
        _refresh_open_panel(win)
        sp = win.settings_panel() if hasattr(win, "settings_panel") else None
        if sp is not None and getattr(sp, "section", "") == "tags":
            sp.show_section("tags")
        if manual:
            if not r.total and not _panel_open(win):
                win.show_toast(tr("Library check: nothing to look at."), 5000, dot="ACC")
        elif r.total > (before.total if before is not None else 0):
            win.show_toast(tr("Library check: {n} things to look at.", n=f"{r.total:,}"), 9000,
                           actions=[("Show", lambda: open_panel(win), True)], dot="WARN")

    from .. import startup_log

    startup_log.mark("health_check_started")
    win._health_job = win.run_job(work, done)
    return win._health_job


def _panel_open(win) -> bool:
    ov = getattr(win, "overlay", None)
    return ov is not None and isinstance(getattr(ov, "panel", None), HealthPanel)


def _refresh_open_panel(win, busy: bool = False) -> None:
    if _panel_open(win):
        win.overlay.set_panel(_make_panel(win, busy))


def _make_panel(win, busy: bool = False) -> HealthPanel:
    panel = HealthPanel(last_report(win), busy=busy or getattr(win, "_health_job", None) is not None)
    panel.closed.connect(win.close_overlay)
    panel.check_now.connect(lambda: run_check(win, manual=True))
    panel.open_tool.connect(lambda k: _open_tool(win, k))
    return panel


def open_panel(win) -> HealthPanel | None:
    from .bg_job import refuse_if_busy

    if refuse_if_busy(win):
        return None
    win.close_overlay()
    if win.overlay is not None:
        return None
    panel = _make_panel(win)
    win._open_overlay(panel, tr("Library check"))
    panel.close_btn.setFocus()
    return panel


def _open_tool(win, key: str) -> None:
    fn = getattr(win, TOOLS.get(key, ""), None)
    win.close_overlay()
    if fn is not None:
        fn()


def set_enabled(win, on: bool) -> None:
    """Settings › Library › Check the library regularly."""
    win.set_setting("health_check", bool(on))
    win.health_pill.setVisible(bool(on))
    if on:
        maybe_run(win)
