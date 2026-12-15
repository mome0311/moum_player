"""U2: search, Up next (drag reorder), context / album menus, Edit properties + player.db (kept across
restarts; deck DB and music files untouched), Also write tags to file (tmp copies only), Remove from
library, SOURCES, the empty / noDb / locked / unplayable states, keyboard. Offscreen Qt, synthetic data
in tmp, NullOutput."""
import hashlib
import shutil

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtWidgets import QApplication, QFileDialog

from conftest import register_cjk_fonts
from moum_player.audio.engine import PLAYING, STOPPED, PlayerEngine
from moum_player.audio.output import NullOutput
from moum_player.library import deck_reader
from moum_player.library.player_db import PlayerDB, path_key
from moum_player.settings import Settings
from moum_player.ui import i18n, main_window, theme
from moum_player.ui.main_window import MainWindow
from synth import make_deck_db, random_tracks, write_audio


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


@pytest.fixture
def lib(tmp_path, deck_db_path):
    """8 short real files (copies made for this test in tmp) + 40 made-up paths; playlists made in
    the order Zed, Alpha (ids 1, 2)."""
    music = tmp_path / "music_copy"
    music.mkdir()
    tracks = []
    for i in range(8):
        f = write_audio(music / f"{i}.wav", 8000 * 8, 8000, value=0.05, subtype="PCM_16")
        tracks.append({"rel_path": str(f), "title": f"Song {i}", "artist": "Alpha" if i < 5 else "Beta",
                       "album": "First Album" if i < 3 else ("Second" if i < 5 else "Third"),
                       "duration_sec": 8.0, "track_number": i % 3 + 1, "year": 2020, "bpm": 120.0 + i,
                       "musical_key": "8A", "genre": "House", "file_format": "wav"})
    tracks += random_tracks(40, root=str(music / "x"))
    make_deck_db(deck_db_path, tracks, [("Zed", [3, 1, 2]), ("Alpha mix", [4, 5])])
    return music


def build(qtbot, settings=None, size=(1440, 900)):
    register_cjk_fonts()
    shown = settings is None
    if settings is None:
        from test_ui_u1 import _settings_with_queue_open
        settings = _settings_with_queue_open()
    win = MainWindow(settings, PlayerEngine(output_factory=lambda: NullOutput(8000), threaded=False),
                     device_lister=lambda: [])
    qtbot.addWidget(win)
    win.setMinimumSize(0, 0)
    win.resize(*size)
    if shown and win.settings.get("queue_open"):
        win.set_queue_open(True)       # the window starts with the queue closed (review U-4); these tests want it
    win.show()
    qtbot.waitExposed(win)
    win.activateWindow()
    QApplication.processEvents()
    return win


def need_focus(win):
    if not win.isActiveWindow():
        pytest.skip("this offscreen runner gives no window focus")


def track(win, title):
    return next(t for t in win.cache.tracks if t.title == title)


def select(win, title, view=None):
    v = view or win.songs_pane
    v.clearSelection()
    v.select_track(track(win, title).id)
    v.selectionModel().select(v.currentIndex(), v.selectionModel().SelectionFlag.ClearAndSelect)


def search(win, text):
    win.search.setText(text)
    win._search_timer.stop()
    win.refresh()


# ---- search ---------------------------------------------------------------------------------------------------------
def test_search_as_you_type_ctrl_f_escape_and_no_results(qtbot, lib):
    win = build(qtbot)
    need_focus(win)
    qtbot.keyClick(win, Qt.Key.Key_F, Qt.KeyboardModifier.ControlModifier)
    assert win.search.hasFocus()
    qtbot.keyClicks(win.search, "song 6")
    qtbot.waitUntil(lambda: [t.title for t in win.songs_pane.tmodel.tracks] == ["Song 6"], timeout=2000)
    assert win.page.heading.lines() == ("Songs", "1 of 48 songs")
    qtbot.keyClicks(win.search, "zz")
    qtbot.waitUntil(lambda: win.page.page() == "zero", timeout=2000)
    assert win.page.zero.heading.lines() == ("No results", "“song 6zz”")
    qtbot.keyClick(win.search, Qt.Key.Key_Escape)
    assert win.search.text() == "" and not win.search.hasFocus()
    qtbot.waitUntil(lambda: win.page.page() == "songs" and win.songs_pane.tmodel.rowCount() == 48, timeout=2000)


def test_search_inside_a_source_filter_and_by_key(qtbot, lib):
    win = build(qtbot)
    win.edit_track(track(win, "Song 6"))
    win.overlay.panel.chips["cd"].click()
    win.overlay.panel.save_btn.click()
    win.wait_jobs()                     # the tags are written behind a progress panel
    win.sidebar.src_rows["cd"].click()
    assert win.filter == ("src", "cd") and [t.title for t in win.songs_pane.tmodel.tracks] == ["Song 6"]
    assert win.sidebar.src_rows["cd"].selected and not win.sidebar.nav["songs"].selected
    assert win.page.heading.lines()[0] == "CD" and win.sidebar.src_rows["cd"].count == "1"
    search(win, "8a")
    assert [t.title for t in win.songs_pane.tmodel.tracks] == ["Song 6"]
    search(win, "zzz")
    assert win.page.page() == "zero"


# ---- keyboard -------------------------------------------------------------------------------------------------------
def test_space_arrows_enter_and_text_fields_keep_their_keys(qtbot, lib):
    win = build(qtbot)
    need_focus(win)
    v = win.songs_pane
    v.setFocus()
    v.setCurrentIndex(v.tmodel.index(0))
    qtbot.keyClick(v, Qt.Key.Key_Down)
    assert v.currentIndex().row() == 1
    qtbot.keyClick(v, Qt.Key.Key_Return)
    assert win.engine.state == PLAYING and win.engine.queue.current.track_id == v.tmodel.tracks[1].id
    qtbot.keyClick(v, Qt.Key.Key_Space)
    assert win.engine.state == "paused"
    qtbot.keyClick(v, Qt.Key.Key_Space)
    assert win.engine.state == PLAYING
    qtbot.keyClick(v, Qt.Key.Key_Right)
    assert abs(win.engine.position() - 5.0) < 0.05               # ← → seek 5 s
    qtbot.keyClick(v, Qt.Key.Key_Left)
    assert win.engine.position() < 0.05
    # typing in the search box: Space and arrows stay in the text field
    win.search.setFocus()
    qtbot.keyClicks(win.search, "a b")
    assert win.search.text() == "a b" and win.engine.state == PLAYING
    qtbot.keyClick(win.search, Qt.Key.Key_Left)
    assert win.search.cursorPosition() == 2 and win.engine.position() < 0.05
    qtbot.keyClick(win.search, Qt.Key.Key_Escape)


def test_window_level_up_down_enter_when_the_list_has_no_focus(qtbot, lib):
    win = build(qtbot)
    win.sidebar.nav["songs"].setFocus()
    qtbot.keyClick(win.sidebar.nav["songs"], Qt.Key.Key_Down)
    v = win.songs_pane
    assert v.currentIndex().row() == 0
    win.step_selection(1)
    win.play_selected()
    assert win.engine.queue.current.track_id == v.tmodel.tracks[1].id


def test_ctrl_shortcuts_views_queue_dark_zoom_edit(qtbot, lib):
    win = build(qtbot)
    need_focus(win)
    qtbot.keyClick(win, Qt.Key.Key_2, Qt.KeyboardModifier.ControlModifier)
    assert win.view == "albums"
    qtbot.keyClick(win, Qt.Key.Key_1, Qt.KeyboardModifier.ControlModifier)
    assert win.view == "songs"
    CA = Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier
    was = win.queue_open
    qtbot.keyClick(win, Qt.Key.Key_U, CA)
    assert win.queue_open != was and win.isVisible()             # Ctrl Alt U = the queue (iTunes, review U-10)
    qtbot.keyClick(win, Qt.Key.Key_Q, Qt.KeyboardModifier.ControlModifier)
    assert win.queue_open != was and win.isVisible()             # Ctrl Q does nothing now
    dark = theme.is_dark()
    qtbot.keyClick(win, Qt.Key.Key_D, Qt.KeyboardModifier.ControlModifier)
    assert theme.is_dark() == dark                               # Dark mode has no key any more
    qtbot.keyClick(win, Qt.Key.Key_Equal, Qt.KeyboardModifier.ControlModifier)
    assert theme.zoom_pct() == 110
    qtbot.keyClick(win, Qt.Key.Key_0, Qt.KeyboardModifier.ControlModifier)
    assert theme.zoom_pct() == 100
    select(win, "Song 1")
    qtbot.keyClick(win.songs_pane, Qt.Key.Key_I, Qt.KeyboardModifier.ControlModifier)
    assert win.overlay is not None and win._edit["kind"] == "track"
    assert win.overlay.panel.heading.lines() == ("Edit properties", "Song 1")
    # shortcuts behind the dialog do nothing; Esc closes it
    qtbot.keyClick(win.overlay.panel.first_field(), Qt.Key.Key_2, Qt.KeyboardModifier.ControlModifier)
    assert win.view == "songs"
    qtbot.keyClick(win.overlay.panel.first_field(), Qt.Key.Key_Escape)
    assert win.overlay is None


def test_menu_bar_from_the_keyboard(qtbot, lib):
    win = build(qtbot)
    need_focus(win)
    qtbot.keyClick(win, Qt.Key.Key_V, Qt.KeyboardModifier.AltModifier)
    view = win.menubar.menus["View"]
    assert view.isVisible() and view.activeAction() is not None
    qtbot.keyClick(view, Qt.Key.Key_Right)
    qtbot.waitUntil(lambda: win.menubar.menus["Library"].isVisible(), timeout=2000)
    assert not view.isVisible()
    ctl = win.menubar.menus["Library"]
    qtbot.keyClick(ctl, Qt.Key.Key_Left)
    qtbot.waitUntil(lambda: win.menubar.menus["View"].isVisible(), timeout=2000)
    win.menubar.menus["View"].close()
    qtbot.keyClick(win, Qt.Key.Key_F10)
    assert win.menubar.menus["File"].isVisible()
    win.menubar.menus["File"].close()
    for key, name in ((Qt.Key.Key_S, "Song"), (Qt.Key.Key_L, "Library")):    # the two new menus (review U-1)
        qtbot.keyClick(win, key, Qt.KeyboardModifier.AltModifier)
        assert win.menubar.menus[name].isVisible()
        win.menubar.menus[name].close()


def test_previous_restarts_after_three_seconds(qtbot, lib):
    win = build(qtbot)
    v = win.songs_pane
    win._play_from(v.tmodel.tracks, 2)
    first = win.engine.queue.current_index
    win.engine.seek(4.0)
    win.prev_btn.click()
    assert win.engine.queue.current_index == first and win.engine.position() < 0.05
    win.engine.seek(1.0)
    win.prev_btn.click()
    assert win.engine.queue.current_index == first - 1


# ---- Up next ----------------------------------------------------------------------------------------------------------
def up_next_titles(win):
    return [r["title"] for r in win.queue_panel.list.qmodel.rows]


def test_up_next_drag_reorder_delete_clear_double_click(qtbot, lib):
    win = build(qtbot)
    v = win.songs_pane
    win._play_from(v.tmodel.tracks, 0)
    for name in ("Song 3", "Song 4", "Song 5", "Song 6"):
        win._enqueue([track(win, name)], next_up=False)
    assert up_next_titles(win) == ["Song 3", "Song 4", "Song 5", "Song 6"]
    ql = win.queue_panel.list
    vp = ql.viewport()
    r0, r2 = ql.visualRect(ql.qmodel.index(0)), ql.visualRect(ql.qmodel.index(2))
    qtbot.mousePress(vp, Qt.MouseButton.LeftButton, pos=QPoint(60, r0.center().y()))
    qtbot.mouseMove(vp, QPoint(60, r0.center().y() + 20))
    qtbot.mouseMove(vp, QPoint(60, r2.center().y()))
    assert ql.drag_row == 0 and ql.drop_row == 2
    ql.grab()                                                     # paints the drop line
    qtbot.mouseRelease(vp, Qt.MouseButton.LeftButton, pos=QPoint(60, r2.center().y()))
    assert up_next_titles(win) == ["Song 4", "Song 5", "Song 3", "Song 6"]
    # the engine plays them in that order right after the current song
    q = win.engine.queue
    order = [q.items[q._order[q._pos + i]].title for i in range(1, 5)]
    assert order == ["Song 4", "Song 5", "Song 3", "Song 6"]
    # keyboard: Alt+Up moves the current row
    ql.setCurrentIndex(ql.qmodel.index(3))
    qtbot.keyClick(ql, Qt.Key.Key_Up, Qt.KeyboardModifier.AltModifier)
    assert up_next_titles(win) == ["Song 4", "Song 5", "Song 6", "Song 3"]
    # x removes, Delete removes
    x = ql.itemDelegate().x_rect(ql.visualRect(ql.qmodel.index(0)).toRectF()).center().toPoint()
    qtbot.mouseClick(vp, Qt.MouseButton.LeftButton, pos=x)
    assert up_next_titles(win) == ["Song 5", "Song 6", "Song 3"]
    ql.setCurrentIndex(ql.qmodel.index(2))
    qtbot.keyClick(ql, Qt.Key.Key_Delete)
    assert up_next_titles(win) == ["Song 5", "Song 6"]
    # double click plays it now and takes it out of Up next
    r1 = ql.visualRect(ql.qmodel.index(1))
    qtbot.mouseClick(vp, Qt.MouseButton.LeftButton, pos=QPoint(60, r1.center().y()))      # a real double
    qtbot.mouseDClick(vp, Qt.MouseButton.LeftButton, pos=QPoint(60, r1.center().y()))     # click: press first
    assert win.engine.queue.current.title == "Song 6" and up_next_titles(win) == ["Song 5"]
    win.queue_panel.clear_btn.click()
    assert up_next_titles(win) == [] and win.queue_panel.empty.isVisible()


def test_up_next_stays_shown_at_larger_display_sizes(qtbot, lib):
    win = build(qtbot, size=(1200, 860))
    win.set_zoom(125)
    assert win.queue_panel.isVisible()                            # threshold is not x display size
    win.resize(1100, 860)
    qtbot.waitUntil(lambda: not win.queue_panel.isVisible(), timeout=2000)
    win.set_zoom(100)


# ---- menus ------------------------------------------------------------------------------------------------------------
def open_song_menu(win, title):
    v = win.songs_pane
    v.clearSelection()
    r = v.tmodel.row_of(track(win, title).id)
    v.scrollTo(v.tmodel.index(r))
    rect = v.visualRect(v.tmodel.index(r))
    v._menu(QPoint(rect.x() + 300, rect.center().y()))
    return v._open_menu


def labels(menu):
    return [a.text().split("\t")[0] for a in menu.actions() if not a.isSeparator()]


def test_context_menu_items_and_actions(qtbot, lib, monkeypatch):
    win = build(qtbot)
    m = open_song_menu(win, "Song 4")
    # UX review U-3 / U-26: play / the stars / go to / change / the file / out of the library
    assert labels(m) == ["Play", "Play next", "Add to queue", "",                                 # "" = the Rating row
                         "Go to album", "Go to artist", "Edit properties…", "Convert…", "Show in folder",
                         "Remove from library"]
    assert m.actions()[0].text() == "Play\tEnter" and "Ctrl I" in [a.text().split("\t")[-1] for a in m.actions()]
    win.grab()
    m.close()
    act = {a.text().split("\t")[0]: a for a in open_song_menu(win, "Song 4").actions()}
    act["Play next"].trigger()
    act["Add to queue"].trigger()
    assert up_next_titles(win) == ["Song 4"]
    act["Go to album"].trigger()
    assert win.page.page() == "album" and win.page.album.hero.heading.lines()[0] == "Second"
    win.set_view("songs")
    act = {a.text().split("\t")[0]: a for a in open_song_menu(win, "Song 6").actions()}
    act["Go to artist"].trigger()
    assert win.filter == ("artist", "Beta")
    seen = []
    monkeypatch.setattr("moum_player.platform.reveal.reveal", lambda p: seen.append(p) or True)
    win.set_view("songs")
    act = {a.text().split("\t")[0]: a for a in open_song_menu(win, "Song 6").actions()}
    act["Show in folder"].trigger()
    assert seen == [track(win, "Song 6").path]
    act["Edit properties…"].trigger()
    assert win.overlay is not None and win.overlay.panel.fields["title"].text() == "Song 6"
    win.close_overlay()
    act["Play"].trigger()
    assert win.engine.queue.current.title == "Song 6"
    # several songs selected: Edit properties edits them together (P2; was off in U2, D16)
    v = win.songs_pane
    v.selectAll()
    rect = v.visualRect(v.tmodel.index(0))
    v._menu(QPoint(rect.x() + 300, rect.center().y()))
    edit = next(a for a in v._open_menu.actions() if a.text().startswith("Edit properties"))
    assert edit.isEnabled()
    v._open_menu.close()


def test_album_more_menu_opens_edit_album(qtbot, lib):
    win = build(qtbot)
    win.open_album("first album")
    win._album_menu()
    acts = {a.text(): a for a in win._open_popup.actions() if not a.isSeparator()}
    assert acts["Edit album info…"].isEnabled() and acts["Change artwork…"].isEnabled()
    acts["Edit album info…"].trigger()
    p = win.overlay.panel
    assert p.kind == "album" and p.heading.lines() == ("Edit album", "First Album")
    assert list(p.fields) == ["album", "album_artist", "year", "genre",
                              "label", "catalog_no", "purchase_date", "price"]       # + purchase details (E)
    assert p.fields["album_artist"].text() == "Alpha" and p.fields["year"].text() == "2020"
    assert p.file_text.text().startswith("3 files · ")
    win.close_overlay()


# ---- Edit properties + player.db -------------------------------------------------------------------------------------------
def test_edit_track_saves_to_player_db_and_survives_restart(qtbot, lib, deck_db_path):
    deck_before = sha(deck_db_path)
    music_before = {p.name: sha(p) for p in lib.glob("*.wav")}
    win = build(qtbot)
    t = track(win, "Song 1")
    win.edit_track(t)
    p = win.overlay.panel
    assert p.deck_text.text() == "121 BPM · 8A" and p.file_text.text().endswith("1.wav")
    assert p.tags.isChecked()                                     # Also write tags: on by default (Settings)
    p.tags.setChecked(False)                                      # this test is about the library only
    p.fields["title"].setText("Glass Harbour")
    p.fields["genre"].setText("Deep House")
    p.fields["year"].setText("2021")
    p.chips["bandcamp"].click()
    win.grab()
    p.save_btn.click()
    win.wait_jobs()                     # the tags are written behind a progress panel
    assert win.overlay is None
    assert t.title == "Glass Harbour" and t.genre == "Deep House" and t.year == 2021 and t.source == "bandcamp"
    assert win.sidebar.src_rows["bandcamp"].count == "1"
    assert "Glass Harbour" in [x.title for x in win.songs_pane.tmodel.tracks]
    row = PlayerDB().load_overrides()[path_key(t.path)]
    assert (row.title, row.genre, row.year, row.source, row.artist, row.album) == \
        ("Glass Harbour", "Deep House", 2021, "bandcamp", None, None)
    win.close()
    win2 = build(qtbot)
    t2 = track(win2, "Glass Harbour")
    assert t2.source == "bandcamp" and t2.genre == "Deep House" and t2.bpm == 121.0
    win2.cols["src"] = True
    win2.set_column("src", True)
    win2.page.songs.header.click_column("src")
    assert win2.songs_pane.tmodel.tracks[0].title == "Glass Harbour"   # sorted by source, unset last
    win2.grab()
    win2.close()
    assert sha(deck_db_path) == deck_before
    assert {p.name: sha(p) for p in lib.glob("*.wav")} == music_before


def test_edit_back_to_deck_values_clears_the_row_and_validates_numbers(qtbot, lib):
    win = build(qtbot)
    t = track(win, "Song 2")
    win.edit_track(t)
    p = win.overlay.panel
    p.fields["year"].setText("20x1")
    p.save_btn.click()
    win.wait_jobs()                     # the tags are written behind a progress panel
    assert win.overlay is not None and p.fields["year"].property("invalid") is True   # not saved
    p.fields["year"].setText("1999")
    p.save_btn.click()
    win.wait_jobs()                     # the tags are written behind a progress panel
    assert t.year == 1999
    win.edit_track(t)
    win.overlay.panel.fields["year"].setText("2020")
    win.overlay.panel.save_btn.click()
    win.wait_jobs()                     # the tags are written behind a progress panel
    assert t.year == 2020 and PlayerDB().load_overrides() == {}


def test_edit_cancel_escape_and_veil_click_do_not_save(qtbot, lib):
    win = build(qtbot)
    t = track(win, "Song 1")
    win.edit_track(t)
    win.overlay.panel.fields["title"].setText("Nope")
    win.overlay.panel.cancel_btn.click()
    assert win.overlay is None and t.title == "Song 1"
    win.edit_track(t)
    win.overlay.panel.fields["title"].setText("Nope")
    qtbot.mouseClick(win.overlay, Qt.MouseButton.LeftButton, pos=QPoint(5, 5))
    assert win.overlay is None and t.title == "Song 1" and PlayerDB().load_overrides() == {}


def test_overlay_keeps_tab_inside(qtbot, lib):
    win = build(qtbot)
    need_focus(win)
    win.edit_track(track(win, "Song 1"))
    ov = win.overlay
    chain = ov.focus_chain()
    assert chain[0] is ov.panel.fields["title"]
    for _ in range(len(chain) + 2):
        qtbot.keyClick(QApplication.focusWidget(), Qt.Key.Key_Tab)
        assert ov.isAncestorOf(QApplication.focusWidget())
    win.close_overlay()


def test_edit_album_applies_to_every_song_and_artwork(qtbot, lib, deck_db_path):
    deck_before = sha(deck_db_path)
    win = build(qtbot)
    win.open_album("first album")
    win.edit_album("first album")
    p = win.overlay.panel
    p.fields["album"].setText("Low Tide Sessions")
    p.fields["album_artist"].setText("Neon Tidal")
    p.fields["genre"].setText("Ambient")
    p.chips["cd"].click()
    from test_ui_u1 import _jpeg

    assert win.set_pending_artwork(_jpeg("#00aa00", 200))
    assert p.art.image is not None and p.art_remove.isEnabled()
    p.save_btn.click()
    win.wait_jobs()                     # the tags are written behind a progress panel
    songs = [track(win, f"Song {i}") for i in range(3)]
    assert {(s.album, s.album_artist, s.genre, s.source, s.artist) for s in songs} == \
        {("Low Tide Sessions", "Neon Tidal", "Ambient", "cd", "Alpha")}
    assert all(s.art_file and s.art_file.endswith(".jpg") for s in songs)
    assert win.cache.art_path(songs[0]) == songs[0].art_file
    assert win.filter == ("album", "low tide sessions") and win.page.album.hero.heading.lines() == \
        ("Low Tide Sessions", "Neon Tidal")
    assert win.page.album.hero.kicker.text() == "Album · CD · WAV"
    rows = PlayerDB().load_overrides()
    assert len(rows) == 3 and all(r.album == "Low Tide Sessions" and r.artwork_id for r in rows.values())
    # Remove the replacement cover again
    win.edit_album("low tide sessions")
    win.overlay.panel.art_remove.click()
    win.overlay.panel.save_btn.click()
    win.wait_jobs()                     # the tags are written behind a progress panel
    assert not any(s.art_file for s in songs)
    win.close()
    assert sha(deck_db_path) == deck_before


def test_also_write_tags_is_default_on_and_writes_only_the_copy(qtbot, lib, deck_db_path, tmp_path):
    pytest.importorskip("mutagen")
    from moum_player.library.tag_writer import read_tags

    deck_before = sha(deck_db_path)
    win = build(qtbot)
    t = track(win, "Song 0")
    others = {p.name: sha(p) for p in lib.glob("*.wav") if p.name != "0.wav"}
    win.edit_track(t)
    p = win.overlay.panel
    assert p.tags.isChecked()                                     # remembered setting, default on
    p.fields["title"].setText("Harbour Lights")
    p.save_btn.click()
    win.wait_jobs()                     # the tags are written behind a progress panel
    assert win.overlay is None                                    # no question: the setting is the consent
    tags = read_tags(lib / "0.wav")
    assert tags["title"] == "Harbour Lights" and tags["artist"] == "Alpha" and tags["album"] == "First Album"
    assert {p.name: sha(p) for p in lib.glob("*.wav") if p.name != "0.wav"} == others
    assert sha(deck_db_path) == deck_before
    assert "tags of 1 file were written" in win.toast_text()
    # unticking is remembered
    win.edit_track(track(win, "Song 1"))
    win.overlay.panel.tags.setChecked(False)
    assert win.settings.get("write_tags") is False
    win.close_overlay()
    win.edit_track(track(win, "Song 1"))
    assert not win.overlay.panel.tags.isChecked()

def test_bulk_write_tags_previews_writes_and_logs(qtbot, lib, deck_db_path):
    pytest.importorskip("mutagen")
    from moum_player.library.tag_writer import read_tags

    deck_before = sha(deck_db_path)
    win = build(qtbot)
    t = track(win, "Song 2")
    win.edit_track(t)
    win.overlay.panel.fields["title"].setText("Bulk Title")
    win.overlay.panel.tags.setChecked(False)                      # library only
    win.overlay.panel.save_btn.click()
    win.wait_jobs()                     # the tags are written behind a progress panel
    assert read_tags(lib / "2.wav")["title"] == ""
    p = win.open_write_tags()
    win.wait_jobs()
    assert p.state == "preview"
    mine = [i for i, (tr_, d) in enumerate(p.items) if tr_.title == "Bulk Title"]
    assert len(mine) == 1 and p.items[mine[0]][1]["title"][1] == "Bulk Title"
    p.none_btn.click()
    assert not p.selected and not p.write_btn.isEnabled()
    p.rows[mine[0]].check.setChecked(True)
    assert p.selected == {mine[0]}
    p.write_btn.click()
    win.wait_jobs()
    assert p.state == "result"
    assert read_tags(lib / "2.wav")["title"] == "Bulk Title"
    others = [x for x in lib.glob("*.wav") if x.name != "2.wav"]
    assert all(read_tags(x)["title"] == "" for x in others)     # only the ticked song
    import json

    log = [json.loads(x) for x in (win.pdb.path.with_name("tag_write_log.jsonl")).read_text(encoding="utf-8").splitlines()]
    assert log[-1]["old"]["title"] == "" and log[-1]["path"].endswith("2.wav")
    assert sha(deck_db_path) == deck_before
    p.cancel_btn.click()
    assert win.overlay is None
    p = win.open_write_tags()                                    # again: that song is up to date now
    win.wait_jobs()
    assert all(tr_.title != "Bulk Title" for tr_, _d in p.items)

def test_undo_tag_writes_panel_lists_previews_and_restores(qtbot, lib, deck_db_path):
    pytest.importorskip("mutagen")
    from moum_player.library import tag_writer as tw
    from moum_player.library.tag_writer import read_tags

    win = build(qtbot)
    win.edit_track(track(win, "Song 2"))
    win.overlay.panel.fields["title"].setText("Bulk Title")
    win.overlay.panel.tags.setChecked(False)
    win.overlay.panel.save_btn.click()
    win.wait_jobs()                     # the tags are written behind a progress panel
    p = win.open_write_tags()
    win.wait_jobs()
    p.write_btn.click()
    win.wait_jobs()
    assert read_tags(lib / "2.wav")["title"] == "Bulk Title"
    p.cancel_btn.click()
    u = win.open_undo_tags()
    assert u.state == "list" and len(u.batches) == 1 and u.batches[0].files >= 1
    u.grab()
    u.batch_chosen.emit(0)
    win.wait_jobs()
    assert u.state == "preview" and u.restore_btn.isEnabled() and u.plan[0].status == "ok"
    u.grab()
    u.restore_btn.click()
    win.wait_jobs()
    assert u.state == "result" and read_tags(lib / "2.wav")["title"] == ""
    u.grab()
    u.cancel_btn.click()
    assert win.overlay is None
    u = win.open_undo_tags()
    assert u.batches == []                                        # nothing left to undo
    u.cancel_btn.click()

# ---- Remove from library --------------------------------------------------------------------------------------------------
def test_remove_from_library_hides_with_undo_and_keeps_files(qtbot, lib, deck_db_path):
    deck_before = sha(deck_db_path)
    win = build(qtbot)
    n = len(win.cache.tracks)
    select(win, "Song 3")
    qtbot.keyClick(win.songs_pane, Qt.Key.Key_Delete)
    assert len(win.cache.tracks) == n - 1 and "Song 3" not in [t.title for t in win.songs_pane.tmodel.tracks]
    assert win.sidebar.nav["songs"].count == f"{n - 1}"
    assert "Removed 1 song from the library" in win.toast_text() and win.toast.button("Undo") is not None
    pl = next(p for p in win.cache.playlists if p.name == "Zed")
    assert "Song 3" not in [t.title for t in win.cache.playlist_tracks(pl)]
    win.close()
    win2 = build(qtbot)
    assert len(win2.cache.tracks) == n - 1                        # still removed after a restart
    select(win2, "Song 4")
    win2.actions_by_name["remove"].trigger()                       # Edit > Remove from library
    assert len(win2.cache.tracks) == n - 2
    win2.toast.button("Undo").click()
    assert len(win2.cache.tracks) == n - 1 and "Song 4" in [t.title for t in win2.cache.tracks]
    win2.close()
    assert sha(deck_db_path) == deck_before and (lib / "3.wav").is_file()


# ---- sidebar order, sources -----------------------------------------------------------------------------------------------
def test_playlists_and_albums_in_creation_order(qtbot, lib, deck_db_path):
    win = build(qtbot)
    assert [win.sidebar.playlist_rows[p.id].text() for p in win.playlists()] == ["Zed", "Alpha mix"]
    assert [r.text() for r in win.sidebar.playlist_rows.values()] == ["Zed", "Alpha mix"]
    assert [p.name for p in deck_reader.read_library(deck_db_path).playlists] == ["Alpha mix", "Zed"]  # reader as before
    win.set_view("playlists")
    assert [c.title for c in win.grid.cmodel.cards] == ["Zed", "Alpha mix"]
    win.set_album_sort("old")                                     # albums: oldest added first
    win.set_view("albums")
    firsts = [min(t.added_at for t in win.cache.album_by_key(c.payload[1]).tracks) for c in win.grid.cmodel.cards]
    assert firsts == sorted(firsts) and len(firsts) == len(win.cache.albums())


# ---- states -----------------------------------------------------------------------------------------------------------------
def test_unplayable_toast_buttons(qtbot, lib, monkeypatch):
    opened = []
    monkeypatch.setattr(main_window, "open_url", lambda u: opened.append(u) or True)
    win = build(qtbot)
    win.show_unplayable("“Tram Line 4.m4a” can’t be played. ffmpeg is needed for m4a files.", ffmpeg=True)
    # U3 (user decision): the button installs ffmpeg in the app instead of opening the browser
    assert win.toast.kind == "unplayable" and [b.text() for b in win.toast.buttons] == ["Install ffmpeg", "Skip"]
    assert not win.toast.timer.isActive()                         # stays until dealt with
    win.grab()
    monkeypatch.setattr(main_window.ffmpeg_setup, "can_install", lambda: True)
    win.toast.button("Install ffmpeg").click()
    assert opened == [] and win.toast.isHidden() and win.overlay is not None
    assert win.overlay.panel.accessibleName() == "Install ffmpeg"
    win.overlay.panel.buttons["Cancel"].click()
    assert win.overlay is None
    # Skip after the engine stopped on an unplayable song: on to the next one
    v = win.songs_pane
    win._play_from(v.tmodel.tracks, 0)
    win.engine.stop()
    cur = win.engine.queue.current_index
    win.show_unplayable("x can’t be played.")
    win.toast.button("Skip").click()
    assert win.engine.queue.current_index == cur + 1 and win.engine.state == PLAYING


def test_unplayable_toast_hides_when_another_song_starts(qtbot, lib):
    win = build(qtbot)
    win.show_unplayable("“x.m4a” can’t be played.")
    win._batch += 1
    win._on_event(("track", 0))
    assert win.toast.isHidden()


def test_banner_buttons_locate_and_retry(qtbot, deck_db_path, monkeypatch, tmp_path):
    win = build(qtbot)
    assert win.banner.button.text() == "Locate…" and "not found" in win.sidebar.db.label
    make_deck_db(tmp_path / "elsewhere.db", random_tracks(5))
    monkeypatch.setattr(QFileDialog, "getOpenFileName",
                        staticmethod(lambda *a, **k: (str(tmp_path / "elsewhere.db"), "")))
    win.banner.button.click()
    assert win.banner.isHidden() and len(win.cache.tracks) == 5 and win.sidebar.db.label == "moum deck · connected"


def test_empty_library_state(qtbot, deck_db_path):
    make_deck_db(deck_db_path, [])
    win = build(qtbot)
    assert win.page.page() == "empty" and win.banner.isHidden()
    assert win.queue_panel.empty.isVisible() and win.transport.now_title() == "Nothing playing"
    assert all(not r.isVisible() for r in win.sidebar.src_rows.values())


def test_damaged_player_db_is_reported(qtbot, lib):
    from moum_player import paths

    (paths.app_data_dir() / "player.db").write_bytes(b"x" * 5000)
    win = build(qtbot)
    assert win.pdb.recovered_from is not None and "damaged" in win.toast_text()


def test_japanese_texts_of_u2(qtbot, lib):
    win = build(qtbot)
    win.set_language("ja")
    win.edit_track(track(win, "Song 1"))
    p = win.overlay.panel
    assert p.note.text() == "タグは moum player に保存します（チェックを入れるとファイルにも）。moum deck のタグは変えません。"
    assert p.deck_note.text() == "moum deck の解析値です。変更は moum deck で行います。"
    assert p.save_btn.text() == "保存" and p.tags.text() == "タグもファイルに書き込む"
    win.close_overlay()
    select(win, "Song 1")
    win.remove_from_library()
    assert "ライブラリから外しました" in win.toast_text()
    win.show_unplayable(i18n.tr("“{name}” can’t be played. ffmpeg is needed for {ext} files.", name="a.m4a", ext="m4a"),
                        ffmpeg=True)
    assert win.toast_text() == "「a.m4a」を再生できません。m4a の再生には ffmpeg が必要です。"
    assert i18n.missing() == set()
    win.set_language("en")


def test_edit_writes_the_tags_on_a_worker_thread(qtbot, lib, monkeypatch):
    """Review A8 / B16: Save in Edit properties / Edit album saves the library at once and writes the files
    on a worker thread behind a progress panel (a whole FLAC album is copied while it is written)."""
    pytest.importorskip("mutagen")
    import threading

    from moum_player.library import tag_writer

    threads = []
    real = tag_writer.write_tags
    monkeypatch.setattr(tag_writer, "write_tags",
                        lambda *a, **k: threads.append(threading.current_thread()) or real(*a, **k))
    win = build(qtbot)
    t = track(win, "Song 0")
    win.edit_track(t)
    p = win.overlay.panel
    p.tags.setChecked(True)
    p.fields["title"].setText("Night Ferry")
    p.save_btn.click()
    assert track(win, "Night Ferry") is not None                  # the library is saved before the files
    assert win.overlay is not None and win.overlay.panel is not p   # the progress panel
    win.wait_jobs()
    assert threads and all(th is not threading.main_thread() for th in threads)
    assert win.overlay is None and "tags of 1 file were written" in win.toast_text()
    assert tag_writer.read_tags(lib / "0.wav")["title"] == "Night Ferry"
    win.close()


def test_e4_tags_not_written_while_busy_are_remembered_and_listed_first(qtbot, lib, monkeypatch):
    """Review E4: an Edit save while another task runs keeps the library but not the files; those songs are
    remembered (also after a restart) and Edit › Write tags to files… lists them first, then forgets them once
    written."""
    from moum_player.library import tag_writer as tw
    from moum_player.library.player_db import path_key
    from moum_player.ui import bg_job

    win = build(qtbot)
    t = track(win, "Song 6")
    win.edit_track(t)
    p = win.overlay.panel
    p.tags.setChecked(False)                                     # library only: the file now differs
    p.fields["title"].setText("Glass Harbour")
    p.save_btn.click()
    win.wait_jobs()
    monkeypatch.setattr(bg_job, "busy", lambda w: True)          # "another task is running"
    assert win._write_edit_tags([(t.path, tw.values_from_track(t), None)]) is None
    assert "listed first" in win.toast.message
    assert win.tags_pending == {path_key(t.path)}
    again = build(qtbot)                                         # a restart: the list is kept in player.db
    assert again.tags_pending == {path_key(t.path)}
    again.close()
    monkeypatch.undo()
    panel = win.open_write_tags()
    win.wait_jobs()
    qtbot.waitUntil(lambda: panel.state == "preview", timeout=5000)
    assert panel.items and panel.items[0][0] is t
    assert "not in its file yet" in panel.status.text()
    panel.write_btn.click()
    win.wait_jobs()
    qtbot.waitUntil(lambda: panel.state == "result", timeout=5000)
    assert win.tags_pending == set()
    win.close()
    assert build(qtbot).tags_pending == set()                    # forgotten for good once written
