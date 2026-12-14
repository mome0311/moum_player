"""player.db (moum player's own library): creation, WAL, user_version migration, newer / damaged /
busy files, overrides and their display rule, tag writing (on copies in tmp only)."""
import hashlib
import shutil
import sqlite3

import pytest

from moum_player import paths
from moum_player.library import overrides
from moum_player.library.models import Track
from moum_player.library.player_db import SCHEMA_VERSION, Override, PlayerDB, PlayerDBError, path_key
from synth import write_audio


def db_file():
    return paths.app_data_dir() / "player.db"


def test_created_in_app_data_with_wal_and_version():
    db = PlayerDB()
    assert db.path == db_file() and db.path.is_file()
    assert db.conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    assert db.conn.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION == 9      # 2: P2 import, 3: provisional BPM / key, 4: added date, 5: purchase, 6: moves, 7: sources, 8: source icons, 9: disc number / total
    assert {"tracks", "artwork", "play_state", "session", "meta", "library", "folders", "deck_pending", "sources"} <= {
        r[0] for r in db.conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert db.writable and not db.read_only and not db.unavailable and db.recovered_from is None
    db.close()


def test_values_survive_reopen():
    db = PlayerDB()
    db.save_overrides([Override(path="C:/Music/A/01 x.flac", source="bandcamp", title="New", year=0, track_no=4)])
    db.record_play("C:/Music/A/01 x.flac")
    db.save_resume("C:/Music/A/01 x.flac", 12.5)
    db.set_session({"current": "C:/Music/A/01 x.flac"})
    db.close()
    db2 = PlayerDB()
    ov = db2.load_overrides()
    o = ov[path_key("c:\\music\\a\\01 X.FLAC")]                 # same file, other spelling (Windows)
    assert (o.source, o.title, o.year, o.track_no, o.artist) == ("bandcamp", "New", 0, 4, None)
    assert db2.play_state("C:/Music/A/01 x.flac") == (12.5, 1, db2.play_state("C:/Music/A/01 x.flac")[2])
    assert db2.session("current") == "C:/Music/A/01 x.flac"
    db2.close()


def test_added_date_override_shows_instead_of_decks_and_reverts():
    db = PlayerDB()
    db.save_overrides([Override(path="C:/a.flac", added_at="2019-04-02T10:00:00")])
    db.close()
    db = PlayerDB()
    ov = db.load_overrides()
    assert ov[path_key("C:/a.flac")].added_at == "2019-04-02T10:00:00"
    t = Track(id=1, path="C:/a.flac", title="A", added_at="2026-11-12T03:00:00")
    overrides.apply([t], ov)
    assert t.added_at == "2019-04-02T10:00:00"
    overrides.apply([t], {})                                      # override gone: deck's date again
    assert t.added_at == "2026-11-12T03:00:00"
    o = ov[path_key("C:/a.flac")].copy()
    o.title = "Edited"                                            # an edit keeps the date
    db.save_overrides([o])
    assert db.load_overrides()[path_key("C:/a.flac")].added_at == "2019-04-02T10:00:00"
    db.close()


def test_empty_row_is_deleted_and_bad_source_refused():
    db = PlayerDB()
    db.save_overrides([Override(path="C:/a.flac", genre="House")])
    db.save_overrides([Override(path="C:/a.flac")])
    assert db.load_overrides() == {}
    with pytest.raises(PlayerDBError):
        db.save_overrides([Override(path="C:/b.flac", source="napster")])
    assert db.load_overrides() == {}                              # the whole transaction rolled back
    db.close()


def test_migrates_a_version_0_file():
    sqlite3.connect(db_file()).execute("CREATE TABLE something_else (x)").connection.close()
    db = PlayerDB()
    assert db.conn.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION and db.writable
    assert db.conn.execute("SELECT count(*) FROM something_else").fetchone()[0] == 0   # kept
    db.close()


def test_newer_version_is_read_only_and_ignores_unknown_columns():
    db = PlayerDB()
    db.save_overrides([Override(path="C:/a.flac", title="T")])
    db.conn.execute("ALTER TABLE tracks ADD COLUMN mood TEXT")
    db.conn.execute("CREATE TABLE future (x)")
    db.conn.execute(f"PRAGMA user_version={SCHEMA_VERSION + 3}")
    db.close()
    before = hashlib.sha256(db_file().read_bytes()).hexdigest()
    db2 = PlayerDB()
    assert db2.read_only and not db2.writable
    assert db2.load_overrides()[path_key("C:/a.flac")].title == "T"
    with pytest.raises(PlayerDBError):
        db2.save_overrides([Override(path="C:/a.flac", title="X")])
    db2.record_play("C:/a.flac")                                  # silently not written
    db2.close()
    assert hashlib.sha256(db_file().read_bytes()).hexdigest() == before


def test_damaged_file_is_kept_aside_and_replaced():
    db_file().write_bytes(b"this is not sqlite" * 300)
    db = PlayerDB()
    assert db.recovered_from is not None and db.recovered_from.name.startswith("player.db.broken-")
    assert db.recovered_from.read_bytes().startswith(b"this is not sqlite")
    assert db.writable and db.load_overrides() == {}
    db.save_overrides([Override(path="C:/a.flac", source="cd")])
    db.close()
    assert PlayerDB().load_overrides()[path_key("C:/a.flac")].source == "cd"


def test_busy_file_falls_back_to_memory():
    PlayerDB().close()
    holder = sqlite3.connect(db_file(), isolation_level=None)
    holder.execute("PRAGMA locking_mode=EXCLUSIVE")
    holder.execute("BEGIN EXCLUSIVE")
    try:
        db = PlayerDB()
        assert db.unavailable and db.writable
        db.save_overrides([Override(path="C:/a.flac", source="cd")])      # this session only
        assert db.load_overrides()
        db.close()
    finally:
        holder.execute("ROLLBACK")
        holder.close()
    assert PlayerDB().load_overrides() == {}


def test_artwork_is_stored_outside_the_db_once():
    db = PlayerDB()
    png = b"\x89PNG\r\n\x1a\n" + b"0" * 40
    a = db.add_artwork(png, 10, 10)
    assert db.add_artwork(png) == a
    files = db.artwork_files()
    assert list(files) == [a] and files[a].endswith(".png") and (paths.app_data_dir() / "artwork").is_dir()
    db.close()


# ---- the display rule ------------------------------------------------------------------------------------------------
def mk(i=1, **kw):
    base = dict(id=i, path=f"C:/Music/{i}.flac", title=f"T{i}", artist="Art", album="Alb", genre="House",
                year=2020, track_number=i)
    base.update(kw)
    return Track(**base)


def test_player_value_wins_and_deck_values_are_kept():
    t = mk()
    ov = {path_key(t.path): Override(path=t.path, title="Mine", genre="", year=0, source="cd", album_artist="AA")}
    vis, removed = overrides.apply([t, mk(2)], ov)
    assert [x.id for x in vis] == [1, 2] and removed == []
    assert (t.title, t.genre, t.year, t.artist, t.source, t.album_artist) == ("Mine", "", None, "Art", "cd", "AA")
    assert overrides.deck_values(t)["title"] == "T1" and overrides.deck_values(t)["year"] == 2020
    overrides.apply([t], {})                                      # override gone: deck's values again
    assert (t.title, t.genre, t.year, t.source, t.album_artist) == ("T1", "House", 2020, "", "")


def test_override_for_stores_only_differences():
    t = mk()
    o = overrides.override_for(t, None, {"title": "T1", "artist": "Other", "track_no": 1, "year": None,
                                         "genre": "House", "source": "beatport", "album_artist": ""})
    assert (o.title, o.artist, o.track_no, o.year, o.genre, o.source, o.album_artist) == \
        (None, "Other", None, 0, None, "beatport", None)
    overrides.apply_one(t, o)
    back = overrides.override_for(t, o, {"artist": "Art", "year": 2020, "source": None})
    assert back.is_empty()                                        # all equal to deck again


def test_removed_tracks_are_hidden():
    a, b = mk(1), mk(2)
    vis, removed = overrides.apply([a, b], {path_key(b.path): Override(path=b.path, removed=True)})
    assert vis == [a] and removed == [b]


# ---- tag writing: copies in tmp only ------------------------------------------------------------------------------------
@pytest.mark.parametrize("ext,fmt,sub", [(".flac", "FLAC", "PCM_16"), (".aiff", "AIFF", "PCM_16"), (".wav", "WAV", "PCM_16")])
def test_tag_writer_on_a_copy(tmp_path, ext, fmt, sub):
    pytest.importorskip("mutagen")
    from moum_player.library.tag_writer import read_tags, write_tags

    orig = write_audio(tmp_path / ("orig" + ext), 800, 8000, value=0.1, subtype=sub)
    before = hashlib.sha256(orig.read_bytes()).hexdigest()
    work = tmp_path / "copy"
    work.mkdir()
    copy = Path_copy(orig, work)
    write_tags(copy, {"title": "Glass Harbour", "artist": "Neon Tidal", "album_artist": "Neon Tidal",
                      "album": "Low Tide Sessions", "genre": "House", "track_no": 2, "year": 2021})
    got = read_tags(copy)
    assert got["title"] == "Glass Harbour" and got["album"] == "Low Tide Sessions" and got["track_no"].startswith("2")
    assert got["year"].startswith("2021")
    write_tags(copy, {"genre": ""})                               # empty = tag removed
    assert read_tags(copy)["genre"] == "" and read_tags(copy)["title"] == "Glass Harbour"
    assert hashlib.sha256(orig.read_bytes()).hexdigest() == before
    import soundfile as sf

    assert sf.info(str(copy)).frames == 800                      # still a valid audio file


def test_tag_writer_refuses_unknown_formats(tmp_path):
    from moum_player.library.tag_writer import TagWriteError, write_tags

    p = tmp_path / "x.xyz"
    p.write_bytes(b"1234")
    with pytest.raises(TagWriteError):
        write_tags(p, {"title": "x"})
    assert p.read_bytes() == b"1234"


def Path_copy(src, folder):
    dst = folder / src.name
    shutil.copy2(src, dst)
    return dst
