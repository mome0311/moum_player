"""One background job on a worker thread, its results handed back on the UI thread (review A22).

Every long task (Rescan, import, export, the online lookups, the ffmpeg download, ...) runs the same way:

    job = Worker(work, name="moum-import", on_progress=..., on_batch=..., on_done=..., on_failed=...,
                 gate=lambda: win._closing).start()

`work(job)` runs on the thread. It reports with `job.report(value)` (-> on_progress), hands over finished
pieces with `job.send(value)` (-> on_batch, e.g. rows to store as it goes) and polls `job.cancelled()`
between items. What it returns goes to on_done; an exception it raises is logged and goes to on_failed
(to on_done when there is no on_failed, as the exception itself). All four arrive on the UI thread, in the
order they were sent, through queued signals.

- `job.cancel` is the threading.Event behind cancelled(); `job.thread`, `job.join(timeout)` for waiting
  (closing, tests).
- `job.running()` stays True until the result has been handed over (not only while the thread lives), so
  a panel is not closed between the thread's end and its result (review A19).
- `gate()` True: the result is not handed to on_done / on_failed (the window is closing). Progress and
  batches are still delivered - a batch is work already done that must still be stored (except when the
  `owner` below is gone: then nothing is delivered).
- `job.ended`: callables run (with no argument) when the result arrives, before the gate - bookkeeping such
  as dropping the job from a list.
- A started worker is kept alive until its result has been delivered, so nobody has to hold it. It is never
  a Qt child of a panel: a panel deleted while the thread still emits would take the worker's C++ object
  with it in the middle of an emit (a crash, review W1). With `owner` (the panel), progress, batches and the
  result are checked on the UI thread instead and dropped once the panel is gone.
- `cancel`: an Event of the caller's to use (a panel's own Cancel flag); `expected`: exception types that are
  part of the job's normal outcome (cancelled, a download that failed) - handed to on_failed without a
  warning in the log.
"""
from __future__ import annotations

import logging
import threading
from collections.abc import Callable

import shiboken6
from PySide6.QtCore import QObject, Qt, Signal

logger = logging.getLogger(__name__)

_QUEUED = Qt.ConnectionType.QueuedConnection
_live: set["Worker"] = set()


class Worker(QObject):
    progress = Signal(object)
    batch = Signal(object)
    finished = Signal(object)
    failed = Signal(object)

    def __init__(self, fn: Callable[["Worker"], object], *, name: str = "moum-job", on_progress=None,
                 on_batch=None, on_done=None, on_failed=None, gate: Callable[[], bool] | None = None,
                 cancel: threading.Event | None = None, expected: tuple = (), owner: QObject | None = None):
        super().__init__()
        self.fn, self.name = fn, name
        self.cancel = cancel if cancel is not None else threading.Event()
        self._expected = tuple(expected)
        self._owner = owner
        self.thread: threading.Thread | None = None
        self.result = None
        self.delivered = False
        self.ended: list[Callable[[], None]] = []
        self._gate = gate
        self._on_done, self._on_failed = on_done, on_failed
        self._on_progress, self._on_batch = on_progress, on_batch
        if on_progress is not None:
            self.progress.connect(self._deliver_progress, _QUEUED)
        if on_batch is not None:
            self.batch.connect(self._deliver_batch, _QUEUED)
        self.finished.connect(self._deliver_done, _QUEUED)
        self.failed.connect(self._deliver_failed, _QUEUED)

    # ---- the worker thread's side -------------------------------------------------------------------------------
    def cancelled(self) -> bool:
        return self.cancel.is_set()

    def report(self, value) -> None:
        self._emit(self.progress, value)

    def send(self, value) -> None:
        self._emit(self.batch, value)

    def _run(self) -> None:
        try:
            r = self.fn(self)
        except BaseException as exc:  # noqa: BLE001 - a background job never takes the window down
            if not isinstance(exc, self._expected):
                logger.warning("background job %s failed", self.name, exc_info=True)
            self._emit(self.failed, exc)
        else:
            self._emit(self.finished, r)

    def _emit(self, signal, value) -> None:
        try:
            signal.emit(value)
        except RuntimeError:                  # the application is being torn down: nobody waits for it any more
            logger.debug("background job %s: nobody to tell", self.name)

    # ---- the UI thread's side -----------------------------------------------------------------------------------
    def start(self) -> "Worker":
        if self.thread is not None:
            raise RuntimeError("a Worker runs once")
        _live.add(self)
        self.thread = threading.Thread(target=self._run, name=self.name, daemon=True)
        self.thread.start()
        return self

    def running(self) -> bool:
        """Started and its result not handed over yet."""
        return self.thread is not None and not self.delivered

    def is_alive(self) -> bool:
        return self.thread is not None and self.thread.is_alive()

    def join(self, timeout: float | None = None) -> bool:
        """Wait for the thread (its result still arrives through the event loop). True when it has ended."""
        if self.thread is not None:
            self.thread.join(timeout)
        return not self.is_alive()

    def owner_gone(self) -> bool:
        return self._owner is not None and not shiboken6.isValid(self._owner)

    def _deliver_progress(self, value) -> None:
        if not self.owner_gone():
            self._on_progress(value)

    def _deliver_batch(self, value) -> None:
        if not self.owner_gone():
            self._on_batch(value)

    def _deliver_done(self, r) -> None:
        self._deliver(r, self._on_done)

    def _deliver_failed(self, exc) -> None:
        self._deliver(exc, self._on_failed if self._on_failed is not None else self._on_done)

    def _deliver(self, r, cb) -> None:
        self.result, self.delivered = r, True
        _live.discard(self)
        for fn in self.ended:
            try:
                fn()
            except Exception:  # noqa: BLE001
                logger.warning("background job %s: clean-up failed", self.name, exc_info=True)
        if cb is None or self.owner_gone() or (self._gate is not None and self._gate()):
            return
        cb(r)
