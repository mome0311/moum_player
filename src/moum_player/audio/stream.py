"""TrackStream: one track decoded, down/up-mixed to stereo and resampled to the output rate.

A reader thread keeps ~BUFFER_SEC of audio ready so the audio callback only copies memory
(`read`, never blocks). `threaded=False` decodes inside `read` instead - used by tests so the
result is deterministic.
"""
from __future__ import annotations

import threading
from collections import deque

import numpy as np

from .levelling import soft_limit
from .resample import StreamResampler
from .sources import SourceError, open_source

CHUNK = 8192            # source frames per decode step
BUFFER_SEC = 3.0
CLOSE_WAIT = 2.0          # seconds close() waits for the reader thread (an ffmpeg seek can take longer)


def to_stereo(x: np.ndarray) -> np.ndarray:
    ch = x.shape[1]
    if ch == 2:
        return x
    if ch == 1:
        return np.repeat(x, 2, axis=1)
    return np.ascontiguousarray(x[:, :2])      # >2 channels: front pair


class TrackStream:
    def __init__(self, path: str, out_rate: int, duration_hint: float | None = None,
                 start_sec: float = 0.0, threaded: bool = True):
        self.path = path
        self.out_rate = out_rate
        self._src = open_source(path, out_rate, duration_hint)     # may raise SourceError
        try:
            self._setup(duration_hint, start_sec, threaded)
        except BaseException:
            try:                                                    # no ffmpeg process or open file left behind
                self._src.close()
            except Exception:  # noqa: BLE001
                pass
            raise

    def _setup(self, duration_hint, start_sec: float, threaded: bool) -> None:
        out_rate = self.out_rate
        self._rs = StreamResampler(self._src.samplerate, out_rate, 2) \
            if self._src.samplerate != out_rate and self._src.samplerate > 0 else None
        if self._src.frames is not None:
            self.duration = self._src.frames / self._src.samplerate
        else:
            self.duration = duration_hint or 0.0
        self._lock = threading.Condition()
        self._chunks: deque[np.ndarray] = deque()
        self._buffered = 0
        self._eof = False            # decoder reached the end and flushed
        self._error: str | None = None
        self._closed = False
        self._start_frame = 0        # output-rate frame the buffer's first sample corresponds to
        self._delivered = 0
        self._threaded = threaded
        self._thread: threading.Thread | None = None
        self._seek_to: int | None = None
        # volume levelling (audio/levelling.py): the engine sets the target; `read_leveled` ramps to it
        self.item = None
        self.level_target = 1.0
        self.level_soft = False
        self._level_cur = 1.0
        self.applied = None
        self.level_mode = ""
        if start_sec > 0:
            self._do_seek(start_sec)            # a fresh source is already at the start: no second ffmpeg (B13)
        if threaded:
            self._thread = threading.Thread(target=self._run, name="moum-reader", daemon=True)
            self._thread.start()

    # ---- decoding -----------------------------------------------------------------------
    def _seek_source(self, sec: float) -> float:
        """Move the decoder (and reset the resampler); may raise. The reader thread calls it without the lock,
        because an ffmpeg seek stops and starts a process and the audio callback waits for the lock."""
        sec = max(0.0, sec)
        if self.duration:
            sec = min(sec, self.duration)
        self._src.seek(int(sec * self._src.samplerate))
        if self._rs is not None:
            self._rs.reset()
        return sec

    def _do_seek(self, sec: float) -> None:
        sec = self._seek_source(sec)
        self._start_frame = int(round(sec * self.out_rate))
        self._delivered = 0
        self._chunks.clear()
        self._buffered = 0
        self._eof = False

    def _decode_step(self) -> None:
        """Decode one chunk into the buffer (caller must not hold the lock while decoding)."""
        try:
            data = self._src.read(CHUNK)
            final = len(data) < CHUNK
            if data.size:
                data = to_stereo(data)
            if self._rs is not None:
                data = self._rs.process(data if data.size else np.zeros((0, 2), np.float32), final=final)
            elif not data.size:
                data = np.zeros((0, 2), np.float32)
            err = None
        except (SourceError, ValueError, RuntimeError) as exc:
            data, final, err = np.zeros((0, 2), np.float32), True, str(exc)
        with self._lock:
            if self._seek_to is not None or self._closed:
                return                      # a seek arrived meanwhile: this chunk is stale
            if data.shape[0]:
                self._chunks.append(np.ascontiguousarray(data, dtype=np.float32))
                self._buffered += data.shape[0]
            if final:
                self._eof = True
                self._error = err
            self._lock.notify_all()

    def _run(self) -> None:
        target = int(BUFFER_SEC * self.out_rate)
        while True:
            with self._lock:
                while not self._closed and self._seek_to is None and (self._eof or self._buffered >= target):
                    self._lock.wait(0.2)
                if self._closed:
                    return
                seek = self._seek_to
            if seek is not None:
                try:
                    self._seek_source(seek / self.out_rate)    # outside the lock (B12)
                    err = None
                except Exception as exc:  # noqa: BLE001 - SourceError, LibsndfileError, OSError…
                    err = str(exc) or type(exc).__name__
                with self._lock:
                    closed = self._closed
                if closed:                      # close() gave up waiting while the seek started a new ffmpeg:
                    self._close_source()        # close that one too, or it would outlive the stream
                    return
                with self._lock:
                    if self._seek_to != seek:
                        continue                # a newer seek came while this one ran: do that one (B11)
                    self._seek_to = None        # seek() already emptied the buffer and set the position
                    if err is not None:         # the song ends here (with the error) instead of hanging (B14)
                        self._chunks.clear()
                        self._buffered = 0
                        self._eof = True
                        self._error = err
                    self._lock.notify_all()
                continue
            self._decode_step()

    # ---- consumer API (audio callback) ----------------------------------------------------
    def read(self, n: int) -> np.ndarray:
        """Up to n frames; fewer only when the buffer ran dry (underrun) or at the end."""
        if not self._threaded:
            while True:
                with self._lock:
                    if self._buffered >= n or self._eof:
                        break
                self._decode_step()
        out = np.zeros((n, 2), dtype=np.float32)
        got = 0
        with self._lock:
            while got < n and self._chunks:
                c = self._chunks[0]
                take = min(n - got, c.shape[0])
                out[got:got + take] = c[:take]
                if take == c.shape[0]:
                    self._chunks.popleft()
                else:
                    self._chunks[0] = c[take:]
                got += take
            self._buffered -= got
            self._delivered += got
            if self._threaded:
                self._lock.notify_all()
        return out[:got]

    @property
    def has_data(self) -> bool:
        """Something to play now (an unthreaded stream decodes inside `read`, so it always can)."""
        return self._buffered > 0 or self._eof or not self._threaded

    @property
    def fresh(self) -> bool:
        """Nothing handed to the output yet."""
        return self._delivered == 0

    def set_level(self, gain: float, soft: bool = False, immediate: bool = False) -> None:
        self.level_target, self.level_soft = float(gain), soft
        if immediate:
            self._level_cur = self.level_target

    def read_leveled(self, n: int) -> np.ndarray:
        """`read` with this song's levelling gain (smoothed over the block when it just changed)."""
        out = self.read(n)
        g0, g1 = self._level_cur, self.level_target
        if out.shape[0]:
            if g0 == g1:
                if g1 != 1.0:
                    out = out * np.float32(g1)
            else:
                out = out * np.linspace(g0, g1, out.shape[0], dtype=np.float32)[:, None]
                self._level_cur = g1
            if self.level_soft:
                soft_limit(out)
        return out

    def remaining_frames(self) -> int | None:
        """Output frames still to come; None when the length is not known yet."""
        with self._lock:
            if self._eof:
                return self._buffered
            if self.duration:
                total = int(round(self.duration * self.out_rate))
                return max(self._buffered, total - (self._start_frame + self._delivered))
        return None

    @property
    def finished(self) -> bool:
        """Everything decoded and handed out."""
        with self._lock:
            return self._eof and self._buffered == 0

    @property
    def error(self) -> str | None:
        return self._error

    @property
    def position(self) -> float:
        """Seconds of the track already handed to the output."""
        return (self._start_frame + self._delivered) / self.out_rate

    @property
    def buffered_seconds(self) -> float:
        return self._buffered / self.out_rate

    def seek(self, sec: float) -> None:
        sec = max(0.0, sec)
        if self.duration:
            sec = min(sec, self.duration)
        with self._lock:
            if self._threaded:
                self._seek_to = int(round(sec * self.out_rate))
                self._chunks.clear()
                self._buffered = 0
                self._eof = False
                self._start_frame = self._seek_to
                self._delivered = 0
                self._lock.notify_all()
            else:
                self._do_seek(sec)

    def wait_ready(self, seconds: float = 0.2, timeout: float = 2.0) -> bool:
        """Block until `seconds` are buffered (or EOF). For starting playback without a glitch."""
        need = int(seconds * self.out_rate)
        with self._lock:
            return self._lock.wait_for(lambda: self._buffered >= need or self._eof or self._closed, timeout)

    def close(self) -> None:
        with self._lock:
            self._closed = True
            self._lock.notify_all()
        if self._thread is not None and self._thread is not threading.current_thread():
            self._thread.join(timeout=CLOSE_WAIT)
        self._close_source()

    def _close_source(self) -> None:
        """Close the decoder; safe to call twice (close() and a reader thread that outlived its join)."""
        try:
            self._src.close()
        except Exception:  # noqa: BLE001
            pass
