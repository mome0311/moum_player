"""moum deck follows moum player: the player's side of the automatic relink (library/deck_relink.py).

After moum player moves a file (Organise, Tidy single remixes, Convert, Find missing files) PlayerDB.relocate has
recorded old -> new in player.db (`moves`). This controller applies those records to moum deck's library:

  * right after a move batch, when moum deck is closed (its lock file can be taken) - on a worker thread;
  * when moum deck is open: they stay pending, and a cheap check every POLL_SEC (the lock file; for a library without
    one a read-only look at its columns, and for an older deck the process look with a back-off) applies them
    as soon as moum deck has closed;
  * at moum player's start-up (leftovers of a crash or of an earlier session) and, quickly, when it quits.

The database is written only by library/deck_relink.apply_pending (deck's own R4 statements, one transaction, under
the lock). Here: scheduling, the failure count (MAX_ATTEMPTS, then left alone until "Update locations now"), the toast and the
Settings > moum deck line. player.db is only touched on this (the UI) thread.
"""
from __future__ import annotations

import logging
import os
import threading
import time
from dataclasses import dataclass, field

from PySide6.QtCore import QTimer

from ..library import deck_relink as R
from ..library import deck_sync
from ..library.player_db import path_key
from .i18n import tr, trn

logger = logging.getLogger(__name__)

QUIT_WAIT = 5.0                  # seconds the quit may wait for the relink (never longer)
TOAST_JOIN = 12.0                # a move toast this young is extended with the relink's result instead of replaced


@dataclass
class Status:
    pending: int = 0                                  # deck's songs whose move is waiting
    failed: int = 0                                   # given up on (see problems)
    busy: bool | None = None                          # moum deck is open (last look); None = not known
    running: bool = False
    enabled: bool = True
    problems: list[tuple[str, str, str]] = field(default_factory=list)    # (song, reason text (English), detail)


class DeckRelinkController:
    def __init__(self, win, poll_sec: float = R.POLL_SEC):
        self.win = win
        self.running = False
        self.busy: bool | None = None
        self.attempts: dict[str, int] = {}
        self.failed: dict[str, tuple[str, str, str]] = {}      # path key of the old path -> (song, reason, detail)
        self.problems: list[tuple[str, str, str]] = []         # conflicts and failures of this session
        self.applied_total = 0
        self._deck_keys_for = None
        self._deck_keys: set[str] = set()
        self._move_toast: tuple | None = None                  # (time, text, timeout, actions, dot, kind)
        self._note_shown = False
        self._checked_at = 0.0
        self._backoff_until = 0.0                                # after repeated "busy" writes with no lock in sight
        self._busy_writes = 0
        self._busy_looks = 0
        self.timer = QTimer(win)
        self.timer.setInterval(int(poll_sec * 1000))
        self.timer.timeout.connect(self.poll)
        self.timer.start()

    # ---- what is waiting ----------------------------------------------------------------------------------------
    def enabled(self) -> bool:
        return bool(self.win.settings.get("deck_auto_relink"))

    def _keys(self) -> set[str]:
        raw = self.win._deck_raw
        if raw is not self._deck_keys_for:
            self._deck_keys = {path_key(t.path) for t in raw}
            self._deck_keys_for = raw
        return self._deck_keys

    def _all_moves(self) -> list[tuple[str, str]]:
        try:
            return [m for m in self.win.pdb.pending_moves() if path_key(m[0]) not in self.failed]
        except Exception:  # noqa: BLE001
            return []

    def deck_count(self, moves) -> int:
        keys = self._keys()
        return sum(1 for a, _b in moves if path_key(a) in keys)

    def pending(self) -> list[tuple[str, str]]:
        """The waiting moves of songs moum deck has (and that were not given up on)."""
        keys = self._keys()
        return [m for m in self._all_moves() if path_key(m[0]) in keys]

    def status(self) -> Status:
        return Status(pending=len(self.pending()), failed=len(self.failed), busy=self.busy, running=self.running,
                      enabled=self.enabled(), problems=list(self.problems))

    # ---- triggers -----------------------------------------------------------------------------------------------
    def announce_move(self, moves, text: str, timeout_ms: int, actions=(), dot: str = "ACC", kind: str = "") -> None:
        """The toast of a move batch (Organise ...), with the note when moum deck is open; then the relink starts."""
        note = ""
        if moves and self.enabled() and self.deck_count(moves):
            if R.quick_state(self.win.deck_db_path()) is True:
                self.busy = True
                note = self._pending_note()
        self._move_toast = (time.monotonic(), text, timeout_ms, tuple(actions), dot, kind)
        self._note_shown = bool(note)
        self.win.show_toast(f"{text} {note}" if note else text, timeout_ms, actions, dot, kind)
        self._trigger(moves)

    def after_move(self, moves) -> None:
        """Moves were just recorded (relocate) by something that shows no move toast of its own (Convert, an Undo): the
        earlier move toast is over, then apply them to moum deck as soon as that is possible."""
        self._move_toast = None
        self._trigger(moves)

    def _trigger(self, moves) -> None:
        if moves and self.enabled() and self.deck_count(moves):
            self._busy_writes = 0
            self._busy_looks = 0
            self._backoff_until = 0.0
            self.kick()

    def poll(self) -> None:
        """The periodic look (and start-up): is there something waiting, and has moum deck closed?"""
        if not self.running and self.enabled() and not self._closing():
            self.kick()

    def _closing(self) -> bool:
        w = self.win
        return bool(getattr(w, "_closing", False) or getattr(w, "_shutdown_done", False))

    def kick(self, force: bool = False) -> bool:
        """Apply what is waiting if moum deck is closed. `force` (Update locations now): also tries what was given up on.
        Returns True when a check / write was started."""
        w = self.win
        if self.running or self._closing() or (not self.enabled() and not force):
            return False
        if force:
            self.failed.clear()
            self.attempts.clear()
            self.problems.clear()
            self._backoff_until = 0.0
        elif time.monotonic() < self._backoff_until:
            return False
        if not self.pending():
            return False
        db = w.deck_db_path()
        if not db.is_file():
            return False
        moves = self._all_moves()
        state = R.quick_state(db)
        if state is True:
            self._set_busy(True)
            return False
        if state is False:
            self.busy = False
            self._write(db, moves)
            return True
        self.running = True                                       # no lock file: the (slow) process look, off the UI thread

        def check(_progress, _cancelled):
            return deck_sync.deck_running_strict(deck_sync.deck_data_dir(db)) is not False   # not proven closed = open

        def checked(busy):
            self.running = False
            if isinstance(busy, Exception):
                return
            self._set_busy(bool(busy))
            if busy:
                self._busy_looks += 1
                if self._busy_looks >= 3:                         # an open deck: do not run the slow look every 45 s
                    self._backoff_until = time.monotonic() + 300.0
                return
            self._busy_looks = 0
            # the look took a while: is it still wanted, is it still the configured library, what is waiting now?
            if self._closing() or (not self.enabled() and not force) or w.deck_db_path() != db or not self.pending():
                return
            self._write(db, self._all_moves())
        w.run_job(check, checked)
        return True

    def _set_busy(self, busy: bool) -> None:
        changed = self.busy != busy
        self.busy = busy
        if busy and not self._note_shown and self._fresh_toast() is not None and self.pending():
            self._note_shown = True
            self._show(self._pending_note(), "ACC")
        if changed:
            self._refresh_settings()

    # ---- the write (worker thread) ------------------------------------------------------------------------------
    def _write(self, db, moves) -> None:
        w = self.win
        self.running = True
        configured = w.deck_db_path()
        watch = getattr(w, "_deck_watch", None)
        if watch is not None:
            watch.close()                                         # the player lets go of moum deck's database first

        def work(_progress, _cancelled):             # rel_path only: no folder source is added (nothing else changes in deck)
            return R.apply_pending(db, configured, moves)
        w.run_job(work, self._applied)

    def _applied(self, out) -> None:
        self.running = False
        w = self.win
        if isinstance(out, Exception):
            out = R.Outcome(R.ERROR, detail=str(out))
        try:
            if out.forget:
                w.pdb.forget_moves(out.forget)
            if out.relinked:                         # a move made meanwhile (or an Undo) keeps its record
                w.pdb.settle_moves([(r.player_old or r.old, r.new) for r in out.relinked])
        except Exception:  # noqa: BLE001 - the records stay and are looked at again (idempotent)
            logger.info("moves could not be settled", exc_info=True)
        new_problems = 0
        if out.status == R.BUSY:
            self.busy = True
            self._busy_writes += 1
            if self._busy_writes >= 3:               # busy with no lock file to show for it: look again in 5 minutes
                self._backoff_until = time.monotonic() + 300.0
        elif out.status in (R.ERROR, R.REFUSED):
            keys = self._keys()
            for old in out.attempted:
                if path_key(old) in keys:            # only moum deck's own songs are counted as failures
                    new_problems += self._bump(old, "", "The moum deck library could not be updated: {detail}", out.detail)
        elif out.status == R.NO_DB:
            pass
        else:
            self.busy = False
            for r in out.conflicts:
                self._problem(r.title, r.reason, "")
                new_problems += 1
            for r in out.retry:
                new_problems += self._bump(r.player_old or r.old, r.title, r.reason, "")
            self.applied_total += len(out.relinked)
            self._busy_writes = 0
        if out.relinked:
            w.load_library(force=True)                            # ONE reload for the whole batch
        else:
            w.load_library()                                      # nothing changed: the watcher reads again if it must
        n = len(out.relinked)
        parts = []
        if n:
            parts.append(trn("Updated the song locations in moum deck: {n} song",
                             "Updated the song locations in moum deck: {n} songs", n))
        if new_problems:
            parts.append(trn("{n} song in moum deck could not be updated. See Settings > moum deck.",
                             "{n} songs in moum deck could not be updated. See Settings > moum deck.", new_problems))
        if out.status == R.BUSY and not self._note_shown and self._fresh_toast() is not None:
            self._note_shown = True
            parts.append(self._pending_note())
        if parts:
            self._show(" ".join(parts), "ACC" if n and not new_problems else "WARN")
        self._refresh_settings()

    def _bump(self, old: str, title: str, reason: str, detail: str) -> int:
        """One failed attempt for the move starting at `old`; after MAX_ATTEMPTS it is given up on. 1 when it was."""
        k = path_key(old)
        n = self.attempts[k] = self.attempts.get(k, 0) + 1
        if n < R.MAX_ATTEMPTS:
            return 0
        name = title or os.path.splitext(os.path.basename(old))[0]
        self.failed[k] = (name, reason, detail)
        self._problem(name, reason, detail)
        return 1

    def _problem(self, name: str, reason: str, detail: str) -> None:
        logger.info("moum deck relink not done: %s (%s %s)", name, reason, detail)
        self.problems.append((name, reason, detail))
        del self.problems[:-50]

    # ---- messages -----------------------------------------------------------------------------------------------
    def _pending_note(self) -> str:
        n = len(self.pending())
        return str(trn("When moum deck is closed, its song locations are updated automatically ({n} song)",
                       "When moum deck is closed, its song locations are updated automatically ({n} songs)", max(n, 1)))

    def _fresh_toast(self):
        t = self._move_toast
        return t if t is not None and time.monotonic() - t[0] < TOAST_JOIN else None

    def _show(self, text: str, dot: str) -> None:
        t = self._fresh_toast()
        if t is not None:
            self.win.show_toast(f"{t[1]} {text}", t[2], t[3], dot, t[5])
        else:
            self.win.show_toast(text, 8000, dot=dot, kind="deck_relink")

    # ---- Settings > moum deck -----------------------------------------------------------------------------------
    def _refresh_settings(self) -> None:
        try:
            sp = self.win.settings_panel()
            if sp is not None and sp.section == "deck":
                sp.show_section("deck")
        except RuntimeError:                                       # the window is gone
            pass

    def look(self) -> None:
        """Settings > moum deck was opened: look (off the UI thread) whether moum deck is open, so the line is right."""
        w = self.win
        if self.running or self._closing() or time.monotonic() - self._checked_at < 5.0:
            return
        self._checked_at = time.monotonic()
        db = w.deck_db_path()
        state = R.quick_state(db)
        if state is not None:
            if self.busy != state:
                self.busy = state
            return

        def check(_progress, _cancelled):
            return deck_sync.deck_running(deck_sync.deck_data_dir(db))

        def checked(busy):
            if not isinstance(busy, Exception) and self.busy != bool(busy):
                self.busy = bool(busy)
                self._refresh_settings()
        w.run_job(check, checked)

    # ---- quitting -----------------------------------------------------------------------------------------------
    def on_shutdown(self) -> None:
        """moum player is closing: if moum deck is closed and moves are waiting, relink them (with the backup, like any
        other relink) but wait at most QUIT_WAIT seconds; what is not done stays recorded and is done next time."""
        w = self.win
        try:
            if self.running or not self.enabled() or not self.pending():
                return
            db = w.deck_db_path()
            if not db.is_file() or R.quick_state(db) is not False:     # unknown (an older deck): next start-up looks properly
                return
            moves = self._all_moves()
            result: list = []

            def work():
                result.append(R.apply_pending(db, db, moves))
            th = threading.Thread(target=work, name="moum-relink-quit", daemon=True)
            th.start()
            th.join(QUIT_WAIT)
            if result:
                if result[0].forget:
                    w.pdb.forget_moves(result[0].forget)
                if result[0].relinked:
                    w.pdb.settle_moves([(r.player_old or r.old, r.new) for r in result[0].relinked])
        except Exception:  # noqa: BLE001 - quitting is never blocked by this
            logger.info("relink at quit failed", exc_info=True)
