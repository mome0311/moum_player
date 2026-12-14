"""Fixes from the review's P3 list and the notes (N1-N5) of the fix/review-p2 re-review."""
from __future__ import annotations

import sqlite3
import threading
from pathlib import Path
import time

from PySide6.QtWidgets import QApplication

from synth import make_deck_db
from test_export_formats import lib  # noqa: F401  (the fixture of the export tests)


def _slow_overlay_job(win, seconds, stored):
    from moum_player.ui.bg_job import run_in_overlay
    started = threading.Event()

    def work(step, cancelled):
        started.set()
        time.sleep(seconds)
        return "moved one file"

    run_in_overlay(win, "Move", "Moving…", work, lambda r, c: stored.append(r))
    assert started.wait(5)


# ---- N1 / N5: closing waits for a task, but not forever and not while Windows logs off -----------------------

def test_closing_past_the_limit_closes_without_the_result(qtbot, deck_db_path):
    from test_p2_ui import build
    make_deck_db(deck_db_path, [])
    win = build(qtbot)
    win.SHUTDOWN_WAIT = 0.5
    stored = []
    _slow_overlay_job(win, 3, stored)
    t0 = time.monotonic()
    win._quitting = True
    win.close()
    assert time.monotonic() - t0 < 4.5 and stored == []      # (the jobs get a last 2 s join)


def test_closing_waits_only_seconds_while_windows_logs_off(qtbot, deck_db_path, monkeypatch):
    from test_p2_ui import build
    make_deck_db(deck_db_path, [])
    win = build(qtbot)
    win.SESSION_END_WAIT = 0.5
    monkeypatch.setattr(type(win), "_saving_session", staticmethod(lambda: True))
    stored = []
    _slow_overlay_job(win, 3, stored)
    t0 = time.monotonic()
    win.close()
    assert time.monotonic() - t0 < 4.5 and stored == []      # (the jobs get a last 2 s join)


def test_close_now_on_the_note_ends_the_wait_and_the_window_is_locked_meanwhile(qtbot, deck_db_path):
    from test_p2_ui import build
    make_deck_db(deck_db_path, [])
    win = build(qtbot)
    seen = {}

    def press_close_now():
        seen["locked"] = not win.transport.isEnabled() or not win.transport.parentWidget().isEnabled()
        acts = win._toast_args[1]
        seen["buttons"] = [a for a, _cb, _p in acts]
        acts[0][1]()

    t = threading.Thread(target=time.sleep, args=(5,), daemon=True)
    t.start()
    from PySide6.QtCore import QTimer
    QTimer.singleShot(600, press_close_now)
    t0 = time.monotonic()
    assert win.wait_threads([t], limit=30) is False
    assert time.monotonic() - t0 < 3
    assert seen["locked"] and seen["buttons"] == ["Close now"]
    assert win.transport.isEnabled() and win.transport.parentWidget().isEnabled()   # put back for a non-closing caller
    QApplication.processEvents()


def test_close_now_also_skips_the_next_wait(qtbot, deck_db_path):
    """N1: after "Close now", a second task that is still running (a conversion after a move) is not waited
    for again - the user already chose to close."""
    from test_p2_ui import build
    make_deck_db(deck_db_path, [])
    win = build(qtbot)
    win._close_without_waiting()                   # pressed during an earlier wait
    t = threading.Thread(target=time.sleep, args=(5,), daemon=True)
    t.start()
    t0 = time.monotonic()
    assert win.wait_threads([t], limit=30) is False
    assert time.monotonic() - t0 < 1
    assert win.transport.isEnabled() and win.transport.parentWidget().isEnabled()


# ---- N2: "copied" and "added" are told apart when copies could not be saved ---------------------------------

def test_import_done_says_added_and_copied_apart(qtbot, deck_db_path):
    from PySide6.QtWidgets import QLabel

    from moum_player.library import importer
    from moum_player.library.player_db import LibRow
    from moum_player.ui.import_panel import ImportPanel
    from test_p2_ui import build
    make_deck_db(deck_db_path, [])
    win = build(qtbot)
    p = ImportPanel(win, [], start=False)
    qtbot.addWidget(p)
    rows = [LibRow(path=f"/m/A/{i}.flac", mode="copy") for i in range(4)]
    p.run_res = importer.RunResult(added=rows)
    p.unsaved = [r.path for r in rows]
    p.store_error = "disk full"
    p.step = "done"
    p.rebuild()
    text = " ".join(lb.text() for lb in p.findChildren(QLabel))
    assert "0 songs added to the library (4 copied to" in text
    assert "0 songs copied to" not in text


# ---- N3 / B23 / B16: the rewritten file keeps its permissions; write_files parses each file once --------------

def test_tag_write_keeps_the_permission_bits(tmp_path):
    import os
    import stat
    import sys

    import pytest
    pytest.importorskip("mutagen")
    from moum_player.library import tag_writer as tw
    from synth import write_audio
    if sys.platform == "win32":
        pytest.skip("POSIX permission bits")
    p = write_audio(tmp_path / "song.flac", 4410)
    os.chmod(p, 0o644)
    assert tw.write_tags(p, {"title": "New"})
    assert stat.S_IMODE(os.stat(p).st_mode) == 0o644


def test_write_files_reads_each_file_once_and_logs_what_it_overwrites(tmp_path, monkeypatch):
    import json

    import pytest
    pytest.importorskip("mutagen")
    from moum_player.library import tag_writer as tw
    from synth import write_audio
    p = write_audio(tmp_path / "song.flac", 4410)
    tw.write_tags(p, {"title": "Old"})
    opened = []
    real = tw._open
    monkeypatch.setattr(tw, "_open", lambda f, *a: opened.append(Path(f).name) or real(f, *a))
    log = tmp_path / "player_tag_log.jsonl"
    res = tw.write_files([(p, {"title": "New"}, None)], log)
    assert res.written
    assert opened.count("song.flac") == 1                       # the snapshot; the write works on its temp copy
    assert tw._canon(real(p), ".flac")["title"] == "New"
    line = json.loads(log.read_text(encoding="utf-8").splitlines()[0])
    assert line["old"]["title"] == "Old"


# ---- B19: a song that is not stored exactly as asked costs one pass over moum deck, not one per play ----------

def test_deck_lookups_reuse_one_path_map_until_the_deck_changes(tmp_path, monkeypatch):
    import sqlite3

    from moum_player.library import deck_gain, deck_paths, deck_rescan
    deck_paths.forget()
    db = make_deck_db(tmp_path / "deck.db", [{"rel_path": "a.flac"}, {"rel_path": "b.flac"}])
    c = sqlite3.connect(db)
    c.execute("ALTER TABLE tracks ADD COLUMN auto_gain_db REAL")
    c.execute("UPDATE tracks SET auto_gain_db=-3.5 WHERE rel_path='a.flac'")
    c.commit()
    c.close()
    _age(db, 60)                                             # written a minute ago, not just now
    keyed = []
    real = deck_paths.path_key
    monkeypatch.setattr(deck_paths, "path_key", lambda p: keyed.append(p) or real(p))
    other = "sub/../a.flac"                                  # the same file, not the stored string
    assert deck_gain.read_deck_gain_db(db, other) == -3.5
    first = len(keyed)
    assert first == 2                                        # one pass over the two rows
    assert deck_gain.read_deck_gain_db(db, other) == -3.5
    assert deck_gain.read_deck_gain_db(db, "own/song.flac") is None    # moum player's own song
    assert len(keyed) == first                               # no new pass
    import time
    time.sleep(0.01)
    c = sqlite3.connect(db)
    c.execute("INSERT INTO tracks (id, rel_path, added_at, auto_gain_db) VALUES (3, 'c.flac', '2026', -1.0)")
    c.commit()
    c.close()
    assert deck_gain.read_deck_gain_db(db, "sub/../c.flac") == -1.0     # the deck changed: the map is rebuilt
    assert len(keyed) == first + 3
    deck_paths.forget()


def _age(db, seconds):
    import os
    for f in (db, db.with_name(db.name + "-wal")):
        if f.exists():
            st = f.stat()
            os.utime(f, (st.st_atime - seconds, st.st_mtime - seconds))


def test_deck_path_map_is_not_kept_while_the_deck_was_just_written(tmp_path, monkeypatch):
    """P3 (B19): on a drive with coarse file times (FAT: 2 s) two commits within that time can leave the same time
    and size. A map read from a file changed in the last few seconds is used once and not kept."""
    import os
    import sqlite3

    from moum_player.library import deck_paths
    deck_paths.forget()
    db = make_deck_db(tmp_path / "deck.db", [{"rel_path": "a.flac"}])
    st = db.stat()
    coarse = (int(time.time()) // 2) * 2                     # a FAT time, a moment ago
    os.utime(db, ns=(st.st_atime_ns, coarse * 10**9))
    size = db.stat().st_size

    def read():
        c = sqlite3.connect(db)
        try:
            return deck_paths.rel_path_index(c, db)
        finally:
            c.close()

    assert set(read()) == {deck_paths.path_key("a.flac")}
    c = sqlite3.connect(db)                                  # another commit, same size, same coarse time
    c.execute("UPDATE tracks SET rel_path='b.flac' WHERE rel_path='a.flac'")
    c.commit()
    c.close()
    os.utime(db, ns=(st.st_atime_ns, coarse * 10**9))
    assert db.stat().st_size == size
    assert set(read()) == {deck_paths.path_key("b.flac")}   # not the map kept from before
    _age(db, 60)
    assert set(read()) == {deck_paths.path_key("b.flac")}
    assert deck_paths._CACHE                                 # an older file: its map is kept
    deck_paths.forget()


# ---- B19: a big player.db is not read whole at every start; removing songs reads only those rows --------------

def test_big_player_db_runs_the_quick_check_once_a_week(tmp_path, monkeypatch):
    import sqlite3

    from moum_player.library import player_db as P
    f = tmp_path / "player.db"
    P.PlayerDB(f).close()
    checks = []
    real = P.PlayerDB._quick_check_due

    def due(self):
        r = real(self)
        checks.append(r)
        return r

    monkeypatch.setattr(P.PlayerDB, "_quick_check_due", due)
    monkeypatch.setattr(P.PlayerDB, "QUICK_CHECK_ALWAYS_BYTES", 0)       # count this one as big
    P.PlayerDB(f).close()                                                # checked when it was made (small then)
    P.PlayerDB(f).close()
    assert checks == [False, False]
    c = sqlite3.connect(f)
    c.execute("UPDATE meta SET value='0' WHERE key='quick_check_at'")    # a week (and more) ago
    c.commit()
    c.close()
    P.PlayerDB(f).close()
    assert checks == [False, False, True]
    P.PlayerDB(f).close()
    assert checks == [False, False, True, False]


def test_remove_library_reads_only_the_rows_it_removes(tmp_path):
    from moum_player.library.player_db import LibRow, PlayerDB, path_key
    db = PlayerDB(tmp_path / "player.db")
    db.add_library([LibRow(path=f"/m/{i}.flac") for i in range(5)])
    gone = db.remove_library([path_key("/m/1.flac"), path_key("/m/3.flac"), path_key("/m/none.flac")])
    assert sorted(r.path for r in gone) == ["/m/1.flac", "/m/3.flac"]
    assert [r.path for r in db.library_rows()] == ["/m/0.flac", "/m/2.flac", "/m/4.flac"]
    db.close()


# ---- B20: the USB copy of player.db -----------------------------------------------------------------------------

def test_player_db_copy_handles_uri_characters_and_keeps_the_old_copy_on_failure(tmp_path):
    import sqlite3

    import pytest
    from moum_player.library.export_deck_usb import _backup_db
    folder = tmp_path / "a#b?c%20d"
    folder.mkdir()
    src = folder / "player.db"
    c = sqlite3.connect(src)
    c.execute("CREATE TABLE t (x)")
    c.execute("INSERT INTO t VALUES (42)")
    c.commit()
    c.close()
    out = tmp_path / "usb"
    out.mkdir()
    _backup_db(src, out / "player.db")
    c = sqlite3.connect(out / "player.db")
    assert c.execute("SELECT x FROM t").fetchone() == (42,)
    c.close()
    bad = tmp_path / "bad.db"
    bad.write_bytes(b"not a database" * 100)
    with pytest.raises(sqlite3.DatabaseError):
        _backup_db(bad, out / "player.db")
    c = sqlite3.connect(out / "player.db")
    assert c.execute("SELECT x FROM t").fetchone() == (42,)     # the previous copy is whole
    c.close()
    assert sorted(p.name for p in out.iterdir()) == ["player.db"]


# ---- B21: Find missing files does not offer a file from the recycle bin -----------------------------------------

def test_find_missing_files_skips_the_recycle_bin(tmp_path):
    from moum_player.library import relink
    (tmp_path / "$RECYCLE.BIN" / "S-1").mkdir(parents=True)
    (tmp_path / "$RECYCLE.BIN" / "S-1" / "$R1.flac").write_bytes(b"x" * 10)
    (tmp_path / "Music").mkdir()
    (tmp_path / "Music" / "song.flac").write_bytes(b"x" * 10)
    found = list(relink._audio_files(str(tmp_path)))
    assert [p.replace("\\", "/").split("/")[-1] for p in found] == ["song.flac"]


# ---- A19: the export panel stays busy until the worker's result has been handled --------------------------------

def test_export_panel_is_busy_until_its_result_arrives(qtbot):
    from PySide6.QtWidgets import QApplication

    from moum_player.ui.export_panel import ExportPanel
    from moum_player.ui.worker import Worker
    p = ExportPanel.__new__(ExportPanel)
    p.job = Worker(lambda job: None).start()
    p.job.join(5)                                       # ended, result still queued
    assert ExportPanel.busy(p) and ExportPanel.wait(p, 0.1)
    QApplication.processEvents()                        # the result has arrived (_on_finished would run now)
    assert not ExportPanel.busy(p)


# ---- A20: a worker thread uses the deck target noted on the UI thread ---------------------------------------------

def test_rescan_request_from_a_worker_uses_the_target_noted_on_the_ui_thread(qtbot, deck_db_path, monkeypatch):
    from moum_player.library import deck_rescan
    from test_p2_ui import build
    make_deck_db(deck_db_path, [])
    win = build(qtbot)
    win._note_rescan_target()
    seen = []
    monkeypatch.setattr(deck_rescan, "request_rescan", lambda db, paths, busy, watcher=None: seen.append(db) or 1)
    monkeypatch.setattr(type(win), "_deck_rescan_target",
                        lambda self: (_ for _ in ()).throw(AssertionError("read on the worker")))
    out = []
    t = threading.Thread(target=lambda: out.append(win.request_deck_rescan(["/m/a.flac"])))
    t.start()
    t.join(5)
    assert out == [1] and seen == [win.deck_db_path()]


def test_e2_a_failed_moum_deck_read_says_why_instead_of_reading_forever(qtbot, lib, tmp_path, monkeypatch):
    from moum_player.library import deck_sync
    from moum_player.ui.export_panel import ExportContext, ExportPanel

    calls, go = [], threading.Event()

    def broken(*a, **k):
        calls.append(1)
        go.wait(5)                                               # still reading while the panel is looked at
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(deck_sync, "plan", broken)
    ctx = ExportContext(tracks=list(lib["data"].tracks), playlists=list(lib["data"].playlists), deck_db=lib["db"],
                        roots=[str(lib["music"])])
    drives = [{"id": "folder", "name": "Choose folder…", "kind": "Folder", "fs": "", "cap": 0, "free": 0, "last": ""}]
    p = ExportPanel(drives, len(ctx.tracks), 3.0, [], ctx=ctx)
    qtbot.addWidget(p)
    p.state.update(dest="folder", folder=str(tmp_path / "x"), format="deck_pc")
    p.rebuild()
    assert p.sync_pending()
    go.set()
    qtbot.waitUntil(lambda: not p.sync_pending(), timeout=5000)
    ok, why = p.can_export()
    assert not ok and "could not be read" in why and "database is locked" in why
    p.rebuild()
    p.rebuild()
    assert len(calls) == 1                                       # not tried again on every repaint
    p.set_value("comment", not p.state["comment"])               # a change tries again
    qtbot.waitUntil(lambda: len(calls) == 2, timeout=5000)

