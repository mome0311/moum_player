"""R: USB store rel_path in the OS's form (+ migration of "/" rows), no user_version written, the player's own
rescan request is not a deck change, skipped relinks are forgotten. tmp data only."""
import os
import sqlite3
from pathlib import Path

from moum_player.library import deck_reader, deck_rescan, deck_sync, export_deck_usb as usb
from test_export_formats import _export, lib  # noqa: F401  (the fixture of the export tests)
from synth import make_deck_db


def _store(drive):
    return sqlite3.connect(usb.store_path(drive))


def test_usb_rel_path_is_os_form_and_new_store_has_user_version_0(lib, tmp_path):
    ts, ex, pls = _export(lib)
    drive = tmp_path / "USB"
    usb.run(usb.plan(ts, drive, "deck", "add"), pls, ex, usb.Options())
    con = _store(drive)
    rels = [r[0] for r in con.execute("SELECT rel_path FROM tracks")]
    scan = [r[0] for r in con.execute("SELECT rel_path FROM scan_state")]
    assert len(rels) == 3 and sorted(rels) == sorted(scan)
    for r in rels:
        assert r == str(Path(r)) and r.startswith("Music" + os.sep) and (drive / r).is_file()
    assert con.execute("PRAGMA user_version").fetchone()[0] == 0
    con.close()


def test_store_with_slash_rows_is_migrated_keeping_ids_and_cues(lib, tmp_path):
    ts, ex, pls = _export(lib)
    drive = tmp_path / "USB"
    usb.run(usb.plan(ts, drive, "deck", "add"), pls, ex, usb.Options())
    con = _store(drive)
    before = dict(con.execute("SELECT id, rel_path FROM tracks"))
    cues = con.execute("SELECT track_id, idx FROM cue_points ORDER BY track_id, idx").fetchall()
    assert cues
    with con:                                                 # a store written by an earlier version: "/" everywhere
        con.execute("UPDATE tracks SET rel_path = replace(rel_path, ?, '/')", (os.sep,))
        con.execute("UPDATE scan_state SET rel_path = replace(rel_path, ?, '/')", (os.sep,))
        con.execute("PRAGMA user_version = 5")
    con.close()
    ts, ex, pls = _export(lib)
    res = usb.run(usb.plan(ts, drive, "deck", "add"), pls, ex, usb.Options())
    assert not res.failed
    con = _store(drive)
    assert dict(con.execute("SELECT id, rel_path FROM tracks")) == before          # same ids, OS form, no second copy
    assert sorted(r[0] for r in con.execute("SELECT rel_path FROM scan_state")) == sorted(before.values())
    assert con.execute("SELECT track_id, idx FROM cue_points ORDER BY track_id, idx").fetchall() == cues
    assert con.execute("PRAGMA user_version").fetchone()[0] == 5                   # an existing store's is left alone
    con.close()


def test_mirror_removal_and_sidecar_with_either_separator(lib, tmp_path):
    ts, ex, pls = _export(lib)
    drive = tmp_path / "USB"
    usb.run(usb.plan(ts, drive, "deck", "add"), pls, ex, usb.Options())
    side = usb._sidecar(drive)
    assert all("\\" not in v for v in side["files"].values())                      # the sidecar stays portable
    con = _store(drive)
    with con:
        con.execute("UPDATE tracks SET rel_path = replace(rel_path, ?, '/')", (os.sep,))
    con.close()
    p = usb.plan(ts[:2], drive, "deck", "mirror")
    assert len(p.removed) == 1 and p.removed[0] == str(Path(p.removed[0]))
    usb.run(p, pls, ex, usb.Options())
    con = _store(drive)
    assert con.execute("SELECT count(*) FROM tracks").fetchone()[0] == 2
    con.close()


# ---- 3: the player's own rescan request is not a deck change -------------------------------------------------------
def _wal_deck(tmp_path, rels):
    db = make_deck_db(tmp_path / "lib.db", [{"rel_path": r, "title": "t"} for r in rels])
    c = sqlite3.connect(db)
    c.execute("PRAGMA journal_mode=WAL")
    c.execute("CREATE TABLE IF NOT EXISTS rescan_requests (rel_path TEXT PRIMARY KEY, requested_at TEXT NOT NULL, "
              "source TEXT DEFAULT 'player')")
    c.commit()
    c.close()
    return db


def _deck_commit(db):
    c = sqlite3.connect(db)
    with c:
        c.execute("UPDATE tracks SET title='changed by deck' WHERE id=1")
    c.close()


def test_own_rescan_request_does_not_trigger_a_reload(tmp_path):
    song = str(tmp_path / "a.mp3")
    db = _wal_deck(tmp_path, [song])
    w = deck_reader.DeckChangeWatcher(db)
    assert w.arm() and not w.poll()
    assert deck_rescan.request_rescan(db, [song], watcher=w) == 1
    assert not w.poll()                                       # our own commit: nothing to re-read
    _deck_commit(db)
    assert w.poll()                                           # a later deck change is still seen
    w.close()


def test_deck_change_before_our_write_is_still_seen(tmp_path):
    song = str(tmp_path / "a.mp3")
    db = _wal_deck(tmp_path, [song])
    w = deck_reader.DeckChangeWatcher(db)
    assert w.arm()
    _deck_commit(db)                                          # deck committed, not yet polled
    assert deck_rescan.request_rescan(db, [song], watcher=w) == 1
    assert w.poll()
    w.arm()
    assert not w.poll()
    w.close()


def test_two_commits_in_a_row_do_not_hide_a_deck_change(tmp_path):
    song = str(tmp_path / "a.mp3")
    db = _wal_deck(tmp_path, [song])

    class Racy(deck_reader.DeckChangeWatcher):
        def own_write_end(self, token, committed, nobody_else=None):
            _deck_commit(db)                                  # deck commits right after ours, before the watcher looks
            super().own_write_end(token, committed, nobody_else)

    w = Racy(db)
    assert w.arm()
    assert deck_rescan.request_rescan(db, [song], watcher=w) == 1
    assert w.poll()                                           # data_version alone could not tell: the writer vouches
    w.close()


# ---- 4: skipped relinks -------------------------------------------------------------------------------------------
def _moves_world(tmp_path):
    a, b, c = (tmp_path / n for n in ("a.flac", "b.flac", "c.flac"))
    for f in (a, b):
        f.write_bytes(b"x")
    db = make_deck_db(tmp_path / "local_library.db", [{"rel_path": str(a), "title": "A"}, {"rel_path": str(b), "title": "B"}])
    return db, a, b, c


def test_only_permanently_skipped_relinks_are_forgettable(tmp_path):
    db, a, b, c = _moves_world(tmp_path)
    ghost = tmp_path / "nowhere" / "x.flac"
    p = deck_sync.plan(db, [], moves=[(str(a), str(b)), (str(b), str(ghost))])
    assert {r.reason for r in p.relink_skipped} == {deck_sync.DUP_REASON, "the file is not there"}
    assert p.forgettable == [str(a)]                           # the missing-file one may come back (drive offline)


def test_panel_forget_button_drops_the_record(qtbot, lib, tmp_path):
    from moum_player.ui.export_panel import ExportContext, ExportPanel

    files = lib["files"]
    forgotten: list = []
    ctx = ExportContext(tracks=list(lib["data"].tracks), playlists=list(lib["data"].playlists), deck_db=lib["db"],
                        roots=[str(lib["music"])], moves=[(str(files[0]), str(files[1]))],
                        moves_done=lambda olds: forgotten.extend(olds))
    drives = [{"id": "folder", "name": "Choose folder…", "kind": "Folder", "fs": "", "cap": 0, "free": 0, "last": ""}]
    p = ExportPanel(drives, len(ctx.tracks), 3.0, [], ctx=ctx)
    qtbot.addWidget(p)
    p.state.update(dest="folder", folder=str(tmp_path / "x"), format="deck_pc")
    p.rebuild()
    assert p.sync_pending() and p.can_export()[0] is False      # read on a worker thread (review A9)
    assert p.wait_plan()                                         # the panel rebuilds when it arrives
    assert p.sync_plan().forgettable == [str(files[0])]
    assert "already has a song" in p.preview_box.toPlainText()
    assert p.forget_btn is not None
    p.forget_btn.click()
    assert forgotten == [str(files[0])] and ctx.moves == []
    assert not p.sync_plan().relink_skipped
