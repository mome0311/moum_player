"""The review's data P2 points (B4-B8, B17, B18, A5-A7, A10, A11) and the two notes on the P0/P1 fix (R1, R2)."""
from __future__ import annotations

import sqlite3

import pytest

from moum_player.library import deck_sync
from test_export_formats import _export, lib  # noqa: F401


# ---- B6: a song edited in moum deck after the preview keeps deck's value ------------------------------------------
def test_deck_edit_after_the_preview_is_kept(lib):  # noqa: F811
    ts, _ex, _pls = _export(lib)
    ts[0].title, ts[1].title = "Player one", "Player two"
    p = deck_sync.plan(lib["db"], ts)
    assert len(p.changes) == 2
    con = sqlite3.connect(lib["db"])                       # the person edits song 1 in moum deck meanwhile
    con.execute("UPDATE tracks SET title='Deck edit' WHERE id=?", (p.changes[0].deck_id,))
    con.commit()
    con.close()
    deck_sync.apply(p, is_running=lambda: False, backup=False)
    con = sqlite3.connect(lib["db"])
    got = dict(con.execute("SELECT id, title FROM tracks"))
    con.close()
    assert got[p.changes[0].deck_id] == "Deck edit" and got[p.changes[1].deck_id] == "Player two"
    assert [c.deck_id for c in p.stale] == [p.changes[0].deck_id]


# ---- B7: a deck library that is not there is never created --------------------------------------------------------
def test_missing_deck_library_is_not_created(lib, tmp_path):  # noqa: F811
    ts, _ex, _pls = _export(lib)
    ts[0].title = "Changed"
    p = deck_sync.plan(lib["db"], ts)
    p.db = tmp_path / "gone" / "local_library.db"
    p.db.parent.mkdir()
    with pytest.raises(deck_sync.DeckBusy):
        deck_sync.apply(p, is_running=lambda: False)
    assert not p.db.exists()


# ---- B8: automatic relinks back up at most once a day, under their own name --------------------------------------
def test_automatic_backups_are_daily_and_separate(lib):  # noqa: F811
    ts, _ex, _pls = _export(lib)
    db = lib["db"]
    for i in range(deck_sync.BACKUPS_KEPT):                # backups of syncs the person ran
        ts[0].title = f"manual {i}"
        deck_sync.apply(deck_sync.plan(db, ts), is_running=lambda: False)
    manual = sorted(db.parent.glob(f"{db.name}.backup-*.zip"))
    for i in range(4):                                     # four automatic writes on one day: one backup
        ts[0].title = f"auto {i}"
        deck_sync.apply(deck_sync.plan(db, ts), is_running=lambda: False, backup="auto")
    assert len(list(db.parent.glob(f"{db.name}.auto-backup-*.zip"))) == 1
    assert sorted(db.parent.glob(f"{db.name}.backup-*.zip")) == manual
