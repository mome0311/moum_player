"""SOURCES pages switch between Songs / Albums / Artists, right-click menus on album / artist
cards, artist cards show a cover, the grid's hover ring stays inside the card, sliders keep
room for the knob. Offscreen Qt, NullOutput, tmp data only."""
from PySide6.QtCore import QPoint
from PySide6.QtGui import QContextMenuEvent
from PySide6.QtWidgets import QApplication

from p2_helpers import make_song
from synth import make_deck_db
from test_p2_ui import build


def _lib(tmp_path, deck_db_path):
    tracks = []
    for i, (artist, album) in enumerate((("A1", "Alb X"), ("A1", "Alb X"), ("B2", "Alb Y"), ("C3", "Alb Z"))):
        f = make_song(tmp_path / "m" / f"{i}.flac", f"T{i}", artist, album, track=i + 1, value=0.05 + i / 50)
        tracks.append({"rel_path": str(f), "title": f"T{i}", "artist": artist, "album": album,
                       "duration_sec": 1.0, "track_number": i + 1, "file_format": "flac"})
    make_deck_db(deck_db_path, tracks)


def _with_source(win):
    for t in win.cache.tracks:
        t.source = "bandcamp" if t.artist in ("A1", "B2") else ""
    win._refresh_sidebar()


def test_source_scope_switch(qtbot, tmp_path, deck_db_path):
    _lib(tmp_path, deck_db_path)
    win = build(qtbot)
    _with_source(win)
    win.open_source("bandcamp")
    pg = win.page
    assert pg.scope_seg.isVisible() and pg.page() == "songs" and len(win.songs_pane.tmodel.tracks) == 3

    pg.scope_seg.changed.emit("albums")
    assert win.view == "albums" and pg.page() == "grid" and pg.seg.isVisible()
    assert sorted(c.title for c in win.grid.cmodel.cards) == ["Alb X", "Alb Y"]

    pg.scope_seg.changed.emit("artists")
    cards = win.grid.cmodel.cards
    assert sorted(c.title for c in cards) == ["A1", "B2"]
    assert all(c.art_path for c in cards)                      # artist cards show a cover

    # an album opened from a source page goes back to it
    pg.scope_seg.changed.emit("albums")
    win._card_activated(win.grid.cmodel.cards[0])
    assert pg.page() == "album" and not pg.scope_seg.isVisible()
    win.back()
    assert win.filter == ("src", "bandcamp") and win.view == "albums"

    # the choice is kept for the next source; the library views hide the switch
    win.set_view("songs")
    assert not pg.scope_seg.isVisible()
    win.open_source("bandcamp")
    assert win.view == "albums" and pg.scope_seg.current == "albums"


def test_card_context_menu(qtbot, tmp_path, deck_db_path):
    _lib(tmp_path, deck_db_path)
    win = build(qtbot)
    win.set_view("albums")
    g = win.grid
    QApplication.processEvents()
    got = []
    g.menu_card.connect(lambda c, p: got.append(c))
    r = g.visualRect(g.model().index(0, 0))
    g.contextMenuEvent(QContextMenuEvent(QContextMenuEvent.Reason.Mouse, r.center(), g.viewport().mapToGlobal(r.center())))
    assert got and got[0].payload[0] == "album"
    m = win._open_popup
    texts = [a.text().split("\t")[0] for a in m.actions() if not a.isSeparator()]
    assert texts[:3] == ["Play", "Play next", "Add to queue"] and "Change artwork…" in texts
    m.close()
    # Add to queue from the album card
    key = got[0].payload[1]
    next(a for a in m.actions() if a.text().startswith("Add to queue")).trigger()
    assert [e.track_id for e in win._explicit] == [t.id for t in win.cache.album_by_key(key).tracks]

    win.set_view("artists")
    win._card_menu(win.grid.cmodel.cards[0], QPoint(10, 10))
    texts = [a.text() for a in win._open_popup.actions() if not a.isSeparator()]
    assert "Go to artist" in texts
    win._open_popup.close()


def test_sliders_keep_room_for_knob(qtbot, tmp_path, deck_db_path):
    _lib(tmp_path, deck_db_path)
    win = build(qtbot)
    for s in (win.seek_slider, win.volume_slider):
        assert s.inset >= (s.knob / 2 + 3)


def test_albums_sorted_by_date_added(qtbot, tmp_path, deck_db_path):
    _lib(tmp_path, deck_db_path)
    win = build(qtbot)
    dates = {"Alb X": "2024-01-05T10:00:00", "Alb Y": "2025-06-01T10:00:00", "Alb Z": "2023-03-01T10:00:00"}
    for t in win.cache.tracks:
        t.added_at = dates[t.album]
    win.set_view("albums")
    pg = win.page
    assert pg.album_sort_btn.isVisible() and pg.album_sort_btn.text() == "Newest first"
    assert [c.title for c in win.grid.cmodel.cards] == ["Alb Y", "Alb X", "Alb Z"]       # newest added first
    win.set_album_sort("old")
    assert [c.title for c in win.grid.cmodel.cards] == ["Alb Z", "Alb X", "Alb Y"]
    assert win.settings.get("album_sort") == "old" and pg.album_sort_btn.text() == "Oldest first"
    pg.album_sort_btn.click()                                     # the menu lists the orders
    assert [a.text() for a in win._open_popup.actions()] == ["Newest first", "Oldest first", "Name (A–Z)", "Artist (A–Z)", "Year (newest first)",
                                                         "Year (oldest first)"]
    win._open_popup.actions()[2].trigger()
    assert [c.title for c in win.grid.cmodel.cards] == ["Alb X", "Alb Y", "Alb Z"]
    win.set_view("songs")
    assert not pg.album_sort_btn.isVisible()


def test_seek_bar_shows_decks_cue_points_read_only(qtbot, tmp_path, deck_db_path):
    import hashlib
    import sqlite3
    from moum_player.library.deck_reader import read_marks

    _lib(tmp_path, deck_db_path)
    c = sqlite3.connect(deck_db_path)
    with c:
        c.executemany("INSERT INTO cue_points (track_id, idx, position_sec, color, name) VALUES (?,?,?,?,?)",
                      [(1, 2, 0.6, "#30A46C", "Drop"), (1, 1, 0.2, "#E5484D", "")])
        c.execute("INSERT INTO loops (track_id, start_sec, end_sec, name) VALUES (1, 0.6, 0.8, 'x')")
    c.close()
    before = hashlib.sha256(deck_db_path.read_bytes()).hexdigest()
    m = read_marks(deck_db_path, 1)
    assert [x[:2] for x in m.cues] == [(1, 0.2), (2, 0.6)] and m.loops == [(0.6, 0.8, "x")]
    assert read_marks(tmp_path / "nope.db", 1).cues == []

    win = build(qtbot)
    t = next(t for t in win.cache.tracks if t.id == 1)
    win._play_from([t], 0)
    win._update_now_playing()
    sl = win.seek_slider
    assert [(s, col) for s, col, _l in sl.cues] == [(0.2, "#E5484D"), (0.6, "#30A46C")]
    assert sl.loops == [(0.6, 0.8)] and "Drop" in sl.cues[1][2] and sl.cues[0][2].startswith("Cue 1")
    sl.set_mark_length(1.0)
    sl.resize(400, sl.height())
    assert sl.cue_at(sl._mark_x(0.6)) == sl.cues[1] and sl.cue_at(sl._mark_x(0.4)) is None
    sl.grab()                                                             # paints without error
    win.set_setting("show_cues", False)
    assert sl.cues == [] and sl.loops == []
    assert hashlib.sha256(deck_db_path.read_bytes()).hexdigest() == before   # deck's DB never written
