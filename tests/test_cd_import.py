"""Import CD: the Disc ID, the MusicBrainz answer, the rip into the library folder, and the Import CD window.
A fake drive and a fake fetcher only (no hardware, no network); everything in tmp."""
import functools
import threading
from pathlib import Path

import numpy as np
import pytest
from PySide6.QtWidgets import QApplication

from conftest import register_cjk_fonts
from fake_cd import (DOC_DISC_ID, DOC_TOC, FakeBackend, FakeCdDevice, FakeFetcher, doc_toc, release_json, small_toc,
                     stub_encoder)
from moum_player.audio.engine import PlayerEngine
from moum_player.audio.output import NullOutput
from moum_player.library import cd_meta, cd_rip, cdrom, tag_writer
from moum_player.library.tags import read_file_tags
from moum_player.settings import Settings
from moum_player.ui import cd_import_window, i18n
from moum_player.ui.main_window import MainWindow
from p2_helpers import deck_sources
from synth import make_deck_db, random_tracks

REL = cd_meta.ReleaseMeta(title="Fake Album", artist="Fake Artist", year=1999, genre="Pop", label="Fake Label",
                          catalog_no="CAT-001", tracks=[cd_meta.TrackMeta(i) for i in (1, 2, 3)])


@pytest.fixture(autouse=True)
def _fresh_cache():
    cd_meta.clear_cache()
    yield
    cd_meta.clear_cache()


def jobs(toc, names=None):
    return [cd_rip.TrackJob(t.number, (names or {}).get(t.number, f"Song {t.number}")) for t in toc.audio_tracks]


def files_under(root: Path) -> list[Path]:
    return sorted(p for p in Path(root).rglob("*") if p.is_file())


# ---- the Disc ID ---------------------------------------------------------------------------------------------------
def test_disc_id_of_the_musicbrainz_documentation_example():
    toc = doc_toc()
    assert len(toc.audio_tracks) == 11 and not toc.data_tracks
    assert cd_meta.disc_id(toc) == DOC_DISC_ID
    assert cd_meta.toc_string(toc) == DOC_TOC


def test_toc_bytes_are_parsed_and_data_tracks_are_not_audio():
    def entry(num, control, lba):
        a = lba + 150
        return bytes([0, (1 << 4) | control, num, 0, 0, a // 4500, (a // 75) % 60, a % 75])

    starts = [0, 300, 600, 900 + cdrom.DATA_GAP]
    raw = bytes([0, 0, 1, 4]) + b"".join(entry(i + 1, 4 if i == 3 else 0, s) for i, s in enumerate(starts)) \
        + entry(0xAA, 4, 1300 + cdrom.DATA_GAP)
    raw = (len(raw) - 2).to_bytes(2, "big") + raw[2:]
    toc = cdrom.parse_toc(raw)
    assert [t.number for t in toc.tracks] == [1, 2, 3, 4]
    assert [t.number for t in toc.audio_tracks] == [1, 2, 3] and [t.number for t in toc.data_tracks] == [4]
    assert toc.tracks[0].start == 0 and toc.leadout == 1300 + cdrom.DATA_GAP
    assert toc.audio_tracks[2].end == starts[3] - cdrom.DATA_GAP         # the gap before a data track is not audio
    with pytest.raises(cdrom.CdError):
        cdrom.parse_toc(b"\x00\x02\x01\x01")


# ---- MusicBrainz ----------------------------------------------------------------------------------------------------
def test_musicbrainz_answer_is_parsed():
    toc = small_toc(3)
    did = cd_meta.disc_id(toc)
    res = cd_meta.lookup(toc, FakeFetcher(release_json(did, toc, n=2)))
    assert res.status == cd_meta.OK and len(res.releases) == 2
    r = res.releases[0]
    assert (r.title, r.artist, r.year, r.label, r.catalog_no, r.country) == ("Fake Album 1", "Fake Artist", 1999,
                                                                           "Fake Label", "CAT-001", "JP")
    assert (r.disc_number, r.disc_total) == (1, 1)
    assert [t.title for t in r.tracks] == ["Song 1", "Song 2", "Song 3"]
    assert [t.artist for t in r.tracks] == ["", "Guest", ""]          # only a different artist is kept per track
    assert r.mbid and r.group_mbid and r.has_cover is True
    assert "Fake Album 1" in r.summary() and "JP" in r.summary()


def test_lookup_uses_the_discid_url_and_is_cached():
    toc = small_toc(3)
    f = FakeFetcher(release_json(cd_meta.disc_id(toc), toc))
    cd_meta.lookup(toc, f)
    cd_meta.lookup(toc, f)
    assert len(f.urls) == 1
    u = f.urls[0]
    assert u.startswith("https://musicbrainz.org/ws/2/discid/" + cd_meta.disc_id(toc))
    assert "inc=artists+recordings+labels+release-groups" in u and "fmt=json" in u


def test_offline_no_match_and_lookup_off_give_no_releases_and_blank_metadata():
    toc = small_toc(3)
    assert cd_meta.lookup(toc, FakeFetcher(offline=True)).status == cd_meta.OFFLINE
    assert cd_meta.lookup(toc, FakeFetcher(not_found=True)).status == cd_meta.NONE
    f = FakeFetcher(release_json("x", toc))
    off = cd_meta.lookup(toc, f, online=False)
    assert off.status == cd_meta.DISABLED and not off.releases and f.urls == []   # not even a request
    blank = cd_meta.blank_release(toc)
    assert blank.source == "blank" and blank.title == "" and blank.artist == "" and blank.year is None
    assert [t.number for t in blank.tracks] == [1, 2, 3] and all(t.title == "" for t in blank.tracks)


def test_cover_comes_from_the_cover_art_archive_and_is_skipped_when_there_is_none():
    toc = small_toc(3)
    rel = cd_meta.parse_discid_response(release_json(cd_meta.disc_id(toc), toc), cd_meta.disc_id(toc), toc)[0]
    f = FakeFetcher()
    assert cd_meta.fetch_cover(rel, f)
    assert f.urls == [f"https://coverartarchive.org/release/{rel.mbid}/front-500"]
    rel.has_cover = False
    assert cd_meta.fetch_cover(rel, FakeFetcher()) is None
    assert cd_meta.fetch_cover(cd_meta.blank_release(toc), FakeFetcher()) is None


# ---- reading ----------------------------------------------------------------------------------------------------------
def test_secure_mode_reads_again_when_two_reads_differ():
    toc = small_toc(1, secs=2)
    clean = np.concatenate([np.frombuffer(FakeCdDevice.sector(s), "<i2") for s in range(toc.tracks[0].sectors)])
    dev = FakeCdDevice(toc)
    dev.glitch_once = {0}                              # the first read of the first chunk is wrong
    frames, rep = cdrom.rip_track(dev, toc.tracks[0], secure=True)
    assert (frames.reshape(-1) == clean).all()
    assert rep.rereads >= 1 and rep.clean
    n_secure = len(dev.calls)
    dev2 = FakeCdDevice(toc)
    dev2.glitch_once = {0}
    frames2, _rep2 = cdrom.rip_track(dev2, toc.tracks[0], secure=False)
    assert not (frames2.reshape(-1) == clean).all()    # without secure mode the glitch goes into the file
    assert n_secure > len(dev2.calls)                  # secure mode reads (at least) every chunk twice


def test_unreadable_sectors_become_silence_and_are_reported():
    toc = small_toc(1, secs=2)
    dev = FakeCdDevice(toc)
    dev.fail = {40}
    frames, rep = cdrom.rip_track(dev, toc.tracks[0], secure=True, retries=1)
    assert rep.unreadable == [40] and not rep.clean
    s = 40 * cdrom.SECTOR_FRAMES
    assert not frames[s:s + cdrom.SECTOR_FRAMES].any() and frames[:s].any() and frames[s + cdrom.SECTOR_FRAMES:].any()
    assert len(frames) == toc.tracks[0].sectors * cdrom.SECTOR_FRAMES


def test_chunks_are_at_most_26_sectors():
    toc = small_toc(1, secs=3)
    dev = FakeCdDevice(toc)
    cdrom.rip_track(dev, toc.tracks[0], secure=False, chunk=100)
    assert max(c for _l, c in dev.calls) <= cdrom.MAX_CHUNK_SECTORS


# ---- ripping into the library folder ---------------------------------------------------------------------------------
def rip(tmp_path, toc, dev=None, fmt="wav", **kw):
    dev = dev or FakeCdDevice(toc)
    rows, calls = [], []
    enc = functools.partial(stub_encoder, calls=calls)
    res = cd_rip.rip_disc(dev, toc, kw.pop("rel", REL), kw.pop("jobs", jobs(toc)), tmp_path / "lib", fmt,
                          on_rows=lambda r, _fx: rows.extend(r), encoder=enc, **kw)
    return res, rows, calls, dev


def test_rip_writes_tagged_files_in_the_library_layout_and_registers_them(tmp_path):
    toc = small_toc(3, secs=2)
    cover = b"\xff\xd8\xff\xe0" + b"x" * 30
    res, rows, calls, _dev = rip(tmp_path, toc, cover=cover)
    lib = tmp_path / "lib"
    names = [p.relative_to(lib).as_posix() for p in files_under(lib)]
    assert names == [f"Fake Artist/Fake Album/0{i} Song {i}.wav" for i in (1, 2, 3)]
    assert [t.status for t in res.tracks] == ["done"] * 3 and res.folders == [str(lib)]
    assert [r.path for r in rows] == [str(lib / n) for n in names]
    assert all(r.mode == "copy" and r.album == "Fake Album" and r.album_artist == "Fake Artist" for r in rows)
    t = read_file_tags(rows[1].path)
    assert (t.title, t.artist, t.album, t.album_artist, t.genre, t.year, t.track_number, t.disc_number,
            t.label, t.catalog_no) == ("Song 2", "Fake Artist", "Fake Album", "Fake Artist", "Pop", 1999, 2, 1,
                                       "Fake Label", "CAT-001")
    v = tag_writer.read_values(rows[1].path)
    assert (v["track_no"], v["track_total"], v["disc_no"], v["disc_total"]) == (2, 3, 1, 1)
    assert calls[0]["cover"] == cover and calls[0]["fmt"] == "wav"
    assert res.problems == 0


def test_the_default_format_is_aiff_and_a_changed_format_is_honoured(tmp_path):
    assert Settings().get("cd_import_format") == "aiff" and cd_rip.DEFAULT_FORMAT == "aiff"
    toc = small_toc(1, secs=2)
    res, _rows, calls, _d = rip(tmp_path, toc, fmt=Settings().get("cd_import_format"))
    assert res.tracks[0].path.endswith(".aiff") and calls[0]["fmt"] == "aiff"
    res2, _r, calls2, _d = rip(tmp_path / "x", toc, fmt="flac", quality=cd_rip.quality_for("flac", 256))
    assert res2.tracks[0].path.endswith(".flac") and calls2[0]["fmt"] == "flac" and calls2[0]["quality"] is None
    assert cd_rip.quality_for("mp3", 192) == {"bitrate": 192}


def test_an_unknown_format_in_settings_falls_back_to_aiff():
    s = Settings()
    s.set("cd_import_format", "ogg")
    s.set("cd_import_bitrate", 99)
    s.save()
    s2 = Settings()
    assert s2.get("cd_import_format") == "aiff" and s2.get("cd_import_bitrate") == 256
    assert s2.get("cd_import_secure") is True and s2.get("cd_import_eject") is False


def test_data_tracks_are_skipped(tmp_path):
    toc = small_toc(2, secs=2, data_last=True)
    assert [t.number for t in toc.audio_tracks] == [1, 2] and not toc.tracks[2].audio
    dev = FakeCdDevice(toc)
    res, rows, _c, _d = rip(tmp_path, toc, dev, jobs=[cd_rip.TrackJob(n, f"S{n}") for n in (1, 2, 3)])
    assert [t.status for t in res.tracks] == ["done", "done", "failed"] and len(rows) == 2
    assert max(lba for lba, _c in dev.calls) < toc.tracks[2].start               # the data area was never read


def test_an_existing_file_is_never_overwritten(tmp_path):
    toc = small_toc(1, secs=2)
    existing = tmp_path / "lib" / "Fake Artist" / "Fake Album" / "01 Song 1.wav"
    existing.parent.mkdir(parents=True)
    existing.write_bytes(b"precious")
    res, _rows, _c, _d = rip(tmp_path, toc)
    assert existing.read_bytes() == b"precious"
    assert Path(res.tracks[0].path).name == "01 Song 1 (2).wav"


def test_cancel_while_reading_keeps_finished_tracks_and_leaves_no_partial_files(tmp_path):
    toc = small_toc(3, secs=2)
    dev = FakeCdDevice(toc)
    flag = {"stop": False}
    dev.on_read = lambda lba, _n: flag.__setitem__("stop", lba >= toc.tracks[1].start + 30)
    res, rows, _c, _d = rip(tmp_path, toc, dev, cancel=lambda: flag["stop"])
    assert res.cancelled and [t.status for t in res.tracks] == ["done", "cancelled", "cancelled"]
    left = [p.name for p in files_under(tmp_path / "lib")]
    assert left == ["01 Song 1.wav"] and len(rows) == 1                       # no .part, no 02 / 03


def test_cancel_inside_the_encoder_removes_everything_it_wrote(tmp_path):
    toc = small_toc(2, secs=2)
    flag = {"stop": False}

    def enc(frames, rate, dst, fmt, quality=None, tags=None, cover=None, cancel=None):
        Path(dst).write_bytes(b"half")                   # an encoder that stops half way and raises
        flag["stop"] = True
        raise RuntimeError("cancelled")

    res = cd_rip.rip_disc(FakeCdDevice(toc), toc, REL, jobs(toc), tmp_path / "lib", "wav", cancel=lambda: flag["stop"],
                          encoder=enc)
    assert res.cancelled and files_under(tmp_path / "lib") == []
    assert not (tmp_path / "lib" / "Fake Artist").exists()                   # not even the empty folders


def test_a_failing_track_does_not_stop_the_others(tmp_path):
    toc = small_toc(3, secs=2)
    n = {"i": 0}

    def enc(frames, rate, dst, fmt, quality=None, tags=None, cover=None, cancel=None):
        n["i"] += 1
        if n["i"] == 2:
            raise OSError("disk full")
        return stub_encoder(frames, rate, dst, fmt, quality, tags, cover, cancel)

    res = cd_rip.rip_disc(FakeCdDevice(toc), toc, REL, jobs(toc), tmp_path / "lib", "wav", encoder=enc)
    assert [t.status for t in res.tracks] == ["done", "failed", "done"] and res.tracks[1].error == "disk full"
    assert len(files_under(tmp_path / "lib")) == 2


def test_the_real_transcode_module_takes_the_arguments_we_pass():
    transcode = pytest.importorskip("moum_player.library.transcode")
    assert "aiff" in transcode.FORMATS and "aiff" in transcode.available_formats()
    import inspect

    params = inspect.signature(transcode.encode_pcm).parameters
    for k in ("frames", "rate", "dst", "fmt", "quality", "tags", "cover", "cancel"):
        assert k in params


def test_rip_with_the_real_encoder_writes_a_tagged_aiff_with_the_cover(tmp_path):
    pytest.importorskip("moum_player.library.transcode")
    from fake_cd import cover_bytes

    toc = small_toc(2, secs=2)
    rows = []
    res = cd_rip.rip_disc(FakeCdDevice(toc), toc, REL, jobs(toc), tmp_path / "lib", Settings().get("cd_import_format"),
                          cover=cover_bytes(), on_rows=lambda r, _fx: rows.extend(r))
    assert [t.status for t in res.tracks] == ["done", "done"], [t.error for t in res.tracks]
    names = [p.relative_to(tmp_path / "lib").as_posix() for p in files_under(tmp_path / "lib")]
    assert names == [f"Fake Artist/Fake Album/0{i} Song {i}.aiff" for i in (1, 2)]      # no leftover temp files
    t = read_file_tags(rows[0].path)
    assert (t.title, t.album, t.track_number, t.file_format) == ("Song 1", "Fake Album", 1, "aiff")
    assert abs(t.duration - 2.0) < 0.05 and tag_writer.read_cover(rows[0].path)


def test_cancel_with_the_real_encoder_leaves_nothing(tmp_path):
    pytest.importorskip("moum_player.library.transcode")
    toc = small_toc(2, secs=2)
    state = {"n": 0}

    def cancel():
        state["n"] += 1
        return state["n"] > 3            # during the first track's reading or encoding

    res = cd_rip.rip_disc(FakeCdDevice(toc), toc, REL, jobs(toc), tmp_path / "lib", "aiff", cancel=cancel)
    assert res.cancelled and files_under(tmp_path / "lib") == []


# ---- the window -------------------------------------------------------------------------------------------------------
def build(qtbot, backend, settings=None, ar=False):
    register_cjk_fonts()
    if settings is None:
        settings = Settings()
        settings.set("cd_import_accuraterip", ar)       # the AccurateRip tests switch it on; the others do not ask
    win = MainWindow(settings, PlayerEngine(output_factory=lambda: NullOutput(8000), threaded=False),
                     device_lister=lambda: [])
    win.cd_backend = backend
    qtbot.addWidget(win)
    win.setMinimumSize(0, 0)
    win.resize(1440, 900)
    win.show()
    qtbot.waitExposed(win)
    QApplication.processEvents()
    return win


@pytest.fixture
def deck(deck_db_path):
    make_deck_db(deck_db_path, random_tracks(3))
    return deck_db_path


def open_window(qtbot, win, fetcher, monkeypatch):
    monkeypatch.setattr(cd_import_window, "FETCHER", lambda: fetcher)
    win.actions_by_name["import_cd"].trigger()
    w = win._cd_win
    assert w is not None
    qtbot.waitUntil(lambda: w.state in ("ready", "idle"), timeout=10000)
    return w


def test_menu_opens_one_reusable_top_level_window(qtbot, deck, monkeypatch):
    toc = small_toc(3, secs=2)
    win = build(qtbot, FakeBackend(toc))
    w = open_window(qtbot, win, FakeFetcher(release_json(cd_meta.disc_id(toc), toc)), monkeypatch)
    assert w.isWindow() and w.isVisible() and w.parent() is None and win.overlay is None
    qtbot.waitUntil(lambda: w.state == "ready", timeout=5000)
    win.actions_by_name["import_cd"].trigger()
    assert win._cd_win is w and len([x for x in QApplication.topLevelWidgets()
                                    if type(x).__name__ == "CdImportWindow"]) == 1
    assert win.actions_by_name["import_cd"].shortcut().toString() == "Ctrl+Shift+I"
    w.close()
    QApplication.processEvents()
    assert win._cd_win is None


def test_disc_found_shows_the_release_and_the_rip_lands_in_the_library(qtbot, deck, monkeypatch):
    toc = small_toc(3, secs=2)
    backend = FakeBackend(toc)
    win = build(qtbot, backend)
    fetcher = FakeFetcher(release_json(cd_meta.disc_id(toc), toc))
    w = open_window(qtbot, win, fetcher, monkeypatch)
    assert w.state == "ready" and w.f_album.text() == "Fake Album" and w.f_artist.text() == "Fake Artist"
    assert w.f_year.text() == "1999" and [r.title.text() for r in w.rows] == ["Song 1", "Song 2", "Song 3"]
    qtbot.waitUntil(lambda: w.cover is not None, timeout=5000)               # the cover came from the archive
    assert w.fmt == "aiff" and not w.release_row.isVisible()
    calls = []
    w.encoder = functools.partial(stub_encoder, calls=calls)
    w.fmt = "wav"                                                             # the stub writes WAV / AIFF / FLAC
    w.rows[2].include.setChecked(False)
    w.rows[1].title.setText("Edited Title")
    qtbot.waitUntil(lambda: w.cover_state != "loading", timeout=5000)   # Start is off while the cover loads
    w.start()
    qtbot.waitUntil(lambda: w.state == "done", timeout=15000)
    lib = Path(win.import_dest())
    assert [p.relative_to(lib).as_posix() for p in files_under(lib)] == [
        "Fake Artist/Fake Album/01 Song 1.wav", "Fake Artist/Fake Album/02 Edited Title.wav"]
    assert calls[0]["cover"] is not None and calls[1]["tags"]["title"] == "Edited Title"
    own = [t for t in win.cache.tracks if t.display_title in ("Song 1", "Edited Title")]
    assert len(own) == 2                                                      # registered as the player's own songs
    assert sorted(r.title for r in win.pdb.library_rows() if r.album == "Fake Album") == ["Edited Title", "Song 1"]
    assert deck_sources(deck) == [("folder", str(lib))]                       # "Add imported folders to moum deck"
    assert "Imported 2 of 2 tracks" in w.status.text()
    assert [r.status.text() for r in w.rows] == ["Done", "Done", ""]
    assert not backend.devices[-1].ejected and backend.devices[-1].closed
    w.close()


def test_deck_is_left_alone_when_the_setting_is_off_and_eject_when_done_works(qtbot, deck, monkeypatch):
    toc = small_toc(2, secs=2)
    backend = FakeBackend(toc)
    s = Settings()
    s.set("deck_register", False)
    s.set("cd_import_eject", True)
    win = build(qtbot, backend, s)
    w = open_window(qtbot, win, FakeFetcher(release_json(cd_meta.disc_id(toc), toc)), monkeypatch)
    w.encoder = stub_encoder
    w.fmt = "wav"
    qtbot.waitUntil(lambda: w.cover_state != "loading", timeout=5000)   # Start is off while the cover loads
    w.start()
    qtbot.waitUntil(lambda: w.state == "done", timeout=15000)
    assert deck_sources(deck) == [] and backend.devices[-1].ejected
    w.close()


def test_several_releases_are_picked_by_the_user(qtbot, deck, monkeypatch):
    toc = small_toc(3, secs=2)
    win = build(qtbot, FakeBackend(toc))
    w = open_window(qtbot, win, FakeFetcher(release_json(cd_meta.disc_id(toc), toc, n=2)), monkeypatch)
    assert w.release_row.isVisible() and len(w.releases) == 2 and w.f_album.text() == "Fake Album 1"
    w._pick_release("1")
    assert w.f_album.text() == "Fake Album 2" and w.f_year.text() == "2000"
    w.close()


def test_offline_or_unknown_disc_gives_blank_fields_to_fill_in(qtbot, deck, monkeypatch):
    toc = small_toc(3, secs=2)
    win = build(qtbot, FakeBackend(toc))
    w = open_window(qtbot, win, FakeFetcher(offline=True), monkeypatch)
    assert w.state == "ready" and w.f_album.text() == "" and w.f_artist.text() == "" and len(w.rows) == 3
    assert all(r.title.text() == "" and r.title.placeholderText() == f"Track {r.number:02d}" for r in w.rows)
    assert "could not be reached" in w.disc_status.text()
    w.f_album.setText("Mine")
    w.f_artist.setText("Me")
    w.encoder = stub_encoder
    w.fmt = "wav"
    qtbot.waitUntil(lambda: w.cover_state != "loading", timeout=5000)   # Start is off while the cover loads
    w.start()
    qtbot.waitUntil(lambda: w.state == "done", timeout=15000)
    lib = Path(win.import_dest())
    assert [p.relative_to(lib).as_posix() for p in files_under(lib)] == [
        f"Me/Mine/0{i} Track 0{i}.wav" for i in (1, 2, 3)]
    w.close()


def test_online_lookup_off_sends_no_request(qtbot, deck, monkeypatch):
    toc = small_toc(2, secs=2)
    s = Settings()
    s.set("online_lookup", False)
    win = build(qtbot, FakeBackend(toc), s)
    f = FakeFetcher(release_json(cd_meta.disc_id(toc), toc))
    w = open_window(qtbot, win, f, monkeypatch)
    assert f.urls == [] and w.f_album.text() == "" and "off in Settings" in w.disc_status.text()
    w.close()


def test_no_disc_and_no_drive_are_said_plainly(qtbot, deck, monkeypatch):
    win = build(qtbot, FakeBackend(None))
    w = open_window(qtbot, win, FakeFetcher(), monkeypatch)
    assert w.state == "idle" and "no disc" in w.disc_status.text().lower() and not w.start_btn.isEnabled()
    w.close()
    win2 = build(qtbot, FakeBackend(None, drives=()))
    w2 = open_window(qtbot, win2, FakeFetcher(), monkeypatch)
    assert "No CD drive" in w2.disc_status.text()
    w2.close()


def test_a_data_track_is_listed_but_cannot_be_ticked(qtbot, deck, monkeypatch):
    toc = small_toc(2, secs=2, data_last=True)
    win = build(qtbot, FakeBackend(toc))
    w = open_window(qtbot, win, FakeFetcher(offline=True), monkeypatch)
    assert len(w.rows) == 3 and not w.rows[2].include.isEnabled() and not w.rows[2].include.isChecked()
    assert [j.number for j in w.jobs()] == [1, 2]
    w.close()


def test_cancel_in_the_window_stops_and_leaves_no_partial_files(qtbot, deck, monkeypatch):
    toc = small_toc(3, secs=2)
    backend = FakeBackend(toc)
    win = build(qtbot, backend)
    w = open_window(qtbot, win, FakeFetcher(offline=True), monkeypatch)
    w.encoder = stub_encoder
    w.fmt = "wav"
    w.f_album.setText("A")
    w.f_artist.setText("B")
    backend.on_read = lambda lba, _n: w.job.cancel.set() if lba >= toc.tracks[1].start else None
    qtbot.waitUntil(lambda: w.cover_state != "loading", timeout=5000)   # Start is off while the cover loads
    w.start()
    qtbot.waitUntil(lambda: w.state == "done", timeout=15000)
    lib = Path(win.import_dest())
    assert [p.name for p in files_under(lib)] == ["01 Track 01.wav"]
    assert "Stopped" in w.status.text()
    assert [r.status.text() for r in w.rows] == ["Done", "Cancelled", "Cancelled"]
    w.close()


def test_settings_library_tab_has_the_cd_import_rows(qtbot, deck):
    win = build(qtbot, FakeBackend(None))
    win.open_settings("library")
    p = win.settings_panel()
    assert p.controls["CD import format"].text() == "AIFF"                    # AIFF by default
    for name in ("CD import secure mode", "CD import eject", "Import CD"):
        assert name in p.controls
    assert p.controls["CD import secure mode"].isChecked() and not p.controls["CD import eject"].isChecked()
    p.controls["CD import eject"].setChecked(True)
    assert Settings().get("cd_import_eject") is True
    win.set_setting("cd_import_format", "mp3")
    p.show_section("library")
    assert "CD import bitrate" in p.controls and p.controls["CD import format"].text() == "MP3"
    win.close_settings_window()


def _literals(path, func=None):
    """Every string given to tr() / trn() (and Row / _group / pill labels) in a source file or one function of it."""
    import ast

    tree = ast.parse(Path(path).read_text(encoding="utf-8"))
    nodes = [n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == func] if func else [tree]
    out = set()
    for root in nodes:
        for n in ast.walk(root):
            if isinstance(n, ast.Call) and getattr(n.func, "id", getattr(n.func, "attr", "")) in ("tr", "trn", "_group"):
                for a in n.args[:2 if getattr(n.func, "id", "") == "trn" else 1]:
                    if isinstance(a, ast.Constant) and isinstance(a.value, str):
                        out.add(a.value)
    return out


def test_every_text_of_the_cd_import_has_a_japanese_translation():
    ui = Path(cd_import_window.__file__).parent
    texts = _literals(ui / "cd_import_window.py") | _literals(ui / "settings_panel.py", "_cd_import_rows")
    texts |= {cdrom.UNSUPPORTED, "There is no disc in the drive.", "There is no readable disc in the drive.",
              "The disc's table of contents could not be read.", "The drive could not be opened.",
              "The disc could not be ejected.", "The disc was changed. Press Refresh and try again.",
              "This is not an audio track."}
    assert len(texts) > 40
    lacking = {t for t in texts if i18n._ja_text(t) is None and i18n._needs_entry(t)}
    assert lacking == set()
    i18n.set_language("ja")
    assert i18n.tr("Import CD") != "Import CD" and "Windows" in i18n.tr(cdrom.UNSUPPORTED)


def test_a_swapped_disc_is_refused_and_reopening_keeps_the_edits(qtbot, deck, monkeypatch):
    toc = small_toc(3, secs=2)
    backend = FakeBackend(toc)
    win = build(qtbot, backend)
    w = open_window(qtbot, win, FakeFetcher(offline=True), monkeypatch)
    w.f_album.setText("Edited")
    win.actions_by_name["import_cd"].trigger()                 # raises the window; must not read the disc again
    assert w.f_album.text() == "Edited"
    backend.toc = small_toc(4, secs=2)                         # another disc is in the drive now
    w.encoder = stub_encoder
    qtbot.waitUntil(lambda: w.cover_state != "loading", timeout=5000)   # Start is off while the cover loads
    w.start()
    qtbot.waitUntil(lambda: w.state == "ready" and "stopped" in w.status.text(), timeout=10000)
    assert "changed" in w.status.text() and files_under(Path(win.import_dest())) == []
    w.close()


# ---- the cover: found / none / failed, and the TLS context ---------------------------------------------------------
def _mb_release(toc):
    did = cd_meta.disc_id(toc)
    return cd_meta.parse_discid_response(release_json(did, toc), did, toc)[0]


class FlakyCoverFetcher(FakeFetcher):
    """The disc lookup works; the cover fails (cover_error) or is missing (cover_missing) until `heal()`."""

    def __init__(self, payload, cover_error=True, cover_missing=False):
        super().__init__(payload)
        self.cover_error, self.cover_missing = cover_error, cover_missing

    def heal(self):
        self.cover_error = self.cover_missing = False

    def get_bytes(self, url):
        self.urls.append(url)
        if self.cover_error:
            from moum_player.library.online_lookup import OfflineError
            raise OfflineError("CERTIFICATE_VERIFY_FAILED")
        if self.cover_missing:
            raise LookupError(url)
        return super().get_bytes(url)


def test_fetch_cover_ok_none_and_failed(caplog):
    toc = small_toc(3)
    rel = _mb_release(toc)
    assert cd_meta.fetch_cover(rel, FakeFetcher())                                   # ok
    cd_meta.clear_cache()
    assert cd_meta.fetch_cover(rel, FlakyCoverFetcher(None, cover_error=False, cover_missing=True)) is None   # 404
    cd_meta.clear_cache()
    with caplog.at_level("WARNING"), pytest.raises(cd_meta.CoverFetchError, match="CERTIFICATE_VERIFY_FAILED"):
        cd_meta.fetch_cover(rel, FlakyCoverFetcher(None))                             # network / TLS failure
    assert "CERTIFICATE_VERIFY_FAILED" in caplog.text
    assert cd_meta.fetch_cover(rel, FakeFetcher())                                    # a failure is not cached


def test_ssl_context_uses_truststore_and_falls_back(monkeypatch, caplog):
    import builtins
    import ssl

    from moum_player.library import online_lookup

    real_import = builtins.__import__

    def no_truststore(name, *a, **k):
        if name == "truststore":
            raise ImportError("no truststore")
        return real_import(name, *a, **k)

    online_lookup.ssl_context.cache_clear()
    try:
        ctx = online_lookup.ssl_context()
        assert isinstance(ctx, ssl.SSLContext)
        online_lookup.ssl_context.cache_clear()
        monkeypatch.setattr(builtins, "__import__", no_truststore)
        with caplog.at_level("WARNING"):
            fallback = online_lookup.ssl_context()                                    # must not crash
        assert isinstance(fallback, ssl.SSLContext) and fallback.verify_mode == ssl.CERT_REQUIRED
        assert "truststore is not available" in caplog.text
    finally:
        monkeypatch.undo()
        online_lookup.ssl_context.cache_clear()


def test_cover_failed_shows_a_message_and_retry_brings_the_cover(qtbot, deck, monkeypatch):
    toc = small_toc(3, secs=2)
    win = build(qtbot, FakeBackend(toc))
    f = FlakyCoverFetcher(release_json(cd_meta.disc_id(toc), toc))
    w = open_window(qtbot, win, f, monkeypatch)
    qtbot.waitUntil(lambda: w.cover_state == "failed", timeout=5000)
    assert w.cover is None and w.cover_note.isVisible() and w.cover_retry_btn.isVisible()
    assert w.cover_msg.text() == "Couldn't fetch the cover art."
    f.heal()
    w.cover_retry_btn.click()
    qtbot.waitUntil(lambda: w.cover is not None, timeout=5000)
    assert w.cover_state == "ok" and not w.cover_note.isVisible()


def test_cover_absent_says_so_without_retry_and_ripping_works_without_art(qtbot, deck, monkeypatch):
    toc = small_toc(3, secs=2)
    win = build(qtbot, FakeBackend(toc))
    f = FlakyCoverFetcher(release_json(cd_meta.disc_id(toc), toc), cover_error=False, cover_missing=True)
    w = open_window(qtbot, win, f, monkeypatch)
    qtbot.waitUntil(lambda: w.cover_state == "absent", timeout=5000)
    assert w.cover_msg.text() == "No cover art found." and not w.cover_retry_btn.isVisible()


def test_rip_with_a_failed_cover_works_and_retry_is_off_while_ripping(qtbot, deck, monkeypatch):
    toc = small_toc(3, secs=2)
    win = build(qtbot, FakeBackend(toc))
    f = FlakyCoverFetcher(release_json(cd_meta.disc_id(toc), toc))
    w = open_window(qtbot, win, f, monkeypatch)
    qtbot.waitUntil(lambda: w.cover_state == "failed", timeout=5000)
    calls = []
    w.encoder = functools.partial(stub_encoder, calls=calls)
    w.fmt = "wav"
    qtbot.waitUntil(lambda: w.cover_state != "loading", timeout=5000)   # Start is off while the cover loads
    w.start()
    assert not w.cover_retry_btn.isEnabled()
    w.retry_cover()                                                    # ignored while ripping
    qtbot.waitUntil(lambda: w.state == "done", timeout=15000)
    assert len(calls) == 3 and all(c["cover"] is None for c in calls)
    assert w.cover_retry_btn.isEnabled()


def test_cover_messages_are_japanese(qtbot, deck, monkeypatch):
    i18n.set_language("ja")
    try:
        assert i18n.tr("Couldn't fetch the cover art.") == "ジャケット画像を取得できませんでした。"
        assert i18n.tr("No cover art found.") == "ジャケット画像が見つかりません。"
        assert i18n.tr("Retry") == "再試行"
    finally:
        i18n.set_language("en")


# ---- cover candidates (iTunes / release group / release / own file) --------------------------------------------------
def color_bytes(r, g, b) -> bytes:
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice
    from PySide6.QtGui import QColor, QImage

    img = QImage(64, 64, QImage.Format.Format_RGB32)
    img.fill(QColor(r, g, b))
    ba = QByteArray()
    buf = QBuffer(ba)
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(buf, "PNG")
    return bytes(ba)


ITUNES_RED, ITUNES_GREEN, GROUP_BLUE, RELEASE_GREY = (color_bytes(200, 0, 0), color_bytes(0, 200, 0),
                                                       color_bytes(0, 0, 200), color_bytes(90, 90, 90))


class CandFetcher(FakeFetcher):
    """Disc lookup + iTunes + CAA with a table of answers: url prefix -> bytes | LookupError | OfflineError."""

    def __init__(self, payload, itunes=None, pictures=None):
        super().__init__(payload)
        self.itunes = itunes or {}          # country ("" = default) -> list of (collectionName, artwork url)
        self.pictures = pictures or {}
        self.params: list[dict] = []

    def get_json(self, url, params=None):
        if "itunes.apple.com" in url:
            self.urls.append(url)
            self.params.append(dict(params or {}))
            rows = self.itunes.get((params or {}).get("country", ""), [])
            return {"results": [{"collectionName": n, "artistName": "Fake Artist", "artworkUrl100": u,
                                 "releaseDate": "2024-06-07T07:00:00Z"} for n, u in rows]}
        return super().get_json(url, params)

    def get_bytes(self, url):
        self.urls.append(url)
        for prefix, v in self.pictures.items():
            if url.startswith(prefix):
                if isinstance(v, Exception):
                    raise v
                return v
        raise LookupError(url)


CAA_G = "https://coverartarchive.org/release-group/99999999-aaaa-bbbb-cccc-000000000000/front-"
CAA_R = "https://coverartarchive.org/release/00000000-aaaa-bbbb-cccc-000000000000/front-"
IT_JP = "https://is1-ssl.mzstatic.com/image/jp/Music/aaa/100x100bb.jpg"
IT_DEF = "https://is1-ssl.mzstatic.com/image/us/Music/bbb/100x100bb.jpg"


def full_fetcher(toc, **kw):
    pics = {"https://is1-ssl.mzstatic.com/image/jp/": ITUNES_GREEN, "https://is1-ssl.mzstatic.com/image/us/": ITUNES_RED,
            CAA_G: GROUP_BLUE, CAA_R: RELEASE_GREY}
    over = kw.pop("pictures", {})
    pics = {**over, **{k: v for k, v in pics.items() if k not in over}}              # the overrides are matched first
    itunes = kw.pop("itunes", {"jp": [("Fake Album", IT_JP)], "": [("Fake Album (Deluxe)", IT_DEF)]})
    return CandFetcher(release_json(cd_meta.disc_id(toc), toc), itunes=itunes, pictures=pics, **kw)


def test_candidates_are_gathered_with_the_store_country_and_ordered():
    toc = small_toc(3)
    rel = _mb_release(toc)
    assert rel.country == "JP"
    f = full_fetcher(toc)
    cands = cd_meta.gather_covers(rel, f)
    assert [p.get("country", "") for p in f.params] == ["jp", ""]                     # the release's store, then default
    assert all(p["term"] == "Fake Artist Fake Album" for p in f.params)
    assert [c.kind for c in cands] == ["itunes", "itunes", "group", "release"]
    assert cands[0].full == ITUNES_GREEN and cands[0].thumb == ITUNES_GREEN           # the JP store match comes first
    assert cd_meta.default_candidate(cands).kind == "itunes"


def test_default_order_is_itunes_then_group_then_release():
    from moum_player.library.cover_fetch import CoverCandidate

    def cand(kind):
        return CoverCandidate("x", "", "", kind=kind)

    shuffled = [cand("release"), cand("group"), cand("itunes"), cand("release")]
    assert [c.kind for c in cd_meta.order_candidates(shuffled)] == ["itunes", "group", "release", "release"]
    assert cd_meta.default_candidate([cand("release"), cand("group")]).kind == "group"
    assert cd_meta.default_candidate([]) is None


def test_missing_pictures_are_dropped_and_identical_ones_deduplicated():
    toc = small_toc(3)
    rel = _mb_release(toc)
    none = {"jp": [], "": []}
    f = full_fetcher(toc, itunes=none, pictures={CAA_G: LookupError("404")})
    assert [c.kind for c in cd_meta.gather_covers(rel, f)] == ["release"]
    f = full_fetcher(toc, itunes=none, pictures={CAA_R: GROUP_BLUE})               # same picture as the group front
    assert [c.kind for c in cd_meta.gather_covers(rel, f)] == ["group"]
    f = full_fetcher(toc, itunes=none, pictures={CAA_G: LookupError("404"), CAA_R: LookupError("404")})
    assert cd_meta.gather_covers(rel, f) == []                                         # no cover exists, no error
    f = full_fetcher(toc, itunes={"jp": [("Fake Album", IT_JP)], "": [("Fake Album", IT_JP)]})
    assert [c.kind for c in cd_meta.gather_covers(rel, f)].count("itunes") == 1


def test_gather_fails_only_when_every_fetch_errored():
    from moum_player.library.online_lookup import OfflineError

    toc = small_toc(3)
    rel = _mb_release(toc)
    boom = OfflineError("CERTIFICATE_VERIFY_FAILED")
    f = full_fetcher(toc, pictures={"https://is1": boom, CAA_G: boom, CAA_R: boom})
    with pytest.raises(cd_meta.CoverFetchError):
        cd_meta.gather_covers(rel, f)
    f = full_fetcher(toc, pictures={"https://is1": boom, CAA_G: boom})                    # one picture is still there
    assert [c.kind for c in cd_meta.gather_covers(rel, f)] == ["release"]


def _rip_and_get_cover(qtbot, w):
    calls = []
    w.encoder = functools.partial(stub_encoder, calls=calls)
    w.fmt = "wav"
    qtbot.waitUntil(lambda: w.cover_state != "loading", timeout=5000)   # Start is off while the cover loads
    w.start()
    qtbot.waitUntil(lambda: w.state == "done", timeout=15000)
    return {c["cover"] for c in calls}


def test_window_shows_thumbnails_selects_the_default_and_embeds_the_clicked_one(qtbot, deck, monkeypatch):
    toc = small_toc(3, secs=2)
    win = build(qtbot, FakeBackend(toc))
    w = open_window(qtbot, win, full_fetcher(toc), monkeypatch)
    qtbot.waitUntil(lambda: w.cover is not None, timeout=5000)
    assert len(w.thumb_btns) == 4 and w.cand_index == 0 and w.cover == ITUNES_GREEN
    assert w.cover_picks.isVisible() and w.thumb_btns[0].toolTip() == "iTunes"
    assert w.thumb_btns[2].toolTip() == "MusicBrainz · release group"
    w.thumb_btns[2].click()
    assert w.cand_index == 2 and w.cover == GROUP_BLUE
    assert _rip_and_get_cover(qtbot, w) == {GROUP_BLUE}


def test_default_cover_is_embedded_when_nothing_is_clicked(qtbot, deck, monkeypatch):
    toc = small_toc(3, secs=2)
    win = build(qtbot, FakeBackend(toc))
    w = open_window(qtbot, win, full_fetcher(toc), monkeypatch)
    qtbot.waitUntil(lambda: w.cover is not None, timeout=5000)
    assert _rip_and_get_cover(qtbot, w) == {ITUNES_GREEN}


def test_choose_image_file_becomes_the_selected_cover(qtbot, deck, monkeypatch, tmp_path):
    from PySide6.QtWidgets import QFileDialog

    toc = small_toc(3, secs=2)
    win = build(qtbot, FakeBackend(toc))
    w = open_window(qtbot, win, full_fetcher(toc), monkeypatch)
    qtbot.waitUntil(lambda: w.cover is not None, timeout=5000)
    mine = color_bytes(10, 20, 30)
    f = tmp_path / "mine.png"
    f.write_bytes(mine)
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **k: (str(f), ""))
    w.choose_btn.click()
    assert len(w.thumb_btns) == 5 and w.cand_index == 4 and w.cover == mine
    bad = tmp_path / "bad.png"
    bad.write_bytes(b"not an image")
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **k: (str(bad), ""))
    w.choose_btn.click()
    assert len(w.thumb_btns) == 5 and w.cover == mine                       # unchanged
    assert _rip_and_get_cover(qtbot, w) == {mine}


def test_all_failed_shows_the_note_and_retry_still_works(qtbot, deck, monkeypatch):
    from moum_player.library.online_lookup import OfflineError

    toc = small_toc(3, secs=2)
    win = build(qtbot, FakeBackend(toc))
    boom = OfflineError("CERTIFICATE_VERIFY_FAILED")
    f = full_fetcher(toc, pictures={"https://is1": boom, CAA_G: boom, CAA_R: boom})
    w = open_window(qtbot, win, f, monkeypatch)
    qtbot.waitUntil(lambda: w.cover_state == "failed", timeout=5000)
    assert w.cover is None and w.thumb_btns == [] and w.cover_retry_btn.isVisible()
    f.pictures.clear()
    f.pictures.update({"https://is1-ssl.mzstatic.com/image/jp/": ITUNES_GREEN, CAA_G: GROUP_BLUE})
    w.cover_retry_btn.click()
    qtbot.waitUntil(lambda: w.cover is not None, timeout=5000)
    assert w.cover == ITUNES_GREEN and w.cover_state == "ok" and not w.cover_note.isVisible()


def test_a_rescan_resets_the_candidates(qtbot, deck, monkeypatch):
    toc = small_toc(3, secs=2)
    win = build(qtbot, FakeBackend(toc))
    w = open_window(qtbot, win, full_fetcher(toc), monkeypatch)
    qtbot.waitUntil(lambda: w.cover is not None, timeout=5000)
    gen = w._cover_gen
    w.scan_disc()
    assert w._cover_gen == gen + 1 and w.thumb_btns == [] and w.cover is None
    qtbot.waitUntil(lambda: w.state == "ready", timeout=10000)
    qtbot.waitUntil(lambda: w.cover is not None, timeout=5000)
    assert len(w.thumb_btns) == 4


def test_candidate_strings_are_japanese():
    i18n.set_language("ja")
    try:
        assert i18n.tr("Choose image…") == "画像を選択…"
        assert i18n.tr("release group") == "リリースグループ"
        assert i18n.tr("Your file") != "Your file"
    finally:
        i18n.set_language("en")


def test_start_waits_while_the_cover_candidates_load(qtbot, deck, monkeypatch):
    toc = small_toc(3, secs=2)
    win = build(qtbot, FakeBackend(toc))
    f = full_fetcher(toc)
    w = open_window(qtbot, win, f, monkeypatch)
    qtbot.waitUntil(lambda: w.cover is not None, timeout=5000)
    assert w.start_btn.isEnabled()
    w._set_cover_note("")
    w.cover_state = "loading"
    w._resync_start()
    assert not w.start_btn.isEnabled()
    w._set_cover_note("ok")
    assert w.start_btn.isEnabled()


def test_choose_image_rejects_other_formats(qtbot, deck, monkeypatch, tmp_path):
    from PySide6.QtWidgets import QFileDialog

    toc = small_toc(3, secs=2)
    win = build(qtbot, FakeBackend(toc))
    w = open_window(qtbot, win, full_fetcher(toc), monkeypatch)
    qtbot.waitUntil(lambda: w.cover is not None, timeout=5000)
    gif = tmp_path / "x.gif"
    gif.write_bytes(b"GIF89a" + bytes(40))
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **k: (str(gif), ""))
    w.choose_btn.click()
    assert len(w.thumb_btns) == 4 and w.cover == ITUNES_GREEN and w.cover_msg.text() == "That file is not a JPEG or PNG image."
    assert "MusicBrainz" in w.disc_status.text()                       # the disc info stays


def test_a_picked_file_survives_the_candidates_arriving_late(qtbot, deck, monkeypatch, tmp_path):
    from PySide6.QtWidgets import QFileDialog

    toc = small_toc(3, secs=2)
    win = build(qtbot, FakeBackend(toc))
    w = open_window(qtbot, win, full_fetcher(toc), monkeypatch)
    qtbot.waitUntil(lambda: w.cover is not None, timeout=5000)
    mine = color_bytes(1, 2, 3)
    f = tmp_path / "m.png"
    f.write_bytes(mine)
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **k: (str(f), ""))
    w.choose_btn.click()
    w._load_cover(w.releases[0])                                       # candidates arrive again
    qtbot.waitUntil(lambda: w.cover_state == "ok", timeout=5000)
    assert w.cover == mine and w.cands[-1].kind == "file" and len(w.thumb_btns) == 5


def test_import_again_also_waits_for_the_cover_after_switching_release(qtbot, deck, monkeypatch):
    toc = small_toc(3, secs=2)
    win = build(qtbot, FakeBackend(toc))
    w = open_window(qtbot, win, full_fetcher(toc, ), monkeypatch)
    qtbot.waitUntil(lambda: w.cover is not None, timeout=5000)
    assert _rip_and_get_cover(qtbot, w)
    w.state = "done"
    w.start_btn.setVisible(True)
    w.cover_state = "loading"
    w._resync_start()
    assert not w.start_btn.isEnabled()
    w.start()
    assert w.state == "done"                                           # refused while the cover loads


class GatedFetcher(CandFetcher):
    """The iTunes lookup for the term containing `slow` blocks until `gate` is set."""

    def __init__(self, *a, slow="Album 1", **kw):
        super().__init__(*a, **kw)
        self.slow, self.gate = slow, threading.Event()

    def get_json(self, url, params=None):
        if url.rstrip("/").endswith("/ws/2/release"):          # no other editions in this test
            raise LookupError(url)
        if "itunes.apple.com" in url and self.slow in (params or {}).get("term", ""):
            self.gate.wait(10)
        return super().get_json(url, params)


def test_switching_release_while_candidates_load_ignores_the_stale_result(qtbot, deck, monkeypatch):
    toc = small_toc(3, secs=2)
    win = build(qtbot, FakeBackend(toc))
    pics = {CAA_G: GROUP_BLUE, CAA_R: RELEASE_GREY, "https://coverartarchive.org/release/00000001": RELEASE_GREY,
            "https://is1-ssl.mzstatic.com/image/jp/": ITUNES_GREEN}
    f = GatedFetcher(release_json(cd_meta.disc_id(toc), toc, n=2), itunes={"jp": [("Fake Album 1", IT_JP)]},
                     pictures=pics)
    w = open_window(qtbot, win, f, monkeypatch)
    try:
        assert w.rel_index == 0 and w.cover_state == "loading" and w.cover is None   # release 1: still loading
        w._pick_release("1")                                                       # switch while it loads
        qtbot.waitUntil(lambda: w.cover_state == "ok", timeout=5000)
        kinds = [c.kind for c in w.cands]
        assert kinds == ["group", "release"] and w.cover == GROUP_BLUE                     # release 2's own candidates
        f.gate.set()                                                               # release 1 finishes late
        qtbot.waitUntil(lambda: not win._jobs, timeout=5000)
        qtbot.wait(50)
        assert [c.kind for c in w.cands] == kinds and w.cover == GROUP_BLUE        # nothing stale applied
        assert w.rel_index == 1 and w.f_album.text() == "Fake Album 2"
    finally:
        f.gate.set()


def test_candidates_arriving_mid_rip_wait_for_the_rip_to_end(qtbot, deck, monkeypatch):
    toc = small_toc(3, secs=2)
    win = build(qtbot, FakeBackend(toc))
    w = open_window(qtbot, win, full_fetcher(toc), monkeypatch)
    qtbot.waitUntil(lambda: w.cover is not None, timeout=5000)
    rel = w.releases[0]
    w.state = "ripping"                                                           # a rip is running with this cover
    before, n = w.cover, len(w.thumb_btns)
    w._load_cover(rel)                                                            # a gather runs while "ripping"
    qtbot.waitUntil(lambda: w._late_cands is not None, timeout=5000)
    assert w.cover == before and len(w.thumb_btns) == n and w.cover_state == ""   # the rip's cover is untouched
    from moum_player.library.cover_fetch import CoverCandidate
    late = [CoverCandidate("x", "", "", kind="group", thumb=GROUP_BLUE, full=GROUP_BLUE)]
    w._late_cands = (rel, late)
    w.state = "done"
    w._apply_late_candidates()
    assert w._late_cands is None and w.cover == GROUP_BLUE and w.cover != before and len(w.thumb_btns) == 1
    # an error arriving mid-rip leaves Retry once the rip is over
    w._late_cands = (rel, cd_meta.CoverFetchError("x"))
    w._apply_late_candidates()
    assert w.cover_state == "failed" and w.cover_retry_btn.isVisible()
    # a late result for a release that is no longer shown is dropped
    w._late_cands = (cd_meta.blank_release(toc), late)
    w._apply_late_candidates()
    assert w.cover_state == "failed" and w._late_cands is None
    assert n == 4


def test_too_large_image_has_its_own_message(qtbot, deck, monkeypatch, tmp_path):
    from PySide6.QtWidgets import QFileDialog

    toc = small_toc(3, secs=2)
    win = build(qtbot, FakeBackend(toc))
    w = open_window(qtbot, win, full_fetcher(toc), monkeypatch)
    qtbot.waitUntil(lambda: w.cover is not None, timeout=5000)
    big = tmp_path / "big.png"
    with open(big, "wb") as fh:
        fh.write(b"\x89PNG\r\n\x1a\n")
        fh.truncate(cd_import_window.MAX_COVER_BYTES + 1)                          # sparse, over the limit
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **k: (str(big), ""))
    w.choose_btn.click()
    assert w.cover_msg.text() == "The image is too large (over 30 MB)." and w.cover == ITUNES_GREEN
    assert len(w.thumb_btns) == 4
    i18n.set_language("ja")
    try:
        assert i18n.tr("The image is too large (over 30 MB).") != "The image is too large (over 30 MB)."
    finally:
        i18n.set_language("en")


# ---- barcode, Deezer, genre, CD-Text (BC) ------------------------------------------------------------------------------
BARCODE = "4943674402915"
DEEZER_RED, DEEZER_XL_PURPLE, ITUNES_UPC_PINK = color_bytes(200, 0, 200), color_bytes(120, 0, 200), color_bytes(255, 100, 180)
DZ_COVER = "https://cdn-images.dzcdn.net/images/cover/aaaa/{}x{}-000000-80-0-0.jpg"
UPC_JP = "https://is1-ssl.mzstatic.com/image/jp/Music/upc/100x100bb.jpg"


class StoreFetcher(CandFetcher):
    """CandFetcher + the iTunes lookup (UPC) and Deezer (UPC / search) answers; every request is recorded."""

    def __init__(self, payload, itunes=None, pictures=None, upc=None, deezer_upc=None, deezer_search=None):
        super().__init__(payload, itunes=itunes, pictures=pictures)
        self.upc = upc or {}                        # country -> rows [(collectionName, artwork url)]
        self.deezer_upc = deezer_upc                # the album object, or None = "no data"
        self.deezer_search = deezer_search or []    # [(title, artist)]
        self.asked: list[tuple[str, dict]] = []

    def get_json(self, url, params=None):
        self.asked.append((url, dict(params or {})))
        if "itunes.apple.com/lookup" in url:
            rows = self.upc.get((params or {}).get("country", ""), [])
            return {"resultCount": len(rows), "results": [
                {"wrapperType": "collection", "collectionName": n, "artistName": "Fake Artist", "artworkUrl100": u,
                 "releaseDate": "2024-06-07T07:00:00Z"} for n, u in rows]}
        if "api.deezer.com/album/upc:" in url:
            if self.deezer_upc is None:
                return {"error": {"type": "DataException", "message": "no data", "code": 800}}
            return self.deezer_upc
        if "api.deezer.com/search/album" in url:
            return {"data": [{"id": i, "title": t, "artist": {"name": a}, "release_date": "2024-06-07",
                              "cover_medium": DZ_COVER.format(250, 250), "cover_xl": DZ_COVER.format(1000, 1000)}
                             for i, (t, a) in enumerate(self.deezer_search, 1)], "total": len(self.deezer_search)}
        return super().get_json(url, params)


def dz_album(title="Fake Album"):
    return {"id": 42, "title": title, "artist": {"name": "Fake Artist"}, "release_date": "2024-06-07",
            "cover_medium": DZ_COVER.format(250, 250), "cover_xl": DZ_COVER.format(1000, 1000)}


def store_fetcher(toc, **kw):
    pics = {"https://is1-ssl.mzstatic.com/image/jp/Music/upc/": ITUNES_UPC_PINK,
            "https://cdn-images.dzcdn.net/images/cover/aaaa/1000x1000": DEEZER_XL_PURPLE,
            "https://cdn-images.dzcdn.net/images/cover/aaaa/250x250": DEEZER_RED,
            "https://is1-ssl.mzstatic.com/image/jp/": ITUNES_GREEN, "https://is1-ssl.mzstatic.com/image/us/": ITUNES_RED,
            CAA_G: GROUP_BLUE, CAA_R: RELEASE_GREY}
    payload = release_json(cd_meta.disc_id(toc), toc, **kw.pop("release", {}))
    kw.setdefault("itunes", {})
    return StoreFetcher(payload, pictures=pics, **kw)


def test_clean_barcode_accepts_only_12_or_13_digits():
    from moum_player.library.cover_fetch import clean_barcode

    assert clean_barcode("4943674402915") == "4943674402915" and clean_barcode(" 4943-6744 02915 ") == "4943674402915"
    assert clean_barcode("012345678905") == "012345678905"
    for bad in ("", None, "12345", "49436744029150", "494367440291X", "4943674402915; DROP", "４９４３６７４４０２９１５"):
        assert clean_barcode(bad) == ""


def test_release_carries_barcode_and_top_voted_genre():
    toc = small_toc(3)
    did = cd_meta.disc_id(toc)
    g = {"genres": [{"name": "pop", "count": 2}, {"name": "dance-pop", "count": 7}, {"name": "electronic", "count": 3}]}
    data = release_json(did, toc, barcode=" 4943 6744 02915")
    data["releases"][0]["release-group"].update(g)
    r = cd_meta.parse_discid_response(data, did, toc)[0]
    assert r.barcode == BARCODE and r.genre == "Dance-Pop"                    # the group's most voted genre
    # the release's own genres count too; a bad barcode is dropped
    data = release_json(did, toc, barcode="not a barcode", genres=[{"name": "hip hop", "count": 9}])
    data["releases"][0]["release-group"].update(g)
    r = cd_meta.parse_discid_response(data, did, toc)[0]
    assert r.barcode == "" and r.genre == "Hip Hop"
    # no genres: the most voted tag; no tags: nothing
    data = release_json(did, toc, tags=[{"name": "j-pop", "count": 1}, {"name": "idol", "count": 4}])
    assert cd_meta.parse_discid_response(data, did, toc)[0].genre == "Idol"
    assert cd_meta.parse_discid_response(release_json(did, toc), did, toc)[0].genre == ""


def test_lookup_asks_for_genres_and_tags():
    toc = small_toc(3)
    f = FakeFetcher(release_json(cd_meta.disc_id(toc), toc))
    cd_meta.lookup(toc, f)
    assert "genres" in f.urls[0] and "tags" in f.urls[0]


def test_itunes_upc_lookup_sends_only_a_valid_barcode_and_marks_exact_matches():
    from moum_player.library import cover_fetch as cf

    f = store_fetcher(small_toc(3), upc={"jp": [("Fake Album", UPC_JP)]})
    got = cf.itunes_upc_candidates(BARCODE, f, "jp")
    assert [(c.kind, c.source, c.title) for c in got] == [("itunes_upc", "itunes", "Fake Album")]
    assert f.asked[0][0] == "https://itunes.apple.com/lookup"
    assert f.asked[0][1] == {"upc": BARCODE, "entity": "album", "country": "jp"}
    assert got[0].full_url.endswith("/1000x1000bb.jpg")
    assert cf.itunes_upc_candidates("123", f, "jp") == [] and len(f.asked) == 1       # invalid: nothing is sent


def test_deezer_by_barcode_and_by_name():
    from moum_player.library import cover_fetch as cf

    f = store_fetcher(small_toc(3), deezer_upc=dz_album(),
                      deezer_search=[("Fake Album (Deluxe)", "Fake Artist"), ("Other Record", "Fake Artist"),
                                     ("Fake Album", "Somebody Else"), ("Fake Album", "FAKE ARTIST feat. X")])
    up = cf.deezer_upc_candidates(BARCODE, f)
    assert [(c.kind, c.source) for c in up] == [("deezer_upc", "deezer")]
    assert up[0].full_url.endswith("1000x1000-000000-80-0-0.jpg") and up[0].thumb_url.endswith("250x250-000000-80-0-0.jpg")
    assert f.asked[0][0] == f"https://api.deezer.com/album/upc:{BARCODE}"
    found = cf.deezer_candidates("Fake Artist", "Fake Album", f)
    assert [c.title for c in found] == ["Fake Album (Deluxe)", "Fake Album"]         # title matches; the artist is loose
    assert [c.artist for c in found] == ["Fake Artist", "FAKE ARTIST feat. X"]
    assert f.asked[-1][1]["q"] == 'artist:"Fake Artist" album:"Fake Album"'
    n = len(f.asked)
    assert cf.deezer_upc_candidates("1", f) == [] and len(f.asked) == n              # invalid barcode: nothing is sent
    nothing = store_fetcher(small_toc(3))
    assert cf.deezer_upc_candidates(BARCODE, nothing) == []                          # Deezer's "no data" answer
    no_pic = dz_album()
    no_pic["cover_xl"] = no_pic["cover_medium"] = "https://cdn-images.dzcdn.net/images/cover//1000x1000-000000-80-0-0.jpg"
    assert cf.deezer_upc_candidates(BARCODE, store_fetcher(small_toc(3), deezer_upc=no_pic)) == []


def test_candidate_order_is_barcode_then_text_then_group_then_release():
    from moum_player.library import cover_fetch
    from moum_player.library.cover_fetch import CoverCandidate

    def c(kind, url=""):
        return CoverCandidate("x", url or kind, "", kind=kind)

    shuffled = [c("release"), c("group"), c("deezer"), c("itunes"), c("deezer_upc"), c("itunes_upc"), c("itunes", "b"),
                c("unknown")]
    assert [x.kind for x in cd_meta.order_candidates(shuffled)] == [
        "itunes_upc", "deezer_upc", "itunes", "itunes", "deezer", "group", "release", "unknown"]
    assert cd_meta.default_candidate(shuffled).kind == "itunes_upc"
    assert cd_meta.default_candidate([c("release"), c("deezer")]).kind == "deezer"
    assert cd_meta.order_candidates is cover_fetch.order_candidates                   # one ordering function


def test_gather_covers_with_a_barcode_ranks_exact_matches_first():
    toc = small_toc(3)
    did = cd_meta.disc_id(toc)
    rel = cd_meta.parse_discid_response(release_json(did, toc, barcode=BARCODE), did, toc)[0]
    f = store_fetcher(toc, upc={"jp": [("Fake Album", UPC_JP)]}, deezer_upc=dz_album(),
                      itunes={"jp": [("Fake Album", IT_JP)], "": [("Fake Album (Deluxe)", IT_DEF)]},
                      deezer_search=[("Fake Album", "Fake Artist")])
    cands = cd_meta.gather_covers(rel, f)
    # the Deezer text match is the same picture as the Deezer barcode match: shown once
    assert [c.kind for c in cands] == ["itunes_upc", "deezer_upc", "itunes", "itunes", "group", "release"]
    assert cands[0].full == ITUNES_UPC_PINK and cands[1].full == DEEZER_XL_PURPLE and cands[1].thumb == DEEZER_RED
    assert cd_meta.default_candidate(cands).kind == "itunes_upc"
    lookups = [p.get("country", "") for u, p in f.asked if u.endswith("itunes.apple.com/lookup")]
    assert lookups == ["jp", ""]                                                       # the release's store, then default
    assert all(p["upc"] == BARCODE for u, p in f.asked if u.endswith("/lookup"))


def test_without_a_barcode_nothing_is_looked_up_by_barcode_and_text_matches_lead():
    toc = small_toc(3)
    f = store_fetcher(toc, itunes={"jp": [("Fake Album", IT_JP)]}, deezer_search=[("Fake Album", "Fake Artist")])
    rel = _mb_release(toc)
    assert rel.barcode == ""
    cands = cd_meta.gather_covers(rel, f)
    assert [c.kind for c in cands] == ["itunes", "deezer", "group", "release"]
    assert not any("/lookup" in u or "upc:" in u for u, _p in f.asked)


def test_a_deezer_failure_does_not_hide_the_other_candidates():
    from moum_player.library.online_lookup import OfflineError

    class DeezerDown(StoreFetcher):
        def get_json(self, url, params=None):
            if "deezer.com" in url:
                raise OfflineError("503 Service Unavailable")
            return super().get_json(url, params)

    toc = small_toc(3)
    f = DeezerDown(release_json(cd_meta.disc_id(toc), toc), itunes={"jp": [("Fake Album", IT_JP)]},
                   pictures={"https://is1-ssl.mzstatic.com/image/jp/": ITUNES_GREEN, CAA_G: GROUP_BLUE})
    assert [c.kind for c in cd_meta.gather_covers(_mb_release(toc), f)] == ["itunes", "group"]


def test_window_labels_and_default_for_barcode_matches(qtbot, deck, monkeypatch):
    toc = small_toc(3, secs=2)
    win = build(qtbot, FakeBackend(toc))
    f = store_fetcher(toc, release={"barcode": BARCODE}, upc={"jp": [("Fake Album", UPC_JP)]}, deezer_upc=dz_album())
    w = open_window(qtbot, win, f, monkeypatch)
    qtbot.waitUntil(lambda: w.cover is not None, timeout=5000)
    assert [b.toolTip() for b in w.thumb_btns] == ["iTunes · barcode match", "Deezer · barcode match",
                                                   "MusicBrainz · release group", "MusicBrainz · release"]
    assert w.cand_index == 0 and w.cover == ITUNES_UPC_PINK
    i18n.set_language("ja")
    try:
        assert w._source_label(w.cands[0]) == "iTunes · バーコード一致"
        assert w._source_label(w.cands[1]) == "Deezer · バーコード一致"
        w.cands[1].kind = "deezer"
        assert w._source_label(w.cands[1]) == "Deezer"
    finally:
        i18n.set_language("en")
    w.close()


def test_genre_is_prefilled_editable_and_written_into_the_files(qtbot, deck, monkeypatch):
    toc = small_toc(2, secs=2)
    win = build(qtbot, FakeBackend(toc))
    payload = release_json(cd_meta.disc_id(toc), toc)
    payload["releases"][0]["release-group"]["genres"] = [{"name": "dance-pop", "count": 5}, {"name": "pop", "count": 2}]
    w = open_window(qtbot, win, FakeFetcher(payload), monkeypatch)
    assert w.f_genre.text() == "Dance-Pop" and w.f_genre.isEnabled()
    calls = []
    w.encoder = functools.partial(stub_encoder, calls=calls)
    w.fmt = "wav"
    qtbot.waitUntil(lambda: w.cover_state != "loading", timeout=5000)
    w.start()
    qtbot.waitUntil(lambda: w.state == "done", timeout=15000)
    assert {c["tags"]["genre"] for c in calls} == {"Dance-Pop"}
    w.close()
    # edited by the user before the rip
    cd_meta.clear_cache()
    win2 = build(qtbot, FakeBackend(toc))
    w2 = open_window(qtbot, win2, FakeFetcher(payload), monkeypatch)
    w2.f_genre.setText("J-Pop")
    qtbot.waitUntil(lambda: w2.cover_state != "loading", timeout=5000)
    calls2 = []
    w2.encoder = functools.partial(stub_encoder, calls=calls2)
    w2.fmt = "wav"
    w2.start()
    qtbot.waitUntil(lambda: w2.state == "done", timeout=15000)
    assert {c["tags"]["genre"] for c in calls2} == {"J-Pop"}
    w2.close()


def test_no_genre_leaves_the_field_empty(qtbot, deck, monkeypatch):
    toc = small_toc(2, secs=2)
    win = build(qtbot, FakeBackend(toc))
    w = open_window(qtbot, win, FakeFetcher(release_json(cd_meta.disc_id(toc), toc)), monkeypatch)
    assert w.f_genre.text() == ""
    calls = []
    w.encoder = functools.partial(stub_encoder, calls=calls)
    w.fmt = "wav"
    qtbot.waitUntil(lambda: w.cover_state != "loading", timeout=5000)   # Start is off while the cover loads
    w.start()
    qtbot.waitUntil(lambda: w.state == "done", timeout=15000)
    assert all(not c["tags"].get("genre") for c in calls)
    w.close()


def _cdtext():
    return cdrom.CdText("Disc Album", "Disc Artist", {1: "Disc One", 2: "Disc Two"}, {1: "Disc Artist", 2: "Disc Guest"})


def test_cdtext_prefills_the_window_when_musicbrainz_has_no_match(qtbot, deck, monkeypatch):
    toc = small_toc(3, secs=2)
    backend = FakeBackend(toc)
    backend.cdtext = _cdtext()
    win = build(qtbot, backend)
    w = open_window(qtbot, win, FakeFetcher(not_found=True), monkeypatch)
    assert w.f_album.text() == "Disc Album" and w.f_artist.text() == "Disc Artist"
    assert [r.title.text() for r in w.rows] == ["Disc One", "Disc Two", ""]
    assert [r.artist.text() for r in w.rows] == ["", "Disc Guest", ""]
    assert "CD-Text" in w.disc_status.text() and w.state == "ready"
    w.close()


def test_musicbrainz_wins_over_cdtext_which_fills_only_the_gaps_in_the_window(qtbot, deck, monkeypatch):
    toc = small_toc(3, secs=2)
    backend = FakeBackend(toc)
    backend.cdtext = _cdtext()
    win = build(qtbot, backend)
    payload = release_json(cd_meta.disc_id(toc), toc)
    payload["releases"][0]["media"][0]["tracks"][2]["title"] = ""
    payload["releases"][0]["media"][0]["tracks"][2]["recording"]["title"] = ""
    w = open_window(qtbot, win, FakeFetcher(payload), monkeypatch)
    assert w.f_album.text() == "Fake Album" and w.f_artist.text() == "Fake Artist"
    assert [r.title.text() for r in w.rows] == ["Song 1", "Song 2", ""]                # track 3 has no text on the disc
    assert "Found on MusicBrainz" in w.disc_status.text()
    w.close()


def test_cdtext_fills_a_musicbrainz_gap_without_changing_the_cached_release(qtbot, deck, monkeypatch):
    toc = small_toc(3, secs=2)
    backend = FakeBackend(toc)
    backend.cdtext = cdrom.CdText("", "", {3: "Disc Three"}, {})
    win = build(qtbot, backend)
    payload = release_json(cd_meta.disc_id(toc), toc)
    payload["releases"][0]["media"][0]["tracks"][2]["title"] = ""
    payload["releases"][0]["media"][0]["tracks"][2]["recording"]["title"] = ""
    w = open_window(qtbot, win, FakeFetcher(payload), monkeypatch)
    assert [r.title.text() for r in w.rows] == ["Song 1", "Song 2", "Disc Three"]
    assert cd_meta.lookup(toc, FakeFetcher(offline=True)).releases[0].tracks[2].title == ""
    w.close()


def test_a_drive_that_errors_on_cdtext_just_has_none(qtbot, deck, monkeypatch):
    toc = small_toc(2, secs=2)
    backend = FakeBackend(toc)
    backend.cdtext_error = OSError(1, "Incorrect function")
    win = build(qtbot, backend)
    w = open_window(qtbot, win, FakeFetcher(not_found=True), monkeypatch)
    assert w.state == "ready" and w.f_album.text() == "" and "CD-Text" not in w.disc_status.text()
    assert w.cdtext is None
    w.close()
    assert cd_import_window._read_cdtext(object()) is None                            # a device that cannot say


def test_cdtext_and_barcode_strings_are_japanese():
    i18n.set_language("ja")
    try:
        for t in ("This disc is not on MusicBrainz. The details come from the disc's CD-Text; check them.",
                  "barcode match", "Include albums that already have a cover", "another edition"):
            assert i18n.tr(t) != t
        assert i18n.tr("Include albums that already have a cover") == "ジャケットがあるアルバムも含める"
        assert i18n.tr("Deezer") == "Deezer"
    finally:
        i18n.set_language("en")
