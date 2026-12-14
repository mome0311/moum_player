"""Q: after tags are written into files, moum deck is asked to re-read them (rescan_requests, R2). tmp only."""
import datetime
import sqlite3

import pytest

from moum_player.library import deck_rescan
from synth import make_deck_db
from platform_marks import not_as_root, windows_only

CREATE = """CREATE TABLE IF NOT EXISTS rescan_requests (
    rel_path TEXT PRIMARY KEY, requested_at TEXT NOT NULL, source TEXT DEFAULT 'player')"""


def _deck(tmp_path, rels, with_table=True, name="lib.db"):
    db = make_deck_db(tmp_path / name, [{"rel_path": r, "title": "t"} for r in rels])
    if with_table:
        c = sqlite3.connect(db)
        c.execute(CREATE)
        c.commit()
        c.close()
    return db


def _rows(db):
    c = sqlite3.connect(db)
    try:
        return c.execute("SELECT rel_path, requested_at, source FROM rescan_requests ORDER BY rel_path").fetchall()
    finally:
        c.close()


def _tables(db):
    c = sqlite3.connect(db)
    try:
        return {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    finally:
        c.close()


@windows_only
def test_request_uses_exact_rel_path_and_utc_time(tmp_path):
    song = tmp_path / "Music" / "A_b%.mp3"
    db = _deck(tmp_path, [str(song), str(tmp_path / "Music" / "other.mp3")])
    before = datetime.datetime.now(datetime.timezone.utc)
    # the caller's spelling differs (slashes, case); the row is written with the string stored in tracks
    asked = str(song).replace("\\", "/").upper().replace("MP3", "mp3")
    assert deck_rescan.request_rescan(db, [asked]) == 1
    rows = _rows(db)
    assert len(rows) == 1 and rows[0][0] == str(song) and rows[0][2] == "player"
    t = datetime.datetime.fromisoformat(rows[0][1])
    assert t.utcoffset() == datetime.timedelta(0) and before <= t <= datetime.datetime.now(datetime.timezone.utc)
    deck_rescan.request_rescan(db, [str(song)])                       # again: replaced, not duplicated
    assert len(_rows(db)) == 1


def test_non_ascii_upper_case_names_are_found(tmp_path):
    song = tmp_path / "Éric Ünal Ａ.mp3"
    db = _deck(tmp_path, [str(song)])
    assert deck_rescan.request_rescan(db, [str(song)]) == 1
    assert [r[0] for r in _rows(db)] == [str(song)]


def test_old_deck_without_the_table_gets_nothing(tmp_path):
    song = tmp_path / "a.mp3"
    db = _deck(tmp_path, [str(song)], with_table=False)
    before = _tables(db)
    assert deck_rescan.request_rescan(db, [str(song)]) == 0
    assert _tables(db) == before and "rescan_requests" not in _tables(db)


def test_own_songs_and_bad_input_are_skipped(tmp_path):
    song = tmp_path / "a.mp3"
    db = _deck(tmp_path, [str(song)])
    assert deck_rescan.request_rescan(db, [str(tmp_path / "own" / "a.mp3"), str(tmp_path / "zzz.mp3")]) == 0
    assert _rows(db) == []
    assert deck_rescan.request_rescan(db, []) == 0
    assert deck_rescan.request_rescan(tmp_path / "missing.db", [str(song)]) == 0
    assert not (tmp_path / "missing.db").exists()                    # never creates a database
    assert deck_rescan.request_rescan(None, [str(song)]) == 0


def test_locked_db_returns_zero_without_raising(tmp_path, monkeypatch):
    song = tmp_path / "a.mp3"
    db = _deck(tmp_path, [str(song)])
    monkeypatch.setattr(deck_rescan, "BUSY_TIMEOUT_MS", 100)
    c = sqlite3.connect(db, isolation_level=None)
    c.execute("BEGIN EXCLUSIVE")
    try:
        assert deck_rescan.request_rescan(db, [str(song)]) == 0
    finally:
        c.execute("ROLLBACK")
        c.close()
    assert _rows(db) == []
    assert deck_rescan.request_rescan(db, [str(song)]) == 1          # free again


@not_as_root
def test_read_only_file_returns_zero(tmp_path):
    import os
    import stat

    song = tmp_path / "a.mp3"
    db = _deck(tmp_path, [str(song)])
    os.chmod(db, stat.S_IREAD)
    try:
        assert deck_rescan.request_rescan(db, [str(song)]) == 0
    finally:
        os.chmod(db, stat.S_IWRITE | stat.S_IREAD)
    assert _rows(db) == []


# ---- integration through the window ---------------------------------------------------------------------------------
from test_ui_u2 import build, lib, track  # noqa: E402,F401  (the fixtures of the u2 window tests)


def _add_table(db):
    c = sqlite3.connect(db)
    c.execute(CREATE)
    c.commit()
    c.close()


def test_edit_with_write_tags_requests_a_rescan_and_usb_gets_none(qtbot, lib, deck_db_path, tmp_path):
    pytest.importorskip("mutagen")
    _add_table(deck_db_path)
    usb = _deck(tmp_path, [str(lib / "0.wav")], name="usb_store.db")
    win = build(qtbot)
    qtbot.wait(500)
    win.edit_track(track(win, "Song 0"))
    win.overlay.panel.fields["title"].setText("Harbour Lights")
    win.overlay.panel.save_btn.click()
    win.wait_jobs()                     # the tags are written behind a progress panel
    rows = _rows(deck_db_path)
    assert [r[0] for r in rows] == [str(lib / "0.wav")] and rows[0][2] == "player"
    assert _rows(usb) == []
    # library only (write_tags off): nothing was written into a file, nothing is requested
    c = sqlite3.connect(deck_db_path)
    c.execute("DELETE FROM rescan_requests")
    c.commit()
    c.close()
    win.edit_track(track(win, "Song 1"))
    win.overlay.panel.tags.setChecked(False)
    win.overlay.panel.fields["title"].setText("Only Here")
    win.overlay.panel.save_btn.click()
    win.wait_jobs()                     # the tags are written behind a progress panel
    assert _rows(deck_db_path) == []
    win.close()


def test_undo_restore_requests_a_rescan(qtbot, lib, deck_db_path):
    pytest.importorskip("mutagen")
    _add_table(deck_db_path)
    win = build(qtbot)
    win.edit_track(track(win, "Song 2"))
    win.overlay.panel.fields["title"].setText("Bulk Title")
    win.overlay.panel.tags.setChecked(False)
    win.overlay.panel.save_btn.click()
    win.wait_jobs()                     # the tags are written behind a progress panel
    p = win.open_write_tags()
    win.wait_jobs()
    p.write_btn.click()
    win.wait_jobs()
    assert str(lib / "2.wav") in [r[0] for r in _rows(deck_db_path)]
    c = sqlite3.connect(deck_db_path)
    c.execute("DELETE FROM rescan_requests")
    c.commit()
    c.close()
    p.cancel_btn.click()
    u = win.open_undo_tags()
    u.batch_chosen.emit(0)
    win.wait_jobs()
    u.restore_btn.click()
    win.wait_jobs()
    assert str(lib / "2.wav") in [r[0] for r in _rows(deck_db_path)]
    win.close()


def test_no_request_when_the_deck_db_is_missing_or_player_is_read_only(qtbot, lib, deck_db_path):
    _add_table(deck_db_path)
    win = build(qtbot)
    song = str(lib / "0.wav")
    win.pdb.read_only = True
    assert win.request_deck_rescan([song]) == 0 and _rows(deck_db_path) == []
    win.pdb.read_only = False
    from moum_player.library import models as lm

    state, win._db_state = win._db_state, lm.MISSING
    assert win.request_deck_rescan([song]) == 0 and _rows(deck_db_path) == []
    win._db_state = state
    assert win.request_deck_rescan([song]) == 1
    win.close()
