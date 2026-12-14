"""MainWindow in the offscreen Qt platform, synthetic deck DB in tmp, NullOutput (no audio device).
(Moved to the U1 layout: the sort combo is gone - the column header sorts; the status bar is gone -
errors are toasts; the Queue view is the Up next panel; the device combo is the device pill.)"""
import hashlib
import sqlite3

import numpy as np
import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from conftest import register_cjk_fonts
from moum_player.audio.devices import DeviceInfo
from moum_player.audio.engine import PLAYING, STOPPED, PlayerEngine
from moum_player.audio.output import NullOutput
from moum_player.library import deck_reader
from moum_player.settings import Settings
from moum_player.ui import theme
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
    register_cjk_fonts()
    settings = settings or Settings()
    engine = PlayerEngine(output_factory=lambda: NullOutput(8000), threaded=False)
    win = MainWindow(settings, engine, device_lister=lambda: list(devices))
    qtbot.addWidget(win)
    return win


def search(win, text):
    win.search.setText(text)
    win._search_timer.stop()
    win.refresh()


def titles(win):
    return [t.title for t in win.songs_pane.tmodel.tracks]


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def test_songs_view_lists_and_filters(qtbot, deck):
    win = build(qtbot)
    pane = win.songs_pane
    assert pane.tmodel.rowCount() == 107
    assert win.banner.isHidden()
    search(win, "song 3")
    assert titles(win) == ["Song 3"]
    search(win, "")
    assert pane.tmodel.rowCount() == 107


def test_search_timer_debounces_and_applies(qtbot, deck):
    win = build(qtbot)
    win.search.setText("beta needs")
    qtbot.waitUntil(lambda: win.songs_pane.tmodel.rowCount() == 1, timeout=2000)


def test_sorting_by_column_header(qtbot, deck):
    win = build(qtbot)
    hdr = win.page.songs.header
    hdr.click_column("time")
    durs = [t.duration for t in win.songs_pane.tmodel.tracks]
    assert durs == sorted(durs) and win.sort_key == "duration" and not win.sort_desc
    hdr.click_column("time")                                  # again: reverses
    durs = [t.duration for t in win.songs_pane.tmodel.tracks]
    assert durs == sorted(durs, reverse=True) and win.sort_desc
    hdr.click_column("title")
    assert win.sort_key == "title" and not win.sort_desc
    hdr.click_column("title")
    assert win.sort_desc is True
    assert win.settings.get("sort_key") == "title" and win.settings.get("sort_desc") is True


def test_albums_artists_playlists_views(qtbot, deck):
    win = build(qtbot)
    win.set_view("albums")
    assert win.page.page() == "grid"
    names = [c.title for c in win.grid.cmodel.cards]
    assert "First" in names and "Second" in names
    win._card_activated(win.grid.cmodel.cards[names.index("First")])
    assert win.page.page() == "album"
    assert [t.title for t in win.album_pane.tmodel.tracks] == ["Song 0", "Song 1", "Song 2"]
    win.set_view("artists")
    cards = win.grid.cmodel.cards
    win._card_activated(cards[[c.title for c in cards].index("Beta")])
    assert win.page.page() == "songs" and set(titles(win)) == {"Song 4", "Song 5", "Needs ffmpeg"}
    win.set_view("playlists")
    cards = win.grid.cmodel.cards
    win._card_activated(cards[[c.title for c in cards].index("Mix")])
    assert titles(win) == ["Song 2", "Song 0", "Song 1"]          # playlist order kept
    empty = next(p for p in win.cache.playlists if p.name == "Empty")
    win.open_playlist(empty.id)
    assert win.songs_pane.tmodel.rowCount() == 0


def test_search_filters_group_views(qtbot, deck):
    win = build(qtbot)
    win.set_view("albums")
    search(win, "song 4")
    assert [c.title for c in win.grid.cmodel.cards] == ["Second"]
    win._card_activated(win.grid.cmodel.cards[0])
    search(win, "song 4")
    assert [t.title for t in win.album_pane.tmodel.tracks] == ["Song 4"]


def test_double_click_plays_whole_list_from_row(qtbot, deck):
    win = build(qtbot)
    search(win, "song")
    tracks = win.songs_pane.tmodel.tracks
    assert 6 <= len(tracks) <= 107
    row = next(i for i, t in enumerate(tracks) if t.title == "Song 2")
    win.songs_pane.activated_row.emit(row)
    assert win.engine.state == PLAYING
    assert win.engine.queue.current.title == "Song 2" and len(win.engine.queue) == len(tracks)
    win.tick()
    assert win.transport.now_title() == "Song 2"
    assert win.songs_pane.tmodel.current_id == tracks[row].id
    assert win.play_btn.glyph == "pause" and win.play_btn.icon().cacheKey() != 0


def test_playback_through_window_tick(qtbot, deck):
    win = build(qtbot)
    search(win, "song")
    win.songs_pane.activated_row.emit(0)
    out = win.engine._output
    first = out.pull(4000)
    win.tick()
    assert np.count_nonzero(first[:, 0]) == 4000
    assert win.pos_label.text() == "0:00" and win.dur_label.text() == "−0:03"
    win.play_btn.click()                       # pause
    assert win.engine.state == "paused"
    win.play_btn.click()
    assert win.engine.state == PLAYING
    win.next_btn.click()
    assert win.engine.queue.current_index == 1
    win.seek_slider.setValue(500)              # seek slider: release at 50 %
    win.seek_slider.sliderReleased.emit()
    assert abs(win.engine.position() - 1.5) < 0.01


def test_unplayable_format_marked_and_reports_toast(qtbot, deck, audio_dir, monkeypatch):
    from moum_player.audio import sources
    monkeypatch.setattr(sources, "find_ffmpeg", lambda: None)
    (audio_dir / "vid.m4a").write_bytes(bytes(64))           # exists, but needs ffmpeg
    win = build(qtbot)
    search(win, "needs ffmpeg")
    model = win.songs_pane.tmodel
    assert not model.is_playable(model.tracks[0].path)
    assert "ffmpeg" in model.data(model.index(0), Qt.ItemDataRole.ToolTipRole)
    win.songs_pane.activated_row.emit(0)
    win.tick()
    assert win.engine.state == STOPPED
    assert "vid.m4a" in win.toast_text() and "ffmpeg is needed for m4a files" in win.toast_text()


def test_missing_library_shows_banner_not_crash(qtbot):
    win = build(qtbot)
    assert win.cache.status == "missing" and win.songs_pane.tmodel.rowCount() == 0
    assert (not win.banner.isHidden()) and "moum deck" in win.banner.text()
    assert win.page.page() == "empty" and "not found" in win.sidebar.db.label
    for v in ("albums", "artists", "playlists", "songs"):
        win.set_view(v)
    search(win, "x")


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
    assert (not win.banner.isHidden()) and "using its database" in win.banner.text()
    assert win.sidebar.db.label == "deck DB · locked"
    win.load_library(force=True)
    assert win.banner.isHidden() and win.sidebar.db.label == "deck DB · connected"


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


def test_periodic_refresh_reads_deck_on_a_worker_thread(qtbot, deck, monkeypatch):
    """Review A9: the refresh after moum deck wrote reads its library on a worker thread; the result is shown
    when it is done. A forced reload meanwhile wins over it."""
    import threading

    from moum_player.ui.mainwin import library_load

    threads = []
    real = library_load.read_library

    def spy(*a, **k):
        threads.append(threading.current_thread())
        return real(*a, **k)

    win = build(qtbot)
    win.settings.set("deck_auto_refresh", True)
    n = win.songs_pane.tmodel.rowCount()
    monkeypatch.setattr(library_load, "read_library", spy)
    c = sqlite3.connect(deck)
    c.execute("INSERT INTO tracks (rel_path, title, artist, album, added_at) VALUES ('C:/n.wav','Brand New','Z','Z','2026-02-01')")
    c.commit()
    c.close()
    for _ in range(30):
        win.tick()
    assert threads and threads[-1] is not threading.main_thread()
    win.wait_jobs()
    assert win.songs_pane.tmodel.rowCount() == n + 1
    # a forced reload while a background read runs: the late result is not shown over it
    c = sqlite3.connect(deck)
    c.execute("DELETE FROM tracks WHERE title = 'Brand New'")
    c.commit()
    c.close()
    win._lib_reading = object()                               # as if a background read were still running
    win.load_library(force=True)
    assert win._lib_reading is None and win.songs_pane.tmodel.rowCount() == n


def _count_reads(monkeypatch):
    from moum_player.ui.mainwin import library_load
    calls = []
    real = library_load.read_library

    def spy(p):
        calls.append(p)
        return real(p)

    monkeypatch.setattr(library_load, "read_library", spy)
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
    from moum_player.ui.mainwin import library_load
    win = build(qtbot)
    n = win.songs_pane.tmodel.rowCount()
    c = sqlite3.connect(deck)
    c.execute("INSERT INTO tracks (rel_path, title, added_at) VALUES ('C:/r.wav','R','2026-02-01')")
    c.commit()
    c.close()
    real = library_load.read_library
    monkeypatch.setattr(library_load, "read_library", lambda p: LibraryData(db_path=str(p), status=LOCKED))
    win.load_library()                                       # change seen, but the read fails
    assert win.songs_pane.tmodel.rowCount() == n and "using its database" in win.banner.text()
    assert not win._deck_watch.armed                         # the file is not held while unreadable
    monkeypatch.setattr(library_load, "read_library", real)
    win.load_library()                                       # retried although nothing new was committed
    assert win.songs_pane.tmodel.rowCount() == n + 1 and win.banner.isHidden()


def test_window_never_modifies_deck_db(qtbot, deck, audio_dir):
    before, listing = sha(deck), sorted(p.name for p in deck.parent.iterdir())
    music_before = {p.name: sha(p) for p in audio_dir.glob("*.wav")}
    win = build(qtbot)
    search(win, "song")
    win.songs_pane.activated_row.emit(0)
    for v in ("albums", "artists", "playlists"):
        win.set_view(v)
        win.grab()
    win.open_album("first")
    win.grab()
    win.load_library(force=True)
    win.close()
    assert sha(deck) == before and sorted(p.name for p in deck.parent.iterdir()) == listing
    assert {p.name: sha(p) for p in audio_dir.glob("*.wav")} == music_before
    assert not any(p.suffix.lower() in (".jpg", ".png") for p in audio_dir.iterdir())


def test_theme_toggle_applies_and_persists(qtbot, deck):
    win = build(qtbot)
    win.set_theme("dark")
    assert theme.current_name() == "dark" and "#57514b" in QApplication.instance().styleSheet()
    assert Settings().get("theme") == "dark"
    img = win.grab().toImage()
    assert img.pixelColor(5, 5).name() == "#161514"          # window ground
    win.toggle_dark()
    assert theme.current_name() == "light" and Settings().get("theme") == "light"
    assert win.grab().toImage().pixelColor(5, 5).name() == "#d4ccc3"


def test_language_switch_translates_descriptions(qtbot):
    win = build(qtbot)
    assert "database not found" in win.banner.text()
    win.set_language("ja")
    assert "データベースが見つかりません" in win.banner.text()
    assert win.search.placeholderText() == "曲・アーティスト・アルバム・キーで検索"
    assert win.sidebar.nav["songs"].text() == "曲"            # labels are Japanese too (decision Y)
    assert Settings().get("language") == "ja"
    win.set_language("en")
    assert "database not found" in win.banner.text()


def test_shuffle_repeat_volume_persist(qtbot, deck):
    win = build(qtbot)
    win.shuffle_btn.click()
    assert win.engine.queue.shuffle and win.settings.get("shuffle") is True and win.shuffle_btn.isChecked()
    win.repeat_btn.click()
    assert win.engine.queue.repeat == "all"
    win.repeat_btn.click()
    assert win.engine.queue.repeat == "one" and win.repeat_btn.badge == "1"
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
    assert win.device_labels() == ["System default", "Speakers (MME)", "Speakers (Windows WASAPI)"]
    win._device_menu()
    acts = [a.text() for a in win._open_popup.actions()]
    assert acts == win.device_labels() and win._open_popup.actions()[0].isChecked()
    win._open_popup.actions()[2].trigger()
    assert win.engine.device == ("Speakers", "Windows WASAPI")
    assert win.transport.device_btn.text() == "Speakers"
    assert Settings().get("output_device") == {"name": "Speakers", "hostapi": "Windows WASAPI"}
    win2 = build(qtbot, devices=devs)                          # remembered by (name, host API)
    assert win2.current_device_label() == "Speakers (Windows WASAPI)" and win2.engine.device == ("Speakers", "Windows WASAPI")
    win3 = build(qtbot, devices=[])                            # saved device unplugged: system default
    assert win3.current_device_label() == "System default" and win3.engine.device is None


def test_up_next_and_enqueue(qtbot, deck):
    win = build(qtbot)
    search(win, "song")
    win.songs_pane.activated_row.emit(0)
    n = len(win.engine.queue)
    tr = win.songs_pane.tmodel.tracks
    win._enqueue(tr[3:5], next_up=False)                      # Add to queue
    win._enqueue(tr[1:2], next_up=True)                       # Play next: before the others
    assert len(win.engine.queue) == n + 3
    rows = win.queue_panel.list.qmodel.rows
    assert [r["title"] for r in rows] == [tr[1].title, tr[3].title, tr[4].title]
    assert win.queue_panel.heading.lines()[1].startswith("3 songs")
    win.next_track()                                          # Up next plays first, in order
    assert win.engine.queue.current.title == tr[1].title
    assert [r["title"] for r in win.queue_panel.list.qmodel.rows] == [tr[3].title, tr[4].title]
    win._play_up_next(1)                                      # double click a row
    assert win.engine.queue.current.title == tr[4].title
    assert [r["title"] for r in win.queue_panel.list.qmodel.rows] == [tr[3].title]
    win.clear_up_next()
    assert win.queue_panel.list.qmodel.rows == [] and not win.queue_panel.empty.isHidden()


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
    search(win, "song")
    win.songs_pane.activated_row.emit(0)
    keys.dispatch(mk.WM_HOTKEY, 0x6D01)
    assert win.engine.state == "paused"
    keys.dispatch(mk.WM_HOTKEY, 0x6D02)
    assert win.engine.queue.current_index == 1
    keys.stop()


def test_close_stops_engine_and_saves(qtbot, deck):
    win = build(qtbot)
    search(win, "song")
    win.songs_pane.activated_row.emit(0)
    win.set_view("albums")
    win.close()
    assert win.engine.state == STOPPED
    assert Settings().get("last_view") == "albums"
