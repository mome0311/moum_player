"""D-2: the songs moum player played go to moum deck's play history (source 'player') while moum deck is closed
(library/deck_outbox.py + ui/deck_outbox_ui.py). Synthetic deck databases, a real QLockFile as "moum deck is
running"; tmp data only."""
from __future__ import annotations

import hashlib
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

import pytest
from PySide6.QtCore import QLockFile
from PySide6.QtWidgets import QApplication

from moum_player.library import deck_outbox as O
from moum_player.library import deck_relink as R
from moum_player.library import deck_sync
from moum_player.library.player_db import PlayerDB
from moum_player.ui.mainwin.common import queue_item
from synth import make_deck_db
from test_play_count import FakeClock
from test_ui_u2 import build, lib, track  # noqa: F401


@pytest.fixture(autouse=True)
def _no_process_look(monkeypatch):
    monkeypatch.setattr(deck_sync, "_process_state", lambda: False)


def sha(p) -> str:
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def with_source(db) -> None:
    """The play history of moum deck 4+ (D4): the source column."""
    c = sqlite3.connect(db)
    with c:
        c.execute("ALTER TABLE play_history ADD COLUMN source TEXT DEFAULT 'deck'")
    c.close()


def history(db) -> list[tuple]:
    c = sqlite3.connect(db)
    try:
        return c.execute("SELECT track_id, played_at, source FROM play_history ORDER BY id").fetchall()
    finally:
        c.close()


def hold(db) -> QLockFile:
    q = QLockFile(str(deck_sync.deck_data_dir(db) / deck_sync.LOCK_NAME))
    q.setStaleLockTime(0)
    assert q.tryLock(0)
    return q


@pytest.fixture
def deck(tmp_path, deck_db_path):
    songs = [tmp_path / "m" / f"{i}.flac" for i in range(3)]
    make_deck_db(deck_db_path, [{"rel_path": str(p), "title": p.stem} for p in songs[:2]])
    with_source(deck_db_path)
    c = sqlite3.connect(deck_db_path)
    with c:
        c.execute("INSERT INTO play_history (track_id, played_at, source) VALUES (1, '2026-01-01T00:00:00+00:00', 'deck')")
        c.execute("PRAGMA user_version=7")
    c.close()
    return deck_db_path, songs


def queued(pdb: PlayerDB, *items):
    for kind, path, value in items:
        pdb.queue_deck_change(kind, path=str(path), value=value)
    return pdb.deck_changes()


# ---- library/deck_outbox.py --------------------------------------------------------------------------------------------
def test_deck_time_is_utc_with_the_offset():
    local = datetime(2026, 12, 15, 11, 2, 3).astimezone()
    assert O.deck_time("2026-12-15T11:02:03") == local.astimezone(timezone.utc).isoformat()
    assert O.deck_time("2026-12-15T11:02:03+09:00") == "2026-12-15T02:02:03+00:00"
    assert O.deck_time("not a time") == ""


def test_plays_are_added_as_moum_players_once(tmp_path, deck):
    db, songs = deck
    pdb = PlayerDB(tmp_path / "p.db")
    changes = queued(pdb, ("play", songs[0], "2026-12-15T11:00:00+09:00"), ("play", songs[0], "2026-12-15T11:05:00+09:00"),
                     ("play", songs[2], "2026-12-15T11:10:00+09:00"))
    pdb.queue_deck_change("playlist", playlist_id=1)
    changes = pdb.deck_changes()
    out = O.deliver(db, db, changes)
    assert out.status == O.DELIVERED and len(out.done) == 2 and len(out.dropped) == 1 and out.failed == []
    later = [c.id for c in changes if c.kind == "playlist"]
    assert not set(later) & set(out.done + out.dropped)                # no writer for playlists yet: left queued
    assert history(db)[1:] == [(1, "2026-12-15T02:00:00+00:00", "player"), (1, "2026-12-15T02:05:00+00:00", "player")]
    assert out.backup and Path(out.backup).is_file()
    again = O.deliver(db, db, changes)                                 # not settled (a crash in between): no doubles
    assert len(history(db)) == 3 and again.backup == ""                # and the backup was made today already
    c = sqlite3.connect(db)
    assert c.execute("PRAGMA user_version").fetchone()[0] == 7
    c.close()
    pdb.settle_deck_changes(out.settled, out.failed)
    assert [c.kind for c in pdb.deck_changes()] == ["playlist"]


def test_an_older_deck_gets_nothing_and_the_plays_wait(tmp_path, deck_db_path):
    song = tmp_path / "m" / "0.flac"
    make_deck_db(deck_db_path, [{"rel_path": str(song)}])             # play_history without source
    before = sha(deck_db_path)
    pdb = PlayerDB(tmp_path / "p.db")
    changes = queued(pdb, ("play", song, "2026-12-15T11:00:00"))
    out = O.deliver(deck_db_path, deck_db_path, changes)
    assert out.status == R.REFUSED and out.detail == O.D_HISTORY and out.failed == [changes[0].id]
    assert sha(deck_db_path) == before and not list(deck_db_path.parent.glob("*.zip"))
    for _ in range(O.MAX_ATTEMPTS):
        pdb.settle_deck_changes([], out.failed)
    assert not any(O.handled(c) for c in pdb.deck_changes())          # left alone after MAX_ATTEMPTS (still kept)


def test_nothing_is_written_while_moum_deck_runs_or_to_another_library(tmp_path, deck):
    db, songs = deck
    pdb = PlayerDB(tmp_path / "p.db")
    changes = queued(pdb, ("play", songs[0], "2026-12-15T11:00:00"))
    before = sha(db)
    q = hold(db)
    try:
        out = O.deliver(db, db, changes)
    finally:
        q.unlock()
    assert out.status == R.BUSY and out.settled == [] and out.failed == []
    out = O.deliver(db, tmp_path / "other.db", changes)
    assert out.status == R.REFUSED and out.detail == O.D_OTHER
    assert sha(db) == before


def test_an_open_connection_counts_as_busy(tmp_path, deck):
    db, songs = deck
    pdb = PlayerDB(tmp_path / "p.db")
    changes = queued(pdb, ("play", songs[0], "2026-12-15T11:00:00"))
    other = sqlite3.connect(db)
    other.execute("BEGIN EXCLUSIVE")
    try:
        out = O.deliver(db, db, changes, is_running=lambda: False)
    finally:
        other.rollback()
        other.close()
    assert out.status == R.BUSY and len(history(db)) == 1


# ---- the window -----------------------------------------------------------------------------------------------------
def settle(qtbot, win):
    qtbot.waitUntil(lambda: not win.deck_outbox.running and not win._jobs, timeout=15000)
    QApplication.processEvents()


def play_once(win, clock, song):
    clock.pos = 0.0
    win._count_start(queue_item(song))
    clock.play(win, 4.5)


def test_window_hands_a_play_to_moum_deck_when_it_is_closed(qtbot, lib, deck_db_path, monkeypatch):
    with_source(deck_db_path)
    win = build(qtbot)
    clock = FakeClock(win, monkeypatch)
    song = track(win, "Song 0")
    q = hold(deck_db_path)
    try:
        play_once(win, clock, song)
        assert win.deck_outbox.kick() is False and win.deck_outbox.busy is True    # moum deck is open: it waits
        assert len(win.pdb.deck_changes()) == 1 and history(deck_db_path) == []
    finally:
        q.unlock()
    assert win.deck_outbox.kick() is True
    settle(qtbot, win)
    [(tid, at, src)] = history(deck_db_path)
    assert src == "player" and at == O.deck_time(song.last_played_at) and tid == 1
    assert win.pdb.deck_changes() == [] and win.deck_outbox.busy is False and win.deck_outbox.delivered_total == 1


def test_window_setting_off_queues_nothing(qtbot, lib, deck_db_path, monkeypatch):
    with_source(deck_db_path)
    win = build(qtbot)
    win.set_setting("deck_send_plays", False)
    clock = FakeClock(win, monkeypatch)
    song = track(win, "Song 1")
    play_once(win, clock, song)
    assert song.play_count == 1 and win.pdb.deck_changes() == []
    assert win.deck_outbox.kick() is False


def test_window_quit_hands_over_what_waits(qtbot, lib, deck_db_path, monkeypatch):
    with_source(deck_db_path)
    win = build(qtbot)
    clock = FakeClock(win, monkeypatch)
    play_once(win, clock, track(win, "Song 2"))
    monkeypatch.setattr(R, "quick_state", lambda _db: False)           # a deck 4 library: plainly closed
    zips = lambda: sorted(Path(deck_db_path).parent.glob("*.zip"))      # noqa: E731
    Path(f"{deck_db_path}.auto-backup-20261215-000000.zip").write_bytes(b"today's")   # today's backup is there
    win.deck_outbox.on_shutdown()
    assert [h[2] for h in history(deck_db_path)] == ["player"] and win.pdb.deck_changes() == []
    assert len(zips()) == 1                                             # no new zip at quit (PC-3)


def test_window_quit_without_todays_backup_leaves_it_for_next_time(qtbot, lib, deck_db_path, monkeypatch):
    """PC-3: no zip of moum deck's library is started while moum player quits; the play waits for the next start."""
    with_source(deck_db_path)
    win = build(qtbot)
    clock = FakeClock(win, monkeypatch)
    play_once(win, clock, track(win, "Song 2"))
    monkeypatch.setattr(R, "quick_state", lambda _db: False)
    before = sha(deck_db_path)
    win.deck_outbox.on_shutdown()
    assert sha(deck_db_path) == before and len(win.pdb.deck_changes()) == 1
    assert list(Path(deck_db_path).parent.glob("*.zip")) == []


@pytest.mark.parametrize("lang,label,wait", [
    ("ja", "再生した曲を moum deck の再生履歴に追加", "moum deck が閉じたら、1回分の再生を追加します。"),
    ("en", "Add plays to moum deck's play history", "1 play waits until moum deck is closed.")])
def test_settings_row(qtbot, lib, deck_db_path, monkeypatch, lang, label, wait):
    from PySide6.QtWidgets import QLabel

    from moum_player.ui.settings_panel import Row

    with_source(deck_db_path)
    win = build(qtbot)
    win.set_language(lang)
    clock = FakeClock(win, monkeypatch)
    q = hold(deck_db_path)
    try:
        play_once(win, clock, track(win, "Song 3"))
        win.open_settings("deck")
        QApplication.processEvents()
        sp = win.settings_panel()
        texts = [w.text() for w in sp.findChildren(QLabel)]
        labels = [r.label.text() for r in sp.findChildren(Row) if getattr(r, "label", None) is not None]
    finally:
        q.unlock()
    assert any(label in t for t in labels)
    assert any(wait in t for t in texts)

