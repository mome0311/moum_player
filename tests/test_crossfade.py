"""Crossfade in the engine: equal-power overlap between songs that are not consecutive tracks of one album,
gapless otherwise; skip / seek / pause / stop behaviour; queue, repeat and shuffle. NullOutput, synthetic tones."""
import random

import numpy as np
import pytest

from moum_player.audio import levelling as lv
from moum_player.audio.engine import PAUSED, PLAYING, STOPPED, PlayerEngine, consecutive_same_album
from moum_player.audio.output import NullOutput
from moum_player.audio.queue import PlayQueue, QueueItem
from synth import write_audio

RATE = 8000
SEC = RATE


def make_engine(xf=1, **kw):
    e = PlayerEngine(output_factory=lambda: NullOutput(RATE), threaded=False, **kw)
    e.set_volume(1.0)
    e.render(1)
    e.set_crossfade(xf)
    return e


def song(tmp_path, i, value, seconds=3, album="", track=None, disc=None):
    p = write_audio(tmp_path / f"s{i}.wav", int(seconds * RATE), RATE, value=value, subtype="FLOAT")
    return QueueItem(i, str(p), f"t{i}", "artist", album, float(seconds), track_number=track, disc_number=disc)


def run(e, frames, block=500):
    out = []
    done = 0
    while done < frames:
        n = min(block, frames - done)
        out.append(e._output.pull(n))
        e.service()
        done += n
    return np.concatenate(out)


def test_equal_power_overlap_has_no_gap_and_the_right_length(tmp_path):
    a, b = song(tmp_path, 0, 0.5), song(tmp_path, 1, 0.25)
    e = make_engine(1)
    e.set_queue([a, b], 0)
    x = run(e, 7 * SEC)[:, 0]
    total = 5 * SEC                                          # 3 s + 3 s - 1 s overlap
    assert np.all(x[:2 * SEC] == 0.5)
    assert np.all(x[3 * SEC:total] == 0.25)
    assert np.all(x[total:] == 0)
    fading = np.flatnonzero((x[:total] != 0.5) & (x[:total] != 0.25))
    assert abs(len(fading) - SEC) <= 2 and fading[0] == pytest.approx(2 * SEC, abs=2)      # overlap = 1 s
    assert np.all(x[:total] > 0.2)                                                          # no silent sample anywhere
    mid = x[2 * SEC + SEC // 2]
    assert mid == pytest.approx((0.5 + 0.25) * np.sqrt(0.5), abs=1e-3)                     # both at -3 dB
    t = np.arange(1, SEC + 1) / SEC                          # the whole curve: cos for the tail, sin for the head
    want = 0.5 * np.cos(np.pi / 2 * t) + 0.25 * np.sin(np.pi / 2 * t)
    assert np.allclose(x[2 * SEC:3 * SEC], want, atol=1e-4)
    assert e.state == STOPPED and e.underruns == 0


def test_power_is_constant_for_uncorrelated_equal_songs(tmp_path):
    # two different tones of the same level: the mix keeps the power (equal-power curves)
    pa = write_audio(tmp_path / "a.wav", 3 * RATE, RATE, kind="sine", freq=300.0, subtype="FLOAT")
    pb = write_audio(tmp_path / "b.wav", 3 * RATE, RATE, kind="sine", freq=470.0, subtype="FLOAT")
    e = make_engine(2)
    e.set_queue([QueueItem(0, str(pa), "a", duration=3.0), QueueItem(1, str(pb), "b", duration=3.0)], 0)
    x = run(e, 5 * SEC)[:, 0]
    seg = x[int(1.0 * SEC):int(3.0 * SEC)]                    # the 2 s overlap
    rms_mid = np.sqrt(np.mean(seg[SEC // 2:SEC + SEC // 2] ** 2))
    rms_out = np.sqrt(np.mean(x[:SEC // 2] ** 2))
    assert rms_mid == pytest.approx(rms_out, rel=0.08)


def test_current_song_changes_when_the_fade_starts(tmp_path):
    a, b = song(tmp_path, 0, 0.5), song(tmp_path, 1, 0.25)
    e = make_engine(1)
    e.set_queue([a, b], 0)
    run(e, 2 * SEC - 100)
    assert e.queue.current_index == 0
    run(e, 200)
    assert e.queue.current_index == 1 and e.state == PLAYING
    assert 0 < e.position() < 0.1                              # position counts from the new song's first sample
    ev = [v for v in e.drain_events() if v[0] == "track"]
    assert [v[1] for v in ev] == [0, 1]


def test_same_album_consecutive_tracks_stay_gapless(tmp_path):
    a = song(tmp_path, 0, 0.5, album="Blue", track=1)
    b = song(tmp_path, 1, 0.25, album="blue ", track=2)
    e = make_engine(5)
    e.set_queue([a, b], 0)
    x = run(e, 7 * SEC)[:, 0]
    assert np.all(x[:3 * SEC] == 0.5) and np.all(x[3 * SEC:6 * SEC] == 0.25) and np.all(x[6 * SEC:] == 0)


def test_same_album_but_not_consecutive_does_crossfade(tmp_path):
    a = song(tmp_path, 0, 0.5, album="Blue", track=1)
    b = song(tmp_path, 1, 0.25, album="Blue", track=3)       # shuffled / picked: not the next track
    e = make_engine(1)
    e.set_queue([a, b], 0)
    x = run(e, 7 * SEC)[:, 0]
    assert np.all(x[3 * SEC:5 * SEC] == 0.25) and len(np.flatnonzero(x[:5 * SEC] == 0)) == 0


def test_consecutive_rule():
    def it(album, n, d=None):
        return QueueItem(0, "x", "t", "ar", album, 1.0, track_number=n, disc_number=d)

    assert consecutive_same_album(it("A", 1), it("A", 2))
    assert not consecutive_same_album(it("A", 1), it("A", 3))
    assert not consecutive_same_album(it("A", 2), it("A", 1))
    assert not consecutive_same_album(it("A", 1), it("B", 2))
    assert not consecutive_same_album(it("", 1), it("", 2))              # no album: nothing to keep gapless
    assert consecutive_same_album(it("A", 9, 1), it("A", 1, 2))            # disc 1 -> disc 2
    assert not consecutive_same_album(it("A", 9, 1), it("A", 2, 2))
    assert consecutive_same_album(it("A", None), it("A", 5))               # numbers unknown: same album = gapless


def test_off_is_plain_gapless(tmp_path):
    a, b = song(tmp_path, 0, 0.5), song(tmp_path, 1, 0.25)
    e = make_engine(0)
    e.set_queue([a, b], 0)
    x = run(e, 7 * SEC)[:, 0]
    assert np.all(x[:3 * SEC] == 0.5) and np.all(x[3 * SEC:6 * SEC] == 0.25)


def test_overlap_never_exceeds_half_of_a_short_song(tmp_path):
    a, b = song(tmp_path, 0, 0.5, seconds=2), song(tmp_path, 1, 0.25, seconds=3)
    e = make_engine(12)
    e.set_queue([a, b], 0)
    x = run(e, 6 * SEC)[:, 0]
    assert len(np.flatnonzero(x[:4 * SEC] == 0)) == 0
    assert np.all(x[:SEC] == 0.5)                              # the first half of the 2 s song is alone
    fading = np.flatnonzero((x[:4 * SEC] != 0.5) & (x[:4 * SEC] != 0.25))
    assert abs(len(fading) - SEC) <= 2                         # overlap capped at half of the shorter song
    assert np.all(x[2 * SEC:4 * SEC] == 0.25) and np.all(x[4 * SEC:] == 0)


def test_repeat_one_never_crossfades_into_itself(tmp_path):
    a = song(tmp_path, 0, 0.5)
    e = make_engine(2)
    e.set_repeat("one")
    e.set_queue([a], 0)
    x = run(e, 8 * SEC)[:, 0]
    assert np.all(x == 0.5) and e.state == PLAYING
    e.set_repeat("all")                                          # a single song repeating: also not into itself
    x = run(e, 8 * SEC)[:, 0]
    assert np.all(x == 0.5)


def test_repeat_all_crossfades_the_last_song_into_the_first(tmp_path):
    a, b = song(tmp_path, 0, 0.5, seconds=2), song(tmp_path, 1, 0.25, seconds=2)
    e = make_engine(1)
    e.set_repeat("all")
    e.set_queue([a, b], 0)
    x = run(e, 7 * SEC)[:, 0]
    assert np.all(x > 0.2) and e.state == PLAYING
    assert e.queue.current_index in (0, 1)
    tracks = [v[1] for v in e.drain_events() if v[0] == "track"]
    assert tracks[:4] == [0, 1, 0, 1]


def test_up_next_item_is_the_one_faded_into(tmp_path):
    a, b, c = song(tmp_path, 0, 0.5), song(tmp_path, 1, 0.25), song(tmp_path, 2, 0.125)
    e = make_engine(1)
    e.set_queue([a, b], 0)
    first = run(e, SEC)
    e.enqueue([c], next_up=True)                                  # Play next: c goes before b
    x = np.concatenate([first, run(e, 8 * SEC)])[:, 0]
    assert np.all(x[3 * SEC:4 * SEC - 1] == 0.125)                 # a -> c (fade at 2-3 s), c alone, c -> b (4-5 s)
    tracks = [v[1] for v in e.drain_events() if v[0] == "track"]
    assert tracks == [0, 2, 1]


def test_shuffle_follows_the_queue_order_with_one_overlap_per_transition(tmp_path):
    items = [song(tmp_path, i, 0.1 * (i + 1), seconds=2) for i in range(4)]
    e = make_engine(1)
    e.queue = PlayQueue(random.Random(7))
    e.set_shuffle(True)
    e.set_queue(items, 0)
    order = [e.queue.current_index] + [i for i in e.queue._order[1:]]
    x = run(e, 9 * SEC)[:, 0]
    assert np.count_nonzero(x) == 4 * 2 * SEC - 3 * SEC
    assert [v[1] for v in e.drain_events() if v[0] == "track"] == order


# ---- skip, seek, pause, stop -----------------------------------------------------------------------------------
def start_fade(tmp_path, xf=2, n=3):
    items = [song(tmp_path, i, 0.5 / (2 ** i), seconds=4) for i in range(n)]
    e = make_engine(xf)
    e.set_queue(items, 0)
    run(e, 2 * SEC + SEC // 2)                # inside the 2 s overlap that starts at 2 s
    assert e._xf is not None
    return e, items


def test_manual_next_cuts_a_running_fade_at_once(tmp_path):
    e, items = start_fade(tmp_path)
    e.next()
    assert e._xf is None and e._xout is None
    x = e._output.pull(400)[:, 0]
    assert np.all(x == 0.125) and e.queue.current_index == 2          # straight to the third song, no ramp


def test_manual_next_in_normal_playback_cuts_without_fade(tmp_path):
    items = [song(tmp_path, i, 0.5 / (2 ** i), seconds=4) for i in range(2)]
    e = make_engine(2)
    e.set_queue(items, 0)
    run(e, SEC)
    e.next()
    assert np.all(e._output.pull(300)[:, 0] == 0.25)


def test_seek_settles_the_fade_quickly_and_cleanly(tmp_path):
    e, items = start_fade(tmp_path)
    e.seek(1.0)
    x = e._output.pull(600)[:, 0]
    assert e._xf is None and e._xout is None                          # settled
    settle = int(0.02 * RATE)
    assert np.all(x[settle + 2:] == 0.25)                             # only the song seeked into is left
    assert np.all(np.abs(np.diff(x[:settle + 2])) < 0.1)             # eased, not a click
    e.service()
    assert e.position() > 0.9


def test_pause_freezes_the_fade_and_resume_continues_it(tmp_path):
    ref, _ = start_fade(tmp_path / "ref" if (tmp_path / "ref").mkdir() is None else tmp_path)
    expect = run(ref, 2 * SEC)[:, 0]
    e, _ = start_fade(tmp_path / "p" if (tmp_path / "p").mkdir() is None else tmp_path)
    e.pause()
    quiet = e._output.pull(800)
    assert np.all(quiet == 0) and e.state == PAUSED and e._xf is not None
    e.play()
    got = run(e, 2 * SEC)[:, 0]
    assert np.allclose(got, expect, atol=1e-6)                         # same audio as without the pause


def test_stop_drops_the_fade(tmp_path):
    e, _ = start_fade(tmp_path)
    e.stop()
    assert e._xf is None and e._xout is None and e.state == STOPPED
    assert np.all(e._output.pull(500) == 0)
    e.service()
    e.play()                                                          # playing again starts clean
    assert e.state == PLAYING and e._xf is None


def test_crossfade_changed_mid_song_replans_the_next(tmp_path):
    a, b = song(tmp_path, 0, 0.5), song(tmp_path, 1, 0.25)
    e = make_engine(0)
    e.set_queue([a, b], 0)
    first = run(e, SEC // 2)
    e.set_crossfade(1)
    x = np.concatenate([first, run(e, 7 * SEC)])[:, 0]
    assert len(np.flatnonzero(x[:5 * SEC] == 0)) == 0 and np.all(x[5 * SEC:] == 0)   # overlapped: 3 + 3 - 1 s


def test_levelling_gain_is_applied_per_song_during_the_fade(tmp_path):
    a, b = song(tmp_path, 0, 0.5), song(tmp_path, 1, 0.5)
    infos = {a.path: lv.LevelInfo(track_db=-6.0206), b.path: lv.LevelInfo(track_db=-12.0412)}    # x0.5, x0.25
    r = lv.LevelResolver(reader=lambda p: infos[p])
    e = make_engine(1)
    e.level_resolver = r
    e.set_levelling("track")
    e.set_queue([a, b], 0)
    r.get(b.path, 2.0)
    x = run(e, 6 * SEC)[:, 0]
    assert np.all(x[:2 * SEC] == pytest.approx(0.25, abs=1e-4))
    assert x[2 * SEC + SEC // 2] == pytest.approx((0.25 + 0.125) * np.sqrt(0.5), abs=2e-3)
    assert np.allclose(x[3 * SEC:5 * SEC], 0.125, atol=1e-4)
    r.close()


def test_threaded_streams_also_crossfade(tmp_path):
    a, b = song(tmp_path, 0, 0.5, seconds=2), song(tmp_path, 1, 0.25, seconds=2)
    e = PlayerEngine(output_factory=lambda: NullOutput(RATE), threaded=True)
    e.set_volume(1.0)
    e.render(1)
    e.set_crossfade(1)
    e.set_queue([a, b], 0)
    import time

    out = []
    for _ in range(80):
        out.append(e._output.pull(500))
        e.service()
        time.sleep(0.005)
    x = np.concatenate(out)[:, 0]
    nz = np.flatnonzero(x)
    assert abs(len(nz) - 3 * SEC) <= 600 and np.all(x[nz[0]:nz[-1]] != 0) and e.underruns == 0
    e.close()


def test_fade_waits_until_the_incoming_song_has_audio(tmp_path, monkeypatch):
    a, b = song(tmp_path, 0, 0.5), song(tmp_path, 1, 0.25)
    e = make_engine(1)
    e.set_queue([a, b], 0)
    run(e, 2 * SEC - 600)
    e.service()
    nxt = e._next[1]
    monkeypatch.setattr(type(nxt), "has_data", property(lambda self: False))
    x = e._output.pull(1200)[:, 0]
    assert np.all(x == 0.5) and e._xf is None                # the outgoing song plays on, no silent block
