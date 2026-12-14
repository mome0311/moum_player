"""D6: the player's only write into moum deck's database - folder sources (library/deck_link.py).
Synthetic deck databases under tmp_path; the "deck" holding a lock is an ordinary second connection."""
import hashlib
import os
import sqlite3
import threading
import time
from pathlib import Path

import pytest

from moum_player.library import deck_link
from moum_player.library.deck_link import (ADDED, ALREADY, ERROR, INSERT_SQL, LOCKED, NO_DB, OLD_SCHEMA, collapse,
                                           deck_notation, norm, register_folders)
from synth import make_deck_db, random_tracks
from platform_marks import windows_only


def sources(db) -> list[tuple]:
    c = sqlite3.connect(db)
    try:
        return c.execute("SELECT id, kind, path, last_scanned FROM library_sources ORDER BY id").fetchall()
    finally:
        c.close()


def fingerprint(db) -> dict:
    """Everything of the deck database except library_sources' rows: schema, user_version, journal mode,
    and a hash of every other table's content."""
    c = sqlite3.connect(db)
    try:
        out = {
            "schema": sorted(c.execute("SELECT type, name, tbl_name, sql FROM sqlite_master").fetchall(),
                             key=lambda r: (r[0], r[1])),
            "user_version": c.execute("PRAGMA user_version").fetchone()[0],
            "journal_mode": c.execute("PRAGMA journal_mode").fetchone()[0],
        }
        for (name,) in c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"):
            if name == "library_sources":
                continue
            h = hashlib.sha256()
            for row in c.execute(f"SELECT * FROM {name} ORDER BY 1"):
                h.update(repr(row).encode())
            out["table:" + name] = h.hexdigest()
        return out
    finally:
        c.close()


@pytest.fixture
def deck(deck_db_path):
    make_deck_db(deck_db_path, random_tracks(30), [("P", [1, 2, 3])])
    c = sqlite3.connect(deck_db_path)
    c.execute("PRAGMA user_version=1")
    c.execute("INSERT INTO library_sources (kind, path, last_scanned) VALUES ('folder', ?, '2026-01-01')",
              (str(Path("C:/Existing/Music")),))
    c.execute("INSERT INTO library_sources (kind, path) VALUES ('itunes', 'C:/x/Library.xml')")
    c.commit()
    c.close()
    return deck_db_path


@windows_only
def test_registers_folders_with_deck_sql_and_notation(deck, tmp_path):
    before = fingerprint(deck)
    f1 = tmp_path / "Music" / "Imported"
    f2 = tmp_path / "Other"
    r = register_folders(deck, [f1, str(f2) + os.sep, str(f1).upper() if os.name == "nt" else f1])
    assert r.status == ADDED and r.ok
    rows = sources(deck)
    new = [row for row in rows if row[0] > 2]
    assert sorted((k, p, ls) for _i, k, p, ls in new) == sorted([("folder", str(f1), ""), ("folder", str(f2), "")])
    assert all(p == deck_notation(p) == str(Path(p)) for _i, _k, p, _l in new)     # deck's own notation
    assert fingerprint(deck) == before                                                # nothing else changed
    # the same folders again (other spelling, a sub folder): nothing written
    again = register_folders(deck, [str(f1).lower(), f1 / "Sub", f2])
    assert again.status == ALREADY and not again.added and len(sources(deck)) == 4
    assert len(again.covered) == 2


@windows_only
def test_folder_inside_an_existing_deck_source_is_not_added(deck):
    r = register_folders(deck, [Path("C:/Existing/Music/Artist"), Path("c:/existing/music")])
    assert r.status == ALREADY and len(sources(deck)) == 2


def test_insert_sql_is_decks_upsert_source():
    assert INSERT_SQL == "INSERT OR IGNORE INTO library_sources (kind, path) VALUES ('folder', ?)"


def test_wal_database_stays_wal_and_deck_can_read_while_we_write(deck, tmp_path):
    c = sqlite3.connect(deck)
    assert c.execute("PRAGMA journal_mode=WAL").fetchone()[0] == "wal"
    c.close()
    before = fingerprint(deck)
    reader = sqlite3.connect(deck)
    reader.execute("BEGIN")
    n = reader.execute("SELECT count(*) FROM tracks").fetchone()[0]           # deck holds a read transaction
    r = register_folders(deck, [tmp_path / "A"], busy_timeout_ms=200, retry_delays=())
    assert r.status == ADDED
    assert reader.execute("SELECT count(*) FROM tracks").fetchone()[0] == n
    reader.execute("COMMIT")
    reader.close()
    assert fingerprint(deck) == before and fingerprint(deck)["journal_mode"] == "wal"


def test_missing_database_is_never_created(deck_db_path, tmp_path):
    assert not deck_db_path.exists()
    r = register_folders(deck_db_path, [tmp_path / "A"])
    assert r.status == NO_DB and not deck_db_path.exists()
    assert not list(deck_db_path.parent.iterdir())                               # no -wal / -journal either


def test_old_deck_without_library_sources(deck_db_path, tmp_path):
    c = sqlite3.connect(deck_db_path)
    c.execute("CREATE TABLE tracks (id INTEGER PRIMARY KEY, rel_path TEXT UNIQUE NOT NULL, added_at TEXT)")
    c.execute("INSERT INTO tracks (rel_path, added_at) VALUES ('C:/a.mp3', 'x')")
    c.commit()
    c.close()
    before = fingerprint(deck_db_path)
    r = register_folders(deck_db_path, [tmp_path / "A"])
    assert r.status == OLD_SCHEMA and not r.ok
    assert fingerprint(deck_db_path) == before
    assert deck_link.deck_has_sources_table(deck_db_path) is False


def test_library_sources_without_columns_is_old_schema(deck_db_path, tmp_path):
    c = sqlite3.connect(deck_db_path)
    c.execute("CREATE TABLE tracks (id INTEGER PRIMARY KEY, rel_path TEXT)")
    c.execute("CREATE TABLE library_sources (id INTEGER PRIMARY KEY, folder TEXT)")
    c.commit()
    c.close()
    assert register_folders(deck_db_path, [tmp_path / "A"]).status == OLD_SCHEMA


def test_not_a_deck_database(deck_db_path, tmp_path):
    deck_db_path.write_bytes(b"not sqlite at all" * 100)
    before = deck_db_path.read_bytes()
    r = register_folders(deck_db_path, [tmp_path / "A"])
    assert r.status == ERROR and deck_db_path.read_bytes() == before


def test_locked_database_is_retried_then_reported_locked(deck, tmp_path):
    locker = sqlite3.connect(deck, isolation_level=None)
    locker.execute("BEGIN EXCLUSIVE")                                         # deck in the middle of a write
    slept = []
    t0 = time.perf_counter()
    r = register_folders(deck, [tmp_path / "A"], busy_timeout_ms=100, retry_delays=(0.01, 0.02),
                         sleep=lambda s: slept.append(s))
    assert r.status == LOCKED and slept == [0.01, 0.02] and time.perf_counter() - t0 < 5
    locker.execute("ROLLBACK")
    locker.close()
    assert len(sources(deck)) == 2
    assert register_folders(deck, [tmp_path / "A"]).status == ADDED          # the retry later works


def test_lock_released_during_the_retries_succeeds(deck, tmp_path):
    locker = sqlite3.connect(deck, isolation_level=None, check_same_thread=False)
    locker.execute("BEGIN EXCLUSIVE")

    def release():
        time.sleep(0.3)
        locker.execute("ROLLBACK")

    th = threading.Thread(target=release)
    th.start()
    r = register_folders(deck, [tmp_path / "B"], busy_timeout_ms=100, retry_delays=(0.2, 0.3, 0.5))
    th.join()
    locker.close()
    assert r.status == ADDED


def test_collapse_and_norm(tmp_path):
    a = tmp_path / "A"
    out = collapse([a / "x", a, str(a) + os.sep + "y", "", tmp_path / "B"])
    assert out == [str(a), str(tmp_path / "B")]
    assert norm(str(a).upper()) == norm(str(a)) if os.name == "nt" else True
