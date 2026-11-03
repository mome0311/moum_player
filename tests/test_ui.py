"""MainWindow in the offscreen Qt platform, synthetic deck DB in tmp, NullOutput (no audio device)."""
import hashlib
import sqlite3

import numpy as np
import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from moum_player import paths
from moum_player.audio.devices import DeviceInfo
from moum_player.audio.engine import PLAYING, STOPPED, PlayerEngine
from moum_player.audio.output import NullOutput
from moum_player.library import deck_reader
from moum_player.settings import Settings
from moum_player.ui import i18n, theme
from moum_player.ui.main_window import MainWindow
from synth import make_deck_db, random_tracks, write_audio


@pytest.fixture
def audio_dir(tmp_path):
    d = tmp_path / "music"
    d.mkdir()
    return d


@pytest.fixture
def deck(audio_dir, deck_db_path):
    """A small library whose first tracks point at real (tiny) audio files."""
    tracks = []
    for i in range(6):
        f = write_audio(audio_dir / f"{i}.wav", 8000 * 3, 8000, value=0.1 * (i + 1), subtype="FLOAT")
        tracks.append({"rel_path": str(f), "title": f"Song {i}", "artist": "Alpha" if i < 4 else "Beta",
                       "album": "First" if i < 3 else "Second", "duration_sec": 3.0, "track_number": i % 3 + 1,
                       "year": 2000 + i})
    tracks.append({"rel_path": str(audio_dir / "vid.m4a"), "title": "Needs ffmpeg", "artist": "Beta", "album": "Second"})
    tracks += random_tracks(100, root=str(audio_dir / "x"))
    make_deck_db(deck_db_path, tracks, [("Mix", [3, 1, 2]), ("Empty", [])])
    return deck_db_path


def build(qtbot, settings=None, devices=()):
    settings = settings or Settings()
    engine = PlayerEngine(output_factory=lambda: NullOutput(8000), threaded=False)
    win = MainWindow(settings, engine, device_lister=lambda: list(devices))
    qtbot.addWidget(win)
    return win


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def test_songs_view_lists_and_filters(qtbot, deck):
    win = build(qtbot)
    pane = win.songs_pane
    assert pane.tmodel.rowCount() == 107
    assert win.banner.isHidden()
    win.search.setText("song 3")
    win._search_timer.stop()
    win.refresh()
    assert [t.title for t in pane.tmodel.tracks] == ["Song 3"]
    win.search.setText("")
    win.refresh()
    assert pane.tmodel.rowCount() == 107


def test_search_timer_debounces_and_applies(qtbot, deck):
    win = build(qtbot)
    win.search.setText("beta needs")
    qtbot.waitUntil(lambda: win.songs_pane.tmodel.rowCount() == 1, timeout=2000)


def test_sorting_combo_button_and_header(qtbot, deck):
    win = build(qtbot)
    win.sort_combo.setCurrentIndex(win.sort_combo.findData("duration"))
    durs = [t.duration for t in win.songs_pane.tmodel.tracks]
    assert durs == sorted(durs)
    win.desc_btn.setChecked(True)
    durs = [t.duration for t in win.songs_pane.tmodel.tracks]
    assert durs == sorted(durs, reverse=True)
    win.songs_pane._header_clicked(1)               # Title header
    assert win.sort_key == "title" and win.sort_combo.currentData() == "title" and not win.desc_btn.isChecked()
    win.songs_pane._header_clicked(1)               # again: reverses
    assert win.sort_desc is True
    assert win.settings.get("sort_key") == "title" and win.settings.get("sort_desc") is True


def test_albums_artists_playlists_views(qtbot, deck):
    win = build(qtbot)
    win.set_view("albums")
    gm, gv, tp, _ = win.groups["albums"]
    names = [a.name for a in gm.rows]
    assert "First" in names and "Second" in names
    row = names.index("First")
    gv.setCurrentIndex(gm.index(row, 0))
    assert [t.title for t in tp.tmodel.tracks] == ["Song 0", "Song 1", "Song 2"]
    win.set_view("artists")
    gm, gv, tp, _ = win.groups["artists"]
    gv.setCurrentIndex(gm.index([a.name for a in gm.rows].index("Beta"), 0))
    assert {t.title for t in tp.tmodel.tracks} == {"Song 4", "Song 5", "Needs ffmpeg"}
    win.set_view("playlists")
    gm, gv, tp, _ = win.groups["playlists"]
    gv.setCurrentIndex(gm.index([p.name for p in gm.rows].index("Mix"), 0))
    assert [t.title for t in tp.tmodel.tracks] == ["Song 2", "Song 0", "Song 1"]       # playlist order kept
    gv.setCurrentIndex(gm.index([p.name for p in gm.rows].index("Empty"), 0))
    assert tp.tmodel.rowCount() == 0


def test_search_filters_group_views(qtbot, deck):
    win = build(qtbot)
    win.set_view("albums")
    win.search.setText("song 4")
    win.refresh()
    gm, gv, tp, _ = win.groups["albums"]
    assert [a.name for a in gm.rows] == ["Second"] and [t.title for t in tp.tmodel.tracks] == ["Song 4"]
    assert gm.counts == [1]


def test_double_click_plays_whole_list_from_row(qtbot, deck):
    win = build(qtbot)
    win.search.setText("song")
    win.refresh()
    tracks = win.songs_pane.tmodel.tracks
    assert 6 <= len(tracks) <= 107
    row = next(i for i, t in enumerate(tracks) if t.title == "Song 2")
    win.songs_pane.activated_row.emit(row)
    assert win.engine.state == PLAYING
    assert win.engine.queue.current.title == "Song 2" and len(win.engine.queue) == len(tracks)
    win.tick()
    assert win.now_title.text() == "Song 2"
    assert win.songs_pane.tmodel.current_id == tracks[row].id
    assert win.play_btn.icon().cacheKey() != 0


def test_playback_through_window_tick(qtbot, deck):
    win = build(qtbot)
    win.search.setText("song")
    win.refresh()
    win.songs_pane.activated_row.emit(0)
    out = win.engine._output
    first = out.pull(4000)
    win.tick()
    assert np.count_nonzero(first[:, 0]) == 4000
    assert win.pos_label.text() == "0:00" and win.dur_label.text() == "0:03"
    win.play_btn.click()                       # pause
    assert win.engine.state == "paused"
    win.play_btn.click()
    assert win.engine.state == PLAYING
    win.next_btn.click()
    assert win.engine.queue.current_index == 1
    # seek slider: release at 50 %
    win.seek_slider.setValue(500)
    win.seek_slider.sliderReleased.emit()
    assert abs(win.engine.position() - 1.5) < 0.01


def test_unplayable_format_marked_and_reports_status(qtbot, deck, monkeypatch):
    from moum_player.audio import sources
    monkeypatch.setattr(sources, "find_ffmpeg", lambda: None)
    win = build(qtbot)
    win.search.setText("needs ffmpeg")
    win.refresh()
    model = win.songs_pane.tmodel
    assert not model.is_playable(model.tracks[0].path)
    assert "ffmpeg" in model.data(model.index(0, 1), Qt.ItemDataRole.ToolTipRole)
    win.songs_pane.activated_row.emit(0)
    win.tick()
    assert win.engine.state == STOPPED
    assert "ffmpeg" in win.statusBar().currentMessage()


def test_missing_library_shows_banner_not_crash(qtbot):
    win = build(qtbot)
    assert win.cache.status == "missing" and win.songs_pane.tmodel.rowCount() == 0
    assert (not win.banner.isHidden()) and "moum deck" in win.banner.text()
    for v in ("albums", "artists", "playlists", "queue", "songs"):
        win.set_view(v)
    win.search.setText("x")
    win.refresh()


def test_locked_library_keeps_previous_data(qtbot, deck, monkeypatch):
    win = build(qtbot)
    assert win.songs_pane.tmodel.rowCount() == 107
    monkeypatch.setattr(deck_reader, "BUSY_TIMEOUT_SEC", 0.05)
    other = sqlite3.connect(deck, isolation_level=None)
    other.execute("BEGIN EXCLUSIVE")
    try:
        win.load_library(force=True)
    finally:
        other.execute("ROLLBACK")
        other.close()
    assert win.songs_pane.tmodel.rowCount() == 107          # still showing the old list
    assert (not win.banner.isHidden()) and "busy" in win.banner.text()
    win.load_library(force=True)
    assert win.banner.isHidden()


def test_locked_library_at_startup_is_empty_with_message(qtbot, deck, monkeypatch):
    monkeypatch.setattr(deck_reader, "BUSY_TIMEOUT_SEC", 0.05)
    other = sqlite3.connect(deck, isolation_level=None)
    other.execute("BEGIN EXCLUSIVE")
    try:
        win = build(qtbot)
    finally:
        other.execute("ROLLBACK")
        other.close()
    assert win.songs_pane.tmodel.rowCount() == 0 and (not win.banner.isHidden())
    win.load_library()                                       # next poll succeeds
    assert win.songs_pane.tmodel.rowCount() == 107


def test_library_reload_detects_deck_changes(qtbot, deck):
    win = build(qtbot)
    n = win.songs_pane.tmodel.rowCount()
    win.load_library()                                       # unchanged: no re-read
    c = sqlite3.connect(deck)                                # "deck" adds a track
    c.execute("INSERT INTO tracks (rel_path, title, artist, album, added_at) VALUES ('C:/n.wav','Brand New','Z','Z','2026-02-01')")
    c.commit()
    c.close()
    win.load_library()
    assert win.songs_pane.tmodel.rowCount() == n + 1


def _count_reads(monkeypatch):
    from moum_player.ui import main_window
    calls = []
    real = main_window.read_library

    def spy(p):
        calls.append(p)
        return real(p)

    monkeypatch.setattr(main_window, "read_library", spy)
    return calls


def test_library_reload_detects_wal_commits(qtbot, deck, monkeypatch):
    c = sqlite3.connect(deck)                                # deck (WAL) stays open, like moum deck
    assert c.execute("PRAGMA journal_mode=WAL").fetchone()[0] == "wal"
    try:
        win = build(qtbot)
        n = win.songs_pane.tmodel.rowCount()
        calls = _count_reads(monkeypatch)
        for _ in range(3):
            win.load_library()                               # no change, our own reads: no re-read
        assert calls == []
        c.execute("INSERT INTO tracks (rel_path, title, added_at) VALUES ('C:/w.wav','Wal New','2026-02-01')")
        c.commit()
        win.load_library()
        assert win.songs_pane.tmodel.rowCount() == n + 1 and len(calls) == 1
        win.load_library()
        assert len(calls) == 1
    finally:
        c.close()
    assert win._deck_watch.armed
    win.close()
    assert not win._deck_watch.armed                         # connection closed on exit


def test_reload_poll_does_not_wait_on_locked_db(qtbot, deck, monkeypatch):
    monkeypatch.setattr(deck_reader, "BUSY_TIMEOUT_SEC", 0.05)
    win = build(qtbot)
    n = win.songs_pane.tmodel.rowCount()
    other = sqlite3.connect(deck, isolation_level=None)
    other.execute("BEGIN EXCLUSIVE")
    try:
        import time
        t0 = time.perf_counter()
        win.load_library()                                   # poll is skipped, nothing re-read
        assert time.perf_counter() - t0 < 0.3
        other.execute("INSERT INTO tracks (rel_path, title, added_at) VALUES ('C:/l.wav','L','2026-02-01')")
    finally:
        other.execute("COMMIT")
        other.close()
    assert win.songs_pane.tmodel.rowCount() == n and win.banner.isHidden()
    win.load_library()
    assert win.songs_pane.tmodel.rowCount() == n + 1


def test_failed_reload_after_change_is_retried(qtbot, deck, monkeypatch):
    from moum_player.library.models import LOCKED, LibraryData
    from moum_player.ui import main_window
    win = build(qtbot)
    n = win.songs_pane.tmodel.rowCount()
    c = sqlite3.connect(deck)
    c.execute("INSERT INTO tracks (rel_path, title, added_at) VALUES ('C:/r.wav','R','2026-02-01')")
    c.commit()
    c.close()
    real = main_window.read_library
    monkeypatch.setattr(main_window, "read_library", lambda p: LibraryData(db_path=str(p), status=LOCKED))
    win.load_library()                                       # change seen, but the read fails
    assert win.songs_pane.tmodel.rowCount() == n and "busy" in win.banner.text()
    assert not win._deck_watch.armed                         # the file is not held while unreadable
    monkeypatch.setattr(main_window, "read_library", real)
    win.load_library()                                       # retried although nothing new was committed
    assert win.songs_pane.tmodel.rowCount() == n + 1 and win.banner.isHidden()


def test_window_never_modifies_deck_db(qtbot, deck, audio_dir):
    before, listing = sha(deck), sorted(p.name for p in deck.parent.iterdir())
    win = build(qtbot)
    win.search.setText("song")
    win.refresh()
    win.songs_pane.activated_row.emit(0)
    for v in ("albums", "artists", "playlists", "queue"):
        win.set_view(v)
    win.load_library(force=True)
    win.close()
    assert sha(deck) == before and sorted(p.name for p in deck.parent.iterdir()) == listing


def test_theme_toggle_applies_and_persists(qtbot, deck):
    win = build(qtbot)
    win.set_theme("dark")
    assert theme.current_name() == "dark" and "#171410" in QApplication.instance().styleSheet()
    assert Settings().get("theme") == "dark"
    win.set_theme("light")
    assert "#d4ccc3" in QApplication.instance().styleSheet() and Settings().get("theme") == "light"
    win.grab()                                               # renders without error


def test_language_switch_translates_descriptions(qtbot):
    win = build(qtbot)
    assert "No library found" in win.banner.text()
    win.set_language("ja")
    assert "ライブラリが見つかりません" in win.banner.text()
    assert win.nav.item(0).text() == "Songs"                 # labels stay English
    assert Settings().get("language") == "ja"
    win.set_language("en")
    assert "No library found" in win.banner.text()


def test_shuffle_repeat_volume_persist(qtbot, deck):
    win = build(qtbot)
    win.shuffle_btn.click()
    assert win.engine.queue.shuffle and win.settings.get("shuffle") is True
    win.repeat_btn.click()
    assert win.engine.queue.repeat == "all"
    win.repeat_btn.click()
    assert win.engine.queue.repeat == "one"
    win.repeat_btn.click()
    assert win.engine.queue.repeat == "off" and not win.repeat_btn.isChecked()
    win.volume_slider.setValue(30)
    assert abs(win.engine.volume - 0.3) < 1e-9
    win.close()
    s = Settings()
    assert s.get("shuffle") is True and s.get("repeat") == "off" and abs(s.get("volume") - 0.3) < 1e-9
    win2 = build(qtbot)
    assert win2.engine.queue.shuffle and win2.volume_slider.value() == 30


def test_output_device_selection(qtbot, deck):
    devs = [DeviceInfo(0, "Speakers", "MME", 44100, 2), DeviceInfo(1, "Speakers", "Windows WASAPI", 48000, 2),
            DeviceInfo(2, "Speakers", "Windows WDM-KS", 48000, 2)]
    win = build(qtbot, devices=devs)
    assert [win.device_combo.itemText(i) for i in range(win.device_combo.count())] == \
        ["System default", "Speakers (MME)", "Speakers (Windows WASAPI)"]
    win.device_combo.setCurrentIndex(2)
    assert win.engine.device == ("Speakers", "Windows WASAPI")
    assert Settings().get("output_device") == {"name": "Speakers", "hostapi": "Windows WASAPI"}
    win2 = build(qtbot, devices=devs)                          # remembered by (name, host API)
    assert win2.device_combo.currentText() == "Speakers (Windows WASAPI)" and win2.engine.device == ("Speakers", "Windows WASAPI")
    win3 = build(qtbot, devices=[])                            # saved device unplugged: system default
    assert win3.device_combo.currentIndex() == 0 and win3.engine.device is None


def test_queue_view_and_enqueue(qtbot, deck):
    win = build(qtbot)
    win.search.setText("song")
    win.refresh()
    win.songs_pane.activated_row.emit(0)
    n = len(win.engine.queue)
    win._enqueue(win.songs_pane.tmodel.tracks[:2], next_up=True)
    win._enqueue(win.songs_pane.tmodel.tracks[:1], next_up=False)
    assert len(win.engine.queue) == n + 3
    win.set_view("queue")
    assert win.queue_list.count() == n + 3 and win.queue_list.item(0).text().startswith(">")
    win.queue_list.itemDoubleClicked.emit(win.queue_list.item(2))
    assert win.engine.queue.current_index == 2


def test_media_key_actions_reach_engine(qtbot, deck):
    from moum_player.platform.mediakeys import MediaKeys

    class Api:
        def register(self, i, vk): return True
        def unregister(self, i): pass

    win = build(qtbot)
    keys = MediaKeys(lambda a: {"toggle": win.engine.toggle, "next": win.engine.next}[a](), api=Api(), backend="hotkey")
    import moum_player.platform.mediakeys as mk
    mk.sys.platform, saved = "win32", mk.sys.platform
    try:
        keys.start()
    finally:
        mk.sys.platform = saved
    win.search.setText("song")
    win.refresh()
    win.songs_pane.activated_row.emit(0)
    keys.dispatch(mk.WM_HOTKEY, 0x6D01)
    assert win.engine.state == "paused"
    keys.dispatch(mk.WM_HOTKEY, 0x6D02)
    assert win.engine.queue.current_index == 1
    keys.stop()


def test_close_stops_engine_and_saves(qtbot, deck):
    win = build(qtbot)
    win.search.setText("song")
    win.refresh()
    win.songs_pane.activated_row.emit(0)
    win.set_view("albums")
    win.close()
    assert win.engine.state == STOPPED
    assert Settings().get("last_view") == "albums"
