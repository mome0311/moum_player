"""Check for updates in the window (Settings › Online): only by hand, with the "Check now" button (moum player
never checks by itself; `maybe_run` is kept for tests and is not scheduled). Library/updates.py does the asking (GitHub Releases, through online_lookup.Fetcher);
this file decides when, shows the answer in a toast with a button that opens the release page in the browser. moum
player never downloads or installs anything.

No request is made while the update source is not set (moum_player.UPDATE_REPO) or while the online setting
("Look up covers and tags online") is off.
"""
from __future__ import annotations

import datetime
import logging

from PySide6.QtCore import QTimer, QUrl
from PySide6.QtGui import QDesktopServices

from ..library import updates
from .i18n import tr

logger = logging.getLogger(__name__)

FIRST_DELAY_MS = 20_000
POLL_MS = 60 * 60_000          # how often the schedule looks at the clock (a check happens once a day at most)


def open_url(url: str) -> None:
    """Open a web page in the browser (tests replace this)."""
    QDesktopServices.openUrl(QUrl(url))


class UpdateController:
    def __init__(self, win, fetcher=None):
        self.win = win
        self.fetcher = fetcher                 # None: online_lookup.default_fetcher(); tests give a fake
        self._job = None
        self._manual_pending = False
        self.last_result: updates.UpdateResult | None = None
        # No background schedule: the user asked for no automatic update checks. Only "Check now" asks.

    # ---- what the Settings rows need ----------------------------------------------------------------------------------
    @staticmethod
    def configured() -> bool:
        return updates.configured()

    def online(self) -> bool:
        return bool(self.win.settings.get("online_lookup"))

    def last_text(self) -> str:
        last = self.win.settings.get("last_update_check")
        try:
            return datetime.datetime.fromisoformat(last).strftime("%Y-%m-%d %H:%M")
        except (TypeError, ValueError):
            return ""

    # ---- running a check ---------------------------------------------------------------------------------------------
    def maybe_run(self):
        """The schedule: the setting is on, the online setting is on, and the last check is over a day ago."""
        s = self.win.settings
        if (getattr(self.win, "_closing", False) or not s.get("check_updates") or not self.configured()
                or not self.online() or not updates.due(s.get("last_update_check"))):
            return None
        return self.run(manual=False)

    def check_now(self):
        """Settings › Online › Check now: always answers (a toast)."""
        w = self.win
        if not self.configured():
            w.show_toast(tr("Update checking is not set up in this build."), 6000, dot="WARN")
            return None
        if not self.online():
            w.show_toast(tr("Online access is off. Turn on “Look up covers and tags online” in Settings › Online "
                            "first."), 7000, dot="WARN")
            return None
        return self.run(manual=True)

    def run(self, manual: bool):
        if self._job is not None:
            self._manual_pending = self._manual_pending or manual     # the button is answered when the running check ends
            return self._job
        fetcher = self.fetcher

        def work(_report, _cancelled):
            return updates.check(fetcher)

        self._job = self.win.run_job(work, lambda r: self._done(r, manual))
        return self._job

    def _done(self, r, manual: bool) -> None:
        win = self.win
        self._job = None
        manual = manual or self._manual_pending
        self._manual_pending = False
        if isinstance(r, Exception):
            r = updates.UpdateResult(updates.FAILED, detail=str(r))
        self.last_result = r
        s = win.settings
        if r.status != updates.FAILED:
            s.set("last_update_check", datetime.datetime.now().isoformat(timespec="minutes"))
            s.save()
        if r.status == updates.NEWER:
            if not manual and win.tray.active and not win.is_window_shown():
                win.announce(tr("Version {v} of moum player is available.", v=r.version), 12000)
                # not marked as told: the toast with its button comes at the next check while the window is shown
            elif manual or s.get("update_notified") != r.version:    # the daily check says it once per version
                s.set("update_notified", r.version)
                s.save()
                win.show_toast(tr("Version {v} of moum player is available.", v=r.version), 12000,
                               actions=[("Open the release page", lambda u=r.url: open_url(u), True)], dot="ACC",
                               kind="update")
        elif manual:
            if r.status == updates.CURRENT:
                from .. import __version__

                win.show_toast(tr("moum player is up to date (version {v}).", v=__version__), 6000, dot="ACC")
            else:
                win.show_toast(tr("Could not check for updates. Check your internet connection and try again."),
                               7000, dot="WARN")
        sp = win.settings_panel() if hasattr(win, "settings_panel") else None
        if sp is not None and sp.section == "online":
            sp.show_section("online")
