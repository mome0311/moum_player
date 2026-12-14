"""Volume levelling: tag parsing (synthetic files only), the deck gain conversion, the clamp math, album / track
fallback, and the engine applying a gain per song. NullOutput; tmp data only."""
import sqlite3
from types import SimpleNamespace

import numpy as np
import pytest
from mutagen.aiff import AIFF
from mutagen.flac import FLAC
from mutagen.id3 import COMM, TXXX
from mutagen.mp3 import MP3
from mutagen.mp4 import MP4FreeForm
from mutagen.wave import WAVE

from moum_player.audio import levelling as lv
from moum_player.audio.engine import PlayerEngine
from moum_player.audio.output import NullOutput
from moum_player.audio.queue import QueueItem
from moum_player.library import deck_gain
from synth import make_deck_db, write_audio
from platform_marks import windows_only

RATE = 8000


# ---- numbers -------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("text,want", [("-6.54 dB", -6.54), ("+3.2dB", 3.2), ("-6,5", -6.5), (b"-1.0 dB", -1.0),
                                       ("", None), ("loud", None), (None, None), ("999 dB", None)])
def test_parse_db(text, want):
    assert lv.parse_db(text) == want


def test_parse_peak():
    assert lv.parse_peak("0.987654") == 0.987654
    assert lv.parse_peak("0") is None and lv.parse_peak("-1") is None and lv.parse_peak("x") is None


def test_soundcheck_to_db():
    # 1000 (hex 3E8) = 0 dB against the reference, minus the 2 dB target offset; the louder channel decides
    assert lv.soundcheck_db("000003E8 000003E8 0 0 0 0 0 0 0 0") == pytest.approx(-2.0)
    assert lv.soundcheck_db("000003E8 000007D0") == pytest.approx(-10 * np.log10(2) - 2.0)
    assert lv.soundcheck_db("zz") is None and lv.soundcheck_db("00000000 00000000") is None


# ---- tags of every format --------------------------------------------------------------------------------------
GAINS = {"REPLAYGAIN_TRACK_GAIN": "-6.50 dB", "REPLAYGAIN_TRACK_PEAK": "0.800000",
         "REPLAYGAIN_ALBUM_GAIN": "-4.00 dB", "REPLAYGAIN_ALBUM_PEAK": "0.950000"}


def _check(info):
    assert info.track_db == -6.5 and info.track_peak == 0.8
    assert info.album_db == -4.0 and info.album_peak == 0.95


def test_flac_vorbis_tags(tmp_path):
    p = write_audio(tmp_path / "a.flac", 800, RATE, kind="sine", subtype="PCM_16")
    f = FLAC(str(p))
    for k, v in GAINS.items():
        f[k.lower()] = v                           # Vorbis keys are case-insensitive
    f.save()
    _check(lv.read_tags(str(p)))


@pytest.mark.parametrize("ext,cls", [("aiff", AIFF), ("wav", WAVE)])
def test_id3_in_aiff_and_wav(tmp_path, ext, cls):
    p = write_audio(tmp_path / f"a.{ext}", 800, RATE, kind="sine")
    a = cls(str(p))
    a.add_tags()
    for k, v in GAINS.items():
        a.tags.add(TXXX(encoding=3, desc=k, text=[v]))
    a.save()
    _check(lv.read_tags(str(p)))


def _mp3(path):
    frame = b"\xff\xfb\x90\x64" + b"\x00" * 413               # MPEG-1 layer 3, 128 kbit/s, 44.1 kHz: 417 bytes
    path.write_bytes(frame * 8)
    return path


def test_id3_in_mp3_and_itunnorm(tmp_path):
    p = _mp3(tmp_path / "a.mp3")
    m = MP3(str(p))
    m.add_tags()
    for k, v in GAINS.items():
        m.tags.add(TXXX(encoding=3, desc=k.lower(), text=[v]))
    m.tags.add(COMM(encoding=3, lang="eng", desc="iTunNORM", text=["000003E8 000003E8"]))
    m.save()
    info = lv.read_tags(str(p))
    _check(info)
    assert info.soundcheck_db == pytest.approx(-2.0)


def test_mp4_freeform_atoms(monkeypatch):
    # no AAC encoder here: the atoms are handed to the reader the way mutagen's MP4 returns them
    tags = {"----:com.apple.iTunes:REPLAYGAIN_TRACK_GAIN": [MP4FreeForm(b"-6.50 dB")],
            "----:com.apple.iTunes:REPLAYGAIN_TRACK_PEAK": [MP4FreeForm(b"0.800000")],
            "----:com.apple.iTunes:replaygain_album_gain": [MP4FreeForm(b"-4.00 dB")],
            "----:com.apple.iTunes:REPLAYGAIN_ALBUM_PEAK": [MP4FreeForm(b"0.950000")],
            "----:com.apple.iTunes:iTunNORM": [MP4FreeForm(b" 000003E8 000003E8")]}
    import mutagen
    monkeypatch.setattr(mutagen, "File", lambda path: SimpleNamespace(tags=tags))
    info = lv.read_tags("x.m4a")
    _check(info)
    assert info.soundcheck_db == pytest.approx(-2.0)


def test_untagged_missing_and_broken_files(tmp_path):
    p = write_audio(tmp_path / "plain.wav", 800, RATE)
    assert lv.read_tags(str(p)) == lv.LevelInfo()
    assert lv.read_tags(str(tmp_path / "nope.flac")) == lv.LevelInfo()
    bad = tmp_path / "bad.flac"
    bad.write_bytes(b"not audio")
    assert lv.read_tags(str(bad)) == lv.LevelInfo()
    q = write_audio(tmp_path / "junk.flac", 800, RATE, subtype="PCM_16")
    f = FLAC(str(q))
    f["replaygain_track_gain"] = "banana"
    f.save()
    assert lv.read_tags(str(q)).track_db is None


# ---- deck's auto gain ------------------------------------------------------------------------------------------
def test_deck_linear_gain_is_converted_to_db():
    assert deck_gain.linear_to_db(1.0) == pytest.approx(0.0)
    assert deck_gain.linear_to_db(2.0) == pytest.approx(6.0206, abs=1e-3)      # deck shows 20 * log10(auto_gain)
    assert deck_gain.linear_to_db(0.5) == pytest.approx(-6.0206, abs=1e-3)
    assert deck_gain.linear_to_db(0) is None and deck_gain.linear_to_db(-1) is None
    assert deck_gain.linear_to_db(float("inf")) is None and deck_gain.linear_to_db("x") is None


def _deck(folder, column):
    folder.mkdir(exist_ok=True)
    db = make_deck_db(folder / "deck.db", [{"rel_path": "a.flac"}, {"rel_path": "b.flac"}])
    if column:
        c = sqlite3.connect(db)
        c.execute(f"ALTER TABLE tracks ADD COLUMN {column} REAL")
        c.execute(f"UPDATE tracks SET {column}=? WHERE rel_path='a.flac'", (2.0 if column == "auto_gain" else -3.5,))
        c.commit()
        c.close()
    return db


def test_deck_gain_reader_linear_db_and_absent(tmp_path):
    lin = _deck(tmp_path / "lin", "auto_gain")
    assert deck_gain.read_deck_gain_db(lin, "a.flac") == pytest.approx(6.0206, abs=1e-3)
    assert deck_gain.read_deck_gain_db(lin, "b.flac") is None            # NULL
    assert deck_gain.read_deck_gain_db(lin, "zzz.flac") is None          # not in deck
    assert deck_gain.read_deck_gain_db(_deck(tmp_path / "db", "auto_gain_db"), "a.flac") == -3.5
    none = _deck(tmp_path / "none", "")                                  # today's deck schema: no gain column
    assert deck_gain.read_deck_gain_db(none, "a.flac") is None
    assert deck_gain.read_deck_gain_db(tmp_path / "missing.db", "a.flac") is None


def test_deck_gain_reader_never_writes(tmp_path):
    db = _deck(tmp_path / "w", "auto_gain")
    before = db.read_bytes()
    deck_gain.read_deck_gain_db(db, "a.flac")
    assert db.read_bytes() == before


# ---- choosing and the clamp ---------------------------------------------------------------------------------------
FULL = lv.LevelInfo(track_db=-6.0, track_peak=0.9, album_db=-3.0, album_peak=0.95, soundcheck_db=-1.0, deck_db=-8.0)


def test_off_and_no_info_give_no_gain():
    assert lv.choose(FULL, "off") is lv.NO_GAIN
    assert lv.choose(None, "track") is lv.NO_GAIN
    assert lv.choose(lv.LevelInfo(), "album") == lv.NO_GAIN


def test_album_mode_uses_album_gain_then_track_gain():
    a = lv.choose(FULL, "album")
    assert a.source == "album" and a.db == pytest.approx(-3.0) and a.gain == pytest.approx(10 ** (-3 / 20))
    b = lv.choose(lv.LevelInfo(track_db=-6.0, track_peak=0.9), "album")          # no album tag: the track gain
    assert b.source == "track" and b.db == pytest.approx(-6.0)


def test_track_mode_uses_track_gain_then_album_gain():
    assert lv.choose(FULL, "track").source == "track"
    assert lv.choose(lv.LevelInfo(album_db=-3.0), "track").source == "album"


def test_source_order_tags_then_soundcheck_then_deck():
    assert lv.choose(lv.LevelInfo(soundcheck_db=-1.0, deck_db=-8.0), "track").source == "soundcheck"
    a = lv.choose(lv.LevelInfo(deck_db=-8.0), "track")
    assert a.source == "deck" and a.db == pytest.approx(-8.0)
    assert lv.choose(lv.LevelInfo(deck_db=-8.0), "album").source == "deck"       # deck has one value: both modes


def test_boost_is_clamped_by_the_known_peak():
    a = lv.choose(lv.LevelInfo(track_db=+6.0, track_peak=0.8), "track")           # +6 dB = x2.0, peak 0.8 -> x1.25
    assert a.limited and a.gain == pytest.approx(1.25) and a.gain * 0.8 <= 1.0 + 1e-9
    assert a.wanted_db == 6.0 and a.db == pytest.approx(20 * np.log10(1.25))
    b = lv.choose(lv.LevelInfo(track_db=+6.0, track_peak=0.4), "track")           # room enough: not clamped
    assert not b.limited and b.gain == pytest.approx(10 ** (6 / 20))
    c = lv.choose(lv.LevelInfo(track_db=+3.0, track_peak=1.5), "track")           # an already-clipped file: never below 1
    assert c.gain == pytest.approx(1.0) and c.limited


def test_boost_without_peak_uses_the_soft_limiter_and_cuts_do_not():
    a = lv.choose(lv.LevelInfo(track_db=+6.0), "track")
    assert a.soft_limit and not a.limited and a.gain == pytest.approx(10 ** (6 / 20))
    cut = lv.choose(lv.LevelInfo(track_db=-6.0), "track")
    assert not cut.soft_limit and not cut.limited


def test_soft_limiter_shape():
    x = np.array([[0.0, 0.5], [0.9, -0.9], [2.0, -2.0], [10.0, -10.0]], np.float32)
    y = lv.soft_limit(x.copy())
    assert np.allclose(y[:2], x[:2], atol=1e-6)                                 # below the knee: untouched
    assert np.all(np.abs(y) < 1.0 + 1e-6) and y[2, 0] > 0.9 and y[2, 1] < -0.9   # saturates smoothly, sign kept
    assert y[3, 0] >= y[2, 0] - 1e-6                                            # monotonic


# ---- the resolver: cached, off the calling thread --------------------------------------------------------------------
def test_resolver_reads_once_and_caches():
    calls = []

    def reader(path):
        calls.append(path)
        return lv.LevelInfo(track_db=-5.0)

    r = lv.LevelResolver(deck_db=lambda p: -2.0, reader=reader)
    assert r.lookup("a") is None                                               # never blocks
    info = r.get("a", 2.0)
    assert info.track_db == -5.0 and info.deck_db == -2.0
    r.get("a", 2.0)
    r.request("a").result(1)
    assert calls == ["a"] and r.lookup("a") is info
    r.invalidate("a")
    assert r.lookup("a") is None
    r.close()


def test_resolver_survives_a_failing_deck_lookup():
    def boom(_p):
        raise sqlite3.OperationalError("locked")

    r = lv.LevelResolver(deck_db=boom, reader=lambda p: lv.LevelInfo(track_db=-1.0))
    assert r.get("a", 2.0).track_db == -1.0
    r.close()


# ---- the engine ------------------------------------------------------------------------------------------------
def _engine(resolver, mode):
    e = PlayerEngine(output_factory=lambda: NullOutput(RATE), threaded=False)
    e.set_volume(1.0)
    e.render(1)
    e.level_resolver = resolver
    e.set_levelling(mode)
    return e


def _items(tmp_path, *values):
    out = []
    for i, v in enumerate(values):
        p = write_audio(tmp_path / f"s{i}.wav", RATE, RATE, value=v, subtype="FLOAT")
        out.append(QueueItem(i, str(p), f"t{i}", album=f"al{i}"))
    return out


def test_engine_applies_each_songs_own_gain_and_switches_it_on_and_off(tmp_path):
    infos = {}
    r = lv.LevelResolver(reader=lambda p: infos[p])
    items = _items(tmp_path, 0.5, 0.5)
    infos[items[0].path] = lv.LevelInfo(track_db=-6.0206)                       # x0.5
    infos[items[1].path] = lv.LevelInfo(track_db=-20.0, track_peak=0.5)        # x0.1
    e = _engine(r, "track")
    e.set_queue(items, 0)
    x = e._output.pull(RATE // 2)
    assert np.allclose(x[:, 0], 0.25, atol=1e-4)
    assert e.current_level().source == "track" and e.current_level().db == pytest.approx(-6.0206)
    e.set_levelling("off")                                                      # applies at once, on the playing song
    e.service()
    e._output.pull(512)                                                         # the ramp block
    y = e._output.pull(512)
    assert np.allclose(y[:, 0], 0.5, atol=1e-4) and e.current_level().source == ""
    e.set_levelling("track")
    e.service()
    e._output.pull(512)
    assert np.allclose(e._output.pull(512)[:, 0], 0.25, atol=1e-4)
    e.next()                                                                    # the next song has its own gain
    e.service()
    assert np.allclose(e._output.pull(256)[:, 0], 0.05, atol=1e-4)
    r.close()


def test_engine_gain_changes_ease_in_not_step(tmp_path):
    r = lv.LevelResolver(reader=lambda p: lv.LevelInfo(track_db=-6.0206))
    e = _engine(r, "off")
    items = _items(tmp_path, 0.5)
    e.set_queue(items, 0)
    e._output.pull(100)
    r.get(items[0].path, 2.0)                                                   # tags read (off-thread) before the switch
    e.set_levelling("track")
    e.service()
    blk = e._output.pull(400)[:, 0]
    assert blk[0] == pytest.approx(0.5, abs=1e-3) and blk[-1] == pytest.approx(0.25, abs=1e-3)   # a ramp, no click
    assert np.all(np.diff(blk) <= 1e-7)
    r.close()


def test_engine_soft_limiter_when_a_boost_has_no_peak(tmp_path):
    r = lv.LevelResolver(reader=lambda p: lv.LevelInfo(track_db=+3.0))         # 0.9 * 1.41 = 1.27 would clip
    e = _engine(r, "track")
    e.set_queue(_items(tmp_path, 0.9), 0)
    x = e._output.pull(512)
    assert 0.99 < np.max(np.abs(x)) < 1.0 and e.current_level().soft_limit      # saturated smoothly, not hard-clipped
    r.close()


def test_engine_peak_clamp_keeps_output_at_or_below_full_scale(tmp_path):
    r = lv.LevelResolver(reader=lambda p: lv.LevelInfo(track_db=+12.0, track_peak=0.9))
    e = _engine(r, "track")
    e.set_queue(_items(tmp_path, 0.9), 0)
    x = e._output.pull(512)
    assert np.max(np.abs(x)) <= 1.0 + 1e-6 and e.current_level().limited
    r.close()


def test_engine_without_resolver_or_info_plays_unchanged(tmp_path):
    e = _engine(None, "album")
    e.set_queue(_items(tmp_path, 0.5), 0)
    assert np.allclose(e._output.pull(300)[:, 0], 0.5)
    assert e.current_level().source == ""


@windows_only
def test_deck_gain_matches_paths_like_the_rest_of_the_player(tmp_path):
    db = _deck(tmp_path / "pk", "auto_gain_db")
    assert deck_gain.read_deck_gain_db(db, "A.FLAC") == -3.5            # case differs (Windows paths)
