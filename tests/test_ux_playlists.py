"""④ Own playlists (UX review U-18, U-3): New playlist (sidebar, page, Ctrl N), the sidebar's single PLAYLISTS
section, Add to playlist in the context menus, remove / move / rename / delete with Undo. Offscreen Qt."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from moum_player.library.player_db import path_key
from moum_player.ui.playlist_panel import PlaylistNamePanel
from test_ui_u2 import build, lib, track  # noqa: F401


def pump(n=5):
    for _ in range(n):
        QApplication.processEvents()


def make(win, name, tracks):
    pid = win.pdb.create_playlist(name)
    win.pdb.set_playlist_paths(pid, [t.path for t in tracks])
    win._playlists_changed()
    return pid


def test_a_new_playlist_is_made_from_the_panel_and_listed_before_decks(qtbot, lib):
    win = build(qtbot)
    t = track(win, "Song 1")
    assert win.sidebar.new_pl_row.isVisible() and win.sidebar.pl_header.isVisible()
    win.new_playlist([t])                                       # as "Add to playlist > New playlist…"
    panel = win.overlay.panel
    assert isinstance(panel, PlaylistNamePanel) and not panel.ok_btn.isEnabled()
    panel.edit.setText("  Night   drive ")
    assert panel.ok_btn.isEnabled()
    panel.accept()
    pump()
    assert win.overlay is None
    [(pid, name, ts)] = win.player_playlists()
    assert name == "Night drive" and [x.id for x in ts] == [t.id]
    assert win.filter == ("pp", pid) and win.sidebar.own_playlist_rows[pid].selected
    assert list(win.sidebar.own_playlist_rows) == [pid]
    assert len(win.sidebar.playlist_rows) == 2                   # deck's two stay, after the player's
    rows = [w.widget().text() for w in map(win.sidebar.pl_box.itemAt, range(win.sidebar.pl_box.count()))]
    assert rows[0] == "Night drive" and "Zed" in rows
    win.close()


def test_ctrl_n_and_the_page_button_open_the_panel_and_an_empty_name_is_refused(qtbot, lib):
    win = build(qtbot)
    win.set_view("playlists")
    assert win.page.new_playlist_btn.isVisible()
    win.page.new_playlist_btn.click()
    assert isinstance(win.overlay.panel, PlaylistNamePanel)
    win.close_overlay()
    assert win.actions_by_name["new_playlist"].shortcut().toString() == "Ctrl+N"
    win.set_view("songs")
    assert not win.page.new_playlist_btn.isVisible()
    win.close()


def test_add_remove_move_rename_delete_and_undo(qtbot, lib):
    win = build(qtbot)
    a, b, c = track(win, "Song 0"), track(win, "Song 1"), track(win, "Song 2")
    pid = make(win, "Mix", [a])
    win.add_to_player_playlist(pid, [b, c])
    assert [t.id for t in win.player_playlist_tracks(pid)] == [a.id, b.id, c.id]
    win.add_to_player_playlist(pid, [a])                         # a song may be in a playlist twice
    assert [t.id for t in win.player_playlist_tracks(pid)] == [a.id, b.id, c.id, a.id]
    win.open_player_playlist(pid)
    assert [t.id for t in win.current_tracks()] == [a.id, b.id, c.id, a.id]   # the list's own order, no sorting
    win.move_in_player_playlist(c, -1)
    assert [t.id for t in win.player_playlist_tracks(pid)] == [a.id, c.id, b.id, a.id]
    win.remove_from_player_playlist([a])                         # one place per selected song
    assert [t.id for t in win.player_playlist_tracks(pid)] == [c.id, b.id, a.id]
    assert a.id in {t.id for t in win.cache.tracks}              # still in the library
    win.rename_player_playlist(pid)
    win.overlay.panel.edit.setText("Mix 2")
    win.overlay.panel.accept()
    pump()
    assert win.player_playlist_name(pid) == "Mix 2"
    win.delete_player_playlist(pid)
    assert win.player_playlists() == [] and win.filter is None and win.view == "playlists"
    # Undo makes it again from what it held
    win._undo_delete_playlist("Mix 2", [c.path, b.path, a.path])
    [(npid, name, ts)] = win.player_playlists()
    assert name == "Mix 2" and [t.id for t in ts] == [c.id, b.id, a.id]
    win.close()


def test_a_song_missing_from_the_library_stays_in_the_list_but_is_not_shown(qtbot, lib):
    win = build(qtbot)
    a = track(win, "Song 0")
    pid = win.pdb.create_playlist("Gone")
    win.pdb.set_playlist_paths(pid, ["C:/not/in/the/library.flac", a.path])
    win._playlists_changed()
    assert [t.id for t in win.player_playlist_tracks(pid)] == [a.id]
    assert len(win.pdb.playlist_paths(pid)) == 2
    win.close()


def test_the_page_lists_own_playlists_as_cards_and_the_menus_offer_add_to_playlist(qtbot, lib):
    win = build(qtbot)
    a, b = track(win, "Song 0"), track(win, "Song 1")
    pid = make(win, "Cards", [a, b])
    win.set_view("playlists")
    cards = win.grid.cmodel.cards
    assert cards[0].payload == ("pp", pid) and cards[0].title == "Cards" and len(cards) == 3
    assert {c.payload[0] for c in cards[1:]} == {"pl"}
    win._card_activated(cards[0])
    assert win.filter == ("pp", pid)
    win.set_view("songs")
    win._song_menu(win.songs_pane, [a], 0, win.mapToGlobal(win.rect().center()))
    m = win._open_popup
    texts = [x.text() for x in m.actions()]
    assert any(x.startswith("Add to playlist") for x in texts) and "Remove from this playlist" not in texts
    sub = win._playlist_sub
    assert [x.text() for x in sub.actions() if x.text()] == ["New playlist…", "Cards"]
    sub.actions()[-1].trigger()
    assert [t.id for t in win.player_playlist_tracks(pid)] == [a.id, b.id, a.id]
    m.close()
    win.open_player_playlist(pid)
    win._song_menu(win.songs_pane, [b], 1, win.mapToGlobal(win.rect().center()))
    assert "Remove from this playlist" in [x.text().split("\t")[0] for x in win._open_popup.actions()]
    win._open_popup.close()
    win.close()


def test_read_only_player_db_makes_no_playlist(qtbot, lib):
    win = build(qtbot)
    win.pdb.read_only = True
    win.new_playlist()
    assert win.overlay is None
    win.close()


# ---- the hand-over to moum deck (player_changes, kind playlist / playlist_delete) -------------------------------------
def _inbox_deck(tmp_path, rels):
    import sqlite3

    p = tmp_path / "deck.db"
    c = sqlite3.connect(p)
    c.executescript("""
        CREATE TABLE tracks (id INTEGER PRIMARY KEY, rel_path TEXT, rating INTEGER);
        CREATE TABLE deck_capabilities (name TEXT PRIMARY KEY, version INTEGER);
        INSERT INTO deck_capabilities VALUES ('player_changes', 1);
        CREATE TABLE player_changes (id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL, rel_path TEXT NOT NULL,
                                     value TEXT NOT NULL, requested_at TEXT NOT NULL);
        CREATE TABLE play_history (id INTEGER PRIMARY KEY, track_id INTEGER, played_at TEXT, source TEXT);
    """)
    c.executemany("INSERT INTO tracks (rel_path, rating) VALUES (?,0)", [(r,) for r in rels])
    c.commit()
    c.close()
    return p


def test_a_playlist_is_added_to_the_deck_table_once_per_song_and_deletes_follow(tmp_path):
    import json
    import sqlite3

    from moum_player.library import deck_outbox as O
    from moum_player.library.player_db import PlayerDB

    a, b, c_ = str(tmp_path / "a.flac"), str(tmp_path / "b.flac"), str(tmp_path / "c.flac")
    deck = _inbox_deck(tmp_path, [a, b])                         # deck has a and b, not c
    db = PlayerDB()
    pid = db.create_playlist("Mix")
    db.set_playlist_paths(pid, [b, a, b, c_])
    db.queue_deck_change("playlist", playlist_id=pid, value=O.playlist_value(pid, "Mix", db.playlist_paths(pid)))
    db.queue_deck_change("playlist", playlist_id=pid, value=O.playlist_value(pid, "Mix 2", db.playlist_paths(pid)))
    assert [c.kind for c in db.deck_changes()] == ["playlist"]  # only the latest of a playlist waits
    out = O.deliver(deck, deck, db.deck_changes())
    assert out.status == O.DELIVERED and out.inbox and len(out.done) == 1
    rows = sqlite3.connect(deck).execute("SELECT kind, rel_path, value FROM player_changes").fetchall()
    [(kind, rel, value)] = rows
    assert (kind, rel) == ("playlist", "")
    assert json.loads(value) == {"key": f"player-{pid}", "name": "Mix 2", "tracks": [b, a]}   # once each, deck's own
    db.settle_deck_changes(out.done)
    db.delete_playlist(pid)
    db.queue_deck_change("playlist_delete", playlist_id=pid, value=O.playlist_delete_value(pid))
    out = O.deliver(deck, deck, db.deck_changes())
    rows = sqlite3.connect(deck).execute("SELECT kind, rel_path, value FROM player_changes ORDER BY id").fetchall()
    assert rows[-1][0] == "playlist_delete" and json.loads(rows[-1][2]) == {"key": f"player-{pid}"}
    db.close()


def test_playlists_wait_when_moum_deck_has_no_table_of_its_own(tmp_path):
    import sqlite3

    from moum_player.library import deck_outbox as O
    from moum_player.library.player_db import PlayerDB

    p = tmp_path / "old.db"
    sqlite3.connect(p).executescript("CREATE TABLE tracks (id INTEGER PRIMARY KEY, rel_path TEXT);")
    db = PlayerDB()
    pid = db.create_playlist("Mix")
    db.queue_deck_change("playlist", playlist_id=pid, value=O.playlist_value(pid, "Mix", []))
    out = O.deliver(p, p, db.deck_changes())
    assert out.status == O.NOTHING and not out.done and not out.failed and len(db.deck_changes()) == 1
    db.close()


def test_a_new_playlist_is_queued_for_deck_and_not_when_the_setting_is_off(qtbot, lib):
    win = build(qtbot)
    pid = make(win, "Q", [track(win, "Song 0")])
    win._queue_playlist(pid)
    [ch] = win.pdb.deck_changes(["playlist"])
    assert ch.playlist_id == pid and '"name": "Q"' in ch.value
    win.delete_player_playlist(pid)
    assert [c.kind for c in win.pdb.deck_changes()] == ["playlist_delete"]   # the pending one is replaced
    win.settings.set("deck_send_playlists", False)
    pid2 = make(win, "Not sent", [track(win, "Song 1")])
    win._queue_playlist(pid2)
    assert all(c.playlist_id != pid2 for c in win.pdb.deck_changes())
    win.close()


# ---- review follow-ups (fix/ux-select-playlists) ---------------------------------------------------------------
def test_a_song_in_the_list_twice_goes_from_the_selected_place(qtbot, lib):
    win = build(qtbot)
    a, b = track(win, "Song 0"), track(win, "Song 1")
    pid = make(win, "Twice", [a, b, a])
    win.open_player_playlist(pid)
    win.songs_pane.selectRow(2) if hasattr(win.songs_pane, "selectRow") else win.songs_pane.setCurrentIndex(
        win.songs_pane.tmodel.index(2))
    assert win.songs_pane.selected_rows() == [2]
    win.remove_from_player_playlist(win.songs_pane.selected_tracks())
    assert [t.id for t in win.player_playlist_tracks(pid)] == [a.id, b.id]        # not [b, a]
    win.close()


def test_move_up_steps_over_a_song_that_is_not_shown(qtbot, lib):
    win = build(qtbot)
    a, b = track(win, "Song 0"), track(win, "Song 1")
    pid = win.pdb.create_playlist("Gap")
    win.pdb.set_playlist_paths(pid, [a.path, "C:/not/in/the/library.flac", b.path])
    win._playlists_changed()
    win.open_player_playlist(pid)
    win.move_in_player_playlist(b, -1, 1)
    assert [t.id for t in win.player_playlist_tracks(pid)] == [b.id, a.id]
    assert win.pdb.playlist_paths(pid)[1] == "C:/not/in/the/library.flac"        # the hidden one did not move
    win.close()


def test_an_undone_delete_comes_back_in_its_place_and_del_is_named_for_the_playlist(qtbot, lib):
    win = build(qtbot)
    a = track(win, "Song 0")
    p1, p2, p3 = (make(win, n, [a]) for n in ("One", "Two", "Three"))
    win.delete_player_playlist(p2)
    win._undo_delete_playlist("Two", [a.path], 1)
    assert [n for _i, n, _t in win.player_playlists()] == ["One", "Two", "Three"]
    win.open_player_playlist(p1)
    win._sync_actions()
    assert win.actions_by_name["remove"].text() == "Remove from this playlist"   # Del leaves the playlist only
    win.set_view("songs")
    win._sync_actions()
    assert win.actions_by_name["remove"].text() == "Remove from library"
    win.close()


def test_playlists_deleted_while_sending_was_off_are_deleted_in_deck_when_it_is_on_again(qtbot, lib):
    win = build(qtbot)
    pid = make(win, "Gone soon", [track(win, "Song 0")])
    win._queue_playlist(pid)
    assert win._sent_playlist_ids() == [pid]
    win.pdb.deck_changes()
    win.settings.set("deck_send_playlists", False)
    win.delete_player_playlist(pid)                                             # nothing is queued while off
    win.settings.set("deck_send_playlists", True)
    win.requeue_player_playlists()
    kinds = [(c.kind, c.playlist_id) for c in win.pdb.deck_changes()]
    assert ("playlist_delete", pid) in kinds and win._sent_playlist_ids() == []
    win.close()


# ---- review 2: a search on a playlist page, and the record of what deck was given ---------------------------------
def test_del_and_move_use_the_song_not_the_row_number_while_a_search_is_on(qtbot, lib):
    win = build(qtbot)
    s5, s6, s0 = track(win, "Song 5"), track(win, "Song 6"), track(win, "Song 0")        # Beta, Beta, Alpha
    pid = make(win, "Mixed", [s5, s6, s0])
    win.open_player_playlist(pid)
    win.search.setText("Alpha")
    win.refresh()
    assert [t.id for t in win.songs_pane.tmodel.tracks] == [s0.id]
    win.songs_pane.setCurrentIndex(win.songs_pane.tmodel.index(0))
    win.songs_pane.selectionModel().select(win.songs_pane.tmodel.index(0),
                                           win.songs_pane.selectionModel().SelectionFlag.Select)
    win.move_in_player_playlist(s0, -1, 0)                                   # not while a search hides songs
    assert [t.id for t in win.player_playlist_tracks(pid)] == [s5.id, s6.id, s0.id]
    win.remove_from_player_playlist(win.songs_pane.selected_tracks())
    assert [t.id for t in win.player_playlist_tracks(pid)] == [s5.id, s6.id]          # Song 0 went, not Song 5
    win.close()


def test_the_record_of_sent_playlists_lives_in_player_db(tmp_path, qtbot, lib):
    win = build(qtbot)
    pid = make(win, "Sent", [track(win, "Song 0")])
    win._queue_playlist(pid)
    assert win._sent_playlist_ids() == [pid] and win.pdb.session("deck_sent_playlist_ids") == f"[{pid}]"
    assert "deck_sent_playlist_ids" not in win.settings.data                  # not in settings.json (db may be remade)
    win.close()
