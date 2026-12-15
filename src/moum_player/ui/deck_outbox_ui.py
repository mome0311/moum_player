"""moum deck learns what moum player played: the player's side of the hand-over (library/deck_outbox.py).

The plays and the stars (and later the playlists) are queued in player.db as they happen. This controller hands them to
moum deck's library while moum deck is closed, in batches:

  * a few seconds after start-up (what the last session left), then every POLL_SEC;
  * when moum player quits, quickly (at most QUIT_WAIT seconds; what is not done is done next time), and only when
    today's backup of moum deck's library is already there (review PC-3: no zip is started at quit).

While a hand-over runs, the window keeps no connection to moum deck's database (its library read waits), and no
hand-over starts while the window is reading the library or a relink runs (review PC-1). A try that goes wrong is
tried again with growing pauses (ERROR_PAUSES); only a deck library that cannot take a kind counts towards
deck_outbox.MAX_ATTEMPTS, the counts start again at each start-up, and while it cannot no new change of that kind
is queued (review PC-2) - until the deck library file changes, as it does when moum deck is updated (OF-1).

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
ERROR_PAUSES = (60.0, 120.0, 300.0, 900.0)        # seconds after the 1st, 2nd, 3rd, 4th+ try in a row that went wrong
# the setting that lets each kind go to moum deck (a kind whose setting is off waits in player.db)
KIND_SETTINGS = {"play": "deck_send_plays", "rating": "deck_send_ratings"}


class DeckOutboxController:
    def __init__(self, win, poll_sec: float = R.POLL_SEC):
        self.win = win
        self.running = False
        self.busy: bool | None = None
        self.delivered_total = 0
        self.kept_total = 0                                # stars moum deck changed later: deck's stayed
        self.problem = ""                                  # the last reason a hand-over could not be done (English)
        self.retrying = False                              # that reason passes: it is tried again after a pause
        self._busy_count = 0
        self._error_count = 0
        self._backoff_until = 0.0
        self.cannot: dict[str, str] = {}                  # kind -> why the deck library cannot take it (this run)
        self._cannot_seen = None                          # the deck library file as it was when that was found
        try:
            win.pdb.retry_deck_changes()                   # what was refused last time is tried again (PC-2)
        except Exception:  # noqa: BLE001
            logger.debug("deck change counts not reset", exc_info=True)
        self.timer = QTimer(win)
        self.timer.setInterval(int(poll_sec * 1000))
        self.timer.timeout.connect(self.poll)
        self.timer.start()

    def kinds(self) -> tuple[str, ...]:
        """The kinds whose setting is on."""
        s = self.win.settings
        return tuple(k for k in O.WRITERS if k in KIND_SETTINGS and s.get(KIND_SETTINGS[k]))

    def accepts(self, kind: str) -> bool:
        """False while this run found the deck library cannot take `kind` (then nothing of it is queued). Once the
        deck library file changes (moum deck was updated and opened, which updates its library), it is looked at
        again: no restart of moum player is needed (review OF-1)."""
        if kind in self.cannot and self._deck_file_state() != self._cannot_seen:
            self.cannot.clear()
            self._cannot_seen = None
        return kind not in self.cannot

    def _deck_file_state(self):
        """(size, time) of moum deck's library and its WAL: changes whenever moum deck writes to it."""
        try:
            db = self.win.deck_db_path()
        except Exception:  # noqa: BLE001
            return None
        seen = []
        for f in (db, db.with_name(db.name + "-wal")):
            try:
                st = f.stat()
                seen.append((st.st_size, st.st_mtime_ns))
            except OSError:
                seen.append(None)
        return tuple(seen)

    def enabled(self) -> bool:
        return bool(self.kinds())

    def waiting(self, kinds=None) -> list:
        """The changes that will be handed over (only the kinds whose setting is on, unless `kinds` says)."""
        try:
            return [c for c in self.win.pdb.deck_changes(tuple(self.kinds() if kinds is None else kinds))
                    if O.handled(c)]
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
        rl = getattr(w, "deck_relink", None)
        if (rl is not None and rl.running) or getattr(w, "_lib_reading", None) is not None:
            return False                                   # someone else has moum deck's database open: next poll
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
        if not self._closing() and hasattr(self.win, "load_library"):
            try:
                self.win.load_library(background=True)     # the watch let go for the hand-over: look again now
            except Exception:  # noqa: BLE001
                logger.debug("library look after the hand-over failed", exc_info=True)

    def _went_wrong(self) -> None:
        pause = ERROR_PAUSES[min(self._error_count, len(ERROR_PAUSES) - 1)]
        self._error_count += 1
        self._backoff_until = max(self._backoff_until, time.monotonic() + pause)

    def _settle(self, out) -> None:
        released = list(getattr(out, "released", ()) or ())
        try:
            gone = self.win.pdb.settle_deck_changes(out.settled, out.failed, release=[(p, s) for p, s, _d in released])
        except Exception:  # noqa: BLE001 - the rows stay and are handed over again (idempotent)
            logger.info("deck changes could not be settled", exc_info=True)
            gone = []
        if gone:
            hook = getattr(self.win, "_ratings_released", None)
            if hook is not None:
                try:
                    hook(released, set(gone))
                except Exception:  # noqa: BLE001 - the next library load shows the right stars anyway
                    logger.info("released stars not shown", exc_info=True)
        self.kept_total += len(getattr(out, "kept", ()) or ())
        unknown = getattr(out, "unknown", ()) or ()
        if unknown:                                        # not queued again at each load (they stay in player.db)
            from ..library.player_db import path_key

            seen = getattr(self.win, "_stars_not_in_deck", None)
            if seen is None:
                seen = self.win._stars_not_in_deck = set()
            seen.update(path_key(p) for p in unknown)
        if out.status == R.BUSY:
            self._busy(True)
            return
        for kind, why in out.checked.items():
            if why:
                self.cannot[kind] = why
            else:
                self.cannot.pop(kind, None)
        if self.cannot and any(out.checked.values()):
            self._cannot_seen = self._deck_file_state()
        if out.status == R.ERROR or (out.status == R.REFUSED and not out.failed):
            self._went_wrong()                             # tried again later, with a pause; not counted
        elif out.status in (O.DELIVERED, R.NOTHING):
            self._error_count = 0
        self.retrying = out.status == R.ERROR or (out.status == R.REFUSED and not out.failed)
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
            if not deck_sync._recent_backup(db, "auto-backup"):
                return                                     # no zip at quit (PC-3): it is handed over next time
            result: list = []

            def work():
                result.append(O.deliver(db, db, changes, backup=False))
            th = threading.Thread(target=work, name="moum-deck-outbox-quit", daemon=True)
            th.start()
            th.join(QUIT_WAIT)
            if result:
                self._settle(result[0])
        except Exception:  # noqa: BLE001 - quitting is never blocked by this
            logger.info("deck hand-over at quit failed", exc_info=True)
