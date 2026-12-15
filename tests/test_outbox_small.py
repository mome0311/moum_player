"""The small points from the review of fix/outbox-followup: a moum deck that could not take plays is looked at again
once its library changes (OF-1), copies left by a killed moum player are cleared (OF-2), the 15 s wait covers all of
opening player.db (OF-3), and where opening went wrong is kept (the rare "database is locked")."""
from __future__ import annotations

import logging
import os
import sqlite3
import time
from pathlib import Path

from moum_player.library import deck_relink as R
from moum_player.library import deck_sync
from moum_player.library import player_db as P
from moum_player.library.player_db import PlayerDB
from test_deck_outbox import _no_process_look, deck, history, play_once, settle, with_source  # noqa: F401
from test_play_count import FakeClock
from test_ui_u2 import build, lib, track  # noqa: F401


# ---- OF-1 ----------------------------------------------------------------------------------------------------------
def test_of1_plays_are_kept_again_once_moum_deck_is_updated(qtbot, lib, deck_db_path, monkeypatch):
    win = build(qtbot)                                                  # the deck library has no source column
    clock = FakeClock(win, monkeypatch)
    play_once(win, clock, track(win, "Song 1"))
    monkeypatch.setattr(R, "quick_state", lambda _db: False)
    assert win.deck_outbox.kick() is True
    settle(qtbot, win)
    assert win.deck_outbox.accepts("play") is False
    win.open_settings("deck")
    hint = win.settings_panel().row("Add plays to moum deck's play history").hint.text()
    assert "After moum deck has been opened, moum player checks again" in hint
    play_once(win, clock, track(win, "Song 0"))
    assert len(win.pdb.deck_changes()) == 1                             # not kept for moum deck meanwhile
    with_source(deck_db_path)                                           # moum deck was updated and opened
    st = os.stat(deck_db_path)
    os.utime(deck_db_path, ns=(st.st_atime_ns, st.st_mtime_ns + 2_000_000_000))   # (a coarse clock on some disks)
    assert win.deck_outbox.accepts("play") is True                      # no restart of moum player needed
    play_once(win, clock, track(win, "Song 2"))
    assert len(win.pdb.deck_changes()) == 2
    win.deck_outbox._backoff_until = 0.0
    assert win.deck_outbox.kick() is True
    settle(qtbot, win)
    assert win.pdb.deck_changes() == [] and len(history(deck_db_path)) == 2
    win.open_settings("deck")
    hint = win.settings_panel().row("Add plays to moum deck's play history").hint.text()
    assert "After moum deck has been opened, moum player checks again" not in hint


def test_of1_an_unchanged_library_stays_refused(qtbot, lib, deck_db_path, monkeypatch):
    win = build(qtbot)
    clock = FakeClock(win, monkeypatch)
    play_once(win, clock, track(win, "Song 1"))
    monkeypatch.setattr(R, "quick_state", lambda _db: False)
    win.deck_outbox.kick()
    settle(qtbot, win)
    for _ in range(3):
        assert win.deck_outbox.accepts("play") is False


# ---- OF-2 ----------------------------------------------------------------------------------------------------------
def test_of2_old_whole_copies_are_cleared_and_new_ones_kept(tmp_path, deck):
    db, _songs = deck
    dbp = Path(db)
    old = [dbp.with_name(f".{dbp.name}.snapshot-20261201-000000-1"),
           dbp.with_name(f".{dbp.name}.snapshot-20261201-000000-1-journal")]
    young = dbp.with_name(f".{dbp.name}.snapshot-20261215-000000-99")   # another moum player, writing right now
    for f in old + [young]:
        f.write_bytes(b"x")
    t = time.time() - 7200
    for f in old:
        os.utime(f, (t, t))
    other = dbp.with_name("unrelated.snapshot-1")
    other.write_bytes(b"x")
    os.utime(other, (t, t))
    conn = sqlite3.connect(db)
    try:
        deck_sync.backup_locked(conn, dbp, kind="auto-backup")
    finally:
        conn.close()
    assert not any(f.exists() for f in old)
    assert young.exists() and other.exists()


# ---- OF-3 ----------------------------------------------------------------------------------------------------------
def test_of3_the_long_wait_covers_all_of_opening(tmp_path, monkeypatch):
    seen = {}
    real_meta, real_sources = PlayerDB._set_meta, PlayerDB._load_sources

    def meta(self):
        seen["meta"] = self.conn.execute("PRAGMA busy_timeout").fetchone()[0]
        return real_meta(self)

    def sources(self):
        seen.setdefault("sources", self.conn.execute("PRAGMA busy_timeout").fetchone()[0])
        return real_sources(self)
    monkeypatch.setattr(PlayerDB, "_set_meta", meta)
    monkeypatch.setattr(PlayerDB, "_load_sources", sources)
    db = PlayerDB(tmp_path / "player.db")
    try:
        assert seen == {"meta": P.UPDATE_WAIT_MS, "sources": P.UPDATE_WAIT_MS}
        assert db.conn.execute("PRAGMA busy_timeout").fetchone()[0] == 2000    # back to the usual once open
    finally:
        db.close()


# ---- where opening went wrong --------------------------------------------------------------------------------------
def test_where_opening_went_wrong_is_kept(tmp_path, monkeypatch, caplog):
    def locked(self):
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(PlayerDB, "_set_meta", locked)
    with caplog.at_level(logging.WARNING, logger=P.logger.name):
        db = PlayerDB(tmp_path / "player.db")
    try:
        assert db.unavailable == "database is locked"
        assert "_prepare_now" in db.unavailable_trace and "locked" in db.unavailable_trace
        rec = [r for r in caplog.records if "player.db unavailable" in r.getMessage()]
        assert rec and rec[0].exc_info is not None
    finally:
        db.close()


def test_a_good_start_keeps_no_trace(tmp_path):
    db = PlayerDB(tmp_path / "player.db")
    try:
        assert db.unavailable == "" and db.unavailable_trace == ""
    finally:
        db.close()
