"""Review of fix/play-count, PC-1..PC-5: the hand-over of queued changes to moum deck is not blocked by the window's
own connection, a try that goes wrong is tried again (only a deck that cannot take it counts), no zip is started at
quit and a cut-off zip is never left, read-only counts nothing, queued times are UTC. tmp data only."""
from __future__ import annotations

import sqlite3
import time
import zipfile
from pathlib import Path

import pytest

from moum_player.library import deck_outbox as O
from moum_player.library import deck_relink as R
from moum_player.library import deck_sync
from moum_player.library.player_db import PlayerDB
from moum_player.ui import deck_outbox_ui as UI
from test_deck_outbox import _no_process_look, deck, history, play_once, queued, settle, with_source  # noqa: F401
from test_play_count import FakeClock
from test_ui_u2 import build, lib, track  # noqa: F401


# ---- PC-2: library/deck_outbox.py --------------------------------------------------------------------------------
def test_an_error_is_not_counted_and_the_play_goes_later(tmp_path, deck, monkeypatch):
    db, songs = deck
    pdb = PlayerDB(tmp_path / "p.db")
    changes = queued(pdb, ("play", songs[0], "2026-12-15T02:00:00+00:00"))

    def full(*_a, **_k):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(deck_sync, "backup_locked", full)
    for _ in range(O.MAX_ATTEMPTS + 2):
        out = O.deliver(db, db, changes)
        assert out.status == R.ERROR and out.failed == [] and out.settled == []
        pdb.settle_deck_changes(out.settled, out.failed)
    assert all(O.handled(c) for c in pdb.deck_changes())             # still tried, never counted
    monkeypatch.undo()
    out = O.deliver(db, db, pdb.deck_changes())                         # the disk has room again: it goes
    assert out.status == O.DELIVERED and history(db)[-1][2] == "player"


def test_a_database_that_cannot_be_read_now_is_not_counted(tmp_path, deck, monkeypatch):
    db, songs = deck
    pdb = PlayerDB(tmp_path / "p.db")
    changes = queued(pdb, ("play", songs[0], "2026-12-15T02:00:00+00:00"))
    monkeypatch.setattr(O, "check_database", lambda _p: "disk I/O error")
    out = O.deliver(db, db, changes)
    assert out.status == R.ERROR and out.failed == []
    monkeypatch.setattr(O, "check_database", lambda _p: R.D_SHAPE)     # not a moum deck library: counted
    out = O.deliver(db, db, changes)
    assert out.status == R.REFUSED and out.failed == [changes[0].id]


def test_counts_start_again_at_start_up(tmp_path, deck_db_path):
    song = tmp_path / "m" / "0.flac"
    from synth import make_deck_db
    make_deck_db(deck_db_path, [{"rel_path": str(song)}])             # an older deck: no source column
    pdb = PlayerDB(tmp_path / "p.db")
    changes = queued(pdb, ("play", song, "2026-12-15T02:00:00+00:00"))
    out = O.deliver(deck_db_path, deck_db_path, changes)
    assert out.checked == {"play": O.D_HISTORY}
    for _ in range(O.MAX_ATTEMPTS):
        pdb.settle_deck_changes([], out.failed)
    assert not any(O.handled(c) for c in pdb.deck_changes())
    pdb.retry_deck_changes()                                            # the next start-up (moum deck may be newer)
    assert all(O.handled(c) for c in pdb.deck_changes())


# ---- PC-3: the zip backup ------------------------------------------------------------------------------------------
def test_a_backup_that_fails_leaves_no_zip(tmp_path, deck, monkeypatch):
    db, _songs = deck
    real = zipfile.ZipFile.write

    def cut(self, *a, **k):
        real(self, *a, **k)
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(zipfile.ZipFile, "write", cut)
    conn = sqlite3.connect(db)
    try:
        with pytest.raises(OSError):
            deck_sync.backup_locked(conn, Path(db), kind="auto-backup")
    finally:
        conn.close()
    left = [p.name for p in Path(db).parent.iterdir() if "backup" in p.name or "snapshot" in p.name]
    assert left == [] and not deck_sync._recent_backup(Path(db), "auto-backup")


def test_a_backup_is_whole_and_old_pieces_are_cleared(tmp_path, deck):
    db, _songs = deck
    old = Path(db).with_name(f".{Path(db).name}.auto-backup-20261201-000000-1.zip.part")
    old.write_bytes(b"cut off")
    t = time.time() - 7200
    import os
    os.utime(old, (t, t))
    conn = sqlite3.connect(db)
    try:
        z = deck_sync.backup_locked(conn, Path(db), kind="auto-backup")
    finally:
        conn.close()
    assert z.is_file() and zipfile.ZipFile(z).testzip() is None and not old.exists()
    assert not list(Path(db).parent.glob(".*.part"))


# ---- the window ----------------------------------------------------------------------------------------------------
def test_pc1_no_library_read_while_the_hand_over_runs(qtbot, lib, deck_db_path, monkeypatch):
    with_source(deck_db_path)
    win = build(qtbot)
    calls = []
    import moum_player.ui.mainwin.library_load as LL
    real = LL.read_library
    monkeypatch.setattr(LL, "read_library", lambda *a, **k: calls.append(1) or real(*a, **k))
    win.deck_outbox.running = True
    win.load_library(force=True)
    win.load_library(force=True, background=True)
    assert calls == []                                                  # the window keeps off moum deck's database
    win.deck_outbox.running = False
    win.load_library(force=True)
    assert calls == [1]


def test_pc1_no_hand_over_while_the_window_reads_or_relinks(qtbot, lib, deck_db_path, monkeypatch):
    with_source(deck_db_path)
    win = build(qtbot)
    clock = FakeClock(win, monkeypatch)
    play_once(win, clock, track(win, "Song 1"))
    monkeypatch.setattr(R, "quick_state", lambda _db: False)
    win._lib_reading = object()
    assert win.deck_outbox.kick() is False
    win._lib_reading = None
    monkeypatch.setattr(win.deck_relink, "running", True)
    assert win.deck_outbox.kick() is False
    monkeypatch.setattr(win.deck_relink, "running", False)
    assert win.deck_outbox.kick() is True
    settle(qtbot, win)
    assert history(deck_db_path)[-1][2] == "player" and win.pdb.deck_changes() == []


def test_pc1_the_window_watch_reopening_does_not_block_the_hand_over(qtbot, lib, deck_db_path, monkeypatch):
    """The periodic library look (every few seconds) used to reopen the watch connection while the hand-over ran."""
    with_source(deck_db_path)
    c = sqlite3.connect(deck_db_path)
    c.execute("PRAGMA journal_mode=WAL")                               # as moum deck keeps its library
    c.close()
    win = build(qtbot)
    clock = FakeClock(win, monkeypatch)
    play_once(win, clock, track(win, "Song 1"))
    monkeypatch.setattr(R, "quick_state", lambda _db: False)
    real = O.deliver

    def slow(*a, **k):
        time.sleep(0.6)                                             # e.g. the strict look or today's zip
        return real(*a, **k)
    monkeypatch.setattr(O, "deliver", slow)
    assert win.deck_outbox.kick() is True
    for _ in range(6):
        win.load_library(force=True)                                 # what the timer does meanwhile
        qtbot.wait(100)
    settle(qtbot, win)
    assert win.deck_outbox.busy is False and history(deck_db_path)[-1][2] == "player"


def test_pc2_the_window_tries_again_after_errors(qtbot, lib, deck_db_path, monkeypatch):
    with_source(deck_db_path)
    win = build(qtbot)
    clock = FakeClock(win, monkeypatch)
    play_once(win, clock, track(win, "Song 1"))
    monkeypatch.setattr(R, "quick_state", lambda _db: False)
    real = O.deliver
    monkeypatch.setattr(O, "deliver", lambda *a, **k: O.Outcome(R.ERROR, detail="disk full"))
    for n in range(4):
        win.deck_outbox._backoff_until = 0.0                         # the pause has passed
        assert win.deck_outbox.kick() is True
        settle(qtbot, win)
        assert win.deck_outbox._backoff_until - time.monotonic() > UI.ERROR_PAUSES[min(n, 3)] - 5
        assert win.deck_outbox.kick() is False                       # waits for the pause
    monkeypatch.setattr(O, "deliver", real)
    assert all(O.handled(c) for c in win.pdb.deck_changes())
    win.deck_outbox._backoff_until = 0.0
    assert win.deck_outbox.kick() is True
    settle(qtbot, win)
    assert win.pdb.deck_changes() == [] and win.deck_outbox._error_count == 0


def test_pc2_no_plays_are_queued_while_moum_deck_cannot_take_them(qtbot, lib, deck_db_path, monkeypatch):
    win = build(qtbot)                                                  # the deck library has no source column
    clock = FakeClock(win, monkeypatch)
    song = track(win, "Song 1")
    play_once(win, clock, song)
    monkeypatch.setattr(R, "quick_state", lambda _db: False)
    assert win.deck_outbox.kick() is True
    settle(qtbot, win)
    assert win.deck_outbox.accepts("play") is False and len(win.pdb.deck_changes()) == 1
    play_once(win, clock, track(win, "Song 0"))
    assert song.play_count == 1 and len(win.pdb.deck_changes()) == 1   # counted, but not queued again
    with_source(deck_db_path)                                           # moum deck was updated
    UI.DeckOutboxController(win).timer.stop()                           # (a new start-up resets the counts)
    win.deck_outbox.cannot.clear()
    win.deck_outbox._backoff_until = 0.0
    assert win.deck_outbox.kick() is True
    settle(qtbot, win)
    assert win.deck_outbox.accepts("play") and win.pdb.deck_changes() == []


def test_pc4_read_only_counts_nothing(qtbot, lib, monkeypatch):
    win = build(qtbot)
    clock = FakeClock(win, monkeypatch)
    song = track(win, "Song 0")
    monkeypatch.setattr(PlayerDB, "writable", property(lambda _s: False))
    play_once(win, clock, song)
    assert song.play_count == 0 and not song.last_played_at and win.pdb.deck_changes() == []
    win._note_skipped(song.path)
    assert song.skip_count == 0
