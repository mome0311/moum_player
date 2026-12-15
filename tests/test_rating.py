"""Theme 3: stars (0-5, moum deck's scale). Given in moum player (the RATING column, the Rating menu, Alt 0-5), kept
in player.db, and for songs moum deck has handed to moum deck's own stars while moum deck is closed (D-1). The side
that changed the stars last wins. Synthetic deck databases, tmp data only."""
from __future__ import annotations

import sqlite3

import pytest
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication

from moum_player.library import deck_outbox as O
from moum_player.library import deck_relink as R
from moum_player.library import deck_sync
from moum_player.library.player_db import LibRow, PlayerDB, path_key
from moum_player.ui.song_list import STAR_W
from moum_player.ui.theme import pxf
from synth import make_deck_db
from test_deck_outbox import hold, settle
from test_ui_u2 import build, lib, select, track  # noqa: F401


@pytest.fixture(autouse=True)
def _no_process_look(monkeypatch):
    monkeypatch.setattr(deck_sync, "_process_state", lambda: False)


def deck_stars(db, path) -> int:
    c = sqlite3.connect(db)
    try:
        return c.execute("SELECT rating FROM tracks WHERE rel_path=?", (str(path),)).fetchone()[0]
    finally:
        c.close()


def set_deck_stars(db, path, n) -> None:
    c = sqlite3.connect(db)
    with c:
        c.execute("UPDATE tracks SET rating=? WHERE rel_path=?", (n, str(path)))
    c.close()


def own_stars(pdb, path):
    st = pdb.song_stats().get(path_key(path))
    return st.rating if st else None


@pytest.fixture
def deck(tmp_path, deck_db_path):
    songs = [tmp_path / "m" / f"{i}.flac" for i in range(3)]
    make_deck_db(deck_db_path, [{"rel_path": str(p), "title": p.stem, "rating": 2} for p in songs[:2]])
    return deck_db_path, songs


def queue(pdb, path, stars, base):
    pdb.queue_deck_change("rating", path=str(path), value=O.rating_value(stars, base))
    return [c for c in pdb.deck_changes() if c.kind == "rating" and c.path == str(path)]


# ---- library/deck_outbox.py --------------------------------------------------------------------------------------------
def test_the_value_reads_back_and_a_bad_one_is_refused():
    assert O.read_rating(O.rating_value(4, 2)) == (4, 2) and O.read_rating(O.rating_value(0, None)) == (0, None)
    for bad in ("4", '{"stars": 6, "base": 1}', '{"stars": true, "base": 1}', '{"stars": 3, "base": -1}', None, "[]"):
        assert O.read_rating(bad) is None


def test_stars_are_written_when_moum_deck_still_has_what_the_player_read(tmp_path, deck):
    db, songs = deck
    pdb = PlayerDB(tmp_path / "p.db")
    pdb.set_ratings({str(songs[0]): 5})
    changes = queue(pdb, songs[0], 5, 2)
    out = O.deliver(db, db, changes)
    assert out.status == O.DELIVERED and out.done == [changes[0].id] and out.kept == []
    assert out.released == [(str(songs[0]), 5, 5)] and deck_stars(db, songs[0]) == 5
    gone = pdb.settle_deck_changes(out.settled, out.failed, release=[(p, s) for p, s, _d in out.released])
    assert gone == [path_key(songs[0])] and own_stars(pdb, songs[0]) is None and pdb.deck_changes() == []


def test_stars_moum_deck_changed_later_stay(tmp_path, deck):
    db, songs = deck
    pdb = PlayerDB(tmp_path / "p.db")
    pdb.set_ratings({str(songs[0]): 5})
    changes = queue(pdb, songs[0], 5, 2)
    set_deck_stars(db, songs[0], 1)                                     # changed in moum deck after the player read 2
    out = O.deliver(db, db, changes)
    assert out.kept == [changes[0].id] and out.done == [] and out.released == [(str(songs[0]), 5, 1)]
    assert deck_stars(db, songs[0]) == 1                                # deck's value stays
    pdb.settle_deck_changes(out.settled, out.failed, release=[(p, s) for p, s, _d in out.released])
    assert own_stars(pdb, songs[0]) is None and pdb.deck_changes() == []   # the player's gives way: deck's shows


def test_the_same_stars_need_no_write_and_no_stars_is_a_value_too(tmp_path, deck):
    db, songs = deck
    pdb = PlayerDB(tmp_path / "p.db")
    same = queue(pdb, songs[0], 2, 1)                                   # deck already has 2
    zero = queue(pdb, songs[1], 0, 2)                                   # stars taken away
    out = O.deliver(db, db, same + zero)
    assert sorted(out.done) == sorted(c.id for c in same + zero) and out.kept == []
    assert deck_stars(db, songs[0]) == 2 and deck_stars(db, songs[1]) == 0


def test_a_song_moum_deck_does_not_have_is_dropped_and_named(tmp_path, deck):
    db, songs = deck
    pdb = PlayerDB(tmp_path / "p.db")
    pdb.set_ratings({str(songs[2]): 3})
    changes = queue(pdb, songs[2], 3, 0)
    out = O.deliver(db, db, changes)
    assert out.dropped == [changes[0].id] and out.unknown == [str(songs[2])] and out.released == []
    pdb.settle_deck_changes(out.settled, out.failed)
    assert own_stars(pdb, songs[2]) == 3                                # kept in player.db


def test_a_newer_change_keeps_the_players_stars(tmp_path, deck):
    db, songs = deck
    pdb = PlayerDB(tmp_path / "p.db")
    pdb.set_ratings({str(songs[0]): 4})
    changes = queue(pdb, songs[0], 4, 2)
    out = O.deliver(db, db, changes)
    pdb.set_ratings({str(songs[0]): 1})                                 # changed again while it was handed over
    queue(pdb, songs[0], 1, 4)
    assert pdb.settle_deck_changes(out.settled, out.failed, release=[(p, s) for p, s, _d in out.released]) == []
    assert own_stars(pdb, songs[0]) == 1 and len(pdb.deck_changes()) == 1


def test_nothing_is_written_while_moum_deck_runs(tmp_path, deck):
    db, songs = deck
    pdb = PlayerDB(tmp_path / "p.db")
    changes = queue(pdb, songs[0], 5, 2)
    q = hold(db)
    try:
        out = O.deliver(db, db, changes)
    finally:
        q.unlock()
    assert out.status == R.BUSY and out.settled == [] and deck_stars(db, songs[0]) == 2


# ---- the window -----------------------------------------------------------------------------------------------------
def test_window_stars_go_to_moum_deck_when_it_is_closed(qtbot, lib, deck_db_path):
    win = build(qtbot)
    song = track(win, "Song 0")
    q = hold(deck_db_path)
    try:
        assert win.set_stars([song], 4)
        assert song.rating == 4 and song.deck_rating == 0 and own_stars(win.pdb, song.path) == 4
        [c] = win.deck_outbox.waiting()
        assert c.kind == "rating" and O.read_rating(c.value) == (4, 0)
        assert win.deck_outbox.kick() is False                           # moum deck is open: it waits
    finally:
        q.unlock()
    assert win.deck_outbox.kick(force=True) is True
    settle(qtbot, win)
    assert deck_stars(deck_db_path, song.path) == 4 and win.pdb.deck_changes() == []
    assert own_stars(win.pdb, song.path) is None
    song = track(win, "Song 0")
    assert song.rating == 4 and song.deck_rating is None                 # deck's value (now 4) shows


def test_window_moum_deck_changed_later_wins(qtbot, lib, deck_db_path):
    win = build(qtbot)
    song = track(win, "Song 1")
    q = hold(deck_db_path)
    try:
        win.set_stars([song], 5)
    finally:
        q.unlock()
    set_deck_stars(deck_db_path, song.path, 2)                            # rated in moum deck afterwards
    assert win.deck_outbox.kick(force=True) is True
    settle(qtbot, win)
    assert deck_stars(deck_db_path, song.path) == 2 and win.deck_outbox.kept_total == 1
    song = track(win, "Song 1")
    assert song.rating == 2 and own_stars(win.pdb, song.path) is None


def test_window_own_song_keeps_its_stars_and_they_go_once_moum_deck_has_it(qtbot, lib, deck_db_path, tmp_path):
    win = build(qtbot)
    f = tmp_path / "own" / "mine.flac"
    f.parent.mkdir()
    f.write_bytes(b"")
    win.pdb.add_library([LibRow(path=str(f), title="Mine", duration=40.0)])
    win._own_changed()
    mine = track(win, "Mine")
    assert mine.own
    win.set_stars([mine], 3)
    assert own_stars(win.pdb, f) == 3 and win.pdb.deck_changes() == []    # moum deck does not have it: nothing waits
    win._apply_song_stats(win.cache.tracks)
    assert track(win, "Mine").rating == 3                                 # shown again after a load
    mine.own = False                                                      # moum deck now has the song
    win._apply_song_stats([mine])
    [c] = win.pdb.deck_changes()
    assert c.path == str(f) and O.read_rating(c.value) == (3, 0)
    win._apply_song_stats([mine])
    assert len(win.pdb.deck_changes()) == 1                               # queued once


def test_window_setting_off_keeps_the_stars_in_moum_player(qtbot, lib, deck_db_path):
    win = build(qtbot)
    win.set_setting("deck_send_ratings", False)
    song = track(win, "Song 2")
    win.set_stars([song], 1)
    assert song.rating == 1 and win.pdb.deck_changes() == [] and win.deck_outbox.kick() is False
    win.set_setting("deck_send_ratings", True)
    win._apply_song_stats(win.cache.tracks)                                # what the Settings toggle does
    [c] = win.pdb.deck_changes()
    assert O.read_rating(c.value) == (1, 0)


def test_window_read_only_library_refuses_and_says_why(qtbot, lib, deck_db_path):
    win = build(qtbot)
    song = track(win, "Song 3")
    win.pdb.read_only = True
    assert win.set_stars([song], 5) is False
    assert song.rating == 0 and "newer moum player" in win.toast_text()


def click(view, pos: QPoint) -> None:
    for kind in (QMouseEvent.Type.MouseButtonPress, QMouseEvent.Type.MouseButtonRelease):
        e = QMouseEvent(kind, QPointF(pos), QPointF(view.viewport().mapToGlobal(pos)), Qt.MouseButton.LeftButton,
                        Qt.MouseButton.LeftButton if kind == QMouseEvent.Type.MouseButtonPress else Qt.MouseButton.NoButton,
                        Qt.KeyboardModifier.NoModifier)
        QApplication.sendEvent(view.viewport(), e)


def test_window_a_click_on_the_stars_rates_and_the_same_star_clears(qtbot, lib, deck_db_path):
    win = build(qtbot)
    win.set_column("rating", True)
    QApplication.processEvents()
    view = win.songs_pane
    song = view.tmodel.tracks[0]
    x0 = next(x for (c, x, w) in view.layout(view.inner_width()) if c[0] == "rating") + view.inner_left()
    y = view.visualRect(view.tmodel.index(0)).center().y()
    third = QPoint(int(x0 + pxf(STAR_W) * 2.5), y)
    click(view, third)
    assert song.rating == 3 and own_stars(win.pdb, song.path) == 3
    click(view, third)
    assert song.rating == 0 and own_stars(win.pdb, song.path) == 0
    assert view.star_at(QPoint(int(x0 + pxf(STAR_W) * 5.5), y)) is None    # past the fifth star: nothing


def test_window_rating_menu_and_alt_keys(qtbot, lib, deck_db_path):
    win = build(qtbot)
    select(win, "Song 4")
    song = track(win, "Song 4")
    win.actions_by_name["rate_5"].trigger()
    assert song.rating == 5
    assert "★★★★★" in win.toast_text()                                    # no RATING column: the toast says it
    win.actions_by_name["rate_0"].trigger()
    assert song.rating == 0
    assert [a.shortcut().toString() for a in (win.actions_by_name[f"rate_{n}"] for n in range(6))] == \
        [f"Alt+{n}" for n in range(6)]
    win.set_stars([song], 2)
    win._song_menu(win.songs_pane, [song], 0, QPoint(10, 10))
    pick = win._stars_pick
    assert pick.stars == 2 and pick.isEnabled()
    assert pick.pick(2) == 0 and song.rating == 0                         # the same star: no stars
    win.set_stars([track(win, "Song 3")], 1)
    win._song_menu(win.songs_pane, [song, track(win, "Song 3")], 0, QPoint(10, 10))
    assert win._stars_pick.stars is None                                  # the songs differ: none lit
    assert win._stars_pick.pick(4) == 4 and song.rating == 4 and track(win, "Song 3").rating == 4
    win._open_popup.close()


def test_window_sort_by_stars_follows_a_change(qtbot, lib, deck_db_path):
    win = build(qtbot)
    a, b = track(win, "Song 5"), track(win, "Song 6")
    win.set_stars([a], 4)
    win.set_stars([b], 2)
    order = [t.title for t in win.cache.sorted_all("rating", True)[:2]]
    assert order == ["Song 5", "Song 6"]
    win.set_stars([b], 5)
    assert [t.title for t in win.cache.sorted_all("rating", True)[:2]] == ["Song 6", "Song 5"]


@pytest.mark.parametrize("lang,label,wait", [
    ("ja", "評価を moum deck にも付ける", "moum deck が閉じたら、1曲の評価を反映します。"),
    ("en", "Give stars to moum deck too", "1 song's stars wait until moum deck is closed.")])
def test_settings_row(qtbot, lib, deck_db_path, lang, label, wait):
    from PySide6.QtWidgets import QLabel

    from moum_player.ui.settings_panel import Row

    win = build(qtbot)
    win.set_language(lang)
    q = hold(deck_db_path)
    try:
        win.set_stars([track(win, "Song 7")], 3)
        win.open_settings("deck")
        QApplication.processEvents()
        sp = win.settings_panel()
        texts = [w.text() for w in sp.findChildren(QLabel)]
        labels = [r.label.text() for r in sp.findChildren(Row) if getattr(r, "label", None) is not None]
    finally:
        q.unlock()
    assert label in labels and any(wait in t for t in texts)


# ---- review of fix/rating ------------------------------------------------------------------------------------------
def test_rt1_a_change_waiting_is_compared_with_decks_stars_after_the_hand_over(tmp_path, deck):
    db, songs = deck
    pdb = PlayerDB(tmp_path / "p.db")
    pdb.set_ratings({str(songs[0]): 3})
    out = O.deliver(db, db, queue(pdb, songs[0], 3, 2))                 # deck 2 -> 3
    pdb.set_ratings({str(songs[0]): 4})
    queue(pdb, songs[0], 4, 2)                                          # changed again meanwhile: still compared with 2
    assert pdb.settle_deck_changes(out.settled, out.failed, release=out.released) == []
    waiting = pdb.deck_changes(("rating",))
    assert [O.read_rating(c.value) for c in waiting] == [(4, 3)]        # now compared with deck's 3 (the player's own)
    out = O.deliver(db, db, waiting)
    assert out.kept == [] and deck_stars(db, songs[0]) == 4


@pytest.mark.parametrize("second", [4, 0])
def test_rt1_window_quick_second_change_wins(qtbot, lib, deck_db_path, second):
    win = build(qtbot)
    song = track(win, "Song 0")
    win.set_stars([song], 3)                       # the first click
    QApplication.processEvents()
    win.set_stars([song], second)                  # straight after: another star, or the same one (no stars)
    settle(qtbot, win)
    win.deck_outbox._backoff_until = 0.0
    win.deck_outbox.kick(force=True)
    settle(qtbot, win)
    song = track(win, "Song 0")
    assert deck_stars(deck_db_path, song.path) == second and song.rating == second
    assert win.deck_outbox.kept_total == 0 and win.pdb.deck_changes(("rating",)) == []


def test_rt1_window_held_hand_over_then_change_again(qtbot, lib, deck_db_path, monkeypatch):
    win = build(qtbot)
    song = track(win, "Song 0")
    real = O.deliver
    gate = []

    def slow(*a, **k):                              # the first hand-over takes a while (the process look, a zip)
        out = real(*a, **k)
        gate.append(1)
        return out
    monkeypatch.setattr(O, "deliver", slow)
    win.set_stars([song], 3)
    assert win.deck_outbox.running
    win.set_stars([song], 4)                       # while the first is being handed over
    settle(qtbot, win)
    win.deck_outbox._backoff_until = 0.0
    win.deck_outbox.kick(force=True)
    settle(qtbot, win)
    song = track(win, "Song 0")
    assert gate and deck_stars(deck_db_path, song.path) == 4 and song.rating == 4 and win.deck_outbox.kept_total == 0


def test_rt2_alt_digits_while_typing_go_to_the_field(qtbot, lib, deck_db_path):
    from PySide6.QtTest import QTest

    K = Qt.KeyboardModifier
    win = build(qtbot)
    select(win, "Song 4")
    song = track(win, "Song 4")
    before = song.rating
    win.search.setFocus()
    QApplication.processEvents()
    for k in (Qt.Key.Key_0, Qt.Key.Key_2, Qt.Key.Key_3, Qt.Key.Key_3):  # Alt + keypad 0233 (a Windows Alt code)
        QTest.keyClick(win.search, k, K.AltModifier | K.KeypadModifier)
    QTest.keyClick(win.search, Qt.Key.Key_2, K.AltModifier)            # the top row too
    QApplication.processEvents()
    assert track(win, "Song 4").rating == before
    win._current_list_view().setFocus()
    QApplication.processEvents()
    QTest.keyClick(win._current_list_view(), Qt.Key.Key_2, K.AltModifier)   # in the list: the stars
    QApplication.processEvents()
    assert track(win, "Song 4").rating == 2
