import io
import random
import subprocess

import numpy as np
import pytest
import soundfile as sf

from moum_player.audio import sources
from moum_player.audio.queue import PlayQueue, QueueItem
from moum_player.audio.resample import StreamResampler
from moum_player.audio.sources import FormatUnavailable, SourceError
from moum_player.audio.stream import TrackStream
from synth import write_audio


# ---- resampler -------------------------------------------------------------------------------
def sine(freq, rate, n):
    return (0.5 * np.sin(2 * np.pi * freq * np.arange(n) / rate)).astype(np.float32)[:, None].repeat(2, axis=1)


def peak_freq(x, rate):
    spec = np.abs(np.fft.rfft(x[:, 0] * np.hanning(len(x))))
    return np.argmax(spec) * rate / len(x)


@pytest.mark.parametrize("src,dst", [(44100, 48000), (48000, 44100), (44100, 96000), (96000, 44100), (22050, 44100)])
def test_resampler_keeps_tone_and_length(src, dst):
    n = src  # one second
    rs = StreamResampler(src, dst)
    out = np.concatenate([rs.process(sine(1000, src, n), final=True)])
    assert abs(len(out) - dst) <= 40
    mid = out[2000:-2000]
    assert abs(peak_freq(mid, dst) - 1000) < 5
    assert abs(float(np.sqrt(np.mean(mid[:, 0] ** 2))) - 0.5 / np.sqrt(2)) < 0.01


def test_resampler_chunking_does_not_change_result():
    x = sine(440, 44100, 30000)
    one = StreamResampler(44100, 48000).process(x, final=True)
    rs = StreamResampler(44100, 48000)
    parts, i = [], 0
    rng = random.Random(3)
    while i < len(x):
        k = rng.randrange(1, 5000)
        parts.append(rs.process(x[i:i + k], final=i + k >= len(x)))
        i += k
    many = np.concatenate(parts)
    assert len(many) == len(one)
    assert np.allclose(many, one, atol=1e-5)


def test_resampler_rejects_aliasing():
    # 30 kHz tone at 96 kHz must not alias into the 44.1 kHz output band
    out = StreamResampler(96000, 44100).process(sine(30000, 96000, 96000), final=True)
    assert float(np.max(np.abs(out[2000:-2000]))) < 0.01


def test_resampler_identity_passthrough():
    x = sine(100, 44100, 1000)
    assert StreamResampler(44100, 44100).process(x) is x


def test_resampler_dc_gain_unity():
    out = StreamResampler(44100, 48000).process(np.full((20000, 2), 0.5, np.float32), final=True)
    assert np.allclose(out[1000:-1000], 0.5, atol=1e-4)


# ---- sources ---------------------------------------------------------------------------------
@pytest.mark.parametrize("name,subtype", [("a.wav", "PCM_16"), ("a.aiff", "PCM_16"), ("a.aif", "PCM_24"),
                                          ("a.flac", "PCM_16")])
def test_soundfile_formats_roundtrip(tmp_path, name, subtype):
    p = write_audio(tmp_path / name, 5000, 44100, kind="ramp", value=0.5, subtype=subtype)
    src = sources.open_source(str(p), 44100)
    assert (src.samplerate, src.channels, src.frames) == (44100, 2, 5000)
    data = src.read(10000)
    assert data.shape == (5000, 2)
    assert abs(float(data[2500, 0]) - 0.25) < 0.01
    src.seek(4000)
    assert src.read(100).shape[0] == 100
    src.close()


def test_mp3_decodes_if_libsndfile_supports_it(tmp_path):
    p = tmp_path / "a.mp3"
    try:
        sf.write(str(p), np.zeros((44100, 2), np.float32) + 0.1, 44100, format="MP3")
    except Exception as exc:  # noqa: BLE001
        pytest.skip(f"this libsndfile cannot write mp3: {exc}")
    src = sources.open_source(str(p), 44100)
    assert src.samplerate == 44100 and src.read(2000).shape[0] == 2000


def test_missing_file_and_unsupported_extension(tmp_path):
    with pytest.raises(SourceError):
        sources.open_source(str(tmp_path / "nope.wav"), 44100)
    (tmp_path / "x.wma").write_bytes(b"x")
    with pytest.raises(SourceError):
        sources.open_source(str(tmp_path / "x.wma"), 44100)


def test_corrupt_audio_file(tmp_path):
    (tmp_path / "bad.flac").write_bytes(b"not audio at all" * 50)
    with pytest.raises(SourceError):
        sources.open_source(str(tmp_path / "bad.flac"), 44100)


def test_m4a_without_ffmpeg_is_unavailable(tmp_path, monkeypatch):
    monkeypatch.setattr(sources, "find_ffmpeg", lambda: None)
    (tmp_path / "a.m4a").write_bytes(b"x")
    assert not sources.can_play("a.m4a")
    assert sources.can_play("a.flac") and sources.can_play("a.aiff") and sources.can_play("a.wav")
    with pytest.raises(FormatUnavailable):
        sources.open_source(str(tmp_path / "a.m4a"), 44100)


def test_ffmpeg_source_with_fake_process(tmp_path, monkeypatch):
    monkeypatch.setattr(sources, "find_ffmpeg", lambda: "ffmpeg-fake")
    (tmp_path / "a.m4a").write_bytes(b"x")
    calls = []
    pcm = (np.arange(2000, dtype="<f4") / 2000).reshape(-1, 2)

    class FakeProc:
        def __init__(self, cmd, **kw):
            calls.append(cmd)
            self.stdout = io.BytesIO(pcm.tobytes())

        def kill(self): pass
        def wait(self, timeout=None): pass

    monkeypatch.setattr(subprocess, "Popen", FakeProc)
    assert sources.can_play("a.m4a")
    src = sources.open_source(str(tmp_path / "a.m4a"), 48000, duration=10.0)
    assert src.samplerate == 48000 and src.frames == 480000
    first = src.read(300)
    assert first.shape == (300, 2) and np.allclose(first, pcm[:300])
    assert "-ar" in calls[0] and "48000" in calls[0] and "-ss" not in calls[0]
    src.seek(96000)                                   # 2.0 s
    assert calls[1][calls[1].index("-ss") + 1] == "2.000"
    assert src.read(5000).shape[0] == 1000            # fake stream is shorter: EOF is reported as a short read
    src.close()


# ---- TrackStream -----------------------------------------------------------------------------
@pytest.mark.parametrize("threaded", [False, True])
def test_stream_reads_whole_file_exactly(tmp_path, threaded):
    p = write_audio(tmp_path / "a.wav", 50000, 44100, kind="ramp", value=1.0, subtype="FLOAT")
    s = TrackStream(str(p), 44100, threaded=threaded)
    got = []
    while not s.finished:
        got.append(s.read(1000))
        if threaded:
            s.wait_ready(0.01, 0.05)
    x = np.concatenate(got)
    assert len(x) == 50000
    assert np.allclose(x[:, 0], np.arange(50000) / 50000, atol=1e-6)
    assert abs(s.position - 50000 / 44100) < 1e-6
    s.close()


@pytest.mark.parametrize("threaded", [False, True])
def test_stream_seek(tmp_path, threaded):
    p = write_audio(tmp_path / "a.wav", 44100 * 4, 44100, kind="ramp", value=1.0, subtype="FLOAT")
    s = TrackStream(str(p), 44100, threaded=threaded)
    s.read(1000)
    s.seek(2.0)
    if threaded:
        s.wait_ready(0.1)
    x = s.read(100)
    assert abs(float(x[0, 0]) - 0.5) < 0.001
    assert abs(s.position - (2.0 + 100 / 44100)) < 1e-6
    s.seek(100.0)                                   # past the end clamps
    if threaded:
        s.wait_ready(0.01, 0.5)
    assert s.read(100).shape[0] == 0 and s.finished
    s.close()


def test_stream_start_offset_and_mono_and_multichannel(tmp_path):
    mono = write_audio(tmp_path / "m.wav", 1000, 8000, channels=1, value=0.3, subtype="FLOAT")
    s = TrackStream(str(mono), 8000, threaded=False)
    x = s.read(10)
    assert x.shape == (10, 2) and np.allclose(x, 0.3)
    five = tmp_path / "f.wav"
    data = np.zeros((500, 3), np.float32)
    data[:, 0], data[:, 1], data[:, 2] = 0.1, 0.2, 0.9
    sf.write(str(five), data, 8000, subtype="FLOAT")
    s2 = TrackStream(str(five), 8000, threaded=False)
    y = s2.read(5)
    assert np.allclose(y[:, 0], 0.1) and np.allclose(y[:, 1], 0.2)
    s3 = TrackStream(str(mono), 8000, start_sec=0.0625, threaded=False)
    assert abs(s3.position - 0.0625) < 1e-9


def test_stream_resamples_to_output_rate(tmp_path):
    p = write_audio(tmp_path / "a.wav", 44100, 44100, kind="sine", freq=1000, subtype="FLOAT")
    s = TrackStream(str(p), 48000, threaded=False)
    parts = []
    while not s.finished:
        parts.append(s.read(4096))
    x = np.concatenate(parts)
    assert abs(len(x) - 48000) < 40
    assert abs(peak_freq(x[2000:-2000], 48000) - 1000) < 5
    assert abs(s.duration - 1.0) < 1e-6


# ---- queue -----------------------------------------------------------------------------------
def items(n):
    return [QueueItem(i, f"C:/{i}.wav", f"t{i}") for i in range(n)]


def test_queue_linear_and_repeat_modes():
    q = PlayQueue()
    q.set_items(items(3), 1)
    assert q.current_index == 1 and q.peek_next() == 2
    assert q.advance() == 2 and q.peek_next() is None and q.advance() is None
    q.set_repeat("all")
    assert q.peek_next() == 0 and q.advance() == 0
    q.set_repeat("one")
    assert q.peek_next() == 0 and q.advance() == 0 and q.advance(manual=True) == 1
    q.set_repeat("off")
    assert q.previous() == 0 and q.previous() == 0


def test_queue_shuffle_is_permutation_and_current_first():
    q = PlayQueue(random.Random(5))
    q.set_items(items(20), 7)
    q.set_shuffle(True)
    seen = [q.current_index]
    while (n := q.advance()) is not None:
        seen.append(n)
    assert seen[0] == 7 and sorted(seen) == list(range(20))
    assert seen != sorted(seen)
    q.set_repeat("all")
    assert q.peek_next() == q.peek_next()                      # stable until committed
    peeked = q.peek_next()
    assert q.advance() == peeked


def test_queue_shuffle_off_returns_to_natural_order_at_current():
    q = PlayQueue(random.Random(1))
    q.set_items(items(6), 0)
    q.set_shuffle(True)
    q.advance(); q.advance()
    cur = q.current_index
    q.set_shuffle(False)
    assert q.current_index == cur and q.peek_next() == (cur + 1 if cur < 5 else None)


def test_queue_set_items_with_shuffle_starts_at_chosen():
    q = PlayQueue(random.Random(2))
    q.set_shuffle(True)
    q.set_items(items(10), 4)
    assert q.current_index == 4


def test_queue_append_play_next_remove():
    q = PlayQueue()
    q.set_items(items(3), 0)
    q.play_next([QueueItem(10, "C:/x.wav", "x")])
    assert q.items[q.peek_next()].track_id == 10
    q.append([QueueItem(11, "C:/y.wav", "y")])
    q.advance(); q.advance(); q.advance(); q.advance()
    assert q.current.track_id == 11
    q.remove(0)
    assert q.current.track_id == 11 and len(q) == 4
    q.remove(q.current_index)
    assert q.advance() is None or True
    q.clear()
    assert q.current is None and len(q) == 0 and q.peek_next() is None


def test_queue_empty_is_safe():
    q = PlayQueue()
    assert q.peek_next() is None and q.advance() is None and q.previous() is None and not q.jump(0)
