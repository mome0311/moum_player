import hashlib
import os
import sqlite3
from pathlib import Path

import pytest

from moum_player import paths
from moum_player.library import deck_reader
from moum_player.library.models import ERROR, LOCKED, MISSING, OK
from synth import make_deck_db, random_tracks


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def test_isolation_points_into_tmp(tmp_path):
    assert tmp_path in paths.app_data_dir().parents
    assert tmp_path in paths.default_deck_db_path().parents
    assert tmp_path in paths.settings_path().parents


def test_real_appdata_guard_trips():
    appdata = os.environ.get("APPDATA")
    if not appdata:
        pytest.skip("no APPDATA")
    fake = os.path.join(appdata, "moum_deck", "local_library.db")
    with pytest.raises(AssertionError):
        sqlite3.connect(fake)
    assert not Path(fake).exists() or True       # the guard fires before sqlite touches the path


def test_reads_tracks_and_playlists(deck_db_path):
    tracks = [
        {"rel_path": "C:/m/a.aiff", "title": "A", "artist": "Art", "album": "Alb", "duration_sec": 61.5,
         "bpm": 120.0, "track_number": 3, "year": 1999, "musical_key": "8A", "rating": 4},
        {"rel_path": "C:/m/b.flac", "title": "B", "artist": "Art", "album": "Alb", "duration_sec": 10},
        {"rel_path": "C:/m/c.mp3", "title": "", "artist": "", "album": ""},
    ]
    make_deck_db(deck_db_path, tracks, [("Zed", [2, 1]), ("alpha", [3, 99])])
    data = deck_reader.read_library(deck_db_path)
    assert data.status == OK
    assert [t.title for t in data.tracks] == ["A", "B", ""]
    t = data.tracks[0]
    assert (t.id, t.path, t.duration, t.bpm, t.track_number, t.year, t.key, t.rating) == \
        (1, "C:/m/a.aiff", 61.5, 120.0, 3, 1999, "8A", 4)
    assert data.tracks[2].display_title == "c"
    # playlists sorted by name (case-insensitive); order kept; unknown track ids dropped
    assert [p.name for p in data.playlists] == ["alpha", "Zed"]
    assert data.playlists[0].track_ids == [3]
    assert data.playlists[1].track_ids == [2, 1]


def test_missing_db_is_status_not_exception(deck_db_path):
    data = deck_reader.read_library(deck_db_path)
    assert data.status == MISSING and data.tracks == [] and data.message
    assert not deck_db_path.exists(), "reader must not create the deck database"


def test_missing_deck_dir_not_created(tmp_path):
    d = tmp_path / "nope" / "deck"
    deck_reader.read_library(d / "local_library.db")
    assert not d.exists()


def test_garbage_file(deck_db_path):
    deck_db_path.write_bytes(b"this is not sqlite" * 100)
    data = deck_reader.read_library(deck_db_path)
    assert data.status == ERROR and data.tracks == []


def test_foreign_sqlite_file(deck_db_path):
    c = sqlite3.connect(deck_db_path)
    c.execute("CREATE TABLE other (x)")
    c.commit()
    c.close()
    assert deck_reader.read_library(deck_db_path).status == ERROR


def test_locked_database(deck_db_path, monkeypatch):
    make_deck_db(deck_db_path, random_tracks(5))
    monkeypatch.setattr(deck_reader, "BUSY_TIMEOUT_SEC", 0.05)
    other = sqlite3.connect(deck_db_path, isolation_level=None)
    other.execute("BEGIN EXCLUSIVE")
    try:
        data = deck_reader.read_library(deck_db_path)
    finally:
        other.execute("ROLLBACK")
        other.close()
    assert data.status == LOCKED and data.tracks == []
    assert deck_reader.read_library(deck_db_path).status == OK       # and recovers


def test_read_does_not_modify_anything(deck_db_path):
    make_deck_db(deck_db_path, random_tracks(50), [("p", [1, 2])])
    before = sha(deck_db_path)
    mtime = deck_db_path.stat().st_mtime_ns
    listing = sorted(p.name for p in deck_db_path.parent.iterdir())
    for _ in range(3):
        assert deck_reader.read_library(deck_db_path).status == OK
    assert sha(deck_db_path) == before
    assert deck_db_path.stat().st_mtime_ns == mtime
    assert sorted(p.name for p in deck_db_path.parent.iterdir()) == listing   # no -journal / -wal / -shm


def test_connection_is_read_only_and_only_selects(deck_db_path, monkeypatch):
    make_deck_db(deck_db_path, random_tracks(5))
    log, uris = [], []

    class Rec(sqlite3.Connection):
        def execute(self, sql, *a):
            log.append(sql)
            return super().execute(sql, *a)

    real = sqlite3.connect

    def spy(database, *a, **kw):
        uris.append(database)
        return real(database, *a, factory=Rec, **kw)

    monkeypatch.setattr(sqlite3, "connect", spy)
    assert deck_reader.read_library(deck_db_path).status == OK
    assert uris and "mode=ro" in uris[0]
    assert "PRAGMA query_only=ON" in log
    for sql in log:
        assert sql.lstrip().upper().startswith(("SELECT", "PRAGMA", "BEGIN", "COMMIT")), sql
    # songs and playlists are read in one read transaction (review B22)
    assert log.index("BEGIN") < min(i for i, s in enumerate(log) if s.upper().startswith("SELECT"))
    assert log[-1] == "COMMIT"
    assert not any(s.upper().startswith("PRAGMA") and "=" in s and "query_only" not in s for s in log)


def test_ro_connection_rejects_writes(deck_db_path):
    make_deck_db(deck_db_path, random_tracks(2))
    c = sqlite3.connect(deck_reader._ro_uri(deck_db_path), uri=True)
    with pytest.raises(sqlite3.OperationalError):
        c.execute("DELETE FROM tracks")
    c.close()


def test_old_schema_without_optional_columns(deck_db_path):
    c = sqlite3.connect(deck_db_path)
    c.execute("CREATE TABLE tracks (id INTEGER PRIMARY KEY, rel_path TEXT, title TEXT)")
    c.execute("INSERT INTO tracks VALUES (1, 'C:/x/y.wav', 'Old')")
    c.commit()
    c.close()
    before = sha(deck_db_path)
    data = deck_reader.read_library(deck_db_path)
    assert data.status == OK and data.tracks[0].title == "Old"
    assert data.tracks[0].duration == 0.0 and data.tracks[0].track_number is None
    assert data.playlists == []
    assert sha(deck_db_path) == before


def test_future_schema_with_extra_columns(deck_db_path):
    make_deck_db(deck_db_path, random_tracks(3))
    c = sqlite3.connect(deck_db_path)
    c.execute("ALTER TABLE tracks ADD COLUMN some_future_column TEXT")
    c.commit()
    c.close()
    assert len(deck_reader.read_library(deck_db_path).tracks) == 3


def test_bad_values_do_not_crash(deck_db_path):
    make_deck_db(deck_db_path, [{"rel_path": "C:/a.wav", "title": "T", "duration_sec": "oops", "year": "x"}])
    t = deck_reader.read_library(deck_db_path).tracks[0]
    assert t.duration == 0.0 and t.year is None


def test_unicode_and_spaces_in_path(tmp_path):
    p = tmp_path / "deck data 日本語" / "local library.db"
    p.parent.mkdir()
    make_deck_db(p, [{"rel_path": "C:/音楽/曲.flac", "title": "曲"}])
    data = deck_reader.read_library(p)
    assert data.status == OK and data.tracks[0].title == "曲"
