"""D-4: moum deck 5 takes moum player's changes in its own table (player_changes, deck_capabilities
('player_changes', 1)), also while it runs (library/deck_outbox.py, ui/deck_outbox_ui.py). The stars keep "the side
that changed them last wins"; a sent change stays marked in player.db until moum deck has taken it in. Synthetic
deck databases, a real QLockFile as "moum deck is running"; tmp data only."""
from __future__ import annotations

import sqlite3
from datetime import datetime
from pathlib import Path

import pytest

from moum_player.library import deck_outbox as O
from moum_player.library import deck_relink as R
from moum_player.library import deck_sync
from moum_player.library.player_db import PlayerDB
from synth import make_deck_db
from test_deck_outbox import hold, settle, with_source
from test_rating import deck_stars, own_stars, queue, set_deck_stars
from test_ui_u2 import build, lib, track  # noqa: F401

INBOX_SQL = """
CREATE TABLE IF NOT EXISTS player_changes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL, rel_path TEXT, value TEXT, requested_at TEXT NOT NULL, source TEXT DEFAULT 'player');
CREATE TABLE IF NOT EXISTS deck_capabilities (name TEXT PRIMARY KEY, version INTEGER NOT NULL);
INSERT OR REPLACE INTO deck_capabilities VALUES ('player_changes', 1);
"""


@pytest.fixture(autouse=True)
def _no_process_look(monkeypatch):
    monkeypatch.setattr(deck_sync, "_process_state", lambda: False)


def with_inbox(db) -> None:
    c = sqlite3.connect(db)
    c.executescript(INBOX_SQL)
    c.close()


def inbox(db) -> list[tuple]:
    c = sqlite3.connect(db)
    try:
        return c.execute("SELECT id, kind, rel_path, value, requested_at, source FROM player_changes ORDER BY id").fetchall()
    finally:
        c.close()


def take_in(db) -> None:
    """What moum deck does with the rows (the part these tests need): stars written, the rows go."""
    c = sqlite3.connect(db)
    with c:
        for _i, kind, rel, value, _at, _src in c.execute("SELECT * FROM player_changes ORDER BY id").fetchall():
            if kind == "rating":
                c.execute("UPDATE tracks SET rating=? WHERE rel_path=?", (int(value), rel))
        c.execute("DELETE FROM player_changes")
    c.close()


@pytest.fixture
def deck(tmp_path, deck_db_path):
    songs = [tmp_path / "m" / f"{i}.flac" for i in range(3)]
    make_deck_db(deck_db_path, [{"rel_path": str(p), "title": p.stem, "rating": 2} for p in songs[:2]])
    with_source(deck_db_path)
    with_inbox(deck_db_path)
    return deck_db_path, songs


def iso_utc(s: str) -> bool:
    t = datetime.fromisoformat(s)
    return t.utcoffset() is not None and t.utcoffset().total_seconds() == 0


def test_an_older_deck_has_no_table_and_a_new_one_says_so(tmp_path, deck_db_path):
    make_deck_db(deck_db_path, [{"rel_path": str(tmp_path / "a.flac")}])
    assert O.inbox_ready(deck_db_path) is False
    with_inbox(deck_db_path)
    assert O.inbox_ready(deck_db_path) is True
    c = sqlite3.connect(deck_db_path)
    with c:
        c.execute("UPDATE deck_capabilities SET version=0")
    c.close()
    assert O.inbox_ready(deck_db_path) is False


def test_plays_and_stars_go_to_decks_table_while_it_runs(tmp_path, deck):
    db, songs = deck
    pdb = PlayerDB(tmp_path / "p.db")
    pdb.queue_deck_change("play", path=str(songs[0]), value="2026-12-15T11:00:00+09:00")
    pdb.queue_deck_change("play", path=str(songs[0]), value="2026-12-15T11:00:00+09:00")   # the same play twice
    pdb.queue_deck_change("play", path=str(songs[2]), value="2026-12-15T11:10:00+09:00")   # deck has no such song
    queue(pdb, songs[1], 5, 2)
    changes = pdb.deck_changes()
    q = hold(db)                                                     # moum deck is running
    try:
        out = O.deliver(db, db, changes)
    finally:
        q.unlock()
    assert out.inbox and out.status == O.DELIVERED and out.backup == ""
    rows = inbox(db)
    assert [(k, rel, v) for _i, k, rel, v, _at, _s in rows] == [
        ("played", str(songs[0]), "2026-12-15T02:00:00+00:00"), ("rating", str(songs[1]), "5")]
    assert all(iso_utc(at) for *_x, at, _s in rows) and {s for *_x, s in rows} == {"player"}
    assert len(out.done) == 2 and len(out.dropped) == 1 and out.waiting == 1 and out.released == []
    assert not list(Path(db).parent.glob("*.zip"))                  # no backup: moum deck writes its own library
    pdb.settle_deck_changes(out.settled, out.failed, release=out.released, sent=out.sent)
    [left] = pdb.deck_changes()
    assert left.kind == "rating" and O.sent_id(left) == rows[1][0] and O.read_rating(left.value) == (5, 2)


def test_sent_stars_stay_until_moum_deck_took_them_in(tmp_path, deck):
    db, songs = deck
    pdb = PlayerDB(tmp_path / "p.db")
    pdb.set_ratings({str(songs[0]): 4})
    queue(pdb, songs[0], 4, 2)
    out = O.deliver(db, db, pdb.deck_changes())
    pdb.settle_deck_changes(out.settled, out.failed, release=out.released, sent=out.sent)
    again = O.deliver(db, db, pdb.deck_changes())                    # moum deck (closed) has not taken it in
    assert again.waiting == 1 and again.done == [] and again.sent == [] and len(inbox(db)) == 1
    assert own_stars(pdb, songs[0]) == 4                             # the player's stars stay meanwhile
    take_in(db)
    last = O.deliver(db, db, pdb.deck_changes())
    assert last.released == [(str(songs[0]), 4, 4)] and len(last.done) == 1
    pdb.settle_deck_changes(last.settled, last.failed, release=last.released, sent=last.sent)
    assert pdb.deck_changes() == [] and own_stars(pdb, songs[0]) is None and deck_stars(db, songs[0]) == 4


def test_stars_moum_deck_changed_later_are_not_sent(tmp_path, deck):
    db, songs = deck
    pdb = PlayerDB(tmp_path / "p.db")
    set_deck_stars(db, songs[0], 1)                                  # changed in moum deck after the player read 2
    out = O.deliver(db, db, queue(pdb, songs[0], 4, 2))
    assert inbox(db) == [] and len(out.kept) == 1 and out.released == [(str(songs[0]), 4, 1)]


def test_a_newer_change_replaces_a_sent_one(tmp_path, deck):
    db, songs = deck
    pdb = PlayerDB(tmp_path / "p.db")
    first = queue(pdb, songs[0], 4, 2)
    out = O.deliver(db, db, first)
    queue(pdb, songs[0], 3, 2)                                       # changed again before settling
    pdb.settle_deck_changes(out.settled, out.failed, release=out.released, sent=out.sent)
    [c] = pdb.deck_changes()
    assert O.sent_id(c) is None and O.read_rating(c.value) == (3, 2)  # the new one is not marked by the old send
    O.deliver(db, db, [c])
    assert [v for _i, k, _r, v, _a, _s in inbox(db)] == ["4", "3"]   # deck: the larger id wins


def test_an_older_deck_still_waits_until_it_is_closed(tmp_path, deck_db_path):
    song = tmp_path / "m" / "0.flac"
    make_deck_db(deck_db_path, [{"rel_path": str(song)}])
    with_source(deck_db_path)
    pdb = PlayerDB(tmp_path / "p.db")
    pdb.queue_deck_change("play", path=str(song), value="2026-12-15T11:00:00")
    q = hold(deck_db_path)
    try:
        out = O.deliver(deck_db_path, deck_db_path, pdb.deck_changes())
    finally:
        q.unlock()
    assert out.status == R.BUSY and not out.inbox


def test_a_busy_deck_table_is_busy_not_an_error(tmp_path, deck, monkeypatch):
    db, songs = deck
    monkeypatch.setattr(O, "INBOX_TIMEOUT", 0.05)
    pdb = PlayerDB(tmp_path / "p.db")
    pdb.queue_deck_change("play", path=str(songs[0]), value="2026-12-15T11:00:00")
    other = sqlite3.connect(db)
    other.execute("BEGIN IMMEDIATE")
    try:
        out = O.deliver(db, db, pdb.deck_changes())
    finally:
        other.rollback()
        other.close()
    assert out.status == R.BUSY and out.done == [] and inbox(db) == []


# ---- the window -----------------------------------------------------------------------------------------------------
def test_window_hands_stars_over_while_moum_deck_runs(qtbot, lib, deck_db_path):
    with_source(deck_db_path)
    with_inbox(deck_db_path)
    win = build(qtbot)
    song = track(win, "Song 0")
    q = hold(deck_db_path)
    try:
        watch = getattr(win, "_deck_watch", None)
        closed = []
        if watch is not None:
            orig = watch.close
            watch.close = lambda: (closed.append(1), orig())
        assert win.set_stars([song], 4)                                  # handed over at once, though deck is open
        win.deck_outbox.kick(force=True)
        settle(qtbot, win)
        assert closed == []                                              # the window kept its look at deck's library
        [(_i, kind, rel, value, _at, _s)] = inbox(deck_db_path)
        assert (kind, rel, value) == ("rating", song.path, "4") and win.deck_outbox.sent_waiting == 1
        assert own_stars(win.pdb, song.path) == 4 and track(win, "Song 0").rating == 4
        assert win.deck_outbox.kick(force=True) is False                 # nothing new until moum deck writes
        take_in(deck_db_path)
        assert win.deck_outbox.kick(force=True) is True
        settle(qtbot, win)
    finally:
        q.unlock()
    assert win.pdb.deck_changes() == [] and own_stars(win.pdb, song.path) is None
    assert deck_stars(deck_db_path, song.path) == 4 and win.deck_outbox.sent_waiting == 0
