"""PlayerEngine with the NullOutput backend (no audio device). `pull()` stands in for the audio callback."""
import random
import time

import numpy as np
import pytest

from moum_player.audio import sources
from moum_player.audio.engine import PAUSED, PLAYING, STOPPED, PlayerEngine
from moum_player.audio.output import NullOutput
from moum_player.audio.queue import PlayQueue, QueueItem
from synth import write_audio

RATE = 8000


class RateOutput(NullOutput):
    """Pretends each device has its own sample rate; can fail for chosen devices."""
    rates = {None: RATE, ("Dev96", "API"): 16000}
    fail = set()

    def open(self, device, samplerate, render):
        if device in self.fail:
            raise OSError("device gone")
        return super().open(device, self.rates.get(device, RATE), render)


def make_engine(**kw):
    kw.setdefault("threaded", False)
    kw.setdefault("output_factory", RateOutput)
    e = PlayerEngine(**kw)
    e.set_volume(1.0)
    e.render(1)                 # settle the gain ramp
    return e


def item(path, i=0):
    return QueueItem(i, str(path), f"t{i}")


def run(e, blocks, block=512, service_every=1):
    out = []
    for b in range(blocks):
        out.append(e._output.pull(block))
        if b % service_every == 0:
            e.service()
    return np.concatenate(out)


def consts(tmp_path, *specs, rate=RATE):
    """specs: (frames, value) -> list of QueueItems of constant-value WAV files."""
    out = []
    for i, (n, v) in enumerate(specs):
        out.append(item(write_audio(tmp_path / f"c{i}.wav", n, rate, value=v, subtype="FLOAT"), i))
    return out


def test_gapless_exact_sample_count(tmp_path):
    items = consts(tmp_path, (RATE, 0.5), (3333, 0.25), (RATE // 2, 0.125))
    e = make_engine()
    e.set_queue(items, 0)
    x = run(e, 40, block=777)                       # block size never lines up with a track boundary
    a, b, c = RATE, 3333, RATE // 2
    assert np.all(x[:a, 0] == 0.5)
    assert np.all(x[a:a + b, 0] == 0.25)
    assert np.all(x[a + b:a + b + c, 0] == 0.125)    # no silent sample at either boundary
    assert np.all(x[a + b + c:] == 0)
    assert e.state == STOPPED
    ev = [v[0] for v in e.drain_events()]
    assert ev.count("track") == 3 and ev[-1] == "ended"
    assert e.underruns == 0


def test_gapless_when_prefetch_is_late_still_no_data_loss(tmp_path):
    # service() runs only once per 10 blocks: the next stream might not be ready at the boundary;
    # the engine must wait (silence) rather than skip or repeat samples.
    items = consts(tmp_path, (4000, 0.5), (4000, 0.25))
    e = make_engine(prefetch_sec=0.0)
    e.set_queue(items, 0)
    x = run(e, 60, block=300, service_every=10)
    nz = x[:, 0][x[:, 0] != 0]
    assert len(nz) == 8000 and set(np.unique(nz)) == {0.25, 0.5}


def test_gapless_with_resampling_has_no_hole(tmp_path):
    items = [item(write_audio(tmp_path / f"r{i}.wav", 24000, 12000, value=0.5, subtype="FLOAT"), i) for i in range(2)]
    e = make_engine()
    e.set_queue(items, 0)
    x = run(e, 80, block=500)                        # 12000 Hz files -> 8000 Hz output
    n = int(np.count_nonzero(x[:, 0]))
    assert abs(n - 32000) < 100                      # two seconds of output at 8 kHz each, within resampler edges
    # a DC file starts/ends with the resampler's edge ringing (real audio starts and ends near 0),
    # so look away from the boundary at 16000 - but there must be no run of silence around it
    away = np.r_[x[100:15950, 0], x[16050:31900, 0]]
    assert np.all(np.abs(away - 0.5) < 0.02)
    around = x[15950:16050, 0]
    assert np.count_nonzero(np.abs(around) < 0.05) <= 2, "hole at the hand-over"


def test_pause_resume_seek_position(tmp_path):
    p = write_audio(tmp_path / "r.wav", RATE * 10, RATE, kind="ramp", value=1.0, subtype="FLOAT")
    e = make_engine()
    e.set_queue([item(p)], 0)
    run(e, 4, block=1000)
    assert e.state == PLAYING and abs(e.position() - 0.5) < 1e-9 and abs(e.duration() - 10.0) < 1e-9
    e.pause()
    assert e.state == PAUSED
    silent = e._output.pull(1000)
    assert not silent.any() and abs(e.position() - 0.5) < 1e-9
    e.play()
    assert e.state == PLAYING
    e.seek(5.0)
    x = e._output.pull(10)
    assert abs(x[0, 0] - 0.5) < 1e-6 and abs(e.position() - (5.0 + 10 / RATE)) < 1e-9
    e.seek(0.0)
    assert abs(e._output.pull(1)[0, 0]) < 1e-6


def test_seek_near_end_moves_on_to_next_track(tmp_path):
    a = write_audio(tmp_path / "a.wav", RATE * 2, RATE, value=0.5, subtype="FLOAT")
    b = write_audio(tmp_path / "b.wav", RATE, RATE, value=0.25, subtype="FLOAT")
    e = make_engine()
    e.set_queue([item(a, 0), item(b, 1)], 0)
    e.service()
    e.seek(1.99)
    x = run(e, 30, block=400)
    assert x[0, 0] == 0.5 and 0.25 in x[:, 0]
    assert int(np.count_nonzero(x[:, 0] == 0.25)) == RATE


def test_volume(tmp_path):
    e = make_engine()
    e.set_queue(consts(tmp_path, (RATE, 0.8)), 0)
    e.set_volume(0.5)
    x = e._output.pull(2000)
    assert abs(x[-1, 0] - 0.8 * 0.25) < 1e-6          # square taper: 0.5 -> gain 0.25, reached at the block end
    assert x[0, 0] > x[-1, 0]                          # the change is ramped, not a step
    e.set_volume(0.0)
    e._output.pull(1000)
    assert not e._output.pull(100).any()
    e.set_volume(1.0)
    e._output.pull(1000)
    assert abs(e._output.pull(10)[0, 0] - 0.8) < 1e-6


def test_next_previous(tmp_path):
    items = consts(tmp_path, (RATE * 5, 0.1), (RATE * 5, 0.2), (RATE * 5, 0.3))
    e = make_engine()
    e.set_queue(items, 0)
    run(e, 2)
    e.next()
    assert e.queue.current_index == 1 and e._output.pull(4)[0, 0] == pytest.approx(0.2)
    e.previous()                                       # < 3 s into the track: goes to the previous one
    assert e.queue.current_index == 0
    run(e, 10, block=1000)                             # > 1 s in... still under 3 s
    e.seek(4.0)
    e.previous()                                       # past 3 s: restarts the track
    assert e.queue.current_index == 0 and e.position() < 0.1
    e.next(); e.next()
    e.next()                                           # at the end with repeat off: stops
    assert e.state == STOPPED


def test_repeat_one_loops_and_manual_next_leaves(tmp_path):
    items = consts(tmp_path, (4000, 0.5), (4000, 0.25))
    e = make_engine()
    e.set_queue(items, 0)
    e.set_repeat("one")
    x = run(e, 40, block=500)
    assert e.state == PLAYING and np.all(x[:, 0] == 0.5)         # 20000 frames of a 4000-frame track, no gap
    assert [v[0] for v in e.drain_events()].count("track") >= 5
    e.next()
    assert e.queue.current_index == 1


def test_repeat_all_wraps_and_off_stops(tmp_path):
    items = consts(tmp_path, (1000, 0.5), (1000, 0.25))
    e = make_engine()
    e.set_queue(items, 0)
    e.set_repeat("all")
    x = run(e, 20, block=500)
    assert e.state == PLAYING and np.all(x[:, 0] != 0)
    assert x[0, 0] == 0.5 and x[1000, 0] == 0.25 and x[2000, 0] == 0.5
    e.set_repeat("off")
    run(e, 20, block=500)
    assert e.state == STOPPED


def test_shuffle_plays_each_once_gaplessly(tmp_path):
    items = consts(tmp_path, *[(500, 0.05 * (i + 1)) for i in range(12)])
    e = make_engine(queue=PlayQueue(random.Random(11)))
    e.set_shuffle(True)
    e.set_queue(items, 3)
    x = run(e, 30, block=250)
    levels = [round(float(x[i * 500, 0]), 3) for i in range(12)]
    assert levels[0] == round(0.05 * 4, 3)                       # started with the chosen item
    assert sorted(levels) == [round(0.05 * (i + 1), 3) for i in range(12)]
    assert levels != sorted(levels)
    assert np.all(x[:6000, 0] != 0)


def test_toggling_shuffle_midway_drops_stale_prefetch(tmp_path):
    items = consts(tmp_path, *[(800, 0.1 * (i + 1)) for i in range(6)])
    e = make_engine(queue=PlayQueue(random.Random(2)))
    e.set_queue(items, 0)
    e.service()
    assert e._next is not None
    e.set_shuffle(True)
    assert e._next is None
    e.service()
    nxt = e._next[0]
    assert nxt == e.queue.peek_next()
    x = run(e, 30, block=200)
    assert e.queue.current_index is not None or e.state == STOPPED


def test_unreadable_track_is_skipped_with_error_event(tmp_path):
    good = consts(tmp_path, (1000, 0.5), (1000, 0.25))
    bad = QueueItem(99, str(tmp_path / "gone.flac"), "gone")
    e = make_engine()
    e.set_queue([good[0], bad, good[1]], 0)
    x = run(e, 20, block=250)
    nz = x[:, 0][x[:, 0] != 0]
    assert len(nz) == 2000 and nz[0] == 0.5 and nz[-1] == 0.25
    errs = [v for v in e.drain_events() if v[0] == "error"]
    assert errs and errs[0][1] == "unreadable" and errs[0][2] == "gone"
    assert e.state == STOPPED


def test_first_track_unreadable_skips_to_next(tmp_path):
    good = consts(tmp_path, (1000, 0.5))
    e = make_engine()
    e.set_queue([QueueItem(1, str(tmp_path / "x.wav"), "x"), good[0]], 0)
    assert e.state == PLAYING and e.queue.current_index == 1


def test_all_unreadable_stops_cleanly(tmp_path):
    e = make_engine()
    e.set_queue([QueueItem(i, str(tmp_path / f"{i}.wav"), "x") for i in range(3)], 0)
    assert e.state == STOPPED
    evs = e.drain_events()
    assert sum(1 for v in evs if v[0] == "error") == 3 and evs[-1][0] == "ended"


def test_m4a_without_ffmpeg_reports_cannot_play(tmp_path, monkeypatch):
    monkeypatch.setattr(sources, "find_ffmpeg", lambda: None)
    (tmp_path / "a.m4a").write_bytes(b"x")
    e = make_engine()
    e.set_queue([QueueItem(1, str(tmp_path / "a.m4a"), "song")], 0)
    errs = [v for v in e.drain_events() if v[0] == "error"]
    assert errs[0][1] == "no_decoder" and e.state == STOPPED


def test_device_switch_changes_rate_and_keeps_position(tmp_path):
    p = write_audio(tmp_path / "s.wav", RATE * 4, RATE, kind="sine", freq=440, subtype="FLOAT")
    e = make_engine()
    e.set_queue([item(p)], 0)
    run(e, 4, block=1000)                              # 0.5 s... of a 4 s track
    pos = e.position()
    e.set_device(("Dev96", "API"))
    assert e.samplerate == 16000 and e.state == PLAYING
    assert abs(e.position() - pos) < 0.01
    x = run(e, 8, block=1000)
    assert np.count_nonzero(x[:, 0]) > 7000
    e.set_device(None)
    assert e.samplerate == RATE


def test_device_open_failure_falls_back_to_default(tmp_path):
    RateOutput.fail = {("Bad", "API")}
    try:
        e = make_engine()
        e.set_device(("Bad", "API"))
        e.set_queue(consts(tmp_path, (1000, 0.5)), 0)
        assert e.state == PLAYING and e.device is None
        assert any(v[0] == "device_fallback" for v in e.drain_events())
    finally:
        RateOutput.fail = set()


def test_output_open_failure_reports_error(tmp_path):
    class Broken(NullOutput):
        def open(self, *a):
            raise OSError("no audio")

    e = PlayerEngine(output_factory=Broken, threaded=False)
    e.set_queue(consts(tmp_path, (1000, 0.5)), 0)
    assert e.state == STOPPED
    assert any(v[0] == "error" and v[1] == "output" for v in e.drain_events())


def test_remove_current_from_queue_advances(tmp_path):
    items = consts(tmp_path, (RATE, 0.1), (RATE, 0.2), (RATE, 0.3))
    e = make_engine()
    e.set_queue(items, 1)
    e.remove_from_queue(1)
    assert e.state == PLAYING and e.queue.current.track_id == 2
    e.enqueue(consts(tmp_path, (100, 0.9)), next_up=True)
    assert e.queue.items[e.queue.peek_next()].track_id == 0


def test_stop_play_cycle_and_close(tmp_path):
    e = make_engine()
    e.set_queue(consts(tmp_path, (RATE, 0.5)), 0)
    e.stop()
    assert e.state == STOPPED and e.position() == 0.0
    assert not e._output.pull(100).any()
    e.play()
    assert e.state == PLAYING
    e.close()
    assert e.state == STOPPED


def test_threaded_gapless_end_to_end(tmp_path):
    rate = 22050
    items = [item(write_audio(tmp_path / f"t{i}.wav", rate, rate, value=v, subtype="FLOAT"), i)
             for i, v in enumerate((0.5, 0.25))]
    e = PlayerEngine(output_factory=lambda: RateOutput(), threaded=True)
    RateOutput.rates = {None: rate}
    try:
        e.set_volume(1.0)
        e.render(1)
        e.set_queue(items, 0)
        got = []
        deadline = time.time() + 10
        while e.state != STOPPED and time.time() < deadline:
            got.append(e._output.pull(1024))
            e.service()
            time.sleep(0.0005)
        x = np.concatenate(got)
        e.close()
        assert int(np.count_nonzero(x[:, 0])) >= 2 * rate - 1024 * 2 or e.underruns > 0
        nz = x[:, 0][x[:, 0] != 0]
        if e.underruns == 0:
            assert len(nz) == 2 * rate
        assert set(np.unique(nz)) <= {0.25, 0.5}
    finally:
        RateOutput.rates = {None: RATE, ("Dev96", "API"): 16000}


def test_tag_write_hold_closes_the_playing_file_and_comes_back_in_place(tmp_path):
    """Review B2: Windows will not replace an open file, so a tag write first makes the player let go of it."""
    p = write_audio(tmp_path / "r.wav", RATE * 10, RATE, kind="ramp", value=1.0, subtype="FLOAT")
    e = make_engine()
    e.set_queue([item(p)], 0)
    run(e, 8, block=1000)
    stream = e._cur
    e.hold_file(str(p))
    assert e._cur is None and stream._closed
    assert e.state == PLAYING and abs(e.position() - 1.0) < 1e-9 and abs(e.duration() - 10.0) < 1e-9
    assert not e._output.pull(100).any()                 # silence while the file is being replaced
    e.service()
    assert e._cur is None                                # still held: not opened again
    e.release_file(str(p))
    e.drain_events()
    e.service()
    assert e._cur is not None and e._cur is not stream and e.state == PLAYING
    assert abs(e.position() - 1.0) < 1e-9
    assert not [ev for ev in e.drain_events() if ev[0] == "track"]      # the same song, not a new one
    x = e._output.pull(1)
    assert abs(x[0, 0] - 0.1) < 1e-3                    # the ramp at 1 s of 10 s


def test_tag_write_hold_while_paused_stays_paused_and_follows_a_seek(tmp_path):
    p = write_audio(tmp_path / "r.wav", RATE * 10, RATE, kind="ramp", value=1.0, subtype="FLOAT")
    e = make_engine()
    e.set_queue([item(p)], 0)
    run(e, 4, block=1000)
    e.pause()
    e.hold_file(str(p))
    e.seek(3.0)
    assert abs(e.position() - 3.0) < 1e-9
    e.release_file(str(p))
    e.service()
    assert e.state == PAUSED and e._cur is not None and abs(e.position() - 3.0) < 1e-9


def test_tag_write_hold_drops_the_prefetched_song_until_released(tmp_path):
    a, b = consts(tmp_path, (RATE * 2, 0.25), (RATE * 2, 0.5))
    e = make_engine(prefetch_sec=10.0)
    e.set_queue([a, b], 0)
    run(e, 2, block=500)
    assert e._next is not None and e._next[1] is not None
    nxt = e._next[1]
    e.hold_file(b.path)
    assert e._next is None and nxt._closed and e._cur is not None      # the playing song is untouched
    e.service()
    assert e._next is None                               # not prepared again while held
    e.release_file(b.path)
    e.service()
    assert e._next is not None and e._next[1] is not None


def test_two_holds_on_one_file_wait_for_both(tmp_path):
    p = write_audio(tmp_path / "r.wav", RATE * 4, RATE, value=0.5, subtype="FLOAT")
    e = make_engine()
    e.set_queue([item(p)], 0)
    run(e, 2, block=500)
    e.hold_file(str(p))
    e.hold_file(str(p))
    e.release_file(str(p))
    e.service()
    assert e._cur is None
    e.release_file(str(p))
    e.service()
    assert e._cur is not None


def test_stop_or_another_song_during_a_hold_forgets_the_place(tmp_path):
    a, b = consts(tmp_path, (RATE * 4, 0.25), (RATE * 4, 0.5))
    e = make_engine()
    e.set_queue([a, b], 0)
    run(e, 2, block=500)
    e.hold_file(a.path)
    e.next()
    assert e._cur is not None and e.queue.current_index == 1
    e.release_file(a.path)
    e.service()
    assert e.queue.current_index == 1 and e._cur.path == b.path
