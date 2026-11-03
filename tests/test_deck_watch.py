"""DeckChangeWatcher: PRAGMA data_version based change detection of the deck database.
The "deck" side is played by an ordinary read-write connection (WAL like moum deck's
LibraryStore, or the old DELETE journal). Everything lives under tmp_path."""
import os
import sqlite3
import time

import pytest

from moum_player.library import deck_reader
from moum_player.library.deck_reader import DeckChangeWatcher, read_library
from moum_player.library.models import ERROR, OK
from synth import make_deck_db, random_tracks


def open_deck(path, wal=True):
    """The deck's role: a normal read-write connection; WAL is switched on like deck's _enable_wal."""
    c = sqlite3.connect(path)
    if wal:
        assert c.execute("PRAGMA journal_mode=WAL").fetchone()[0] == "wal"
    return c


def add_track(conn, title="New"):
    conn.execute("INSERT INTO tracks (rel_path, title, added_at) VALUES (?, ?, '2026-03-01')",
                 (f"C:/new/{title}-{time.perf_counter_ns()}.wav", title))
    conn.commit()


def journal_mode(path):
    c = sqlite3.connect(path)
    try:
        return c.execute("PRAGMA journal_mode").fetchone()[0]
    finally:
        c.close()


def dump(conn):
    return list(conn.iterdump())


@pytest.fixture
def watcher(deck_db_path):
    w = DeckChangeWatcher(deck_db_path)
    yield w
    w.close()


def test_wal_commit_is_detected(deck_db_path, watcher):
    make_deck_db(deck_db_path, random_tracks(10))
    deck = open_deck(deck_db_path)
    try:
        assert watcher.arm()
        assert read_library(deck_db_path).status == OK
        assert not watcher.poll()
        st = os.stat(deck_db_path)
        add_track(deck)
        st2 = os.stat(deck_db_path)
        # the reason for this change: a WAL commit leaves the main file's mtime / size alone
        assert (st.st_mtime_ns, st.st_size) == (st2.st_mtime_ns, st2.st_size)
        assert os.path.getsize(str(deck_db_path) + "-wal") > 0
        assert watcher.poll()
        assert watcher.poll()                       # stays "changed" until re-armed
        assert watcher.arm()
        assert len(read_library(deck_db_path).tracks) == 11
        assert not watcher.poll()
    finally:
        deck.close()


def test_own_rereads_are_not_reported(deck_db_path, watcher):
    make_deck_db(deck_db_path, random_tracks(10))
    deck = open_deck(deck_db_path)
    try:
        assert watcher.arm()
        for _ in range(3):
            assert read_library(deck_db_path).status == OK
            assert not watcher.poll()
        assert watcher.arm()
        assert not watcher.poll()
    finally:
        deck.close()


def test_delete_mode_commit_is_detected(deck_db_path, watcher):
    make_deck_db(deck_db_path, random_tracks(5))
    assert journal_mode(deck_db_path) == "delete"
    assert watcher.arm()
    assert read_library(deck_db_path).status == OK
    assert not watcher.poll()
    deck = open_deck(deck_db_path, wal=False)
    add_track(deck)
    deck.close()
    assert watcher.poll()
    assert watcher.arm() and not watcher.poll()
    assert journal_mode(deck_db_path) == "delete"
    names = sorted(p.name for p in deck_db_path.parent.iterdir())
    assert names == [deck_db_path.name]             # no -wal / -shm for a DELETE-mode file


def test_switch_from_delete_to_wal_is_detected(deck_db_path, watcher):
    """An old (rollback journal) library that a newer deck switches to WAL while we watch."""
    make_deck_db(deck_db_path, random_tracks(3))
    assert watcher.arm()
    deck = open_deck(deck_db_path)                  # journal_mode=WAL
    try:
        assert watcher.poll()
        assert watcher.arm() and not watcher.poll()
        add_track(deck)
        assert watcher.poll()
    finally:
        deck.close()


def test_missing_then_created(deck_db_path, watcher):
    assert not watcher.arm()
    assert watcher.poll()                           # unarmed: the caller keeps trying
    assert not deck_db_path.exists(), "the watcher must not create the database"
    make_deck_db(deck_db_path, random_tracks(2))
    assert watcher.poll()
    assert watcher.arm() and not watcher.poll()


def test_deleted_and_replaced_database(deck_db_path, watcher, tmp_path):
    make_deck_db(deck_db_path, random_tracks(4))
    other = make_deck_db(tmp_path / "other.db", random_tracks(9, seed=7))
    assert watcher.arm()
    try:
        os.replace(other, deck_db_path)
    except PermissionError:
        # Windows: an open SQLite handle has no FILE_SHARE_DELETE, so the file cannot be
        # replaced or deleted while it is being watched. Once released, a swap is noticed.
        watcher.close()
        os.replace(other, deck_db_path)
    assert watcher.poll()
    assert watcher.arm() and not watcher.poll()
    assert len(read_library(deck_db_path).tracks) == 9
    watcher.close()
    deck_db_path.unlink()
    assert watcher.poll() and not watcher.arm()


def test_other_file_identity_reconnects(deck_db_path, watcher, monkeypatch):
    """Platform-independent check of the swap branch (on Windows a watched file can't be swapped)."""
    make_deck_db(deck_db_path, random_tracks(2))
    assert watcher.arm() and not watcher.poll()
    real = deck_reader._file_identity
    monkeypatch.setattr(deck_reader, "_file_identity", lambda p: ("swapped",) + real(p))
    assert watcher.poll()
    assert not watcher.armed                        # the old connection was closed
    assert watcher.arm() and not watcher.poll()


def test_deleted_database_while_armed_is_detected(deck_db_path, watcher, monkeypatch):
    make_deck_db(deck_db_path, random_tracks(2))
    assert watcher.arm()
    monkeypatch.setattr(deck_reader, "_file_identity", lambda p: None)     # "the file is gone"
    assert watcher.poll() and not watcher.armed
    assert not watcher.arm()


def test_poll_does_not_wait_while_locked_delete_mode(deck_db_path, watcher, monkeypatch):
    make_deck_db(deck_db_path, random_tracks(5))
    assert watcher.arm()
    other = sqlite3.connect(deck_db_path, isolation_level=None)
    other.execute("BEGIN EXCLUSIVE")
    try:
        t0 = time.perf_counter()
        assert watcher.poll() is False              # locked: skip this round
        assert time.perf_counter() - t0 < 0.3
        other.execute("INSERT INTO tracks (rel_path, added_at) VALUES ('C:/l.wav', 'x')")
        assert watcher.poll() is False
    finally:
        other.execute("COMMIT")
        other.close()
    assert watcher.armed and watcher.poll()         # the change shows up on the next poll


def test_poll_does_not_wait_while_deck_writes_wal(deck_db_path, watcher):
    make_deck_db(deck_db_path, random_tracks(5))
    deck = open_deck(deck_db_path)
    try:
        assert watcher.arm()
        deck.isolation_level = None
        deck.execute("BEGIN EXCLUSIVE")
        deck.execute("INSERT INTO tracks (rel_path, added_at) VALUES ('C:/w.wav', 'x')")
        t0 = time.perf_counter()
        assert watcher.poll() is False              # not committed yet
        assert time.perf_counter() - t0 < 0.3
        deck.execute("COMMIT")
        assert watcher.poll()
    finally:
        deck.close()


def test_player_leaves_db_untouched_and_deck_checkpoint_succeeds(deck_db_path, watcher):
    make_deck_db(deck_db_path, random_tracks(30), [("p", [1, 2, 3])])
    deck = open_deck(deck_db_path)
    add_track(deck, "one")
    before = dump(deck)
    uv = deck.execute("PRAGMA user_version").fetchone()[0]
    assert watcher.arm()
    for _ in range(3):
        assert read_library(deck_db_path).status == OK
        watcher.poll()
    # even an attempt through the player's own connection cannot change the journal mode
    with pytest.raises(sqlite3.Error):
        watcher._conn.execute("PRAGMA journal_mode=DELETE").fetchall()
    assert dump(deck) == before
    assert journal_mode(deck_db_path) == "wal"
    assert deck.execute("PRAGMA user_version").fetchone()[0] == uv
    # the deck quits: its wal_checkpoint(TRUNCATE) is not blocked by the idle player
    deck.execute("PRAGMA busy_timeout = 1000")
    busy, _log, _done = deck.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
    deck.close()
    assert busy == 0
    assert watcher.armed                            # player still connected
    wal = deck_db_path.with_name(deck_db_path.name + "-wal")
    assert not wal.exists() or wal.stat().st_size == 0
    assert journal_mode(deck_db_path) == "wal"
    c = sqlite3.connect(deck_db_path)
    assert dump(c) == before
    c.close()


def test_watcher_only_reads(deck_db_path, monkeypatch):
    make_deck_db(deck_db_path, random_tracks(3))
    log, uris, kws = [], [], []

    class Rec(sqlite3.Connection):
        def execute(self, sql, *a):
            log.append(sql)
            return super().execute(sql, *a)

    real = sqlite3.connect

    def spy(database, *a, **kw):
        uris.append(database)
        kws.append(kw)
        return real(database, *a, factory=Rec, **kw)

    monkeypatch.setattr(sqlite3, "connect", spy)
    w = DeckChangeWatcher(deck_db_path)
    try:
        assert w.arm()
        for _ in range(3):
            w.poll()
        assert w.arm()
    finally:
        w.close()
    assert len(uris) == 1 and "mode=ro" in uris[0] and kws[0]["uri"] is True
    assert kws[0]["timeout"] == 0 and kws[0]["isolation_level"] is None
    assert log[0] == "PRAGMA query_only=ON"
    assert set(log[1:]) == {"PRAGMA data_version"}


@pytest.mark.parametrize("side", ["-shm", "-wal"])
def test_unusable_wal_side_file_does_not_raise(deck_db_path, watcher, side):
    make_deck_db(deck_db_path, random_tracks(3))
    open_deck(deck_db_path).close()                 # WAL file, side files removed at close
    assert journal_mode(deck_db_path) == "wal"
    for s in ("-shm", "-wal"):
        p = deck_db_path.with_name(deck_db_path.name + s)
        if p.is_file():
            p.unlink()
    deck_db_path.with_name(deck_db_path.name + side).mkdir()     # cannot be opened as a file
    assert watcher.arm() is False
    assert watcher.poll() is True and not watcher.armed
    data = read_library(deck_db_path)
    assert data.status == ERROR and data.tracks == []


def test_close_releases_the_file(deck_db_path, watcher):
    make_deck_db(deck_db_path, random_tracks(2))
    assert watcher.arm()
    watcher.close()
    assert not watcher.armed
    moved = deck_db_path.with_name("moved.db")
    os.replace(deck_db_path, moved)                 # nothing holds the file any more
    os.replace(moved, deck_db_path)
    watcher.close()                                 # idempotent
