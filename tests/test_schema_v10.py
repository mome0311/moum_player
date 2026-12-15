"""player.db version 10 (docs/SCHEMA_V10.md): rating / skips / imported counts per song, the player's own playlists,
and the copy of an older file made before the update (it can always be put back)."""
import os
import re
import sqlite3
import time
from pathlib import Path

import pytest

import moum_player.library.player_db as P
from moum_player import paths
from moum_player.library.player_db import PlayerDB, PlayerDBError, SongStats, path_key

NEW = P.SCHEMA_VERSION          # the copy before an update is named after the version it updates to (11 since U-9)


def db_file():
    return paths.app_data_dir() / "player.db"


def make_v9(rows=(("C:/a.flac", 3, "2024-05-01T10:00:00"),)):
    """A player.db as moum player 1.3.14 left it (version 9), with play counts and a song override."""
    c = sqlite3.connect(db_file(), isolation_level=None)
    for v in range(1, 10):
        for stmt in P._MIGRATIONS[v].split(";"):
            if stmt.strip():
                c.execute(stmt)
    c.execute("PRAGMA user_version=9")
    for p, n, at in rows:
        c.execute("INSERT INTO play_state (path_key, resume_pos, play_count, last_played_at) VALUES (?,?,?,?)",
                  (path_key(p), 12.5, n, at))
    c.execute("INSERT INTO tracks (path_key, path, title, updated_at) VALUES (?,?,?,?)",
              (path_key("C:/a.flac"), "C:/a.flac", "Kept", "now"))
    c.close()


def backups():
    return sorted(db_file().parent.glob("player.db.before-v*"))


def test_v9_library_is_updated_in_one_step_and_keeps_everything():
    make_v9()
    db = PlayerDB()
    assert db.conn.execute("PRAGMA user_version").fetchone()[0] == P.SCHEMA_VERSION and db.writable and not db.unavailable
    st = db.song_stats()[path_key("C:/a.flac")]
    assert (st.play_count, st.last_played_at, st.skip_count, st.rating) == (3, "2024-05-01T10:00:00", 0, None)
    assert db.play_state("C:/a.flac") == (12.5, 3, "2024-05-01T10:00:00")
    assert db.load_overrides()[path_key("C:/a.flac")].title == "Kept"
    assert db.playlists() == [] and db.conn.execute("SELECT value FROM meta WHERE key='schema_10'").fetchone()
    db.close()


def test_a_copy_of_the_old_file_is_made_first_and_opens_as_version_9():
    make_v9()
    PlayerDB().close()
    [copy] = backups()
    assert copy.name.startswith(f"player.db.before-v{P.SCHEMA_VERSION}-")
    old = sqlite3.connect(copy)
    assert old.execute("PRAGMA user_version").fetchone()[0] == 9
    assert old.execute("SELECT play_count FROM play_state").fetchone()[0] == 3
    assert "playlists" not in {r[0] for r in old.execute("SELECT name FROM sqlite_master")}
    old.close()
    PlayerDB().close()                                   # already the newest version: no second copy
    assert len(backups()) == 1


def test_a_new_library_needs_no_copy():
    PlayerDB().close()
    assert backups() == []


def _no_disk_for_copies(monkeypatch):
    real_connect = sqlite3.connect

    def connect(target, *a, **kw):
        if ".part-" in str(target):
            raise sqlite3.OperationalError("database or disk is full")
        return real_connect(target, *a, **kw)

    monkeypatch.setattr(P.sqlite3, "connect", connect)
    return real_connect


def test_no_copy_no_update_the_library_opens_read_only_as_it_is(monkeypatch):
    """SV-1: the copy cannot be made (a full disk...): the file is not updated, and the library is shown (version 9,
    read-only) instead of an empty one."""
    make_v9()
    real_connect = _no_disk_for_copies(monkeypatch)
    db = PlayerDB()
    assert db.update_held == P.UPDATE_HELD_NO_COPY and "no copy" in db.update_held_detail
    assert db.read_only and not db.writable and not db.unavailable
    assert db.play_counts()[path_key("C:/a.flac")][0] == 3                     # the songs and their counts are there
    assert db.song_stats()[path_key("C:/a.flac")].play_count == 3
    assert db.playlists() == [] and db.deck_changes() == [] and db.playlist_counts() == {}
    db.queue_deck_change("play", path="C:/a.flac", value="2026-12-15T10:00:00")          # silent, nothing written
    with pytest.raises(PlayerDBError):
        db.set_ratings({"C:/a.flac": 4})
    db.close()
    monkeypatch.setattr(P.sqlite3, "connect", real_connect)
    c = sqlite3.connect(db_file())
    assert c.execute("PRAGMA user_version").fetchone()[0] == 9                  # left as it was
    c.close()
    assert backups() == []
    again = PlayerDB()                                                           # space again: the next start updates
    assert again.writable and again.update_held == "" and len(backups()) == 1
    again.close()


def test_the_window_says_why_it_is_read_only(qtbot, monkeypatch):
    from moum_player.ui.i18n import tr
    from test_ui_u1 import build

    make_v9()
    _no_disk_for_copies(monkeypatch)
    shown = []
    from moum_player.ui.main_window import MainWindow

    monkeypatch.setattr(MainWindow, "show_toast", lambda self, text, *a, **kw: shown.append(str(text)))
    win = build(qtbot)
    assert any("not enough free space" in t for t in shown)
    assert "not enough free space" in win._read_only_reason()
    win.set_language("ja")
    assert "空き容量" in tr("The moum player library could not be updated to the new format (not enough free space). "
                         "Changes cannot be saved this time.")


def test_a_copy_made_after_another_start_updated_the_file_is_not_kept(monkeypatch):
    """SV-2: another moum player updated the file while this one was making its copy: no "before" copy of a version
    10 file, and the steps already done are not run again."""
    make_v9()
    real = PlayerDB._backup_before_update
    others = []

    def other_first(self, ver):
        if not others:
            others.append(None)
            others[0] = PlayerDB()                        # the other start: copies and updates the file first
        real(self, ver)

    monkeypatch.setattr(PlayerDB, "_backup_before_update", other_first)
    db = PlayerDB()
    assert db.writable and not db.unavailable and db.conn.execute("PRAGMA user_version").fetchone()[0] == P.SCHEMA_VERSION
    assert db.play_counts()[path_key("C:/a.flac")][0] == 3
    assert len(backups()) == 1                                                  # only the other start's copy
    c = sqlite3.connect(backups()[0])
    assert c.execute("PRAGMA user_version").fetchone()[0] == 9
    c.close()
    db.close()
    others[0].close()
    assert not list(db_file().parent.glob("*.part*"))


def test_two_starts_at_the_same_moment(tmp_path):
    """SV-2: two processes open the same version 9 file at once (their copies at the same second): both get the
    library, the file is version 10, one copy or two, all version 9, no temporary files left."""
    import subprocess
    import sys

    make_v9()
    src = Path(P.__file__).resolve().parents[2]
    script = tmp_path / "start.py"
    script.write_text(
        "import sys, time\n"
        f"sys.path.insert(0, {str(src)!r})\n"
        "from moum_player.library import player_db as m\n"
        "go = float(sys.argv[2])\n"
        "while time.time() < go: time.sleep(0.001)\n"
        "db = m.PlayerDB(sys.argv[1])\n"
        "print(repr(db.unavailable), db.read_only, len(db.play_counts()))\n"
        "sys.stderr.write(db.unavailable_trace)\n"           # where it went wrong, should it ever (a rare "locked")
        "db.close()\n", encoding="utf-8")
    for _ in range(3):
        go = time.time() + 1.5
        ps = [subprocess.Popen([sys.executable, "-I", str(script), str(db_file()), str(go)], stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE, text=True) for _ in range(2)]
        got = [p.communicate(timeout=60) for p in ps]
        outs = [o.strip() for o, _ in got]
        assert outs == ["'' False 1", "'' False 1"], "\n".join(e for _, e in got)
        c = sqlite3.connect(db_file())
        assert c.execute("PRAGMA user_version").fetchone()[0] == P.SCHEMA_VERSION
        c.execute("PRAGMA user_version=9")                                      # back to 9 for the next round
        c.close()
    copies = backups()
    assert copies and all(_version(p) == 9 for p in copies)
    assert not list(db_file().parent.glob("*.part*"))


def _version(p) -> int:
    c = sqlite3.connect(p)
    try:
        return c.execute("PRAGMA user_version").fetchone()[0]
    finally:
        c.close()


def test_the_copy_is_one_file_and_left_over_temporary_copies_go():
    """SV-3: the copy is not in WAL mode (opening it makes no -wal / -shm); a temporary copy a crash left is removed."""
    folder = db_file().parent
    folder.mkdir(parents=True, exist_ok=True)
    stale = folder / "player.db.before-v10-20200101-000000.part-1-1"
    stale.write_bytes(b"x")
    os.utime(stale, (1_600_000_000, 1_600_000_000))
    fresh = folder / "player.db.before-v10-20200101-000000.part-2-2"            # another start's, right now
    fresh.write_bytes(b"x")
    make_v9()
    PlayerDB().close()
    [copy] = [p for p in backups() if _COPY.fullmatch(p.name)]
    c = sqlite3.connect(copy)
    assert c.execute("PRAGMA journal_mode").fetchone()[0] == "delete"
    c.execute("SELECT count(*) FROM play_state").fetchone()
    c.close()
    assert not stale.exists() and fresh.exists()
    assert not copy.with_name(copy.name + "-wal").exists()


def test_a_failed_step_rolls_back_and_the_copy_stays(monkeypatch):
    make_v9()
    real = PlayerDB._already.__func__

    def failing(cls, c, v, stmt):
        if v == 10 and "playlist_items" in stmt:
            raise sqlite3.IntegrityError("constraint failed")
        return real(cls, c, v, stmt)

    monkeypatch.setattr(PlayerDB, "_already", classmethod(failing))
    db = PlayerDB()
    assert db.unavailable and db.recovered_from is None
    db.close()
    c = sqlite3.connect(db_file())
    assert c.execute("PRAGMA user_version").fetchone()[0] == 9
    assert "playlists" not in {r[0] for r in c.execute("SELECT name FROM sqlite_master")}     # all or nothing
    assert "rating" not in {r[1] for r in c.execute("PRAGMA table_info(play_state)")}
    c.close()
    assert len(backups()) == 1


def test_only_the_newest_copies_of_each_version_stay():
    """SV-3: copies are counted per version, by their exact name; other files that start the same are left alone."""
    folder = db_file().parent
    folder.mkdir(parents=True, exist_ok=True)
    for i in range(4):
        p = folder / f"player.db.before-v{NEW}-2020010{i}-000000"
        p.write_bytes(b"x")
        os.utime(p, (1_600_000_000 + i, 1_600_000_000 + i))
    old_version = folder / "player.db.before-v9-20190101-000000"
    old_version.write_bytes(b"x")
    side = folder / f"player.db.before-v{NEW}-20200103-000000-wal"                 # not a copy: never counted
    side.write_bytes(b"x")
    make_v9()
    PlayerDB().close()
    v10 = [p.name for p in backups() if _COPY.fullmatch(p.name) and f"-v{NEW}-" in p.name]
    assert len(v10) == P.BACKUPS_KEPT
    assert any(not n.startswith(f"player.db.before-v{NEW}-2020") for n in v10)      # the new one
    assert f"player.db.before-v{NEW}-20200100-000000" not in v10 and f"player.db.before-v{NEW}-20200101-000000" not in v10
    assert old_version.exists() and side.exists()


_COPY = re.compile(r"player\.db\.before-v\d+-\d{8}-\d{6}(?:-\d+)?")


def test_ratings_set_cleared_and_refused():
    db = PlayerDB()
    assert db.set_ratings({"C:/a.flac": 4, "C:/b.flac": 0}) == 2
    stats = db.song_stats()
    assert stats[path_key("C:/a.flac")].rating == 4 and stats[path_key("C:/b.flac")].rating == 0
    db.set_ratings({"C:/a.flac": None})                       # moum deck's rating shows again
    assert path_key("C:/a.flac") not in db.song_stats()
    for bad in (6, -1, 2.5, True, "3"):
        with pytest.raises(PlayerDBError) as e:
            db.set_ratings({"C:/a.flac": bad})
        assert e.value.code == "rating"
    db.record_play("C:/b.flac")
    db.close()
    st = PlayerDB().song_stats()[path_key("C:/b.flac")]
    assert (st.rating, st.play_count) == (0, 1)


def test_skips_are_counted_apart_from_plays():
    db = PlayerDB()
    db.record_play("C:/a.flac")
    db.record_skip("C:/a.flac")
    db.record_skip("C:/a.flac")
    st = db.song_stats([path_key("C:/a.flac")])[path_key("C:/a.flac")]
    assert (st.play_count, st.skip_count) == (1, 2) and st.last_skipped_at
    assert db.song_stats(["nothing"]) == {}


def test_a_rating_from_a_newer_app_that_this_one_cannot_read_is_not_set():
    db = PlayerDB()
    db.conn.execute("INSERT INTO play_state (path_key, rating) VALUES ('k', 80)")      # e.g. a 0-100 scale
    db.conn.execute("INSERT INTO play_state (path_key, rating, play_count) VALUES ('j', 'x', 2)")
    stats = db.song_stats()
    assert "k" not in stats                                  # nothing this version reads: not listed
    assert stats["j"] == SongStats(play_count=2)              # the count stays, the rating is not set
    db.close()


def test_playlists_folders_order_and_rename():
    db = PlayerDB()
    f = db.create_playlist("DJ", kind="folder")
    a = db.create_playlist("  Warm   up ", parent_id=f)
    b = db.create_playlist("Peak", parent_id=f)
    c = db.create_playlist("First", parent_id=f, index=0)
    top = db.create_playlist("Morning")
    s = db.create_playlist("Top rated", kind="smart", rules='{"match": "all", "rules": []}')
    lists = db.playlists()
    assert [p.name for p in lists] == ["DJ", "Morning", "Top rated", "First", "Warm up", "Peak"]
    assert [p.id for p in lists if p.parent_id == f] == [c, a, b]
    assert next(p for p in lists if p.id == s).rules.startswith("{")
    db.rename_playlist(top, "Mornings")
    assert next(p.name for p in db.playlists() if p.id == top) == "Mornings"
    for bad in ("", "   "):
        with pytest.raises(PlayerDBError):
            db.rename_playlist(top, bad)
    with pytest.raises(PlayerDBError):
        db.create_playlist("x", parent_id=top)             # a plain list holds no playlists
    with pytest.raises(PlayerDBError):
        db.create_playlist("x", kind="album")
    db.close()


def test_moving_playlists_and_no_folder_inside_itself():
    db = PlayerDB()
    f = db.create_playlist("A", kind="folder")
    g = db.create_playlist("B", kind="folder", parent_id=f)
    x = db.create_playlist("x")
    db.move_playlist(x, g, 0)
    assert next(p.parent_id for p in db.playlists() if p.id == x) == g
    with pytest.raises(PlayerDBError):
        db.move_playlist(f, g)                              # into its own folder
    with pytest.raises(PlayerDBError):
        db.move_playlist(f, f)
    db.move_playlist(g, None, 0)
    assert [p.id for p in db.playlists() if p.parent_id is None] == [g, f]
    assert [p.position for p in db.playlists() if p.parent_id is None] == [0, 1]
    db.close()


def test_playlist_songs_in_order_twice_allowed_and_dates_kept():
    db = PlayerDB()
    pl = db.create_playlist("Mix")
    db.set_playlist_paths(pl, ["C:/a.flac", "C:/b.flac", "C:/a.flac"])
    first = dict(db.conn.execute("SELECT path, added_at FROM playlist_items WHERE position=1"))
    db.conn.execute("UPDATE playlist_items SET added_at='2020-01-01T00:00:00' WHERE path='C:/b.flac'")
    assert db.add_to_playlist(pl, ["C:/c.flac"], index=1) == 4
    assert db.playlist_paths(pl) == ["C:/a.flac", "C:/c.flac", "C:/b.flac", "C:/a.flac"]
    assert db.conn.execute("SELECT added_at FROM playlist_items WHERE path='C:/b.flac'").fetchone()[0] == "2020-01-01T00:00:00"
    assert first
    assert db.playlist_counts() == {pl: 4}
    folder = db.create_playlist("F", kind="folder")
    with pytest.raises(PlayerDBError):
        db.set_playlist_paths(folder, ["C:/a.flac"])
    db.close()


def test_deleting_a_folder_deletes_what_is_in_it_but_not_the_songs():
    db = PlayerDB()
    f = db.create_playlist("F", kind="folder")
    inner = db.create_playlist("in", parent_id=f)
    keep = db.create_playlist("keep")
    db.set_playlist_paths(inner, ["C:/a.flac"])
    db.set_playlist_paths(keep, ["C:/a.flac"])
    db.record_play("C:/a.flac")
    assert db.delete_playlist(f) == 2
    assert [p.id for p in db.playlists()] == [keep] and db.playlists()[0].position == 0
    assert db.playlist_paths(keep) == ["C:/a.flac"] and db.song_stats()[path_key("C:/a.flac")].play_count == 1
    assert db.conn.execute("SELECT count(*) FROM playlist_items WHERE playlist_id=?", (inner,)).fetchone()[0] == 0
    with pytest.raises(PlayerDBError):
        db.delete_playlist(f)
    db.close()


def test_a_moved_file_keeps_its_rating_and_playlist_places():
    db = PlayerDB()
    pl = db.create_playlist("Mix")
    db.set_playlist_paths(pl, ["C:/x.flac", "C:/old/a.flac"])
    db.set_ratings({"C:/old/a.flac": 5})
    db.record_skip("C:/old/a.flac")
    db.relocate([("C:/old/a.flac", "C:/new/a.flac")])
    assert db.playlist_paths(pl) == ["C:/x.flac", "C:/new/a.flac"]
    st = db.song_stats()[path_key("C:/new/a.flac")]
    assert (st.rating, st.skip_count) == (5, 1)
    db.close()


def test_itunes_origin_is_unique():
    db = PlayerDB()
    db.create_playlist("From iTunes", origin_id="itunes:ABC")
    with pytest.raises(PlayerDBError):
        db.create_playlist("Again", origin_id="itunes:ABC")
    db.create_playlist("Mine 1")
    db.create_playlist("Mine 2")                             # no origin: any number
    db.close()


def test_in_memory_fallback_has_the_new_tables(monkeypatch):
    def busy(self):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(PlayerDB, "_prepare", busy)
    db = PlayerDB()
    assert db.unavailable
    pl = db.create_playlist("tmp")
    db.set_playlist_paths(pl, ["C:/a.flac"])
    db.set_ratings({"C:/a.flac": 2})
    assert db.playlist_paths(pl) == ["C:/a.flac"] and db.delete_playlist(pl) == 1
    db.close()


def test_newer_file_is_read_only_for_ratings_and_playlists():
    db = PlayerDB()
    pl = db.create_playlist("Mix")
    db.conn.execute(f"PRAGMA user_version={P.SCHEMA_VERSION + 1}")
    db.close()
    db = PlayerDB()
    assert db.read_only and [p.id for p in db.playlists()] == [pl]
    for call in (lambda: db.set_ratings({"C:/a.flac": 1}), lambda: db.create_playlist("x"),
                 lambda: db.set_playlist_paths(pl, []), lambda: db.delete_playlist(pl)):
        with pytest.raises(PlayerDBError):
            call()
    db.record_skip("C:/a.flac")                              # silently not written
    db.close()


def test_changes_for_moum_deck_wait_and_keep_only_the_latest_rating():
    """D-1 / D-2 / D-3: nothing is written to deck's database here; the change waits in player.db."""
    db = PlayerDB()
    db.queue_deck_change("rating", path="C:/a.flac", value="3")
    db.queue_deck_change("play", path="C:/a.flac", value="2026-12-15T10:00:00")
    db.queue_deck_change("play", path="C:/a.flac", value="2026-12-15T11:00:00")
    db.queue_deck_change("rating", path="C:/a.flac", value="5")             # replaces the 3
    pl = db.create_playlist("Mix")
    db.queue_deck_change("playlist", playlist_id=pl)
    db.queue_deck_change("playlist", playlist_id=pl)
    got = db.deck_changes()
    assert [(d.kind, d.value) for d in got] == [("play", "2026-12-15T10:00:00"), ("play", "2026-12-15T11:00:00"),
                                                ("rating", "5"), ("playlist", None)]
    assert [d.kind for d in db.deck_changes(kinds=("play",))] == ["play", "play"]
    db.settle_deck_changes([got[0].id], failed_ids=[got[2].id])
    left = db.deck_changes()
    assert [d.kind for d in left] == ["play", "rating", "playlist"]
    assert next(d for d in left if d.kind == "rating").attempts == 1
    for bad in (lambda: db.queue_deck_change("tempo", path="C:/a.flac"),
                lambda: db.queue_deck_change("rating", playlist_id=pl),
                lambda: db.queue_deck_change("playlist", path="C:/a.flac")):
        with pytest.raises(PlayerDBError):
            bad()
    db.close()
    assert len(PlayerDB().deck_changes()) == 3                                # kept across a restart


def test_waiting_changes_follow_a_moved_file_and_a_deleted_playlist_sends_nothing():
    db = PlayerDB()
    db.queue_deck_change("rating", path="C:/old/a.flac", value="4")
    pl = db.create_playlist("Mix")
    db.queue_deck_change("playlist", playlist_id=pl)
    db.relocate([("C:/old/a.flac", "C:/new/a.flac")])
    assert [d.path for d in db.deck_changes()] == ["C:/new/a.flac", None]
    db.delete_playlist(pl)
    assert [d.kind for d in db.deck_changes()] == ["rating"]
    db.close()


def test_a_stale_rating_of_the_target_goes_and_a_case_rename_updates_the_path():
    """SV-4: a rating still waiting for the file that used to be at the new path is not sent for the moved song."""
    db = PlayerDB()
    db.queue_deck_change("rating", path="C:/new/a.flac", value="1")             # the old song at the target
    db.queue_deck_change("play", path="C:/new/a.flac", value="2026-12-01T10:00:00")
    db.queue_deck_change("rating", path="C:/old/a.flac", value="5")
    db.relocate([("C:/old/a.flac", "C:/new/a.flac")])
    got = [(d.kind, d.path, d.value) for d in db.deck_changes()]
    assert ("rating", "C:/new/a.flac", "5") in got and ("rating", "C:/new/a.flac", "1") not in got
    assert ("play", "C:/new/a.flac", "2026-12-01T10:00:00") in got
    db.relocate([("C:/new/a.flac", "C:/new/A.flac")])                            # only the case: same path key
    assert {d.path for d in db.deck_changes()} == {"C:/new/A.flac"}
    db.close()


def test_a_change_kind_of_a_newer_app_is_left_alone():
    db = PlayerDB()
    db.conn.execute("INSERT INTO deck_outbox (kind, value, created_at) VALUES ('mood', 'x', 'now')")
    assert db.deck_changes() == []
    db.close()


def test_the_deck_playlist_a_playlist_was_sent_to_is_kept():
    db = PlayerDB()
    pl = db.create_playlist("Mix")
    db.set_deck_playlist(pl, 42)
    p = db.playlists()[0]
    assert p.deck_playlist_id == 42 and p.deck_sent_at
    db.set_deck_playlist(pl, None)
    assert db.playlists()[0].deck_playlist_id is None
    db.close()
