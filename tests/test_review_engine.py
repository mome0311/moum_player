"""Review B11–B15: races in the playback engine (seek, ffmpeg seek under the lock, a second ffmpeg start,
a failed seek, queue changes while the audio thread advances)."""
import threading
import time

import numpy as np
import pytest

from moum_player.audio import stream as stream_mod
from moum_player.audio.engine import PlayerEngine
from moum_player.audio.output import NullOutput
from moum_player.audio.queue import QueueItem
from moum_player.audio.sources import SourceError
from moum_player.audio.stream import TrackStream
from synth import write_audio

SR = 8000


class FakeSource:
    """Samples are the source frame number / SR, so the position can be read off the audio."""
    samplerate = SR

    def __init__(self, seconds=10.0, seek_gate=None, seek_error=None):
        self.frames = int(seconds * SR)
        self.pos = 0
        self.seeks = []
        self.closed = False
        self.seek_gate = seek_gate
        self.seek_error = seek_error

    def read(self, n):
        n = max(0, min(n, self.frames - self.pos))
        x = (np.arange(self.pos, self.pos + n, dtype=np.float32) / SR)[:, None].repeat(2, axis=1)
        self.pos += n
        return x

    def seek(self, frame):
        self.seeks.append(frame)
        if self.seek_gate is not None:
            gate, self.seek_gate = self.seek_gate, None
            gate[0].set()                 # "the seek started"
            gate[1].wait(5)               # held until the test lets it go
        if self.seek_error is not None:
            raise self.seek_error
        self.pos = frame

    def close(self):
        self.closed = True


def _with(monkeypatch, src):
    monkeypatch.setattr(stream_mod, "open_source", lambda *a, **k: src)
    return src


def test_b13_a_fresh_stream_does_not_seek_the_source(monkeypatch):
    src = _with(monkeypatch, FakeSource())
    TrackStream("x", SR, threaded=False).close()
    assert src.seeks == []                      # ffmpeg is started once, not killed and started again
    src = _with(monkeypatch, FakeSource())
    s = TrackStream("x", SR, start_sec=2.0, threaded=False)
    assert src.seeks == [2 * SR] and s.position == 2.0
    assert abs(float(s.read(1)[0, 0]) - 2.0) < 1e-6


def test_b11_b12_a_seek_during_a_slow_seek_is_kept_and_reads_do_not_wait(monkeypatch):
    started, release = threading.Event(), threading.Event()
    src = _with(monkeypatch, FakeSource())
    s = TrackStream("x", SR, threaded=True)
    try:
        assert s.wait_ready(0.1)
        src.seek_gate = (started, release)
        s.seek(1.0)
        assert started.wait(5)                  # the reader is inside the (slow) source seek now
        t0 = time.monotonic()
        s.read(100)                             # the audio callback is not held up by the seek (B12)
        s.seek(4.0)                             # the user drags on (B11)
        assert time.monotonic() - t0 < 0.5
        assert src.seeks == [SR]
        release.set()
        assert s.wait_ready(0.1)
        assert src.seeks[-1] == 4 * SR
        assert s.position == 4.0
        assert abs(float(s.read(1)[0, 0]) - 4.0) < 1e-6
    finally:
        release.set()
        s.close()


def test_b14_a_failing_seek_ends_the_song_instead_of_hanging(monkeypatch):
    src = _with(monkeypatch, FakeSource())
    s = TrackStream("x", SR, threaded=True)
    try:
        assert s.wait_ready(0.1)
        src.seek_error = SourceError("ffmpeg could not start")
        s.seek(3.0)
        deadline = time.monotonic() + 5
        while not s.finished and time.monotonic() < deadline:
            time.sleep(0.01)
        assert s.finished and "ffmpeg could not start" in (s.error or "")
        assert s._thread.is_alive() or s.finished
    finally:
        s.close()


def test_b14_a_failure_while_opening_closes_the_source(monkeypatch):
    src = _with(monkeypatch, FakeSource(seek_error=SourceError("bad")))
    with pytest.raises(SourceError):
        TrackStream("x", SR, start_sec=1.0, threaded=False)
    assert src.closed


def test_b15_queue_changes_and_dropping_the_prefetch_happen_under_one_lock(tmp_path):
    e = PlayerEngine(output_factory=NullOutput, threaded=False)
    items = [QueueItem(i, str(write_audio(tmp_path / f"{i}.wav", 4000, SR, value=0.1)), f"t{i}") for i in range(3)]
    e.set_queue(items)
    seen = []
    q = e.queue
    for name in ("append", "play_next", "set_shuffle", "set_repeat", "remove", "jump", "advance", "previous"):
        orig = getattr(q, name)

        def spy(*a, _orig=orig, _name=name, **k):
            seen.append((_name, e._lock.locked()))
            return _orig(*a, **k)
        setattr(q, name, spy)
    e._prepare_next()
    assert e._next is not None
    e.enqueue([QueueItem(9, items[0].path, "t9")])
    assert e._next is None
    e.enqueue([QueueItem(10, items[0].path, "t10")], next_up=True)
    e.set_shuffle(True)
    e.set_repeat("all")
    e.remove_from_queue(len(e.queue) - 1)
    e.play_index(0)
    e.next()
    e.previous()
    names = {n for n, _ in seen}
    assert {"append", "play_next", "set_shuffle", "set_repeat", "remove", "jump", "advance", "previous"} <= names
    assert all(locked for _, locked in seen), seen
    e.close()


def test_e1_a_seek_that_outlives_close_closes_the_new_decoder(monkeypatch):
    """close() waits only CLOSE_WAIT for the reader; a seek still running then (an ffmpeg restart) must not
    leave the new decoder open after the stream is gone."""
    started, release = threading.Event(), threading.Event()
    src = _with(monkeypatch, FakeSource())
    closes = []
    src.close = lambda: closes.append(src.pos)
    monkeypatch.setattr(stream_mod, "CLOSE_WAIT", 0.05)
    s = TrackStream("x", SR, threaded=True)
    try:
        assert s.wait_ready(0.1)
        src.seek_gate = (started, release)
        s.seek(5.0)
        assert started.wait(5)
        s.close()                               # gives up waiting: the seek is still running
        assert len(closes) == 1
        release.set()                           # the seek "starts a new ffmpeg" (pos moves to 5 s)
        s._thread.join(5)
        assert not s._thread.is_alive()
        assert closes[-1] == 5 * SR             # that new decoder was closed too
    finally:
        release.set()
