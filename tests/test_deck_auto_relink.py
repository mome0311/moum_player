"""moum deck follows moum player: the files Organise / Tidy / Convert moved are re-pointed in moum deck's library by
themselves (library/deck_relink.py + ui/deck_relink_ui.py). Synthetic deck databases and a real QLockFile as "moum
deck is running"; tmp data only."""
from __future__ import annotations

import hashlib
import os
import sqlite3
import time
from pathlib import Path

import pytest
from PySide6.QtCore import QLockFile
from PySide6.QtWidgets import QApplication

from moum_player import paths
from moum_player.library import deck_link, deck_relink as R, deck_sync
from moum_player.library.player_db import LibRow, path_key
from moum_player.ui import i18n
from p2_helpers import make_song
from synth import make_deck_db
from test_p2_ui import build


@pytest.fixture(autouse=True)
def _no_process_look(monkeypatch):
    """No lock file = an older deck: the process look would start PowerShell. Tests say "not running" instead."""
    monkeypatch.setattr(deck_sync, "_process_state", lambda: False)


class World:
    pass


def _lock_dir(deck_db_path) -> Path:
    return deck_sync.deck_data_dir(deck_db_path)


def _hold(deck_db_path) -> QLockFile:
    q = QLockFile(str(_lock_dir(deck_db_path) / deck_sync.LOCK_NAME))
    q.setStaleLockTime(0)
    assert q.tryLock(0)
    return q


def dump(db) -> dict:
    """Everything of a deck database with the song paths masked: schema, user_version and every table's rows."""
    c = sqlite3.connect(db)
    try:
        out = {"schema": sorted(c.execute("SELECT type, name, sql FROM sqlite_master").fetchall(), key=lambda r: (r[0], r[1])),
               "user_version": c.execute("PRAGMA user_version").fetchone()[0]}
        for (name,) in c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'").fetchall():
            cols = [r[1] for r in c.execute(f"PRAGMA table_info({name})")]
            sel = ", ".join("''" if col == "rel_path" else col for col in cols)
            out[name] = c.execute(f"SELECT {sel} FROM {name} ORDER BY 1, 2").fetchall()
        return out
    finally:
        c.close()


def rel_paths(db) -> dict:
    c = sqlite3.connect(db)
    try:
        return {"tracks": dict(c.execute("SELECT id, rel_path FROM tracks")),
                "scan": sorted(r[0] for r in c.execute("SELECT rel_path FROM scan_state"))}
    finally:
        c.close()


def sha(p) -> str:
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def settle(qtbot, win, timeout=15000):
    qtbot.waitUntil(lambda: not win.deck_relink.running and not win._jobs, timeout=timeout)
    QApplication.processEvents()


def make_world(qtbot, tmp_path, deck_db_path, outside=False, deck4=True) -> World:
    """root: the library folder. a: a song in player.db AND in moum deck (cues, loops, playlist, scan_state);
    b: a song of the player only. outside=True: c, known by moum deck and the player but outside the folder."""
    w = World()
    w.root = paths.default_music_dir()
    w.a = make_song(w.root / "loose" / "a.flac", "Alpha", "Band", "Record", track=1, value=0.11)
    w.b = make_song(w.root / "loose" / "b.flac", "Beta", "Band", "Record", track=2, value=0.12)
    rows = [{"rel_path": str(w.a), "title": "Alpha", "artist": "Band", "album": "Record", "duration_sec": 1.0,
             "track_number": 1, "bpm": 128.0}]
    w.c = None
    if outside:
        w.c = make_song(tmp_path / "elsewhere" / "c.flac", "Gamma", "Other", "Disc", track=1, value=0.13)
        rows.append({"rel_path": str(w.c), "title": "Gamma", "artist": "Other", "album": "Disc", "duration_sec": 1.0})
    make_deck_db(deck_db_path, rows, playlists=[("P", [1])])
    c = sqlite3.connect(deck_db_path)
    with c:
        c.execute("INSERT INTO cue_points (track_id, idx, position_sec, color, name) VALUES (1, 1, 2.5, '#E5484D', 'c')")
        c.execute("INSERT INTO loops (track_id, start_sec, end_sec) VALUES (1, 1, 2)")
        c.execute("INSERT INTO play_history (track_id, played_at) VALUES (1, '2026-01-01')")
        c.executemany("INSERT INTO scan_state (rel_path, mtime) VALUES (?, ?)",
                      [(r["rel_path"], 11.0 + i) for i, r in enumerate(rows)])
        c.execute("PRAGMA user_version=7")
        if deck4:                                                                # moum deck 4+: the R3 columns
            for col in ("album_artist", "label", "catalog_no"):
                c.execute(f"ALTER TABLE tracks ADD COLUMN {col} TEXT DEFAULT ''")
    c.close()
    w.deck_db = deck_db_path
    w.win = win = build(qtbot)
    lib = [LibRow(path=str(w.a), title="Alpha", artist="Band", album="Record", track_number=1),
           LibRow(path=str(w.b), title="Beta", artist="Band", album="Record", track_number=2)]
    if outside:
        lib.append(LibRow(path=str(w.c), title="Gamma", artist="Other", album="Disc", track_number=1))
    win.pdb.add_library(lib)
    win._own_changed()
    w.new_a = w.root / "Band" / "Record" / "01 Alpha.flac"
    w.new_b = w.root / "Band" / "Record" / "02 Beta.flac"
    return w


def organise(qtbot, w):
    p = _preview(w.win)
    if p is None:                                                                # the look at moum deck ran off the UI thread
        qtbot.waitUntil(lambda: w.win.overlay is not None, timeout=15000)
        p = w.win.overlay.panel
    assert p is not None and p.move_btn.isEnabled()
    p.move_btn.click()
    qtbot.waitUntil(lambda: not w.win._jobs, timeout=15000)                      # an older deck: the look runs first
    QApplication.processEvents()
    return p


def relink_open(qtbot, w):
    """The file of the deck song `a` moved and was relinked in the player (Find missing files) - while moum deck is
    open Organise holds its songs back, so this is how a move reaches the open-deck state."""
    from moum_player.ui.dupes_relink import apply_relink

    w.new_a.parent.mkdir(parents=True, exist_ok=True)
    os.replace(w.a, w.new_a)
    assert apply_relink(w.win, [(str(w.a), str(w.new_a))])


def notation(p) -> str:
    return deck_link.deck_notation(str(p))


# ---- the preview ------------------------------------------------------------------------------------------------------
def test_organise_now_includes_deck_songs_inside_the_library_folder_only(qtbot, tmp_path, deck_db_path):
    w = make_world(qtbot, tmp_path, deck_db_path, outside=True)
    p = _preview(w.win)
    moves = {Path(m.src).name: m for m in p.plan.moves}
    assert set(moves) == {"a.flac", "b.flac"}                                  # c is outside the folder: left alone
    assert moves["a.flac"].deck is True and moves["b.flac"].deck is False
    assert p.plan.deck_moves == 1
    assert [Path(x).name for x in p.plan.skipped.get("outside", [])] == ["c.flac"]
    assert "deck" not in p.plan.skipped
    assert p.deck_note is not None and "1 of them is a moum deck song" in p.deck_note.text()
    tags = [r for r in p.findChildren(type(p.deck_note)) if r is not p.deck_note and r.text() == "moum deck"]
    assert len(tags) == 1                                                       # only a's row is marked
    w.win.close()


def test_the_preview_in_japanese(qtbot, tmp_path, deck_db_path):
    w = make_world(qtbot, tmp_path, deck_db_path)
    w.win.set_language("ja")
    p = _preview(w.win)
    assert "うち1曲は moum deck の曲です。移動後に、moum deck も自動で更新します。" in p.deck_note.text()
    from test_japanese_ui import latin_words, shown_texts

    mine = [p.deck_note.text(), p.foot.note.text()] + [r.toolTip() for r in p.findChildren(type(p.deck_note)) if r.toolTip()]
    assert "ファイルは移動するだけで、上書きはしません。あとから取り消せます。" in mine
    assert "moum deck の曲です。移動後に、moum deck も自動で更新します。" in mine
    assert [t for t in mine if latin_words(t)] == []
    assert not i18n.missing(), i18n.missing()
    w.win.close()


# ---- moum deck closed: applied at once ---------------------------------------------------------------------------------
def test_move_with_deck_closed_relinks_at_once_and_nothing_else_changes(qtbot, tmp_path, deck_db_path):
    w = make_world(qtbot, tmp_path, deck_db_path)
    before = dump(deck_db_path)
    organise(qtbot, w)
    settle(qtbot, w.win)
    assert w.new_a.is_file() and w.new_b.is_file() and not w.a.exists()
    rp = rel_paths(deck_db_path)
    assert rp["tracks"] == {1: notation(w.new_a)} and notation(w.new_a) in rp["scan"]
    after = dump(deck_db_path)
    assert after == before                                                      # every other column, table, user_version
    assert after["library_sources"] == []                                       # no folder source was added either
    assert w.win.pdb.pending_moves() == []                                      # a's record is done; b (not deck's) is settled
    shown = {t.path for t in w.win.cache.tracks}
    assert notation(w.new_a) in shown and str(w.new_b) in shown
    assert not [t for t in w.win.cache.tracks if t.missing]                     # nothing shown as missing
    assert "Updated the song locations in moum deck: 1 song" in w.win.toast.message
    assert "Moved 2 files to match their tags." in w.win.toast.message
    assert len(list(deck_db_path.parent.glob("local_library.db.auto-backup-*.zip"))) == 1       # a backup came first
    assert w.win.deck_relink.status().pending == 0
    w.win.close()


def test_undo_relinks_back(qtbot, tmp_path, deck_db_path):
    w = make_world(qtbot, tmp_path, deck_db_path)
    organise(qtbot, w)
    settle(qtbot, w.win)
    w.win.toast.button("Undo").click()
    settle(qtbot, w.win)
    assert rel_paths(deck_db_path)["tracks"] == {1: str(w.a)} and w.a.is_file()
    w.win.close()


def test_toggle_off_leaves_the_records_pending(qtbot, tmp_path, deck_db_path):
    w = make_world(qtbot, tmp_path, deck_db_path)
    w.win.set_setting("deck_auto_relink", False)
    before = sha(deck_db_path)
    organise(qtbot, w)
    settle(qtbot, w.win)
    assert sha(deck_db_path) == before and len(w.win.pdb.pending_moves()) == 2
    w.win.deck_relink.poll()                                                    # still off
    settle(qtbot, w.win)
    assert sha(deck_db_path) == before
    w.win.set_setting("deck_auto_relink", True)
    w.win.deck_relink.poll()
    settle(qtbot, w.win)
    assert rel_paths(deck_db_path)["tracks"] == {1: notation(w.new_a)}
    w.win.close()


# ---- moum deck running: pending, then the periodic check ---------------------------------------------------------------
def test_deck_running_keeps_it_pending_then_the_check_applies_it(qtbot, tmp_path, deck_db_path):
    w = make_world(qtbot, tmp_path, deck_db_path)
    before = sha(deck_db_path)
    q = _hold(deck_db_path)
    try:
        relink_open(qtbot, w)
        settle(qtbot, w.win)
        assert sha(deck_db_path) == before                                      # nothing written
        st = w.win.deck_relink.status()
        assert st.pending == 1 and st.busy is True
        assert "When moum deck is closed, its song locations are updated automatically (1 song)" in w.win.toast.message
        assert "Relinked 1 song" in w.win.toast.message                            # the note rides on the move toast
        w.win.deck_relink.poll()                                                # a periodic look: still open
        settle(qtbot, w.win)
        assert sha(deck_db_path) == before and w.win.deck_relink.status().pending == 1
        # the shown library still has the song at its new place (nothing missing) while it waits
        assert notation(w.new_a) in {t.path for t in w.win.cache.tracks} or str(w.new_a) in {t.path for t in w.win.cache.tracks}
    finally:
        q.unlock()
    w.win.deck_relink.poll()                                                    # what the timer does every 45 s
    settle(qtbot, w.win)
    assert rel_paths(deck_db_path)["tracks"] == {1: notation(w.new_a)}
    assert w.win.deck_relink.status().pending == 0 and not w.win.deck_relink.problems
    assert "Updated the song locations in moum deck: 1 song" in w.win.toast.message
    w.win.close()


def test_the_timer_is_a_cheap_periodic_check(qtbot, tmp_path, deck_db_path):
    w = make_world(qtbot, tmp_path, deck_db_path)
    ctl = w.win.deck_relink
    assert ctl.timer.isActive() and 30_000 <= ctl.timer.interval() <= 60_000
    w.win.close()


def test_the_write_looks_at_the_lock_again_right_before_writing(qtbot, tmp_path, deck_db_path):
    w = make_world(qtbot, tmp_path, deck_db_path)
    w.new_a.parent.mkdir(parents=True, exist_ok=True)
    os.replace(w.a, w.new_a)
    moves = [(str(w.a), str(w.new_a))]
    before = sha(deck_db_path)
    out = R.apply_pending(deck_db_path, deck_db_path, moves, is_running=lambda: True)     # deck opened in the meantime
    assert out.status == R.BUSY and out.forget == [] and sha(deck_db_path) == before
    assert not list(deck_db_path.parent.glob("*.backup-*.zip"))
    q = _hold(deck_db_path)
    try:
        out = R.apply_pending(deck_db_path, deck_db_path, moves)                          # the real lock file
        assert out.status == R.BUSY and sha(deck_db_path) == before
    finally:
        q.unlock()
    out = R.apply_pending(deck_db_path, deck_db_path, moves)
    assert out.status == R.APPLIED and len(out.relinked) == 1
    again = R.apply_pending(deck_db_path, deck_db_path, moves)                            # idempotent
    assert again.status == R.NOTHING and again.forget == [str(w.a)] and not again.relinked
    w.win.close()


# ---- start-up and quit ------------------------------------------------------------------------------------------------
def test_leftover_pending_moves_are_applied_at_start_up(qtbot, tmp_path, deck_db_path):
    w = make_world(qtbot, tmp_path, deck_db_path)
    w.new_a.parent.mkdir(parents=True)
    os.replace(w.a, w.new_a)                                                     # the file moved ...
    w.win.pdb.relocate([(str(w.a), str(w.new_a))])                               # ... player.db knows ... then "a crash"
    assert w.win.pdb.pending_moves() and rel_paths(deck_db_path)["tracks"] == {1: str(w.a)}
    w.win._own_changed()
    q = _hold(deck_db_path)                                                      # moum deck is open while moum player quits
    w.win.close()
    q.unlock()
    # next start: the controller's first look (the window schedules it 4 s after start-up)
    win2 = build(qtbot)
    assert win2.pdb.pending_moves() == [(str(w.a), str(w.new_a))]
    win2.deck_relink.poll()
    settle(qtbot, win2)
    assert rel_paths(deck_db_path)["tracks"] == {1: notation(w.new_a)}
    assert win2.pdb.pending_moves() == []
    win2.close()


def test_start_up_look_is_scheduled(qtbot, tmp_path, deck_db_path, monkeypatch):
    calls = []
    from moum_player.ui import deck_relink_ui

    monkeypatch.setattr(deck_relink_ui.DeckRelinkController, "poll", lambda self: calls.append(1))
    from PySide6.QtCore import QTimer

    seen = []
    real = QTimer.singleShot
    monkeypatch.setattr(QTimer, "singleShot", staticmethod(lambda ms, *a: (seen.append(ms), real(10_000_000, *a))[1]))
    make_deck_db(deck_db_path, [])
    win = build(qtbot)
    assert 4000 in seen
    win.close()


def test_quit_relinks_with_the_backup_too(qtbot, tmp_path, deck_db_path):
    w = make_world(qtbot, tmp_path, deck_db_path)
    q = _hold(deck_db_path)
    try:
        relink_open(qtbot, w)
        settle(qtbot, w.win)
    finally:
        q.unlock()
    assert rel_paths(deck_db_path)["tracks"] == {1: str(w.a)}
    w.win.deck_relink.on_shutdown()
    assert rel_paths(deck_db_path)["tracks"] == {1: notation(w.new_a)}
    assert len(list(deck_db_path.parent.glob("*.auto-backup-*.zip"))) == 1               # R4: the backup comes first
    w.win.close()


def test_quit_never_waits_long(qtbot, tmp_path, deck_db_path, monkeypatch):
    from moum_player.ui import deck_relink_ui

    w = make_world(qtbot, tmp_path, deck_db_path)
    q = _hold(deck_db_path)
    try:
        relink_open(qtbot, w)
        settle(qtbot, w.win)
    finally:
        q.unlock()
    monkeypatch.setattr(deck_relink_ui, "QUIT_WAIT", 0.3)
    monkeypatch.setattr(R, "apply_pending", lambda *a, **k: time.sleep(5))
    t0 = time.monotonic()
    w.win.deck_relink.on_shutdown()
    assert time.monotonic() - t0 < 2.0
    assert len(w.win.pdb.pending_moves()) == 1                                   # kept for the next start
    w.win.close()


def test_quit_leaves_it_alone_while_deck_runs(qtbot, tmp_path, deck_db_path):
    w = make_world(qtbot, tmp_path, deck_db_path)
    q = _hold(deck_db_path)
    try:
        relink_open(qtbot, w)
        settle(qtbot, w.win)
        before = sha(deck_db_path)
        w.win.deck_relink.on_shutdown()
        assert sha(deck_db_path) == before
    finally:
        q.unlock()
    w.win.close()


# ---- conflicts and repeated failures ----------------------------------------------------------------------------------
def test_conflict_rows_are_skipped_and_reported(qtbot, tmp_path, deck_db_path):
    w = make_world(qtbot, tmp_path, deck_db_path)
    c = sqlite3.connect(deck_db_path)
    with c:                                                                       # deck already has a row at the new path
        c.execute("INSERT INTO tracks (rel_path, title, added_at) VALUES (?, 'dup', '2026-01-01')", (notation(w.new_a),))
    c.close()
    before = dump(deck_db_path)
    rel_before = rel_paths(deck_db_path)
    w.win.load_library(force=True)
    organise(qtbot, w)
    settle(qtbot, w.win)
    assert dump(deck_db_path) == before and rel_paths(deck_db_path) == rel_before   # nothing written for that row
    ctl = w.win.deck_relink
    assert [p[0] for p in ctl.problems] == ["Alpha"] and ctl.problems[0][1] == deck_sync.DUP_REASON
    assert "1 song in moum deck could not be updated" in w.win.toast.message
    assert (str(w.a), str(w.new_a)) not in w.win.pdb.pending_moves()               # a conflict that never applies: forgotten
    w.win.close()


def test_a_row_that_changed_is_never_overwritten(qtbot, tmp_path, deck_db_path):
    w = make_world(qtbot, tmp_path, deck_db_path)
    w.new_a.parent.mkdir(parents=True)
    os.replace(w.a, w.new_a)
    # the plan sees the row at the old path, but it moved on before the write: the guarded SQL changes nothing
    p = deck_sync.plan(deck_db_path, [], moves=[(str(w.a), str(w.new_a))])
    c = sqlite3.connect(deck_db_path)
    with c:
        c.execute("UPDATE tracks SET rel_path='X:/elsewhere.flac' WHERE id=1")
    c.close()
    deck_sync.apply(p, is_running=None, backup=False)
    assert p.relinked == [] and rel_paths(deck_db_path)["tracks"] == {1: "X:/elsewhere.flac"}
    w.win.close()


def test_repeated_failures_are_marked_failed_and_not_retried(qtbot, tmp_path, deck_db_path):
    w = make_world(qtbot, tmp_path, deck_db_path)
    w.win.set_setting("deck_auto_relink", False)
    organise(qtbot, w)
    w.win.set_setting("deck_auto_relink", True)
    new_a = w.new_a
    ghost = Path(str(new_a) + ".gone")
    w.win.pdb.relocate([(str(new_a), str(ghost))])                              # the file is "not there" for deck
    new_a.rename(tmp_path / "away.flac")
    ctl = w.win.deck_relink
    for n in range(R.MAX_ATTEMPTS):
        assert ctl.status().failed == 0
        assert ctl.kick() is True
        settle(qtbot, w.win)
    st = ctl.status()
    assert st.failed == 1 and st.pending == 0 and len(st.problems) == 1
    assert st.problems[0][1] == "the file is not there"
    before = sha(deck_db_path)
    assert ctl.kick() is False                                                   # given up: no more attempts
    settle(qtbot, w.win)
    assert sha(deck_db_path) == before
    assert (str(w.a), str(ghost)) in w.win.pdb.pending_moves()                  # the record stays for a manual sync
    assert ctl.kick(force=True) is True                                          # Update now tries again
    settle(qtbot, w.win)
    assert ctl.attempts[path_key(str(w.a))] == 1
    w.win.close()


def test_errors_count_as_attempts_too(qtbot, tmp_path, deck_db_path, monkeypatch):
    w = make_world(qtbot, tmp_path, deck_db_path)
    w.win.set_setting("deck_auto_relink", False)
    organise(qtbot, w)
    w.win.set_setting("deck_auto_relink", True)

    def boom(*a, **k):
        raise sqlite3.DatabaseError("disk image is malformed")

    monkeypatch.setattr(deck_sync, "apply", boom)
    ctl = w.win.deck_relink
    for _ in range(R.MAX_ATTEMPTS):
        assert ctl.kick() is True
        settle(qtbot, w.win)
    assert ctl.status().failed == 1 and ctl.kick() is False                      # a only: b is not moum deck's
    assert "malformed" in ctl.problems[0][2]
    w.win.close()


# ---- the guards -------------------------------------------------------------------------------------------------------
def test_only_the_configured_database_with_the_agreed_shape_is_written(qtbot, tmp_path, deck_db_path):
    w = make_world(qtbot, tmp_path, deck_db_path)
    w.new_a.parent.mkdir(parents=True)
    os.replace(w.a, w.new_a)
    moves = [(str(w.a), str(w.new_a))]
    other = tmp_path / "other.db"
    other.write_bytes(deck_db_path.read_bytes())
    before = sha(other)
    out = R.apply_pending(other, deck_db_path, moves)                              # not the configured library
    assert out.status == R.REFUSED and sha(other) == before and out.forget == []
    odd = tmp_path / "odd.db"
    c = sqlite3.connect(odd)
    with c:
        c.execute("CREATE TABLE tracks (id INTEGER PRIMARY KEY, path TEXT)")      # no rel_path: not moum deck's schema
    c.close()
    assert R.apply_pending(odd, odd, moves).status == R.REFUSED
    assert R.apply_pending(tmp_path / "none.db", tmp_path / "none.db", moves).status == R.NO_DB
    assert not (tmp_path / "none.db").exists()                                    # never created
    uv = dump(deck_db_path)["user_version"]
    assert R.apply_pending(deck_db_path, deck_db_path, moves).status == R.APPLIED
    assert dump(deck_db_path)["user_version"] == uv == 7                           # never written
    w.win.close()


def test_only_writes_rel_path_columns_in_the_sql():
    assert deck_sync.RELINK_TRACK_SQL.startswith("UPDATE tracks SET rel_path = :new WHERE id = :id AND rel_path = :old")
    assert "NOT EXISTS" in deck_sync.RELINK_TRACK_SQL


# ---- Settings > moum deck ---------------------------------------------------------------------------------------------
def test_settings_line_shows_pending_and_update_now_only_when_closed(qtbot, tmp_path, deck_db_path):
    w = make_world(qtbot, tmp_path, deck_db_path)
    q = _hold(deck_db_path)
    try:
        relink_open(qtbot, w)
        settle(qtbot, w.win)
        w.win.open_settings("deck")
        sp = w.win.settings_panel()
        btn = sp.controls["Update moum deck now"]
        assert not btn.isEnabled() and btn.toolTip() == "Close moum deck first."
        from test_japanese_ui import shown_texts

        assert any("moum deck is waiting for 1 song" in t for t in shown_texts(sp))
    finally:
        q.unlock()
    w.win.deck_relink.look()
    w.win.deck_relink.busy = False
    w.win.open_settings("deck")
    btn = w.win.settings_panel().controls["Update moum deck now"]
    assert btn.isEnabled()
    btn.click()
    settle(qtbot, w.win)
    assert rel_paths(deck_db_path)["tracks"] == {1: notation(w.new_a)}
    w.win.open_settings("deck")
    assert not w.win.settings_panel().controls["Update moum deck now"].isEnabled()    # nothing is waiting
    w.win.close()


def test_settings_in_japanese(qtbot, tmp_path, deck_db_path):
    w = make_world(qtbot, tmp_path, deck_db_path)
    w.win.set_language("ja")
    q = _hold(deck_db_path)
    try:
        relink_open(qtbot, w)
        settle(qtbot, w.win)
        w.win.open_settings("deck")
        sp = w.win.settings_panel()
        from test_japanese_ui import latin_words, shown_texts

        texts = shown_texts(sp)
        assert "場所を今すぐ更新" in texts and any("moum deck の曲の場所の更新待ち: 1曲" in t for t in texts)
        assert [t for t in texts if latin_words(t)] == []
        assert not i18n.missing(), i18n.missing()
        assert i18n.tr("Updated the song locations in moum deck: {n} song", n=3) == "moum deck の曲の場所を更新しました: 3曲"
        assert i18n.trn("When moum deck is closed, its song locations are updated automatically ({n} song)",
                        "When moum deck is closed, its song locations are updated automatically ({n} songs)", 2) \
            == "moum deck を閉じると、曲の場所が自動で更新されます(2曲)"
        assert "moum deck を閉じると、曲の場所が自動で更新されます(1曲)" in w.win.toast.message
    finally:
        q.unlock()
    w.win.close()


# ---- review fixes ----------------------------------------------------------------------------------------------------
def test_a_move_or_undo_during_the_write_keeps_its_record(qtbot, tmp_path):
    from moum_player.library.player_db import PlayerDB

    a, b, c = (str(tmp_path / n / "s.flac") for n in "abc")

    def fresh(name):
        pdb = PlayerDB(tmp_path / name)
        pdb.add_library([LibRow(path=a, title="s")])
        return pdb

    pdb = fresh("1.db")
    pdb.relocate([(a, b)])
    pdb.settle_moves([(a, b)])                                       # nothing happened meanwhile: the record goes
    assert pdb.pending_moves() == []
    pdb = fresh("2.db")
    pdb.relocate([(a, b)])
    pdb.relocate([(b, c)])                                           # moved again while the write ran: A -> C
    pdb.settle_moves([(a, b)])                                       # deck's row is at B now: B -> C stays
    assert pdb.pending_moves() == [(b, c)]
    pdb = fresh("3.db")
    pdb.relocate([(a, b)])
    pdb.relocate([(b, a)])                                           # undone while the write ran: the record is gone
    assert pdb.pending_moves() == []
    pdb.settle_moves([(a, b)])                                       # deck is at B, the file at A: B -> A
    assert pdb.pending_moves() == [(b, a)]


def test_toggle_off_preview_says_so(qtbot, tmp_path, deck_db_path):
    w = make_world(qtbot, tmp_path, deck_db_path)
    w.win.set_setting("deck_auto_relink", False)
    p = _preview(w.win)
    assert "Automatic updating of moum deck is off" in p.deck_note.text()
    w.win.close()


def test_undo_does_not_bring_the_move_toast_back(qtbot, tmp_path, deck_db_path):
    w = make_world(qtbot, tmp_path, deck_db_path)
    organise(qtbot, w)
    settle(qtbot, w.win)
    w.win.toast.button("Undo").click()
    settle(qtbot, w.win)
    assert w.win.deck_relink._move_toast is None
    assert not w.win.toast.isVisible() or w.win.toast.button("Undo") is None or "Moved" not in w.win.toast.message
    w.win.close()


def test_player_only_songs_are_not_counted_as_failures(qtbot, tmp_path, deck_db_path, monkeypatch):
    w = make_world(qtbot, tmp_path, deck_db_path)
    w.win.set_setting("deck_auto_relink", False)
    organise(qtbot, w)
    w.win.set_setting("deck_auto_relink", True)
    monkeypatch.setattr(deck_sync, "apply", lambda *a, **k: (_ for _ in ()).throw(sqlite3.DatabaseError("x")))
    ctl = w.win.deck_relink
    for _ in range(R.MAX_ATTEMPTS):
        ctl.kick()
        settle(qtbot, w.win)
    assert set(ctl.failed) == {path_key(str(w.a))}                    # b (not in moum deck) is not listed
    w.win.close()


def test_quit_does_not_write_when_an_older_deck_cannot_be_told_closed(qtbot, tmp_path, deck_db_path, monkeypatch):
    w = make_world(qtbot, tmp_path, deck_db_path)
    q = _hold(deck_db_path)
    try:
        relink_open(qtbot, w)
        settle(qtbot, w.win)
    finally:
        q.unlock()
    monkeypatch.setattr(R, "quick_state", lambda db: None)          # no lock file, no R3 columns: unknown
    before = sha(deck_db_path)
    w.win.deck_relink.on_shutdown()
    assert sha(deck_db_path) == before
    w.win.close()


# ---- deck songs are not moved while moum deck is open -------------------------------------------------------------------
def add_remix_songs(w):
    """Two single remixes in the library folder: r1 is moum deck's (and the player's), r2 the player's only."""
    w.r1 = make_song(w.root / "misc" / "r1.flac", "Levels (Dua Remix)", "Avicii", "", value=0.2)
    w.r2 = make_song(w.root / "misc" / "r2.flac", "Cola (Z Flip)", "CamelPhat", "", value=0.21)
    c = sqlite3.connect(w.deck_db)
    with c:
        c.execute("INSERT INTO tracks (rel_path, title, artist, album, duration_sec, added_at) "
                  "VALUES (?, 'Levels (Dua Remix)', 'Avicii', '', 1.0, '2026-01-02')", (str(w.r1),))
    c.close()
    w.win.pdb.add_library([LibRow(path=str(w.r1), title="Levels (Dua Remix)", artist="Avicii"),
                           LibRow(path=str(w.r2), title="Cola (Z Flip)", artist="CamelPhat")])
    w.win.load_library(force=True)
    w.win._own_changed()
    w.new_r1 = w.root / "Avicii" / "Remix" / "Levels (Dua Remix).flac"
    w.new_r2 = w.root / "CamelPhat" / "Remix" / "Cola (Z Flip).flac"


def test_organise_holds_deck_songs_back_while_deck_is_open(qtbot, tmp_path, deck_db_path):
    w = make_world(qtbot, tmp_path, deck_db_path)
    before = sha(deck_db_path)
    q = _hold(deck_db_path)
    try:
        p = _preview(w.win)
        assert [Path(m.src).name for m in p.plan.moves] == ["b.flac"]                # the player's own song still moves
        assert [Path(x).name for x in p.plan.skipped["deck"]] == ["a.flac"]
        assert "moum deck song is not moved while moum deck is open. Close moum deck, then run this again." in p.deck_note.text()
        p.move_btn.click()
        settle(qtbot, w.win)
        assert w.new_b.is_file() and w.a.is_file() and not w.new_a.exists()
        assert sha(deck_db_path) == before and w.win.pdb.pending_moves() == [(str(w.b), str(w.new_b))]
    finally:
        q.unlock()
    w.win.close()


def test_the_held_back_preview_in_japanese(qtbot, tmp_path, deck_db_path):
    w = make_world(qtbot, tmp_path, deck_db_path)
    w.win.set_language("ja")
    q = _hold(deck_db_path)
    try:
        p = _preview(w.win)
        assert "moum deck を閉じてから実行してください。" in p.deck_note.text()
        assert not i18n.missing(), i18n.missing()
    finally:
        q.unlock()
    w.win.close()


def test_only_deck_songs_and_deck_open_says_close_deck_first(qtbot, tmp_path, deck_db_path):
    w = make_world(qtbot, tmp_path, deck_db_path)
    w.win.pdb.remove_library([path_key(str(w.b))])                                  # only the deck song is left
    w.win._own_changed()
    q = _hold(deck_db_path)
    try:
        assert _preview(w.win) is None
        assert w.win.toast.message == "Close moum deck, then run this again."
    finally:
        q.unlock()
    w.win.close()


def test_tidy_holds_deck_songs_back_while_deck_is_open(qtbot, tmp_path, deck_db_path):
    w = make_world(qtbot, tmp_path, deck_db_path)
    add_remix_songs(w)
    before = sha(deck_db_path)
    q = _hold(deck_db_path)
    try:
        w.win.open_tidy_remixes()
        qtbot.waitUntil(lambda: w.win.overlay is not None and hasattr(w.win.overlay.panel, "plan"), timeout=15000)
        p = w.win.overlay.panel
        assert [Path(m.src).name for m in p.plan.moves] == ["r2.flac"] and len(p.plan.skipped["deck"]) == 1
        p.move_btn.click()
        qtbot.waitUntil(lambda: w.win.overlay is None, timeout=15000)
        settle(qtbot, w.win)
        assert w.new_r2.is_file() and w.r1.is_file() and sha(deck_db_path) == before
    finally:
        q.unlock()
    w.win.close()


def test_a_deck_that_opens_after_the_preview_holds_the_move_back(qtbot, tmp_path, deck_db_path):
    w = make_world(qtbot, tmp_path, deck_db_path)
    p = _preview(w.win)
    assert p.plan.deck_moves == 1                                                   # closed at preview time
    q = _hold(deck_db_path)                                                         # ... deck opens, then Move
    try:
        p.move_btn.click()
        settle(qtbot, w.win)
        assert w.new_b.is_file() and w.a.is_file()
        assert "1 moum deck song was not moved because moum deck is open" in w.win.toast.message
    finally:
        q.unlock()
    w.win.close()


def test_tidy_rechecks_before_moving(qtbot, tmp_path, deck_db_path):
    w = make_world(qtbot, tmp_path, deck_db_path)
    add_remix_songs(w)
    w.win.open_tidy_remixes()
    qtbot.waitUntil(lambda: w.win.overlay is not None and hasattr(w.win.overlay.panel, "plan"), timeout=15000)
    p = w.win.overlay.panel
    assert p.plan.deck_moves == 1
    q = _hold(deck_db_path)
    try:
        p.move_btn.click()
        qtbot.waitUntil(lambda: w.win.overlay is None, timeout=15000)
        settle(qtbot, w.win)
        assert w.new_r2.is_file() and w.r1.is_file() and not w.new_r1.exists()
        assert "was not moved because moum deck is open" in w.win.toast.message
    finally:
        q.unlock()
    w.win.close()


def test_unknown_deck_state_holds_deck_songs_back_unless_proven_closed(qtbot, tmp_path, deck_db_path, monkeypatch):
    w = make_world(qtbot, tmp_path, deck_db_path, deck4=False)                     # no lock file, no R3 columns: unknown
    assert R.quick_state(deck_db_path) is None
    monkeypatch.setattr(deck_sync, "_process_state", lambda: True)               # the process look sees moum deck
    p = _preview(w.win)                                                         # the look runs off the UI thread
    assert [Path(m.src).name for m in p.plan.moves] == ["b.flac"] and len(p.plan.skipped["deck"]) == 1
    w.win.close_overlay()
    monkeypatch.setattr(deck_sync, "_process_state", lambda: False)              # proven closed: deck songs move
    assert _preview(w.win).plan.deck_moves == 1
    w.win.close()


# ---- lock location, backoff, re-check after the look, quit without R3 ---------------------------------------------------
def test_no_lock_file_means_closed_only_for_a_deck4_in_the_locks_own_folder(qtbot, tmp_path, deck_db_path, monkeypatch):
    w = make_world(qtbot, tmp_path, deck_db_path)
    assert R.quick_state(deck_db_path) is False                                    # deck4, lock folder = the DB's folder
    elsewhere = tmp_path / "elsewhere_appdata"
    elsewhere.mkdir()
    monkeypatch.setenv("MOUM_DECK_APP_DATA_DIR", str(elsewhere))                   # the lock would live somewhere else
    assert R.quick_state(deck_db_path) is None
    w.win.close()


def test_repeated_busy_process_looks_back_off(qtbot, tmp_path, deck_db_path, monkeypatch):
    w = make_world(qtbot, tmp_path, deck_db_path, deck4=False)
    w.win.set_setting("deck_auto_relink", False)
    organise(qtbot, w)
    w.win.set_setting("deck_auto_relink", True)
    looks = []
    monkeypatch.setattr(deck_sync, "deck_running_strict", lambda *a, **k: looks.append(1) or True)
    ctl = w.win.deck_relink
    for _ in range(3):
        assert ctl.kick() is True
        settle(qtbot, w.win)
    assert len(looks) == 3 and ctl._backoff_until > time.monotonic()
    assert ctl.kick() is False and len(looks) == 3                                  # no more slow looks for a while
    w.win.close()


def test_after_the_look_it_is_asked_again_whether_to_write(qtbot, tmp_path, deck_db_path, monkeypatch):
    w = make_world(qtbot, tmp_path, deck_db_path, deck4=False)
    w.win.set_setting("deck_auto_relink", False)
    organise(qtbot, w)
    w.win.set_setting("deck_auto_relink", True)
    before = sha(deck_db_path)
    from moum_player.ui import deck_relink_ui

    asked = []
    monkeypatch.setattr(deck_relink_ui.DeckRelinkController, "enabled",
                        lambda self: asked.append(1) or len(asked) <= 1)           # on when asked to start, off after the look
    monkeypatch.setattr(deck_sync, "deck_running_strict", lambda *a, **k: False)
    assert w.win.deck_relink.kick() is True
    settle(qtbot, w.win)
    assert sha(deck_db_path) == before and len(w.win.pdb.pending_moves()) == 2
    w.win.close()


def test_quit_does_not_write_an_older_deck_without_a_lock_file(qtbot, tmp_path, deck_db_path):
    w = make_world(qtbot, tmp_path, deck_db_path, deck4=False)                      # a real DB without R3 columns
    w.win.set_setting("deck_auto_relink", False)
    organise(qtbot, w)
    w.win.set_setting("deck_auto_relink", True)
    assert not (deck_db_path.parent / deck_sync.LOCK_NAME).exists() and R.quick_state(deck_db_path) is None
    before = sha(deck_db_path)
    w.win.deck_relink.on_shutdown()
    assert sha(deck_db_path) == before
    w.win.close()


def test_a_custom_library_folder_is_not_proven_closed_by_a_missing_lock(qtbot, tmp_path, monkeypatch):
    from moum_player import paths

    app = tmp_path / "real_deck_appdata"                                            # where moum deck keeps its lock
    app.mkdir()
    monkeypatch.setattr(paths, "deck_app_data_dir", lambda: app)
    monkeypatch.delenv("MOUM_DECK_APP_DATA_DIR", raising=False)
    (tmp_path / "custom_folder").mkdir()
    custom = make_deck_db(tmp_path / "custom_folder" / "local_library.db", [])
    c = sqlite3.connect(custom)
    with c:
        for col in ("album_artist", "label", "catalog_no"):
            c.execute(f"ALTER TABLE tracks ADD COLUMN {col} TEXT DEFAULT ''")
    c.close()
    assert R.quick_state(custom) is None                                            # deck4, but its lock is not here
    inside = make_deck_db(app / "local_library.db", [])
    c = sqlite3.connect(inside)
    with c:
        for col in ("album_artist", "label", "catalog_no"):
            c.execute(f"ALTER TABLE tracks ADD COLUMN {col} TEXT DEFAULT ''")
    c.close()
    assert R.quick_state(inside) is False
    q = QLockFile(str(app / deck_sync.LOCK_NAME))
    q.setStaleLockTime(0)
    assert q.tryLock(0)
    try:
        assert R.quick_state(custom) is True                                        # deck's real lock is looked at too
    finally:
        q.unlock()


def test_a_failed_process_look_is_not_proof_of_closed(qtbot, tmp_path, deck_db_path, monkeypatch):
    w = make_world(qtbot, tmp_path, deck_db_path, deck4=False)
    monkeypatch.setattr(deck_sync, "_process_state", lambda: None)                  # no PowerShell, a timeout ...
    assert deck_sync.deck_running_strict(deck_db_path.parent) is None
    assert deck_sync.deck_running(deck_db_path.parent) is False                     # the older, lenient look is unchanged
    p = _preview(w.win)
    assert len(p.plan.skipped["deck"]) == 1 and p.plan.deck_moves == 0
    assert len(w.win.overlay.panel.plan.skipped["deck"]) == 1 and w.win.overlay.panel.plan.deck_moves == 0
    w.win.close()


def test_update_locations_now_works_for_an_older_deck_with_auto_off(qtbot, tmp_path, deck_db_path):
    w = make_world(qtbot, tmp_path, deck_db_path, deck4=False)
    w.win.set_setting("deck_auto_relink", False)
    organise(qtbot, w)
    assert w.win.deck_relink.kick(force=True) is True                               # the process look, then the write
    settle(qtbot, w.win)
    assert rel_paths(deck_db_path)["tracks"] == {1: notation(w.new_a)}
    w.win.close()


def test_only_deck_songs_and_deck_opens_before_move_says_close_deck_first(qtbot, tmp_path, deck_db_path):
    w = make_world(qtbot, tmp_path, deck_db_path)
    w.win.pdb.remove_library([path_key(str(w.b))])
    w.win._own_changed()
    p = _preview(w.win)
    assert p.plan.deck_moves == 1
    q = _hold(deck_db_path)
    try:
        p.move_btn.click()
        settle(qtbot, w.win)
        assert w.a.is_file() and w.win.toast.message == "Close moum deck, then run this again."
    finally:
        q.unlock()
    w.win.close()


def test_the_organise_look_is_not_started_twice(qtbot, tmp_path, deck_db_path):
    w = make_world(qtbot, tmp_path, deck_db_path, deck4=False)
    assert w.win.open_organise() is not None
    assert w.win.open_organise() is None                                       # a second click while it looks
    w.win.wait_jobs()
    assert hasattr(w.win.overlay.panel, "move_btn")
    settle(qtbot, w.win)
    w.win.close()


def test_the_held_note_has_a_singular_form(qtbot, tmp_path, deck_db_path):
    w = make_world(qtbot, tmp_path, deck_db_path)
    q = _hold(deck_db_path)
    try:
        p = _preview(w.win)
        assert p.deck_note.text().startswith("1 moum deck song is not moved")
    finally:
        q.unlock()
    w.win.close()


def _preview(win):
    """Edit › Organise files…: the plan is made on a worker thread; the preview panel (None when nothing opened)."""
    win.open_organise()
    win.wait_jobs()
    ov = win.overlay
    return ov.panel if ov is not None and hasattr(ov.panel, "move_btn") else None


def test_e3_with_moum_deck_open_the_files_are_looked_at_once(qtbot, tmp_path, deck_db_path, monkeypatch):
    from moum_player.library import organise
    from moum_player.ui import tidy

    calls = []
    real = organise.plan

    def counting(*a, **k):
        calls.append(k.get("hold_deck", False))
        return real(*a, **k)
    monkeypatch.setattr(tidy.organise, "plan", counting)
    w = make_world(qtbot, tmp_path, deck_db_path)
    q = _hold(deck_db_path)
    try:
        p = _preview(w.win)
        assert p is not None and p.deck_note.text().startswith("1 moum deck song is not moved")
        assert calls == [True]                                                 # one look, already holding deck's songs
    finally:
        q.unlock()
    w.win.close()
