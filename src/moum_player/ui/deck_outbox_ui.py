"""moum deck learns what moum player played: the player's side of the hand-over (library/deck_outbox.py).

The plays (and later the ratings and playlists) are queued in player.db as they happen. This controller hands them to
moum deck's library while moum deck is closed, in batches:

  * a few seconds after start-up (what the last session left), then every POLL_SEC;
  * when moum player quits, quickly (at most QUIT_WAIT seconds; what is not done is done next time).

When moum deck is open nothing is written: the changes wait in player.db. A library whose state cannot be told
cheaply (no lock file, an older deck) gets the strict process look on the worker thread right before the write.
player.db is only touched on this (the UI) thread; the write is library/deck_outbox.deliver on a worker thread.
"""
from __future__ import annotations

import logging
import threading
import time

from PySide6.QtCore import QTimer

from ..library import deck_outbox as O
from ..library import deck_relink as R
from ..library import deck_sync

logger = logging.getLogger(__name__)

QUIT_WAIT = 3.0


class DeckOutboxController:
    def __init__(self, win, poll_sec: float = R.POLL_SEC):
        self.win = win
        self.running = False
        self.busy: bool | None = None
        self.delivered_total = 0
        self.problem = ""                                  # the last reason a hand-over could not be done (English)
        self._busy_count = 0
        self._backoff_until = 0.0
        self.timer = QTimer(win)
        self.timer.setInterval(int(poll_sec * 1000))
        self.timer.timeout.connect(self.poll)
        self.timer.start()

    def enabled(self) -> bool:
        return bool(self.win.settings.get("deck_send_plays"))

    def waiting(self) -> list:
        try:
            return [c for c in self.win.pdb.deck_changes(tuple(O.WRITERS)) if O.handled(c)]
        except Exception:  # noqa: BLE001
            return []

    def _closing(self) -> bool:
        w = self.win
        return bool(getattr(w, "_closing", False) or getattr(w, "_shutdown_done", False))

    def poll(self) -> None:
        if not self.running and self.enabled() and not self._closing():
            self.kick()

    def kick(self, force: bool = False) -> bool:
        """Hand over what is waiting if moum deck is closed. True when a write was started."""
        w = self.win
        if self.running or self._closing() or not self.enabled():
            return False
        if not force and time.monotonic() < self._backoff_until:
            return False
        changes = self.waiting()
        if not changes:
            return False
        db = w.deck_db_path()
        if not db.is_file():
            return False
        state = R.quick_state(db)
        if state is True:
            self._busy(True)
            return False
        if state is None:                    # cannot be told cheaply: the strict look, on the worker, right before the write
            folder = deck_sync.deck_data_dir(db)

            def is_running():
                return deck_sync.deck_running_strict(folder) is not False
        else:
            is_running = None
        self.running = True
        configured = db
        watch = getattr(w, "_deck_watch", None)
        if watch is not None:
            watch.close()                                  # the player lets go of moum deck's database first

        def work(_progress, _cancelled):
            return O.deliver(db, configured, changes, is_running=is_running)
        w.run_job(work, self._delivered)
        return True

    def _busy(self, busy: bool) -> None:
        self.busy = busy
        if busy:
            self._busy_count += 1
            if self._busy_count >= 3:                      # moum deck stays open: look less often
                self._backoff_until = time.monotonic() + 300.0
        else:
            self._busy_count = 0

    def _delivered(self, out) -> None:
        self.running = False
        if isinstance(out, Exception):
            out = O.Outcome(R.ERROR, detail=str(out))
        self._settle(out)

    def _settle(self, out) -> None:
        try:
            self.win.pdb.settle_deck_changes(out.settled, out.failed)
        except Exception:  # noqa: BLE001 - the rows stay and are handed over again (idempotent)
            logger.info("deck changes could not be settled", exc_info=True)
        if out.status == R.BUSY:
            self._busy(True)
            return
        if out.status in (R.ERROR, R.REFUSED) or out.failed:
            self.problem = out.detail
            logger.info("moum deck hand-over not done: %s", out.detail)
        else:
            self.problem = ""
        if out.status != R.NO_DB:
            self._busy(False)
        self.delivered_total += len(out.done)

    def on_shutdown(self) -> None:
        """moum player is closing: hand over what is waiting if moum deck is plainly closed, waiting at most QUIT_WAIT."""
        w = self.win
        try:
            self.timer.stop()
            if self.running or not self.enabled():
                return
            changes = self.waiting()
            db = w.deck_db_path()
            if not changes or not db.is_file() or R.quick_state(db) is not False:
                return
            result: list = []

            def work():
                result.append(O.deliver(db, db, changes))
            th = threading.Thread(target=work, name="moum-deck-outbox-quit", daemon=True)
            th.start()
            th.join(QUIT_WAIT)
            if result:
                self._settle(result[0])
        except Exception:  # noqa: BLE001 - quitting is never blocked by this
            logger.info("deck hand-over at quit failed", exc_info=True)
