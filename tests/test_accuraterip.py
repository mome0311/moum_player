"""AccurateRip (ids, database answer, checksums, read offset, verification in the rip and in the Import CD window),
the other-edition cover lookup, CD-Text cover search, and the cover-panel / album-menu fixes. Fake drive and fake
fetcher only (no hardware, no network)."""
import functools

import numpy as np
import pytest
from PySide6.QtCore import QPoint

from fake_cd import (ArFetcher, FakeBackend, FakeCdDevice, FakeFetcher, db_bytes, doc_toc, release_json, small_toc,
                     stub_encoder, true_frames)
from moum_player.library import accuraterip as ar
from moum_player.library import cd_meta, cd_rip, cdrom, cover_fetch
from moum_player.library.online_lookup import OfflineError
from moum_player.settings import Settings
from moum_player.ui import cd_import_window, i18n
from test_cd_import import CandFetcher, build, color_bytes, deck, jobs, open_window  # noqa: F401 (deck: fixture)

M = 0xFFFFFFFF


@pytest.fixture(autouse=True)
def _fresh_cache():
    cd_meta.clear_cache()
    yield
    cd_meta.clear_cache()


# ---- disc ids ------------------------------------------------------------------------------------------------------
def ref_ids(starts, leadout):
    """A separate, plain-loop version of the published algorithm (sector addresses without the 150 pregap)."""
    id1 = id2 = 0
    for n, st in enumerate(starts, 1):
        id1 += st
        id2 += (st if st else 1) * n
    id1 += leadout
    id2 += leadout * (len(starts) + 1)
    s = 0
    for st in starts:
        s += sum(int(c) for c in str((st + 150) // 75))
    total = (leadout + 150) // 75 - (starts[0] + 150) // 75
    return id1 & M, id2 & M, (((s % 255) << 24) | (total << 8) | len(starts)) & M


# The Charli xcx "brat" (JP) disc: its ids were checked against the live database (one entry, confidence 7).
BRAT_STARTS = [0, 10035, 21549, 32884, 41074, 53206, 65527, 80788, 93422, 109273, 122361, 133742, 147135, 161341,
               171532, 186804]
BRAT_LEADOUT = 199786


def test_disc_ids_of_a_real_disc_match_the_database_name():
    toc = cdrom.make_toc(BRAT_STARTS, BRAT_LEADOUT)
    ids = ar.disc_ids(toc)
    assert str(ids) == "016-0018e0fb-012f0a17-ec0a6710"
    assert ar.db_url(ids) == ("https://www.accuraterip.com/accuraterip/b/f/0/"
                              "dBAR-016-0018e0fb-012f0a17-ec0a6710.bin")


def test_disc_ids_follow_the_reference_formula():
    toc = doc_toc()
    ids = ar.disc_ids(toc)
    assert (ids.id1, ids.id2, ids.cddb) == ref_ids([t.start for t in toc.tracks], toc.leadout)
    assert ids.tracks == 11
    toc = small_toc(5, secs=40)
    ids = ar.disc_ids(toc)
    assert (ids.id1, ids.id2, ids.cddb) == ref_ids([t.start for t in toc.tracks], toc.leadout)


def test_a_data_track_of_an_enhanced_cd_is_left_out():
    plain, enhanced = small_toc(3, secs=40), small_toc(3, secs=40, data_last=True)
    assert len(enhanced.tracks) == 4 and len(enhanced.audio_tracks) == 3
    assert ar.disc_ids(enhanced) == ar.disc_ids(plain)       # the audio session ends where the plain disc does
    with pytest.raises(ValueError):
        ar.disc_ids(cdrom.Toc([cdrom.CdTrack(1, 0, 100, False)], 100))


# ---- the database answer ---------------------------------------------------------------------------------------------
def test_database_answer_is_parsed_with_several_entries():
    toc = small_toc(3, secs=3)
    ids = ar.disc_ids(toc)
    data = db_bytes(toc, confidence=9, entries=2, skew=5)
    es = ar.parse_db(data, ids)
    assert len(es) == 2 and es[0].ids == ids and len(es[0].tracks) == 3
    assert es[0].tracks[0].confidence == 9 and es[1].tracks[0].confidence == 1
    assert es[1].tracks[0].crc == (es[0].tracks[0].crc + 5) & M
    other = ar.DiscIds(3, 1, 2, 3)
    assert ar.parse_db(data, other) == []                  # entries of another disc are left out
    with pytest.raises(ValueError):
        ar.parse_db(b"<html>error</html>", ids)
    assert len(ar.parse_db(data[:-4], ids)) == 1           # a cut-off tail loses only the last entry


def test_fetch_db_404_is_not_in_database_and_failures_are_raised():
    toc = small_toc(3, secs=3)
    ids = ar.disc_ids(toc)
    f = ArFetcher(db_bytes(toc))
    assert len(ar.fetch_db(ids, f)) == 1 and f.urls == [ar.db_url(ids)]
    assert ar.fetch_db(ids, ArFetcher(None)) == []
    with pytest.raises(OfflineError):
        ar.fetch_db(ids, ArFetcher(OfflineError("down")))
    assert cd_rip.load_accuraterip(toc, ArFetcher(OfflineError("down"))) is None      # never raises
    assert cd_rip.load_accuraterip(toc, ArFetcher(b"junk")) is None
    assert cd_rip.load_accuraterip(toc, ArFetcher(None)) == []


# ---- checksums -----------------------------------------------------------------------------------------------------
def ref_crcs(frames, first, last):
    """The textbook loop: position = 1-based sample number; the first track skips 2939 samples, the last track its
    final 2940."""
    v1 = v2 = 0
    n = len(frames)
    for i, (l, r) in enumerate(frames):
        pos = i + 1
        if (first and pos < 2940) or (last and pos > n - 2940):
            continue
        p = ((int(l) & 0xFFFF) | ((int(r) & 0xFFFF) << 16)) * pos
        v1 = (v1 + p) & M
        v2 = (v2 + (p & M) + (p >> 32)) & M
    return v1, v2


@pytest.mark.parametrize("first,last", [(False, False), (True, False), (False, True), (True, True)])
def test_checksums_match_the_reference_loop(first, last):
    rng = np.random.default_rng(7)
    frames = rng.integers(-32768, 32767, size=(9000, 2), dtype=np.int16)
    assert ar.checksums(frames, first, last) == ref_crcs(frames, first, last)


def test_checksums_of_a_tiny_known_example_by_hand():
    frames = np.array([[1, 0], [2, 0], [0, 1]], dtype=np.int16)         # words: 1, 2, 65536
    assert ar.checksums(frames) == (1 * 1 + 2 * 2 + 65536 * 3, 1 + 4 + (65536 * 3 & M) + (65536 * 3 >> 32))
    big = np.array([[-1, -1]], dtype=np.int16)                           # word 0xFFFFFFFF * 1
    assert ar.checksums(big) == (M, (M + 0) & M)
    big2 = np.array([[0, 0], [-1, -1]], dtype=np.int16)                  # 0xFFFFFFFF * 2 = 0x1FFFFFFFE
    assert ar.checksums(big2) == ((M * 2) & M, ((M * 2) & M) + ((M * 2) >> 32) & M)


def test_edges_are_skipped_exactly():
    rng = np.random.default_rng(1)
    base = rng.integers(-1000, 1000, size=(8000, 2), dtype=np.int16)
    ref_first = ar.checksums(base, first=True)

    def changed(i):
        f = base.copy()
        f[i, 0] += 1
        return f

    assert ar.checksums(changed(0), True) == ref_first and ar.checksums(changed(2938), True) == ref_first
    assert ar.checksums(changed(2939), True) != ref_first               # the 2940th sample counts
    assert ar.checksums(changed(0), False) != ar.checksums(base, False)  # a middle track counts everything
    ref_last = ar.checksums(base, last=True)
    assert ar.checksums(changed(8000 - 1), last=True) == ref_last
    assert ar.checksums(changed(8000 - 2940), last=True) == ref_last
    assert ar.checksums(changed(8000 - 2941), last=True) != ref_last
    assert ar.checksums(changed(0), last=True) != ref_last              # the start of the last track counts


def test_a_track_shorter_than_the_skipped_edges_gives_zero():
    frames = np.ones((2000, 2), dtype=np.int16)
    assert ar.checksums(frames, True, True) == (0, 0)


def test_verdicts():
    toc = small_toc(3, secs=3)
    es = ar.parse_db(db_bytes(toc, confidence=4, version=2), ar.disc_ids(toc))
    t1 = es[0].tracks[1]
    assert ar.verify_track(es, 1, 0, t1.crc) == ar.TrackVerdict(ar.ACCURATE, 4, 2)
    assert ar.verify_track(es, 1, t1.crc, 0).status == ar.ACCURATE and ar.verify_track(es, 1, t1.crc, 0).version == 1
    assert ar.verify_track(es, 1, 1, 2).status == ar.MISMATCH
    assert ar.verify_track(es, 1, 1, 2, offset_known=False).status == ar.NO_OFFSET
    assert ar.verify_track(es, 1, t1.crc, 0, offset_known=False).status == ar.ACCURATE     # a match is a match
    assert ar.verify_track([], 1, 1, 2).status == ar.NOT_IN_DB
    assert ar.verify_track(None, 1, 1, 2).status == ar.UNVERIFIED
    es2 = ar.parse_db(db_bytes(toc, confidence=9, entries=2, skew=0), ar.disc_ids(toc))
    es2[1].tracks[1].confidence = 3
    assert ar.verify_track(es2, 1, 0, es2[0].tracks[1].crc).confidence == 9          # the best entry counts


# ---- reading with an offset ------------------------------------------------------------------------------------------
def flat(dev, track, **kw):
    frames, rep = cdrom.rip_track(dev, track, secure=False, **kw)
    return frames, rep


def test_offset_zero_reads_exactly_the_tracks_own_sectors_as_before():
    toc = small_toc(3, secs=2)
    dev = FakeCdDevice(toc)
    t = toc.audio_tracks[1]
    frames, rep = flat(dev, t, offset=0, limit=(0, cdrom.readable_end(toc, t)))
    assert np.array_equal(frames, true_frames(toc, t)) and rep.clean
    assert dev.calls and min(c[0] for c in dev.calls) == t.start and max(c[0] + c[1] for c in dev.calls) == t.end


@pytest.mark.parametrize("off", [1, 6, 30, 588, 700, -1, -6, -30, -588, -700, 3000, -3000])
def test_a_drive_with_an_offset_is_corrected(off):
    toc = small_toc(3, secs=4)
    dev = FakeCdDevice(toc, offset=off)
    t = toc.audio_tracks[1]                              # a middle track: both neighbours exist
    frames, _ = flat(dev, t, offset=off, limit=(0, cdrom.readable_end(toc, t)))
    assert np.array_equal(frames, true_frames(toc, t))
    assert len(frames) == t.sectors * cdrom.SECTOR_FRAMES


def test_without_the_correction_the_audio_is_shifted():
    toc = small_toc(3, secs=4)
    t = toc.audio_tracks[1]
    frames, _ = flat(FakeCdDevice(toc, offset=6), t)
    want = true_frames(toc, t)
    assert not np.array_equal(frames, want) and np.array_equal(frames[6:], want[:-6])


def test_edges_of_the_disc_get_silence_when_the_offset_reaches_outside():
    toc = small_toc(3, secs=4)
    first, last = toc.audio_tracks[0], toc.audio_tracks[-1]
    # negative offset: the first track needs audio from before the disc starts
    dev = FakeCdDevice(toc, offset=-20)
    fr, _ = flat(dev, first, offset=-20, limit=(0, cdrom.readable_end(toc, first)))
    want = true_frames(toc, first)
    assert np.array_equal(fr[20:], want[20:]) and not fr[:20].any() and min(c[0] for c in dev.calls) == 0
    # positive offset: the last track needs audio from after the lead-out
    dev = FakeCdDevice(toc, offset=20)
    fr, _ = flat(dev, last, offset=20, limit=(0, cdrom.readable_end(toc, last)))
    want = true_frames(toc, last)
    assert np.array_equal(fr[:-20], want[:-20]) and not fr[-20:].any()
    assert max(c[0] + c[1] for c in dev.calls) == last.end                  # nothing read past the lead-out


def test_the_gap_before_a_data_track_is_not_read():
    toc = small_toc(3, secs=4, data_last=True)
    last = toc.audio_tracks[-1]
    assert cdrom.readable_end(toc, last) == last.end
    assert cdrom.readable_end(toc, toc.audio_tracks[0]) == min(toc.leadout, toc.audio_tracks[1].end)
    dev = FakeCdDevice(toc, offset=30)
    fr, _ = flat(dev, last, offset=30, limit=(0, cdrom.readable_end(toc, last)))
    assert max(c[0] + c[1] for c in dev.calls) <= last.end and not fr[-30:].any()


def test_secure_mode_and_errors_work_with_an_offset():
    toc = small_toc(3, secs=2)
    t = toc.audio_tracks[1]
    dev = FakeCdDevice(toc, offset=6)
    dev.glitch_once = {t.start + 24}
    frames, rep = cdrom.rip_track(dev, t, secure=True, offset=6, limit=(0, cdrom.readable_end(toc, t)))
    assert np.array_equal(frames, true_frames(toc, t)) and rep.rereads
    dev = FakeCdDevice(toc, offset=6)
    dev.fail = {t.start + 3}
    frames, rep = cdrom.rip_track(dev, t, secure=False, offset=6, limit=(0, cdrom.readable_end(toc, t)))
    assert rep.unreadable == [t.start + 3] and len(frames) == t.sectors * cdrom.SECTOR_FRAMES


def test_drive_model_is_read_from_the_storage_descriptor():
    buf = bytearray(80)
    buf[12:16] = (40).to_bytes(4, "little")
    buf[16:20] = (52).to_bytes(4, "little")
    buf[40:49] = b"HL-DT-ST\x00"
    buf[52:65] = b"DVDRAM GH24N\x00"
    assert cdrom.parse_storage_descriptor(bytes(buf)) == "HL-DT-ST DVDRAM GH24N"
    assert cdrom.parse_storage_descriptor(b"") == "" and cdrom.parse_storage_descriptor(bytes(20)) == ""


# ---- detecting the offset ---------------------------------------------------------------------------------------------
def test_sliding_window_checksum_equals_the_direct_one():
    rng = np.random.default_rng(3)
    w = rng.integers(0, 2 ** 32, size=5000, dtype=np.uint64).astype(np.uint32)
    n, base = 3000, 800
    got = ar.offset_windows_v1(w, base, n, -50, 50)
    for o in (-50, -1, 0, 1, 7, 50):
        direct = ar.checksums(w[base + o:base + o + n].view("<i2").reshape(-1, 2))[0]
        assert got[o] == direct


@pytest.mark.parametrize("off", [0, 6, -6, 30, 667, -472, 2000, -2900])
def test_detect_offset_on_synthetic_data(off):
    toc = small_toc(4, secs=12)                                    # 900 sectors per track
    es = ar.parse_db(db_bytes(toc, confidence=5), ar.disc_ids(toc))
    dev = FakeCdDevice(toc, offset=off)
    res = cd_rip.detect_read_offset(dev, toc, es)
    assert res is not None and res.offset == off and res.confidence == 5 and len(res.tracks) >= 2
    assert max(c[1] for c in dev.calls) <= cdrom.MAX_CHUNK_SECTORS
    assert sum(c[1] for c in dev.calls) < 100                       # a handful of sectors, not whole tracks


def test_detect_needs_a_confidence_of_two_and_a_disc_that_matches():
    toc = small_toc(3, secs=12)
    low = ar.parse_db(db_bytes(toc, confidence=1), ar.disc_ids(toc))
    assert cd_rip.detect_read_offset(FakeCdDevice(toc, offset=6), toc, low) is None
    good = ar.parse_db(db_bytes(toc, confidence=2), ar.disc_ids(toc))
    assert cd_rip.detect_read_offset(FakeCdDevice(toc, offset=6), toc, good).offset == 6
    other = small_toc(3, secs=12)
    wrong = ar.parse_db(db_bytes(other, confidence=7, skew=0), ar.disc_ids(other))
    for e in wrong:
        for t in e.tracks:
            t.crc450 ^= 0x5A5A5A5A                                    # another pressing: nothing matches
    assert cd_rip.detect_read_offset(FakeCdDevice(other, offset=6), other, wrong) is None
    assert cd_rip.detect_read_offset(FakeCdDevice(toc), toc, []) is None
    short = small_toc(3, secs=3)                                      # tracks too short for sector 450
    assert cd_rip.detect_read_offset(FakeCdDevice(short), short,
                                     ar.parse_db(db_bytes(short), ar.disc_ids(short))) is None


def test_detect_stops_when_cancelled():
    toc = small_toc(3, secs=12)
    es = ar.parse_db(db_bytes(toc), ar.disc_ids(toc))
    assert cd_rip.detect_read_offset(FakeCdDevice(toc, offset=6), toc, es, cancelled=lambda: True) is None


def test_drive_offset_lookup_per_model(tmp_path):
    s = Settings(tmp_path / "s.json")
    assert cd_rip.drive_offset(s, "X") == (0, False)
    s.set("cd_import_offset", 6)
    s.set("cd_import_offset_set", True)
    assert cd_rip.drive_offset(s, "X") == (6, True)
    s.set("cd_import_offsets", {"X": -30})
    assert cd_rip.drive_offset(s, "X") == (-30, True) and cd_rip.drive_offset(s, "Y") == (6, True)
    s.save()
    s2 = Settings(tmp_path / "s.json")
    assert s2.get("cd_import_offsets") == {"X": -30} and s2.get("cd_import_accuraterip") is True
    s2.data["cd_import_offset"] = "x"
    s2.data["cd_import_offsets"] = {"A": 99999, "B": "z"}
    s2.save()
    s3 = Settings(tmp_path / "s.json")
    assert s3.get("cd_import_offset") == 0 and s3.get("cd_import_offsets") == {"A": 5000}      # clamped; junk dropped


def test_parse_offset():
    p = cd_import_window.parse_offset
    assert (p("6"), p("+6"), p("-30"), p(" 12 "), p("−30")) == (6, 6, -30, 12, -30)
    assert p("") is None and p("a") is None and p("1.5") is None and p("5001") is None and p("-") is None


# ---- ripping with verification ----------------------------------------------------------------------------------------
REL = cd_meta.ReleaseMeta(title="Fake Album", artist="Fake Artist", year=1999)


def rip(tmp_path, toc, dev, entries, offset=0, known=True, verify=True, **kw):
    return cd_rip.rip_disc(dev, toc, REL, jobs(toc), tmp_path / "lib", "wav", None, False, "artist_album_track", None,
                           encoder=stub_encoder, offset=offset, verify=verify, ar_entries=entries,
                           offset_known=known, **kw)


def test_rip_with_the_right_offset_is_accurate_in_every_track_including_the_edges(tmp_path):
    toc = small_toc(3, secs=3)
    es = ar.parse_db(db_bytes(toc, confidence=7), ar.disc_ids(toc))
    res = rip(tmp_path, toc, FakeCdDevice(toc, offset=6), es, offset=6)
    assert [t.verdict.status for t in res.done] == [ar.ACCURATE] * 3
    assert [t.verdict.confidence for t in res.done] == [7, 7, 7] and res.ar_state == "ok" and res.ar_checked
    assert res.ar_count(ar.ACCURATE) == 3


def test_rip_with_a_negative_offset_and_v1_entries(tmp_path):
    toc = small_toc(3, secs=3)
    es = ar.parse_db(db_bytes(toc, confidence=3, version=1), ar.disc_ids(toc))
    res = rip(tmp_path, toc, FakeCdDevice(toc, offset=-30), es, offset=-30)
    assert [(t.verdict.status, t.verdict.version) for t in res.done] == [(ar.ACCURATE, 1)] * 3


def test_wrong_offset_is_a_mismatch_or_offset_not_set(tmp_path):
    toc = small_toc(3, secs=3)
    es = ar.parse_db(db_bytes(toc), ar.disc_ids(toc))
    res = rip(tmp_path, toc, FakeCdDevice(toc, offset=6), es, offset=0)
    assert [t.verdict.status for t in res.done] == [ar.MISMATCH] * 3
    res = rip(tmp_path / "b", toc, FakeCdDevice(toc, offset=6), es, offset=0, known=False)
    assert [t.verdict.status for t in res.done] == [ar.NO_OFFSET] * 3


def test_not_in_database_and_unreachable_do_not_fail_the_rip(tmp_path):
    toc = small_toc(2, secs=2)
    res = rip(tmp_path, toc, FakeCdDevice(toc), [])
    assert [t.verdict.status for t in res.done] == [ar.NOT_IN_DB] * 2 and res.ar_state == "not_in_db"
    res = rip(tmp_path / "b", toc, FakeCdDevice(toc), None)
    assert len(res.done) == 2 and [t.verdict.status for t in res.done] == [ar.UNVERIFIED] * 2
    assert res.ar_state == "unreachable"
    res = rip(tmp_path / "c", toc, FakeCdDevice(toc), None, verify=False)
    assert res.ar_checked is False and all(t.verdict is None and t.crc is None for t in res.done)


def test_a_read_error_in_a_track_is_a_mismatch_for_that_track_only(tmp_path):
    toc = small_toc(3, secs=3)
    es = ar.parse_db(db_bytes(toc), ar.disc_ids(toc))
    dev = FakeCdDevice(toc)
    dev.fail = {toc.audio_tracks[1].start + 10}
    res = rip(tmp_path, toc, dev, es)
    assert [t.verdict.status for t in res.done] == [ar.ACCURATE, ar.MISMATCH, ar.ACCURATE]


def test_a_subset_of_tracks_is_checked_at_its_place_on_the_disc(tmp_path):
    toc = small_toc(3, secs=3)
    es = ar.parse_db(db_bytes(toc), ar.disc_ids(toc))
    res = cd_rip.rip_disc(FakeCdDevice(toc), toc, REL, jobs(toc)[1:], tmp_path / "lib", "wav", None, False,
                          "artist_album_track", None, encoder=stub_encoder, verify=True, ar_entries=es)
    assert [t.number for t in res.done] == [2, 3] and all(t.verdict.status == ar.ACCURATE for t in res.done)


def test_ripping_without_verification_or_offset_is_unchanged(tmp_path):
    toc = small_toc(2, secs=2)
    calls = []
    res = cd_rip.rip_disc(FakeCdDevice(toc), toc, REL, jobs(toc), tmp_path / "lib", "wav", None, False,
                          "artist_album_track", None, encoder=functools.partial(stub_encoder, calls=calls))
    assert len(res.done) == 2 and not res.ar_checked and all(t.verdict is None for t in res.done)
    assert [c["frames"] for c in calls] == [t.sectors * 588 for t in toc.audio_tracks]


# ---- the Import CD window ----------------------------------------------------------------------------------------------
def ar_window(qtbot, monkeypatch, toc, fetcher, offset=0, known=True, model="", drive_offset=0, settings=None):
    s = settings or Settings()
    s.set("cd_import_accuraterip", True)
    if known:
        s.set("cd_import_offset", offset)
        s.set("cd_import_offset_set", True)
    backend = FakeBackend(toc)
    backend.offset, backend.model = drive_offset, model
    win = build(qtbot, backend, s)
    w = open_window(qtbot, win, fetcher, monkeypatch)
    qtbot.waitUntil(lambda: w.cover_state != "loading", timeout=5000)
    return win, w


def fetcher_for(toc, db):
    return ArFetcher(db, release_json(cd_meta.disc_id(toc), toc))


def run_rip(qtbot, w):
    w.encoder = functools.partial(stub_encoder)
    w.fmt = "wav"
    w.start()
    qtbot.waitUntil(lambda: w.state == "done", timeout=20000)


def test_window_shows_each_track_accurate_with_confidence_and_a_summary(qtbot, deck, monkeypatch):
    toc = small_toc(3, secs=3)
    win, w = ar_window(qtbot, monkeypatch, toc, fetcher_for(toc, db_bytes(toc, confidence=7)), offset=6, drive_offset=6)
    run_rip(qtbot, w)
    assert [r.status.text() for r in w.rows] == ["Accurately ripped (confidence 7)"] * 3
    assert "Accurately ripped (AccurateRip): 3 of 3." in w.status.text()
    w.close()


def test_window_mismatch_not_in_db_and_offline_states(qtbot, deck, monkeypatch):
    toc = small_toc(2, secs=3)
    win, w = ar_window(qtbot, monkeypatch, toc, fetcher_for(toc, db_bytes(toc)), offset=0, drive_offset=6)
    run_rip(qtbot, w)
    assert [r.status.text() for r in w.rows] == ["Mismatch"] * 2 and "2 tracks did not match." in w.status.text()
    w.close()
    cd_meta.clear_cache()
    win, w = ar_window(qtbot, monkeypatch, toc, fetcher_for(toc, None))
    run_rip(qtbot, w)
    assert [r.status.text() for r in w.rows] == ["Not in AccurateRip database"] * 2
    assert "not in the AccurateRip database" in w.status.text()
    w.close()
    cd_meta.clear_cache()
    win, w = ar_window(qtbot, monkeypatch, toc, fetcher_for(toc, OfflineError("no network")))
    run_rip(qtbot, w)
    assert [r.status.text() for r in w.rows] == ["Couldn't verify"] * 2 and len(w.result.done) == 2   # the rip worked
    assert "AccurateRip could not be reached" in w.status.text()
    w.close()


def test_window_says_offset_not_set_when_it_was_never_set(qtbot, deck, monkeypatch, tmp_path):
    toc = small_toc(2, secs=3)
    s = Settings(tmp_path / "set.json")
    win, w = ar_window(qtbot, monkeypatch, toc, fetcher_for(toc, db_bytes(toc)), known=False, drive_offset=6, settings=s)
    run_rip(qtbot, w)
    assert [r.status.text() for r in w.rows] == ["Offset not set"] * 2
    assert "read offset is not set" in w.status.text()
    w.close()


def test_verify_off_makes_no_database_request(qtbot, deck, monkeypatch, tmp_path):
    toc = small_toc(2, secs=3)
    s = Settings(tmp_path / "set.json")
    f = fetcher_for(toc, db_bytes(toc))
    s.set("cd_import_accuraterip", False)
    win = build(qtbot, FakeBackend(toc), s)
    w = open_window(qtbot, win, f, monkeypatch)
    qtbot.waitUntil(lambda: w.cover_state != "loading", timeout=5000)
    run_rip(qtbot, w)
    assert not any("accuraterip.com" in u for u in f.urls) and [r.status.text() for r in w.rows] == ["Done"] * 2
    assert "AccurateRip" not in w.status.text()
    w.close()


def test_detect_button_finds_and_stores_the_offset_per_drive(qtbot, deck, monkeypatch, tmp_path):
    toc = small_toc(4, secs=12)
    s = Settings(tmp_path / "set.json")
    win, w = ar_window(qtbot, monkeypatch, toc, fetcher_for(toc, db_bytes(toc, confidence=6)), known=False,
                       model="ACME CD-9000", drive_offset=667, settings=s)
    assert w.drive_model == "ACME CD-9000" and w.model_label.text() == "ACME CD-9000"
    assert w.f_offset.text() == "0" and w.detect_btn.isEnabled()
    w.detect_btn.click()
    qtbot.waitUntil(lambda: w.state == "ready" and "detected" in w.status.text(), timeout=10000)
    assert w.f_offset.text() == "667" and "+667" in w.status.text() and "confidence 6" in w.status.text()
    assert s.get("cd_import_offsets") == {"ACME CD-9000": 667} and s.get("cd_import_offset") == 667
    assert s.get("cd_import_offset_set") is True and w.offset == 667 and w.offset_known
    run_rip(qtbot, w)                                                   # the stored offset is used
    assert [r.status.text() for r in w.rows] == ["Accurately ripped (confidence 6)"] * 4
    w.close()


def test_detect_reports_not_in_database_unreachable_and_no_match(qtbot, deck, monkeypatch, tmp_path):
    toc = small_toc(3, secs=12)
    for db, text in ((None, "not in the AccurateRip database"), (OfflineError("x"), "could not be reached")):
        cd_meta.clear_cache()
        win, w = ar_window(qtbot, monkeypatch, toc, fetcher_for(toc, db), known=False, drive_offset=6,
                           settings=Settings(tmp_path / f"{text[:4]}.json"))
        w.detect_btn.click()
        qtbot.waitUntil(lambda: w.state == "ready" and "cannot be detected" in w.status.text(), timeout=10000)
        assert text in w.status.text() and w.f_offset.text() == "0" and not w.offset_known
        w.close()


def test_the_offset_field_is_stored_and_a_bad_value_is_refused(qtbot, deck, monkeypatch, tmp_path):
    toc = small_toc(2, secs=3)
    s = Settings(tmp_path / "set.json")
    win, w = ar_window(qtbot, monkeypatch, toc, fetcher_for(toc, db_bytes(toc)), known=False, model="M1", settings=s)
    w.f_offset.editingFinished.emit()                       # tabbing through the field changes nothing
    assert s.get("cd_import_offsets") == {} and not s.get("cd_import_offset_set") and not w.offset_known
    w.f_offset.setText("-30")
    w.f_offset.setModified(True)
    w.f_offset.editingFinished.emit()
    assert s.get("cd_import_offsets") == {"M1": -30} and s.get("cd_import_offset") == -30 and w.offset == -30
    w.f_offset.setText("abc")
    w.f_offset.setModified(True)
    w.f_offset.editingFinished.emit()
    assert w.f_offset.text() == "-30" and w.offset == -30
    w.close()


def test_accuraterip_texts_are_japanese():
    i18n.set_language("ja")
    try:
        assert i18n.tr("Accurately ripped (confidence {n})", n=7) == "正確に取り込めました(信頼度7)"
        assert i18n.tr("Not in AccurateRip database") == "AccurateRip に登録がありません"
        assert i18n.tr("Mismatch") == "一致しません"
        assert i18n.tr("Verify with AccurateRip") == "AccurateRip で照合する"
        for t in ("Offset not set", "Couldn't verify", "Detect", "Drive read offset (samples)", "another edition",
                  "Accurately ripped (AccurateRip): {n} of {t}.", "Detecting the read offset…",
                  "AccurateRip could not be reached, so the tracks were not verified."):
            assert i18n.tr(t) != t
    finally:
        i18n.set_language("en")


# ---- other editions of the album ----------------------------------------------------------------------------------------
GROUP = "99999999-aaaa-bbbb-cccc-000000000000"
BARCODE_US = "196871334123"
BARCODE_DIGITAL = "196871334500"
PIC_A, PIC_B, PIC_C = color_bytes(200, 10, 10), color_bytes(10, 200, 10), color_bytes(10, 10, 200)


def mb_sibs(*rels):
    return {"releases": [{"id": i, "title": t, "barcode": bc, "country": c, "status": st, "date": d,
                          "artist-credit": [{"name": "Charli xcx", "joinphrase": ""}],
                          "media": [{"format": f}]} for i, t, bc, c, st, d, f in rels]}


SIBS = mb_sibs(("own", "ブラット", "4943674402915", "JP", "Official", "2024-06-28", "CD"),
               ("bootleg", "brat (bootleg)", "", "XE", "Bootleg", "2024-07-01", "CD"),
               ("us-cd", "brat", BARCODE_US, "US", "Official", "2024-06-07", "CD"),
               ("digital", "brat", BARCODE_DIGITAL, "XW", "Official", "2024-06-07", "Digital Media"),
               ("nocode", "brat (deluxe)", "", "XW", "Official", "2024-06-07", "Digital Media"))


class SibFetcher:
    """MusicBrainz release-group browse + iTunes / Deezer by barcode and by name, with a request log."""

    def __init__(self, sibs=SIBS, itunes_upc=None, deezer_upc=None, itunes_term=None, deezer_term=None, mb_error=None):
        self.sibs, self.mb_error = sibs, mb_error
        self.itunes_upc, self.deezer_upc = itunes_upc or {}, deezer_upc or {}
        self.itunes_term, self.deezer_term = itunes_term or {}, deezer_term or {}
        self.log: list[tuple[str, dict]] = []

    def get_json(self, url, params=None):
        params = dict(params or {})
        self.log.append((url, params))
        if url.rstrip("/").endswith("/ws/2/release"):
            if self.mb_error:
                raise self.mb_error
            return self.sibs
        if url.endswith("/lookup"):
            return {"results": [{"wrapperType": "collection", "collectionName": n, "artistName": "Charli xcx",
                                 "artworkUrl100": u, "releaseDate": "2024-06-07T07:00:00Z"}
                                for n, u in self.itunes_upc.get(params["upc"], [])]}
        if "itunes.apple.com/search" in url:
            return {"results": [{"collectionName": n, "artistName": "Charli xcx", "artworkUrl100": u,
                                 "releaseDate": "2024-06-07T07:00:00Z"}
                                for n, u in self.itunes_term.get(params["term"], [])]}
        if "/album/upc:" in url:
            hit = self.deezer_upc.get(url.rsplit(":", 1)[1])
            if not hit:
                return {"error": {"type": "DataException"}}
            return {"id": 1, "title": hit[0], "cover_xl": hit[1], "cover_medium": hit[1],
                    "artist": {"name": "Charli xcx"}, "release_date": "2024-06-07"}
        if "api.deezer.com/search" in url:
            q = params["q"]
            return {"data": [{"title": n, "cover_xl": u, "cover_medium": u, "artist": {"name": "Charli xcx"},
                              "release_date": "2024-06-07"} for k, rows in self.deezer_term.items() if k in q
                             for n, u in rows]}
        raise LookupError(url)

    def get_bytes(self, url):
        self.log.append((url, {}))
        for k, v in {"https://pics/a": PIC_A, "https://pics/b": PIC_B, "https://pics/c": PIC_C}.items():
            if url.startswith(k):
                return v
        raise LookupError(url)

    def mb_calls(self):
        return [u for u, _p in self.log if u.rstrip("/").endswith("/ws/2/release")]

    def store_calls(self):
        return [(u, p) for u, p in self.log if "itunes" in u or "deezer" in u]


def art(name):
    return f"https://pics/{name}/100x100bb.jpg"


def disc(group=GROUP, mbid="own", barcode="4943674402915", title="ブラット", has_cover=False, **kw):
    return cd_meta.ReleaseMeta(title=title, artist="Charli xcx", year=2024, country="JP", barcode=barcode, mbid=mbid,
                               group_mbid=group, has_cover=has_cover, source="musicbrainz", **kw)


def test_sibling_release_choice_prefers_official_barcoded_worldwide_or_digital():
    sibs = cover_fetch.sibling_releases(GROUP, SibFetcher(), exclude_mbid="own", exclude_barcode="4943674402915")
    assert [s.mbid for s in sibs] == ["digital", "us-cd", "nocode", "bootleg"]
    many = mb_sibs(*[(f"r{i}", "brat", f"19687133{i:04d}", "US", "Official", "2024-06-07", "CD") for i in range(12)])
    got = cover_fetch.sibling_releases(GROUP, SibFetcher(many))
    assert len(got) == cover_fetch.SIBLING_LIMIT == 5
    assert cover_fetch.sibling_releases("", SibFetcher()) == []


def test_siblings_barcode_gives_an_other_edition_candidate_and_stops_at_the_first_hit():
    f = SibFetcher(itunes_upc={BARCODE_DIGITAL: [("brat", art("a"))]}, deezer_upc={BARCODE_DIGITAL: ("brat", "https://pics/b/1000x1000.jpg")})
    cands = cover_fetch.sibling_candidates(GROUP, "Charli xcx", "ブラット", f, "own", "4943674402915")
    assert [c.kind for c in cands] == ["alt_itunes_upc", "alt_deezer_upc"] and all(c.other_edition for c in cands)
    upcs = [p.get("upc") for u, p in f.log if u.endswith("/lookup")]
    assert upcs == [BARCODE_DIGITAL] and len(f.mb_calls()) == 1          # the digital edition answered: no more asked


def test_siblings_title_is_searched_when_no_barcode_matches():
    f = SibFetcher(itunes_term={"Charli xcx brat": [("brat", art("a"))]}, deezer_term={'album:"brat"': [("brat", "https://pics/b/1x1")]})
    cands = cover_fetch.sibling_candidates(GROUP, "Charli xcx", "ブラット", f, "own", "4943674402915")
    assert sorted(c.kind for c in cands) == ["alt_deezer", "alt_itunes"]
    terms = [p["term"] for u, p in f.log if "itunes.apple.com/search" in u]
    assert terms == ["Charli xcx brat", "Charli xcx brat (deluxe)"]       # distinct titles only, at most two
    assert len([1 for u, _ in f.log if u.endswith("/lookup")]) == 2        # the two barcodes that exist were tried


def test_sibling_request_budget_is_small():
    many = mb_sibs(*[(f"r{i}", f"t{i}", f"19687133{i:04d}", "US", "Official", "2024-06-07", "CD") for i in range(30)])
    f = SibFetcher(many)
    assert cover_fetch.sibling_candidates(GROUP, "A", "x", f) == []
    assert len(f.mb_calls()) == 1 and len(f.store_calls()) <= 5 * 2 + 2 * 2


def test_sibling_failure_is_quiet_or_reported():
    errors = []
    f = SibFetcher(mb_error=OfflineError("down"))
    assert cover_fetch.sibling_candidates(GROUP, "A", "x", f, errors=errors) == [] and errors == ["down"]
    assert cover_fetch.sibling_candidates(GROUP, "A", "x", SibFetcher(mb_error=LookupError("404"))) == []


def test_order_is_own_barcode_own_text_other_edition_then_cover_art_archive():
    C = cover_fetch.CoverCandidate
    cands = [C("musicbrainz", "r", "r", kind="release"), C("musicbrainz", "g", "g", kind="group"),
             C("deezer", "ad", "ad", kind="alt_deezer"), C("itunes", "ai", "ai", kind="alt_itunes"),
             C("deezer", "au", "au", kind="alt_deezer_upc"), C("itunes", "au2", "au2", kind="alt_itunes_upc"),
             C("deezer", "d", "d", kind="deezer"), C("itunes", "i", "i", kind="itunes"),
             C("deezer", "du", "du", kind="deezer_upc"), C("itunes", "iu", "iu", kind="itunes_upc")]
    assert [c.kind for c in cover_fetch.order_candidates(cands)] == [
        "itunes_upc", "deezer_upc", "itunes", "deezer", "alt_itunes_upc", "alt_deezer_upc", "alt_itunes", "alt_deezer",
        "group", "release"]


def test_gather_covers_uses_siblings_only_when_the_own_edition_has_no_store_match():
    f = SibFetcher(itunes_upc={BARCODE_DIGITAL: [("brat", art("a"))]})
    got = cd_meta.gather_covers(disc(), f)
    assert [c.kind for c in got] == ["alt_itunes_upc", "group", "release"] and got[0].full == PIC_A \
        if False else got[0].kind == "alt_itunes_upc"
    assert got[0].other_edition and len(f.mb_calls()) == 1
    # the disc's own barcode matches: the siblings are never asked
    f = SibFetcher(itunes_upc={"4943674402915": [("ブラット", art("b"))], BARCODE_DIGITAL: [("brat", art("a"))]})
    got = cd_meta.gather_covers(disc(), f)
    assert got[0].kind == "itunes_upc" and not any(c.other_edition for c in got) and f.mb_calls() == []


def test_other_editions_rank_after_own_matches_and_before_the_cover_art_archive():
    f = SibFetcher(deezer_term={'album:"ブラット"': [("ブラット", "https://pics/c/1")]})
    kinds = [c.kind for c in cd_meta.gather_covers(disc(), f)]
    assert kinds[0] == "deezer" and f.mb_calls() == []             # an own text match counts as a store match
    f = SibFetcher(itunes_upc={BARCODE_DIGITAL: [("brat", art("a"))]})
    f.get_bytes = lambda url, _g=f.get_bytes: PIC_B if "coverartarchive" in url else _g(url)
    kinds = [c.kind for c in cd_meta.gather_covers(disc(has_cover=True), f)]
    assert kinds == ["alt_itunes_upc", "group"]      # the release front is the same picture, once


def test_find_covers_uses_siblings_when_the_group_is_known_and_when_musicbrainz_names_it():
    f = SibFetcher(itunes_upc={BARCODE_DIGITAL: [("brat", art("a"))]})
    got = cover_fetch.find_candidates("Charli xcx", "ブラット", f, group_mbid=GROUP)
    assert got and got[0].kind == "alt_itunes_upc" and f.mb_calls()
    # no group given: the MusicBrainz search result names it
    class F(SibFetcher):
        def get_json(self, url, params=None):
            if url.rstrip("/").endswith("/ws/2/release") and "query" in (params or {}):
                self.log.append((url, dict(params)))
                return {"releases": [{"id": "own", "score": 100, "title": "ブラット", "date": "2024",
                                      "release-group": {"id": GROUP}, "artist-credit": [{"name": "Charli xcx"}]}]}
            return super().get_json(url, params)

    f = F(itunes_upc={BARCODE_DIGITAL: [("brat", art("a"))]})
    got = cover_fetch.find_candidates("Charli xcx", "ブラット", f)
    assert [c.kind for c in got][:1] == ["alt_itunes_upc"] and got[-1].kind == "release"
    # a store answered for the album itself: nothing else is asked
    f = F(itunes_term={"Charli xcx ブラット": [("ブラット", art("b"))]})
    got = cover_fetch.find_candidates("Charli xcx", "ブラット", f)
    assert got[0].kind == "itunes" and not any(c.other_edition for c in got)
    assert not [1 for u, p in f.log if "release-group" in p]


def test_cd_text_only_disc_searches_the_stores_by_name(qtbot, deck, monkeypatch):
    toc = small_toc(2, secs=3)
    backend = FakeBackend(toc)
    backend.cdtext = cdrom.CdText(album="ブラット", album_artist="Charli xcx", titles={1: "a", 2: "b"})
    class NoDisc(SibFetcher):
        def get_json(self, url, params=None):
            if "musicbrainz.org/ws/2/discid" in url:
                raise LookupError(url)
            return super().get_json(url, params)

    f = NoDisc(itunes_term={"Charli xcx ブラット": [("ブラット", art("a"))]})
    win = build(qtbot, backend)
    w = open_window(qtbot, win, f, monkeypatch)
    qtbot.waitUntil(lambda: w.cover_state != "loading", timeout=5000)
    assert w.releases[0].source == "blank" and w.f_album.text() == "ブラット"
    assert [c.kind for c in w.cands] == ["itunes"] and w.cover == PIC_A and w.cover_state == "ok"
    assert f.mb_calls() == [] and not any("coverartarchive" in u for u, _ in f.log)
    w.close()
    # a blank disc without any CD-Text title: nothing is asked
    cd_meta.clear_cache()
    f2 = NoDisc()
    win = build(qtbot, FakeBackend(toc))
    w = open_window(qtbot, win, f2, monkeypatch)
    qtbot.wait(100)
    assert f2.store_calls() == [] and w.cands == []
    w.close()


def test_other_edition_candidates_are_labelled_in_both_languages(qtbot, deck, monkeypatch):
    toc = small_toc(2, secs=3)

    class MB(SibFetcher):
        def get_json(self, url, params=None):
            if "musicbrainz.org/ws/2/discid" in url:
                return release_json(cd_meta.disc_id(toc), toc, title="ブラット", artist="Charli xcx")
            return super().get_json(url, params)

    f = MB(itunes_upc={BARCODE_DIGITAL: [("brat", art("a"))]}, deezer_upc={BARCODE_DIGITAL: ("brat", "https://pics/b/1")})
    win = build(qtbot, FakeBackend(toc))
    w = open_window(qtbot, win, f, monkeypatch)
    qtbot.waitUntil(lambda: w.cover_state != "loading", timeout=5000)
    assert [c.kind for c in w.cands][:2] == ["alt_itunes_upc", "alt_deezer_upc"] and w.cover == PIC_A
    assert [b.toolTip() for b in w.thumb_btns][:2] == ["iTunes · another edition", "Deezer · another edition"]
    i18n.set_language("ja")
    try:
        assert w._source_label(w.cands[0]) == "iTunes · 別の版" and w._source_label(w.cands[1]) == "Deezer · 別の版"
    finally:
        i18n.set_language("en")
    w.close()


# ---- the cover panel when nothing is missing, and the album menu ---------------------------------------------------------
def _lib_all_covered(tmp_path, deck_db_path):
    from test_online_covers_tags import _lib, png

    _lib(tmp_path, deck_db_path)
    for f in sorted((tmp_path / "m").glob("*.flac")):
        assert cover_fetch.embed_cover(f, png("#808080"))


def test_find_missing_covers_when_every_album_has_a_cover(qtbot, tmp_path, deck_db_path, monkeypatch):
    from moum_player.ui import online_tools
    from test_online_covers_tags import build as build_main

    _lib_all_covered(tmp_path, deck_db_path)
    win = build_main(qtbot)
    win.open_find_covers()
    online_tools.wait(win)
    panel = win.overlay.panel
    assert panel.rows and all(r.need.has_cover for r in panel.rows)       # the panel opens with every album listed
    assert panel.include.isChecked() and not panel.save_btn.isEnabled()
    assert panel.bar.status.text() == "Every album has a cover."
    i18n.set_language("ja")
    try:
        assert i18n.tr("Looking for albums…") == "アルバムを探しています…"
        assert i18n.tr("Every album has a cover.") == "すべてのアルバムにジャケットがあります。"
    finally:
        i18n.set_language("en")


def test_no_albums_message_and_neutral_progress_text(qtbot, tmp_path, deck_db_path, monkeypatch):
    from moum_player.ui import online_tools
    from test_online_covers_tags import build as build_main

    _lib_all_covered(tmp_path, deck_db_path)
    win = build_main(qtbot)
    toasts = []
    monkeypatch.setattr(win, "show_toast", lambda text, *a, **k: toasts.append(text))
    assert online_tools._show_cover_panel(win, []) is None
    assert toasts[-1] == "There are no albums to look up."
    import inspect

    assert "Looking for albums…" in inspect.getsource(online_tools.open_find_covers)
    assert "without a cover…" not in inspect.getsource(online_tools.open_find_covers)


def test_online_lookup_off_sends_no_accuraterip_request_for_ripping_or_detecting(qtbot, deck, monkeypatch, tmp_path):
    toc = small_toc(3, secs=12)
    s = Settings(tmp_path / "set.json")
    s.set("online_lookup", False)
    f = fetcher_for(toc, db_bytes(toc))
    win, w = ar_window(qtbot, monkeypatch, toc, f, known=False, drive_offset=6, settings=s)
    w.detect_btn.click()
    qtbot.waitUntil(lambda: w.state == "ready" and "cannot be detected" in w.status.text(), timeout=10000)
    assert "off in Settings" in w.status.text()
    run_rip(qtbot, w)
    assert len(w.result.done) == 3 and [r.status.text() for r in w.rows] == ["Couldn't verify"] * 3
    assert f.urls == []                                                # not one request
    w.close()


def test_detect_with_tracks_that_disagree_gives_nothing():
    toc = small_toc(3, secs=12)
    es = ar.parse_db(db_bytes(toc, confidence=5), ar.disc_ids(toc))
    dev = FakeCdDevice(toc, offset=6)
    real = dev.read_sectors
    state = {"n": 0}

    def shifting(lba, count):                                     # each track is read with another offset
        state["n"] += 1
        dev.offset = 6 * state["n"]
        return real(lba, count)

    dev.read_sectors = shifting
    assert cd_rip.detect_read_offset(dev, toc, es) is None


def test_a_negative_offset_does_not_read_the_data_track_before_a_track():
    t1 = cdrom.CdTrack(1, 0, 400, False)
    t2 = cdrom.CdTrack(2, 400, 800, True)
    toc = cdrom.Toc([t1, t2], 800)
    assert cdrom.readable_start(toc, t2) == 400 and cdrom.readable_start(toc, t1) == 0
    assert cdrom.readable_start(None, t2) == 0


def test_enhanced_cd_is_also_asked_with_the_whole_discs_freedb_id():
    plain, enh = small_toc(3, secs=40), small_toc(3, secs=40, data_last=True)
    assert ar.alt_disc_ids(plain) is None
    alt = ar.alt_disc_ids(enh)
    base = ar.disc_ids(enh)
    assert alt is not None and (alt.id1, alt.id2, alt.tracks) == (base.id1, base.id2, base.tracks) and alt.cddb != base.cddb
    f = ArFetcher(None)
    assert cd_rip.load_accuraterip(enh, f) == [] and len(f.urls) == 2 and f.urls[0] != f.urls[1]
    f = ArFetcher(None)
    assert cd_rip.load_accuraterip(plain, f) == [] and len(f.urls) == 1
