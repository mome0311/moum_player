"""DECK_ANSWER_02 on the player side (tmp data only): R1 lock file, R3 columns (deck_sync / deck_reader /
USB store / tag names), R4 moved files re-pointed in deck's library."""
from __future__ import annotations

import os
import sqlite3
import sys
from pathlib import Path

import pytest

from moum_player.library import deck_reader, deck_sync, export_deck_usb as usb
from moum_player.library.export_common import DeckExtras, ExportTrack, export_track, read_deck_extras
from moum_player.library.player_db import PlayerDB
from synth import make_deck_db

pytest.importorskip("mutagen")


# ---- R1: the lock file -----------------------------------------------------------------------------------------------
def _hold(path: Path):
    from PySide6.QtCore import QLockFile

    q = QLockFile(str(path))
    q.setStaleLockTime(0)
    assert q.tryLock(0)
    return q


def test_lock_held_by_another_lockfile_means_running(tmp_path, monkeypatch):
    monkeypatch.setattr(deck_sync, "_process_state", lambda: pytest.fail("the lock file decides"))
    q = _hold(tmp_path / deck_sync.LOCK_NAME)
    try:
        assert deck_sync.deck_running(tmp_path) is True
        assert (tmp_path / deck_sync.LOCK_NAME).is_file()            # looking never removes deck's lock
        assert deck_sync.deck_running(tmp_path) is True               # and can be repeated
    finally:
        q.unlock()


def test_released_or_stale_lock_is_not_running(tmp_path, monkeypatch):
    monkeypatch.setattr(deck_sync, "_process_state", lambda: pytest.fail("the lock file decides"))
    import subprocess

    lock = tmp_path / deck_sync.LOCK_NAME
    code = ("import sys,time\nfrom PySide6.QtCore import QCoreApplication, QLockFile\n"
            "a = QCoreApplication(['x']); a.setApplicationName('moum deck')\n"
            "q = QLockFile(sys.argv[1]); q.setStaleLockTime(0); assert q.tryLock(0)\n"
            "print('held', flush=True); time.sleep(60)\n")
    child = subprocess.Popen([sys.executable, "-c", code, str(lock)], stdout=subprocess.PIPE, text=True)
    try:
        assert child.stdout.readline().strip() == "held"
        assert deck_sync.deck_running(tmp_path) is True                # a live holder in another process
    finally:
        child.kill()                                                  # a crash: the lock file stays behind
        child.wait()
    assert lock.is_file()
    assert deck_sync.deck_running(tmp_path) is False                  # ... and is taken over (not "running")


def test_no_lock_file_falls_back_to_the_process_look(tmp_path, monkeypatch):
    monkeypatch.setattr(deck_sync, "_process_state", lambda: True)
    assert deck_sync.deck_running(tmp_path) is True
    monkeypatch.setattr(deck_sync, "_process_state", lambda: False)
    assert deck_sync.deck_running(tmp_path) is False
    monkeypatch.setattr(deck_sync, "_process_state", lambda: None)       # the look failed: not "running" here
    assert deck_sync.deck_running(tmp_path) is False
    assert deck_sync.deck_running_strict(tmp_path) is None


def test_lock_dir_rule_env_then_db_folder(tmp_path, monkeypatch):
    monkeypatch.delenv("MOUM_DECK_APP_DATA_DIR", raising=False)
    assert deck_sync.deck_data_dir(tmp_path / "x" / "local_library.db") == tmp_path / "x"
    monkeypatch.setenv("MOUM_DECK_APP_DATA_DIR", str(tmp_path / "env"))
    assert deck_sync.deck_data_dir(tmp_path / "x" / "local_library.db") == tmp_path / "env"


def test_apply_refuses_when_the_lock_is_held(tmp_path, monkeypatch):
    monkeypatch.delenv("MOUM_DECK_APP_DATA_DIR", raising=False)
    db = make_deck_db(tmp_path / "local_library.db", [{"rel_path": str(tmp_path / "a.flac"), "title": "A"}])
    p = deck_sync.plan(db, [ExportTrack(uid=1, src=str(tmp_path / "a.flac"), title="B", deck_id=1)])
    q = _hold(tmp_path / deck_sync.LOCK_NAME)
    try:
        with pytest.raises(deck_sync.DeckBusy):
            deck_sync.apply(p)                                         # default check: the lock next to the database
    finally:
        q.unlock()
    assert not list(tmp_path.glob("*.backup-*.zip"))


# ---- R3: the columns ------------------------------------------------------------------------------------------------
R3 = ("album_artist", "label", "catalog_no")


def _deck(tmp_path, with_cols: bool, files, extra_rows=None, name="local_library.db"):
    db = make_deck_db(tmp_path / name,
                      [{"rel_path": str(f), "title": f"T{i}", "artist": "Art", "album": "Alb", "comment": "deck note",
                        **((extra_rows or [{}] * 9)[i])} for i, f in enumerate(files)])
    return db


def _add_cols(db: Path) -> None:
    c = sqlite3.connect(db)
    with c:
        for col in R3:
            c.execute(f"ALTER TABLE tracks ADD COLUMN {col} TEXT DEFAULT ''")
    c.close()


def _et(i, f, **kw):
    return ExportTrack(uid=i, src=str(f), title=f"T{i - 1}", artist="Art", album="Alb", deck_id=i, **kw)


def test_columns_are_written_and_the_comment_is_left_alone(tmp_path):
    f = tmp_path / "a.flac"
    db = _deck(tmp_path, True, [f])
    _add_cols(db)
    t = _et(1, f, album_artist="Various Artists", label="Lbl", catalog_no="CAT-1")
    p = deck_sync.plan(db, [t], with_comment=False)
    assert p.has_columns and set(p.changes[0].fields) == set(R3)
    deck_sync.apply(p, is_running=None)
    row = sqlite3.connect(db).execute("SELECT album_artist, label, catalog_no, comment, title FROM tracks").fetchone()
    assert row == ("Various Artists", "Lbl", "CAT-1", "deck note", "T0")
    # a second look: nothing left to write
    assert deck_sync.plan(db, [t]).changes == []
    # an empty album artist (the artist stands in) never blanks deck's value
    t2 = _et(1, f, album_artist="", label="Lbl", catalog_no="CAT-1")
    assert deck_sync.plan(db, [t2]).changes == []
    # cleared on purpose: label / catalog number do go
    t3 = _et(1, f, album_artist="Various Artists", label="", catalog_no="CAT-1")
    assert set(deck_sync.plan(db, [t3]).changes[0].fields) == {"label"}


def test_comment_option_only_strips_the_old_player_note_when_deck_has_columns(tmp_path):
    f = tmp_path / "a.flac"
    db = _deck(tmp_path, True, [f], [{"comment": "deck note [moum player] Lbl · CAT-1"}])
    _add_cols(db)
    t = _et(1, f, label="Lbl", catalog_no="CAT-1")
    p = deck_sync.plan(db, [t], with_comment=True)
    assert p.changes[0].fields["comment"][1] == "deck note"           # stripped, never appended
    assert set(p.changes[0].fields) == {"comment", "label", "catalog_no"}
    deck_sync.apply(p, is_running=None)
    assert sqlite3.connect(db).execute("SELECT comment FROM tracks").fetchone()[0] == "deck note"
    # option off: comments are not touched even if they hold an old note
    db2 = _deck(tmp_path, True, [f], [{"comment": "deck note [moum player] Lbl"}], name="b.db")
    _add_cols(db2)
    p2 = deck_sync.plan(db2, [t], with_comment=False)
    assert p2.changes and all("comment" not in c.fields for c in p2.changes)


def test_old_schema_keeps_the_comment_fallback(tmp_path):
    f = tmp_path / "a.flac"
    db = _deck(tmp_path, False, [f])
    t = _et(1, f, album_artist="VA", label="Lbl", catalog_no="CAT-1")
    p = deck_sync.plan(db, [t], with_comment=True)
    assert not p.has_columns and set(p.changes[0].fields) == {"comment"}
    assert p.changes[0].fields["comment"][1] == "deck note [moum player] Lbl · CAT-1"
    deck_sync.apply(p, is_running=None)
    cols = {r[1] for r in sqlite3.connect(db).execute("PRAGMA table_info(tracks)")}
    assert not set(R3) & cols                                          # the player never adds a column to deck's table


def test_deck_reader_uses_deck_columns_as_the_base_values(tmp_path):
    f = tmp_path / "a.flac"
    db = _deck(tmp_path, True, [f])
    _add_cols(db)
    c = sqlite3.connect(db)
    with c:
        c.execute("UPDATE tracks SET album_artist='VA', label='Lbl', catalog_no=' CAT-9 '")
    c.close()
    t = deck_reader.read_library(db).tracks[0]
    assert (t.album_artist, t.tag_album_artist, t.label, t.tag_label, t.catalog_no, t.tag_catalog_no) == \
        ("VA", "VA", "Lbl", "Lbl", "CAT-9", "CAT-9")
    # the display rule: the player's override wins, deck's value is what "revert" goes back to
    from moum_player.library import overrides
    from moum_player.library.player_db import Override

    o = Override(path=str(f), label="Mine")
    overrides.apply_one(t, o)
    assert t.label == "Mine" and t.catalog_no == "CAT-9" and t.album_artist == "VA"
    overrides.restore(t)
    assert t.label == "Lbl"
    # an old deck (no columns) reads as empty
    db_old = make_deck_db(tmp_path / "old.db", [{"rel_path": str(f), "title": "x"}])
    t_old = deck_reader.read_library(db_old).tracks[0]
    assert (t_old.album_artist, t_old.label, t_old.catalog_no) == ("", "", "")


# ---- R3: the USB store ----------------------------------------------------------------------------------------------
def _lib3(tmp_path, with_cols=True, tag_schema="4"):
    from p2_helpers import make_song

    files = [make_song(tmp_path / "Music" / "A" / "B" / "01 One.flac", "One", "A", "B", track=1),
             make_song(tmp_path / "Music" / "A" / "B" / "02 Two.flac", "Two", "A", "B", track=2)]
    (tmp_path / "deck").mkdir()
    db = make_deck_db(tmp_path / "deck" / "local_library.db",
                      [{"rel_path": str(f), "title": f.stem, "artist": "A", "album": "B", "file_format": "flac"}
                       for f in files])
    if with_cols:
        _add_cols(db)
        c = sqlite3.connect(db)
        with c:
            c.execute("UPDATE tracks SET album_artist='VA', label='Lbl', catalog_no='C-1' WHERE id=1")
        c.close()
    c = sqlite3.connect(db)
    with c:
        c.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('tag_schema', ?)", (tag_schema,))
    c.close()
    data = deck_reader.read_library(db)
    ts = [export_track(t) for t in data.tracks]
    return db, ts, read_deck_extras(db, [t.deck_id for t in ts])


def test_usb_store_has_the_columns_and_tag_schema_4(tmp_path):
    assert usb.DEFAULT_TAG_SCHEMA == "4"
    db, ts, ex = _lib3(tmp_path)
    drive = tmp_path / "USB"
    res = usb.run(usb.plan(ts, drive, "deck", "add"), [], ex, usb.Options())
    assert not res.failed
    con = sqlite3.connect(usb.store_path(drive))
    assert con.execute("SELECT value FROM meta WHERE key='tag_schema'").fetchone()[0] == "4"
    rows = con.execute("SELECT title, album_artist, label, catalog_no FROM tracks ORDER BY id").fetchall()
    assert rows[0][1:] == ("VA", "Lbl", "C-1") and rows[1][1:] == ("", "", "")
    con.close()


def test_usb_store_from_the_fallback_schema(tmp_path):
    _db, ts, _ex = _lib3(tmp_path, with_cols=False)
    drive = tmp_path / "USB"
    res = usb.run(usb.plan(ts, drive, "deck", "add"), [], DeckExtras(), usb.Options())   # no deck schema to copy
    assert not res.failed
    con = sqlite3.connect(usb.store_path(drive))
    cols = [r[1] for r in con.execute("PRAGMA table_info(tracks)")]
    assert cols[-4:] == ["file_added_at", "album_artist", "label", "catalog_no"]
    assert con.execute("SELECT value FROM meta WHERE key='tag_schema'").fetchone()[0] == "4"
    names = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert "rescan_requests" not in names                                # nothing of R2 is ever written to a drive
    con.close()


def test_usb_store_from_an_older_pc_deck_gets_the_columns_and_schema_4(tmp_path):
    _db, ts, ex = _lib3(tmp_path, with_cols=False, tag_schema="3")       # an old deck on this PC: its CREATE is copied
    assert not any("label" in s for s in ex.schema_sql)
    drive = tmp_path / "USB"
    usb.run(usb.plan(ts, drive, "deck", "add"), [], ex, usb.Options())
    con = sqlite3.connect(usb.store_path(drive))
    assert {"album_artist", "label", "catalog_no"} <= {r[1] for r in con.execute("PRAGMA table_info(tracks)")}
    assert con.execute("SELECT value FROM meta WHERE key='tag_schema'").fetchone()[0] == "4"
    con.close()


# ---- R3: the tag names ----------------------------------------------------------------------------------------------
def test_label_and_catalog_tag_names(tmp_path):
    from mutagen.flac import FLAC
    from mutagen.id3 import ID3
    from mutagen.mp4 import MP4

    from moum_player.library import tag_writer as tw
    from test_tag_writer import VALUES, make_file

    v = {k: VALUES[k] for k in ("label", "catalog_no", "album_artist")}
    m = make_file(tmp_path, ".m4a")
    tw.write_tags(m, v)
    t = MP4(str(m)).tags
    assert bytes(t["----:com.apple.iTunes:LABEL"][0]) == b"Tidal Records"
    assert bytes(t["----:com.apple.iTunes:CATALOGNUMBER"][0]) == b"TR-007" and t["aART"] == ["Various Artists"]
    p3 = make_file(tmp_path, ".mp3")
    tw.write_tags(p3, v)
    i = ID3(str(p3))
    assert str(i["TPUB"]) == "Tidal Records" and str(i["TXXX:CATALOGNUMBER"]) == "TR-007" and str(i["TPE2"]) == "Various Artists"
    fl = make_file(tmp_path, ".flac")
    tw.write_tags(fl, v)
    f = FLAC(str(fl))
    assert f["LABEL"] == ["Tidal Records"] and f["CATALOGNUMBER"] == ["TR-007"] and f["ALBUMARTIST"] == ["Various Artists"]


def test_reading_accepts_the_decks_fallback_tags(tmp_path):
    from mutagen.flac import FLAC

    from moum_player.library import tag_writer as tw
    from test_tag_writer import make_file

    fl = make_file(tmp_path, ".flac")
    f = FLAC(str(fl))
    f["ORGANIZATION"] = ["Org Records"]
    f["ALBUM ARTIST"] = ["Spaced Artist"]
    f["CATALOGNUMBER"] = ["X-1"]
    f.save()
    got = tw.read_values(fl)
    assert (got["label"], got["album_artist"], got["catalog_no"]) == ("Org Records", "Spaced Artist", "X-1")
    # writing a label replaces the fallback key instead of leaving two
    tw.write_tags(fl, {"label": "New"})
    f = FLAC(str(fl))
    assert f["LABEL"] == ["New"] and "ORGANIZATION" not in f


# ---- R4: moved files ------------------------------------------------------------------------------------------------
def _relink_world(tmp_path, scan=True):
    old, new = tmp_path / "old" / "a.flac", tmp_path / "new" / "a.flac"
    other = tmp_path / "old" / "b.flac"
    old.parent.mkdir()
    new.parent.mkdir()
    for f in (old, other):
        f.write_bytes(b"x")
    new.write_bytes(b"x")                                               # the file now lives at `new`
    old.unlink()
    db = make_deck_db(tmp_path / "local_library.db", [{"rel_path": str(old), "title": "A"},
                                                       {"rel_path": str(other), "title": "B"}],
                      playlists=[("P", [1, 2])])
    c = sqlite3.connect(db)
    with c:
        c.execute("INSERT INTO cue_points (track_id, idx, position_sec, color, name) VALUES (1, 1, 2.5, '#E5484D', 'c')")
        c.execute("INSERT INTO loops (track_id, start_sec, end_sec) VALUES (1, 1, 2)")
        c.execute("INSERT INTO play_history (track_id, played_at) VALUES (1, '2026-01-01')")
        c.executemany("INSERT INTO scan_state (rel_path, mtime) VALUES (?, ?)", [(str(old), 11.0), (str(other), 22.0)])
    c.close()
    return db, old, new, other


def test_relink_keeps_cues_playlists_and_moves_scan_state(tmp_path):
    db, old, new, other = _relink_world(tmp_path)
    p = deck_sync.plan(db, [], moves=[(str(old), str(new))])
    assert len(p.relinks) == 1 and p.relinks[0].old == str(old) and p.relinks[0].new == str(new) and p.total == 1
    deck_sync.apply(p, is_running=None)
    assert [r.deck_id for r in p.relinked] == [1]
    c = sqlite3.connect(db)
    assert c.execute("SELECT id, rel_path FROM tracks ORDER BY id").fetchall() == [(1, str(new)), (2, str(other))]
    assert c.execute("SELECT track_id, idx, position_sec FROM cue_points").fetchall() == [(1, 1, 2.5)]
    assert c.execute("SELECT track_id FROM loops").fetchall() == [(1,)]
    assert c.execute("SELECT track_id FROM play_history").fetchall() == [(1,)]
    assert c.execute("SELECT track_id FROM playlist_tracks ORDER BY position").fetchall() == [(1,), (2,)]
    assert dict(c.execute("SELECT rel_path, mtime FROM scan_state")) == {str(new): 11.0, str(other): 22.0}
    c.close()
    # nothing left to move on the next look
    p2 = deck_sync.plan(db, [], moves=[(str(old), str(new))])
    assert not p2.relinks and p2.relink_settled == [str(old)]


def test_relink_is_skipped_when_the_new_path_already_has_a_row(tmp_path):
    db, old, new, other = _relink_world(tmp_path)
    c = sqlite3.connect(db)
    with c:
        c.execute("INSERT INTO tracks (rel_path, title, added_at) VALUES (?, 'dup', '2026-01-01')", (str(new),))
    c.close()
    p = deck_sync.plan(db, [], moves=[(str(old), str(new))])
    assert not p.relinks and len(p.relink_skipped) == 1 and "already" in p.relink_skipped[0].reason
    # and if the row appears between the preview and the write, the guarded SQL changes nothing
    p.relinks = [deck_sync.Relink(1, str(old), str(new), "A", str(old))]
    deck_sync.apply(p, is_running=None)
    assert p.relinked == []
    c = sqlite3.connect(db)
    assert c.execute("SELECT rel_path FROM tracks WHERE id=1").fetchone()[0] == str(old)
    assert c.execute("SELECT count(*) FROM scan_state WHERE rel_path=?", (str(old),)).fetchone()[0] == 1   # not moved
    c.close()


def test_relink_needs_the_new_file_and_a_deck_row(tmp_path):
    db, old, new, other = _relink_world(tmp_path)
    ghost = tmp_path / "nowhere" / "a.flac"
    p = deck_sync.plan(db, [], moves=[(str(old), str(ghost)), (str(tmp_path / "unknown.flac"), str(new))])
    assert not p.relinks and [r.reason for r in p.relink_skipped] == ["the file is not there"]
    assert p.relink_settled == [str(tmp_path / "unknown.flac")]


def test_relink_with_tag_changes_in_one_transaction(tmp_path):
    db, old, new, other = _relink_world(tmp_path)
    t = ExportTrack(uid=1, src=str(old), title="A renamed", deck_id=1)
    p = deck_sync.plan(db, [t], moves=[(str(old), str(new))])
    assert len(p.changes) == 1 and len(p.relinks) == 1
    deck_sync.apply(p, is_running=None)
    assert sqlite3.connect(db).execute("SELECT title, rel_path FROM tracks WHERE id=1").fetchone() == ("A renamed", str(new))


def test_player_db_records_moves_and_collapses_chains(tmp_path):
    pdb = PlayerDB(tmp_path / "player.db")
    from moum_player.library.player_db import LibRow

    a, b, c = (str(tmp_path / n / "s.flac") for n in "abc")
    pdb.add_library([LibRow(path=a, title="s")])
    pdb.relocate([(a, b)])
    assert pdb.pending_moves() == [(a, b)]
    pdb.relocate([(b, c)])
    assert pdb.pending_moves() == [(a, c)]                              # A -> B -> C is A -> C
    pdb.relocate([(c, a)])
    assert pdb.pending_moves() == []                                    # back home: nothing to tell deck
    pdb.relocate([(a, b)])
    pdb.forget_moves([a])
    assert pdb.pending_moves() == []
    pdb.close()
