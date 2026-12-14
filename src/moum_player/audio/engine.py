"""PlayerEngine: queue + streams + gapless hand-over, driven by an output callback.

Threading: `render()` runs on the audio thread. It only copies buffered samples and swaps
pointers under a short lock; it never opens files, closes streams or calls into Qt. All slow
work (opening the next track, closing old streams) happens in `service()`, which the UI calls
from a timer (~10 Hz). Tests call `service()` and `output.pull()` by hand.

Gapless: when the current stream is exhausted inside a callback block, the already-open
prefetched stream is read in the same block, so no sample of silence is inserted.

Crossfade (`crossfade_sec` > 0): between two songs that are not consecutive tracks of one album, the outgoing
tail and the incoming head are mixed with equal-power curves (cos / sin) over the overlap. The queue moves on
when the fade STARTS (the new song is "current" at once; its position counts from its first sample). A manual
Next / Previous / pick cuts at once (no fade), as it always did; seek settles a running fade in 20 ms; pause
freezes it; stop drops it. Repeat-one never crossfades a song into itself. Same-album neighbours stay gapless.

Volume levelling: every stream carries its own gain (audio/levelling.py); the mix applies it per song, so the
two songs of a crossfade each keep theirs.
"""
from __future__ import annotations

import logging
import math
import os
import threading
from collections import deque

import numpy as np

from .levelling import MODES, NO_GAIN, Applied, choose
from .output import NullOutput
from .queue import PlayQueue, QueueItem
from .sources import FormatUnavailable, SourceError
from .stream import TrackStream

logger = logging.getLogger(__name__)

STOPPED, PLAYING, PAUSED = "stopped", "playing", "paused"
PREVIOUS_RESTART_SEC = 3.0
FADE_SETTLE_SEC = 0.02          # a seek during a crossfade: the rest of the fade is done in this time
MAX_CROSSFADE_SEC = 12


def consecutive_same_album(a: QueueItem, b: QueueItem) -> bool:
    """True when b follows a on one album (those songs are played gapless, never crossfaded). Without track
    numbers, the same album counts as consecutive."""
    ka = a.album_key or a.album.casefold().strip()
    kb = b.album_key or b.album.casefold().strip()
    if not ka or ka != kb:
        return False
    if a.track_number is None or b.track_number is None:
        return True
    da, db = a.disc_number or 1, b.disc_number or 1
    if da == db:
        return b.track_number == a.track_number + 1
    return db == da + 1 and b.track_number <= 1


def volume_to_gain(v: float) -> float:
    """Slider 0..1 -> linear gain (square taper: finer control at low levels)."""
    v = min(1.0, max(0.0, float(v)))
    return v * v


def file_key(path) -> str:
    """One spelling per file for comparing paths (case and separators as Windows treats them)."""
    return os.path.normcase(os.path.abspath(str(path)))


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
        self.exclusive = False                  # WASAPI exclusive mode wanted (Settings > Playback)
        self.exclusive_active = False           # ... and really in use
        self.exclusive_active_before_start = False
        self.crossfade_sec = 0.0
        self.levelling = "off"                  # off | track | album
        self.level_resolver = None              # audio/levelling.LevelResolver
        self._xout: TrackStream | None = None   # the song fading out
        self._xf: dict | None = None            # {"t": 0..1, "dt": per frame} while a crossfade runs
        self._next_fade = 0                     # overlap frames planned for the prefetched song (0 = gapless)
        self._held: dict[str, int] = {}         # files a tag write is replacing right now (key -> count)
        self._resume: tuple | None = None       # (queue index, file key, position, duration) of a held current song

    # ---- events ---------------------------------------------------------------------------
    def drain_events(self) -> list[tuple]:
        out = []
        while self._events:
            out.append(self._events.popleft())
        return out

    # ---- output management ----------------------------------------------------------------
    def _ensure_output(self, rate_hint: int | None = None, allow_exclusive: bool = True) -> bool:
        if self._output is not None and self.samplerate:
            return True
        if self._output is None:
            self._output = self._output_factory()
        want = self.exclusive and allow_exclusive
        kw = {"exclusive": True} if want else {}
        hint = rate_hint if want else None
        try:
            rate = self._output.open(self.device, hint, self.render, **kw)
        except Exception as exc:  # noqa: BLE001 - PortAudio errors are many types
            logger.warning("output device failed: %s", exc)
            if self.device is None:
                self._events.append(("error", "output", "", str(exc)))
                return False
            self._events.append(("device_fallback", str(exc)))
            self.device = None
            try:
                rate = self._output.open(None, hint, self.render, **kw)
            except Exception as exc2:  # noqa: BLE001
                self._events.append(("error", "output", "", str(exc2)))
                self._discard_output()
                return False
        self.samplerate = int(rate)
        self.exclusive_active = bool(getattr(self._output, "exclusive_active", False)) and want
        self.exclusive_active_before_start = self.exclusive_active
        why = getattr(self._output, "exclusive_fallback", "") if want else ""
        if why:
            logger.warning("exclusive mode not used: %s", why)
            self._events.append(("exclusive_fallback", why))
        try:
            self._output.start()
        except Exception as exc:  # noqa: BLE001
            self._discard_output()
            if want and self.exclusive_active_before_start:
                logger.warning("exclusive stream did not start: %s", exc)
                self._events.append(("exclusive_fallback", f"failed: {exc}"))
                return self._ensure_output(rate_hint, allow_exclusive=False)
            self._events.append(("error", "output", "", str(exc)))
            return False
        return True

    def _discard_output(self) -> None:
        """A half-opened output must not look open to the next play()."""
        if self._output is not None:
            try:
                self._output.close()
            except Exception:  # noqa: BLE001
                pass
        self._output, self.samplerate, self.exclusive_active = None, 0, False

    def set_device(self, device: tuple[str, str] | None) -> None:
        """Switch output device. The current track continues from the same position, resampled
        to the new device's rate."""
        self.device = device
        self._reopen_output()

    def set_exclusive(self, on: bool) -> None:
        """Exclusive mode on / off: applied at once. The output is reopened and the song continues from the
        same position (paused stays paused); a short break in the sound is unavoidable."""
        on = bool(on)
        if on == self.exclusive:
            return
        self.exclusive = on
        self._reopen_output()

    def _reopen_output(self) -> None:
        pos = self.position()
        had_cur = self._cur is not None
        if self._output is not None:
            self._output.close()
            self._output = None
            self.samplerate = 0
        self.exclusive_active = False
        self._drop_next()
        if had_cur and self.state != STOPPED:
            self._start_current(pos, keep_state=True)

    def set_crossfade(self, sec: float) -> None:
        """0 = off, else 1..12 s. Applies to the next transition (the prefetched song is planned again)."""
        try:
            sec = float(sec)
        except (TypeError, ValueError):
            sec = 0.0
        self.crossfade_sec = min(float(MAX_CROSSFADE_SEC), max(0.0, sec))
        self._drop_next()

    def set_levelling(self, mode: str) -> None:
        """Volume levelling off / track / album: applied at once (the gain eases in over one audio block)."""
        self.levelling = mode if mode in MODES else "off"

    def current_level(self) -> Applied | None:
        cur = self._cur
        return cur.applied if cur is not None else None

    @property
    def volume(self) -> float:
        return self._volume

    def set_volume(self, v: float) -> None:
        self._volume = min(1.0, max(0.0, float(v)))
        self._gain_target = volume_to_gain(self._volume)

    # ---- queue operations (go through here so the prefetched stream stays in sync) ----------------
    def _queue_op(self, fn):
        """Change the queue and drop the prefetched stream in one locked step: the audio thread advances the
        queue at a song's end (render), so between the two it could switch to a stream of the old order."""
        with self._lock:
            result = fn()
            self._drop_next_locked()
        return result

    def set_queue(self, items: list[QueueItem], start: int = 0, play: bool = True) -> None:
        self._queue_op(lambda: self.queue.set_items(items, start))
        if play and items:
            self._start_current()
        else:
            self.stop()

    def enqueue(self, items: list[QueueItem], next_up: bool = False) -> None:
        self._queue_op(lambda: (self.queue.play_next if next_up else self.queue.append)(items))

    def set_shuffle(self, on: bool) -> None:
        self._queue_op(lambda: self.queue.set_shuffle(on))

    def set_repeat(self, mode: str) -> None:
        self._queue_op(lambda: self.queue.set_repeat(mode))

    def remove_from_queue(self, index: int) -> None:
        def op():
            was_current = self.queue.current_index == index
            self.queue.remove(index)
            if was_current and self.state != STOPPED:
                return self.queue.advance(manual=True) is not None
            return None
        moved = self._queue_op(op)
        if moved is False:
            self.stop()
        elif moved:
            self._start_current()

    def play_index(self, index: int) -> None:
        if self._queue_op(lambda: self.queue.jump(index)):
            self._start_current()

    # ---- transport ---------------------------------------------------------------------------
    def play(self) -> None:
        if self.state == PLAYING:
            return
        if self._cur is None and self._resume is not None:
            if self._ensure_output():                # the song comes back where it was once its file is free
                self._set_state(PLAYING)
            return
        if self._cur is None:
            if self.queue.current_index is None and self.queue.items:
                self._queue_op(lambda: self.queue.jump(0))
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
        self._resume = None
        with self._lock:
            old, self._cur = self._cur, None
            if old is not None:
                self._graveyard.append(old)
            self._clear_fade_locked()
        self._drop_next()
        self._set_state(STOPPED)

    def next(self) -> None:
        if self._queue_op(lambda: self.queue.advance(manual=True)) is None:
            self.stop()
        else:
            self._start_current()

    def previous(self) -> None:
        if self._cur is not None and self.position() > PREVIOUS_RESTART_SEC:
            self.seek(0.0)
            return
        if self._queue_op(self.queue.previous) is not None:
            self._start_current()

    def seek(self, sec: float) -> None:
        with self._lock:
            self._settle_fade_locked()
            if self._cur is not None:
                self._cur.seek(sec)
            elif self._resume is not None:
                r = self._resume
                self._resume = (r[0], r[1], max(0.0, float(sec)), r[3])

    def position(self) -> float:
        cur = self._cur
        if cur is None:
            r = self._resume
            return r[2] if r is not None else 0.0
        return cur.position

    def duration(self) -> float:
        cur = self._cur
        if cur is None:
            r = self._resume
            return r[3] if r is not None else 0.0
        if cur.duration:
            return cur.duration
        item = self.queue.current
        return item.duration if item else 0.0

    def _set_state(self, state: str) -> None:
        if state != self.state:
            self.state = state
            self._events.append(("state", state))

    # ---- tag writes (any thread) -------------------------------------------------------------------
    def hold_file(self, path) -> None:
        """A tag write is about to replace `path`. Windows refuses to replace a file that is open, so every
        stream reading it is closed now: the playing song remembers where it was (and the state stays as it
        is), a prefetched or fading-out song is dropped. Call release_file() when the file is replaced;
        service() then opens the song again at the same place. Safe from a worker thread."""
        key = file_key(path)
        dead = []
        with self._lock:
            self._held[key] = self._held.get(key, 0) + 1
            if self._xout is not None and file_key(self._xout.path) == key:
                dead.append(self._xout)
                self._xout = self._xf = None
            nxt = self._next
            if nxt is not None and nxt[1] is not None and file_key(nxt[1].path) == key:
                dead.append(nxt[1])
                self._next, self._next_fade = None, 0
            cur = self._cur
            if cur is not None and file_key(cur.path) == key:
                if self._xout is not None:           # a crossfade into this song: finish it now
                    dead.append(self._xout)
                    self._xout = self._xf = None
                item = self.queue.current
                dur = cur.duration or (item.duration if item else 0.0)
                self._resume = (self.queue.current_index, key, cur.position, dur)
                self._cur = None
                dead.append(cur)
        for s in dead:                               # out of the audio thread's reach: close before the replace
            self._close_quietly(s)

    def release_file(self, path) -> None:
        """The tag write of `path` is over (done or failed)."""
        key = file_key(path)
        with self._lock:
            n = self._held.get(key, 0) - 1
            if n > 0:
                self._held[key] = n
            else:
                self._held.pop(key, None)

    # ---- stream management (UI thread) ----------------------------------------------------------
    def _drop_next(self) -> None:
        with self._lock:
            self._drop_next_locked()

    def _drop_next_locked(self) -> None:
        nxt, self._next = self._next, None
        self._next_fade = 0
        if nxt is not None and nxt[1] is not None:
            self._graveyard.append(nxt[1])

    def _clear_fade_locked(self) -> None:
        if self._xout is not None:
            self._graveyard.append(self._xout)
        self._xout = self._xf = None

    def _settle_fade_locked(self) -> None:
        """Seek during a crossfade: finish the fade quickly instead of cutting the outgoing song."""
        xf = self._xf
        if xf is not None and self.samplerate:
            xf["dt"] = max(xf["dt"], (1.0 - xf["t"]) / max(1.0, FADE_SETTLE_SEC * self.samplerate))

    def _start_current(self, start_sec: float = 0.0, keep_state: bool = False) -> bool:
        """Open queue.current and make it the playing stream; skips unplayable tracks."""
        self._resume = None                      # a song held for a tag write: whatever starts now replaces it
        if not self._ensure_output(self._file_rate(self.queue.current) if self.exclusive and self._output is None else None):
            self._set_state(STOPPED)
            return False
        self._drop_next()
        with self._lock:
            self._clear_fade_locked()          # a manual skip cuts a running crossfade (no fade on skip)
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
                stream.item = item
                self._level_stream(stream, wait=0.25, immediate=True)
                if self.threaded:
                    stream.wait_ready(0.15)
                held = None
                with self._lock:
                    key = file_key(item.path)
                    if key in self._held:            # a tag write began while it opened (review R1): wait for it
                        held, stream = stream, None
                        self._resume = (self.queue.current_index, key, start_sec,
                                        held.duration or item.duration or 0.0)
                    old, self._cur = self._cur, stream
                    if old is not None:
                        self._graveyard.append(old)
                if held is not None:
                    self._close_quietly(held)
                if not keep_state:                   # a reopen (device / exclusive switch) is not a new song
                    self._events.append(("track", self.queue.current_index))
                if not (keep_state and self.state == PAUSED):
                    self._set_state(PLAYING)
                return True
            tries += 1
            start_sec = 0.0
            if self._queue_op(lambda: self.queue.advance(manual=True)) is None:
                break
        with self._lock:
            old, self._cur = self._cur, None
            if old is not None:
                self._graveyard.append(old)
        self._set_state(STOPPED)
        self._events.append(("ended",))
        return False

    @staticmethod
    def _file_rate(item) -> int | None:
        """The file's own sample rate (only asked for when exclusive mode opens the device)."""
        if item is None:
            return None
        try:
            import soundfile as sf

            return int(sf.info(item.path).samplerate)
        except Exception:  # noqa: BLE001 - not a libsndfile format: the device's own rate is used
            return None

    def _fade_frames(self, idx: int) -> int:
        """Overlap (output frames) from the current song into queue item `idx`; 0 = a plain gapless switch."""
        cur, nxt = self.queue.current, self.queue.items[idx]
        if self.crossfade_sec <= 0 or cur is None or idx == self.queue.current_index or not self.samplerate:
            return 0
        if consecutive_same_album(cur, nxt):
            return 0
        sec = self.crossfade_sec
        stream = self._cur
        for d in (stream.duration if stream is not None else cur.duration, nxt.duration):
            if d:
                sec = min(sec, d / 2)          # never more than half of either song
        return int(sec * self.samplerate)

    def _prepare_next(self) -> None:
        idx = self.queue.peek_next()
        if idx is None:
            return
        item = self.queue.items[idx]
        if self._held and file_key(item.path) in self._held:
            return                               # its tags are being written: service() asks again afterwards
        try:
            stream = TrackStream(item.path, self.samplerate, item.duration or None, threaded=self.threaded)
            stream.item = item
            nxt = (idx, stream, "")
        except SourceError as exc:
            nxt = (idx, None, str(exc))
        fade = self._fade_frames(idx) if nxt[1] is not None else 0
        with self._lock:
            if nxt[1] is not None and file_key(item.path) in self._held:
                late = nxt[1]                    # a tag write began while it opened (review R1): not kept
            else:
                late = None
                self._next = nxt
                self._next_fade = fade
        if late is not None:
            self._close_quietly(late)

    @staticmethod
    def _close_quietly(s) -> None:
        try:
            s.close()
        except Exception:  # noqa: BLE001 - a stream that fails to close must not stop the write
            logger.debug("closing a held stream failed", exc_info=True)

    def _level_stream(self, s: TrackStream, wait: float = 0.0, immediate: bool = False) -> None:
        """Set the stream's levelling gain from the resolver (a song whose tags are not read yet keeps its
        gain until they are: service() asks again)."""
        mode, res = self.levelling, self.level_resolver
        if mode == "off" or res is None or s.item is None:
            a = NO_GAIN
        else:
            info = res.get(s.item.path, wait) if wait else res.lookup(s.item.path)
            if info is None:
                res.request(s.item.path)
                return
            a = choose(info, mode)
        s.applied, s.level_mode = a, mode
        s.set_level(a.gain, a.soft_limit, immediate or s.fresh)

    def service(self) -> None:
        """Slow housekeeping; call ~10x per second (and after pull() in tests)."""
        with self._lock:
            dead, self._graveyard = self._graveyard, []
        for s in dead:
            s.close()
        if self.state == STOPPED:
            return
        if self._cur is None:
            r = self._resume
            if r is not None:
                if r[1] not in self._held:           # the tag write is done: open the song again where it was
                    if self.queue.current_index == r[0]:
                        self._start_current(r[2], keep_state=True)
                    else:
                        self._resume = None
                return
            if self.state == PLAYING and self.queue.current_index is not None:
                self._start_current()
            return
        with self._lock:                         # the audio thread swaps these: look at one consistent copy
            cur, xout, nxt = self._cur, self._xout, self._next
        if cur is None:
            return
        for s in (cur, xout, nxt[1] if nxt else None):
            if s is not None and (s.applied is None or s.level_mode != self.levelling):
                self._level_stream(s)
        if nxt is None and self.samplerate:
            dur = self.duration()
            remaining = dur - self.position() if dur else 0.0
            window = self.prefetch_sec
            if self.crossfade_sec > 0:
                idx = self.queue.peek_next()
                if idx is not None and self._fade_frames(idx):
                    window = max(window, self.crossfade_sec + 3.0)     # the head must be buffered by then
            if remaining <= window or cur.finished:
                self._prepare_next()

    # ---- audio thread ---------------------------------------------------------------------------------
    def render(self, frames: int) -> np.ndarray:
        out = np.zeros((frames, 2), dtype=np.float32)
        with self._lock:
            if self.state == PLAYING and self._cur is not None:
                got = 0
                while got < frames:
                    need = frames - got
                    if (self._xf is None and self._next_fade > 0 and self._next is not None and self._next[1] is not None
                            and self._next[1].has_data):
                        rem = self._cur.remaining_frames()
                        if rem is not None:
                            if rem <= self._next_fade:
                                self._begin_fade_locked(max(1, min(rem, self._next_fade)))
                            else:
                                need = min(need, rem - self._next_fade)     # up to where the fade starts
                    if self._xf is not None:
                        n = self._mix_locked(out, got, need)
                        got += n
                        if n < need and self._xf is not None:
                            break                                   # the incoming song is not ready (underrun counted)
                        continue
                    chunk = self._cur.read_leveled(need)
                    n = chunk.shape[0]
                    if n:
                        out[got:got + n] = chunk
                        got += n
                    if n < need:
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

    def _begin_fade_locked(self, frames: int) -> None:
        """The current song is `frames` from its end: the prefetched one becomes current and the old one fades out."""
        _idx, stream, _err = self._next
        self._next, self._next_fade = None, 0
        if self._xout is not None:
            self._graveyard.append(self._xout)
        self._xout, self._cur = self._cur, stream
        self.queue.advance()
        self._xf = {"t": 0.0, "dt": 1.0 / frames}
        self._events.append(("track", self.queue.current_index))

    def _mix_locked(self, out: np.ndarray, at: int, need: int) -> int:
        """Mix up to `need` frames of the running crossfade into out[at:]; returns how many were written."""
        xf = self._xf
        left = max(1, int(math.ceil((1.0 - xf["t"]) / xf["dt"] - 1e-9)))
        m = min(need, left)
        b = self._cur.read_leveled(m)
        nb = b.shape[0]
        if nb == 0:
            if self._cur.finished:
                self._clear_fade_locked()          # the incoming song ended inside the overlap: drop the old one
            else:
                self.underruns += 1
            return 0
        a = self._xout.read_leveled(nb)
        if a.shape[0] < nb:                          # the outgoing song ended early: silence for the rest
            a = np.concatenate([a, np.zeros((nb - a.shape[0], 2), np.float32)])
        t = np.minimum(1.0, xf["t"] + xf["dt"] * np.arange(1, nb + 1))
        w_in = np.sin(0.5 * math.pi * t).astype(np.float32)[:, None]
        w_out = np.cos(0.5 * math.pi * t).astype(np.float32)[:, None]
        out[at:at + nb] = a * w_out + b * w_in
        xf["t"] = float(t[-1])
        if xf["t"] >= 1.0 - 1e-9:
            self._clear_fade_locked()
        return nb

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
        if self.level_resolver is not None:
            self.level_resolver.close()
        if self._output is not None:
            self._output.close()
            self._output = None
