"""PlayerEngine: queue + streams + gapless hand-over, driven by an output callback.

Threading: `render()` runs on the audio thread. It only copies buffered samples and swaps
pointers under a short lock; it never opens files, closes streams or calls into Qt. All slow
work (opening the next track, closing old streams) happens in `service()`, which the UI calls
from a timer (~10 Hz). Tests call `service()` and `output.pull()` by hand.

Gapless: when the current stream is exhausted inside a callback block, the already-open
prefetched stream is read in the same block, so no sample of silence is inserted.
"""
from __future__ import annotations

import logging
import threading
from collections import deque

import numpy as np

from .output import NullOutput
from .queue import PlayQueue, QueueItem
from .sources import FormatUnavailable, SourceError
from .stream import TrackStream

logger = logging.getLogger(__name__)

STOPPED, PLAYING, PAUSED = "stopped", "playing", "paused"
PREVIOUS_RESTART_SEC = 3.0


def volume_to_gain(v: float) -> float:
    """Slider 0..1 -> linear gain (square taper: finer control at low levels)."""
    v = min(1.0, max(0.0, float(v)))
    return v * v


class PlayerEngine:
    def __init__(self, output_factory=NullOutput, threaded: bool = True, prefetch_sec: float = 10.0,
                 queue: PlayQueue | None = None):
        self._output_factory = output_factory
        self._output = None
        self.threaded = threaded
        self.prefetch_sec = prefetch_sec
        self.queue = queue or PlayQueue()
        self.samplerate = 0
        self.state = STOPPED
        self.device: tuple[str, str] | None = None
        self.underruns = 0
        self._volume = 0.8
        self._gain = self._gain_target = volume_to_gain(self._volume)
        self._lock = threading.Lock()
        self._cur: TrackStream | None = None
        self._next: tuple[int, TrackStream | None, str] | None = None   # (queue index, stream, error)
        self._graveyard: list[TrackStream] = []
        self._events: deque = deque()

    # ---- events ---------------------------------------------------------------------------
    def drain_events(self) -> list[tuple]:
        out = []
        while self._events:
            out.append(self._events.popleft())
        return out

    # ---- output management ----------------------------------------------------------------
    def _ensure_output(self) -> bool:
        if self._output is not None and self.samplerate:
            return True
        if self._output is None:
            self._output = self._output_factory()
        try:
            rate = self._output.open(self.device, None, self.render)
        except Exception as exc:  # noqa: BLE001 - PortAudio errors are many types
            logger.warning("output device failed: %s", exc)
            if self.device is None:
                self._events.append(("error", "output", "", str(exc)))
                return False
            self._events.append(("device_fallback", str(exc)))
            self.device = None
            try:
                rate = self._output.open(None, None, self.render)
            except Exception as exc2:  # noqa: BLE001
                self._events.append(("error", "output", "", str(exc2)))
                return False
        self.samplerate = int(rate)
        try:
            self._output.start()
        except Exception as exc:  # noqa: BLE001
            self._events.append(("error", "output", "", str(exc)))
            return False
        return True

    def set_device(self, device: tuple[str, str] | None) -> None:
        """Switch output device. The current track continues from the same position, resampled
        to the new device's rate."""
        pos = self.position()
        had_cur = self._cur is not None
        self.device = device
        if self._output is not None:
            self._output.close()
            self._output = None
            self.samplerate = 0
        self._drop_next()
        if had_cur and self.state != STOPPED:
            self._start_current(pos, keep_state=True)

    @property
    def volume(self) -> float:
        return self._volume

    def set_volume(self, v: float) -> None:
        self._volume = min(1.0, max(0.0, float(v)))
        self._gain_target = volume_to_gain(self._volume)

    # ---- queue operations (go through here so the prefetched stream stays in sync) ----------------
    def set_queue(self, items: list[QueueItem], start: int = 0, play: bool = True) -> None:
        self.queue.set_items(items, start)
        self._drop_next()
        if play and items:
            self._start_current()
        else:
            self.stop()

    def enqueue(self, items: list[QueueItem], next_up: bool = False) -> None:
        (self.queue.play_next if next_up else self.queue.append)(items)
        self._drop_next()

    def set_shuffle(self, on: bool) -> None:
        self.queue.set_shuffle(on)
        self._drop_next()

    def set_repeat(self, mode: str) -> None:
        self.queue.set_repeat(mode)
        self._drop_next()

    def remove_from_queue(self, index: int) -> None:
        was_current = self.queue.current_index == index
        self.queue.remove(index)
        self._drop_next()
        if was_current and self.state != STOPPED:
            if self.queue.advance(manual=True) is None:
                self.stop()
            else:
                self._start_current()

    def play_index(self, index: int) -> None:
        if self.queue.jump(index):
            self._start_current()

    # ---- transport ---------------------------------------------------------------------------
    def play(self) -> None:
        if self.state == PLAYING:
            return
        if self._cur is None:
            if self.queue.current_index is None and self.queue.items:
                self.queue.jump(0)
            if self.queue.current_index is not None:
                self._start_current()
            return
        if self._ensure_output():
            self._set_state(PLAYING)

    def pause(self) -> None:
        if self.state == PLAYING:
            self._set_state(PAUSED)

    def toggle(self) -> None:
        self.pause() if self.state == PLAYING else self.play()

    def stop(self) -> None:
        with self._lock:
            old, self._cur = self._cur, None
            if old is not None:
                self._graveyard.append(old)
        self._drop_next()
        self._set_state(STOPPED)

    def next(self) -> None:
        if self.queue.advance(manual=True) is None:
            self.stop()
        else:
            self._start_current()

    def previous(self) -> None:
        if self._cur is not None and self.position() > PREVIOUS_RESTART_SEC:
            self.seek(0.0)
            return
        if self.queue.previous() is not None:
            self._start_current()

    def seek(self, sec: float) -> None:
        with self._lock:
            if self._cur is not None:
                self._cur.seek(sec)

    def position(self) -> float:
        cur = self._cur
        return cur.position if cur is not None else 0.0

    def duration(self) -> float:
        cur = self._cur
        if cur is None:
            return 0.0
        if cur.duration:
            return cur.duration
        item = self.queue.current
        return item.duration if item else 0.0

    def _set_state(self, state: str) -> None:
        if state != self.state:
            self.state = state
            self._events.append(("state", state))

    # ---- stream management (UI thread) ----------------------------------------------------------
    def _drop_next(self) -> None:
        with self._lock:
            nxt, self._next = self._next, None
            if nxt is not None and nxt[1] is not None:
                self._graveyard.append(nxt[1])

    def _start_current(self, start_sec: float = 0.0, keep_state: bool = False) -> bool:
        """Open queue.current and make it the playing stream; skips unplayable tracks."""
        if not self._ensure_output():
            self._set_state(STOPPED)
            return False
        self._drop_next()
        tries = 0
        limit = max(1, len(self.queue))
        while tries < limit:
            item = self.queue.current
            if item is None:
                break
            try:
                stream = TrackStream(item.path, self.samplerate, item.duration or None,
                                     start_sec=start_sec, threaded=self.threaded)
            except FormatUnavailable as exc:
                self._events.append(("error", "no_decoder", item.title or item.path, str(exc)))
            except SourceError as exc:
                self._events.append(("error", "unreadable", item.title or item.path, str(exc)))
            else:
                if self.threaded:
                    stream.wait_ready(0.15)
                with self._lock:
                    old, self._cur = self._cur, stream
                    if old is not None:
                        self._graveyard.append(old)
                self._events.append(("track", self.queue.current_index))
                if not (keep_state and self.state == PAUSED):
                    self._set_state(PLAYING)
                return True
            tries += 1
            start_sec = 0.0
            if self.queue.advance(manual=True) is None:
                break
        with self._lock:
            old, self._cur = self._cur, None
            if old is not None:
                self._graveyard.append(old)
        self._set_state(STOPPED)
        self._events.append(("ended",))
        return False

    def _prepare_next(self) -> None:
        idx = self.queue.peek_next()
        if idx is None:
            return
        item = self.queue.items[idx]
        try:
            stream = TrackStream(item.path, self.samplerate, item.duration or None, threaded=self.threaded)
            nxt = (idx, stream, "")
        except SourceError as exc:
            nxt = (idx, None, str(exc))
        with self._lock:
            self._next = nxt

    def service(self) -> None:
        """Slow housekeeping; call ~10x per second (and after pull() in tests)."""
        with self._lock:
            dead, self._graveyard = self._graveyard, []
        for s in dead:
            s.close()
        if self.state == STOPPED:
            return
        if self._cur is None:
            if self.state == PLAYING and self.queue.current_index is not None:
                self._start_current()
            return
        if self._next is None and self.samplerate:
            dur = self.duration()
            remaining = dur - self.position() if dur else 0.0
            if remaining <= self.prefetch_sec or self._cur.finished:
                self._prepare_next()

    # ---- audio thread ---------------------------------------------------------------------------------
    def render(self, frames: int) -> np.ndarray:
        out = np.zeros((frames, 2), dtype=np.float32)
        with self._lock:
            if self.state == PLAYING and self._cur is not None:
                got = 0
                while got < frames:
                    chunk = self._cur.read(frames - got)
                    n = chunk.shape[0]
                    if n:
                        out[got:got + n] = chunk
                        got += n
                    if got >= frames:
                        break
                    if self._cur.finished:
                        if not self._switch_locked():
                            break
                    else:
                        self.underruns += 1
                        break
            g0, g1 = self._gain, self._gain_target
            self._gain = g1
        if g0 == g1:
            if g1 != 1.0:
                out *= np.float32(g1)
        else:
            out *= np.linspace(g0, g1, frames, dtype=np.float32)[:, None]
        return out

    def _switch_locked(self) -> bool:
        """Current stream is exhausted. True when playback continues on another stream."""
        nxt = self._next
        if nxt is None:
            if self.queue.peek_next() is not None:
                self.underruns += 1       # next not prepared yet: wait for service()
                return False
            self._graveyard.append(self._cur)
            self._cur = None
            self.state = STOPPED
            self._events.append(("state", STOPPED))
            self._events.append(("ended",))
            return False
        idx, stream, err = nxt
        self._next = None
        self._graveyard.append(self._cur)
        self.queue.advance()
        if stream is None:
            self._cur = None
            return False                  # service() -> _start_current skips ahead
        self._cur = stream
        self._events.append(("track", self.queue.current_index))
        return True

    def close(self) -> None:
        self.stop()
        self.service()
        if self._output is not None:
            self._output.close()
            self._output = None
